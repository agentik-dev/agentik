"""agentik_core.state_db: the machine's operational store (hq ADR 138), as a library.

One SQLite file holds work items, findings, check-queue jobs, checkout leases, the owner's
question batches and the review reports' index. No hook opens it (hq ADR 138); a hook writes a
heartbeat through `agentik_core.spools`, which never imports this module.

- `open(path)` sets WAL, foreign keys and a 1500 ms busy timeout on every connection and makes
  schema version 1 in one `BEGIN IMMEDIATE`. It refuses, as `Unavailable(<reason>)`, an SQLite
  below 3.54.0 or one without FTS5, and makes no folder. A file whose version is above this
  module's raises `TooNew`.
- Times are UTC ISO-8601 text to the second (`2025-12-13T10:00:00Z`); every accessor that
  reads the clock takes `now`, epoch seconds, from its caller.
- A connection is in autocommit mode; each accessor holds its own `BEGIN IMMEDIATE`.
- `export_snapshot` writes the format `agentik.snapshot/1`, this module's own: an object with
  `schema`, `work_items` (the open ones) and `findings` (the parked S3 ones), each a list of
  the table's rows by id, keys sorted, so an unchanged store gives the same bytes.

Python 3.9 floor; standard library alone.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
import urllib.parse

SCHEMA_VERSION = 1
MIN_SQLITE = (3, 54, 0)
BUSY_TIMEOUT_MS = 1500
S4_DAYS = 30
ARTIFACT_DAYS = 90
DAY = 86400
SNAPSHOT_SCHEMA = "agentik.snapshot/1"
SNAPSHOT_FILE = os.path.join("state", "snapshot-open.json")
ASK_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ASK_LENGTH = 10


class StateError(Exception):
    """The store refused; `reason` says why in one line."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Unavailable(StateError):
    """No store here: SQLite too old, FTS5 absent, or the file cannot be opened."""


class TooNew(StateError):
    """The file's schema version is above `SCHEMA_VERSION`."""


# Version 1: the prototype's tables the owner named (hq ADR 138), `records_repo` as text.
_V1 = (
    """CREATE TABLE schema_version (
        version     INTEGER PRIMARY KEY,
        applied_at  TEXT NOT NULL,
        note        TEXT NOT NULL)""",
    """CREATE TABLE work_items (
        id            INTEGER PRIMARY KEY,
        records_repo  TEXT NOT NULL,
        key           TEXT NOT NULL,
        title         TEXT,
        level         TEXT CHECK (level IN ('S1', 'S2', 'S3', 'S4')),
        level_raw     TEXT,
        origin        TEXT,
        base          TEXT,
        branch        TEXT,
        shape         TEXT,
        status        TEXT NOT NULL CHECK (status IN
                      ('open', 'landed', 'pushed', 'closed', 'withdrawn', 'dropped',
                       'unknown')),
        done_date     TEXT,
        done_raw      TEXT,
        ruling        TEXT,
        owed          TEXT,
        has_row_file  INTEGER NOT NULL DEFAULT 1,
        source_path   TEXT,
        source_sha256 TEXT,
        imported_at   TEXT NOT NULL,
        closed_at     TEXT,
        UNIQUE (records_repo, key))""",
    "CREATE INDEX work_items_status ON work_items(status, level)",
    """CREATE TABLE findings (
        id            INTEGER PRIMARY KEY,
        records_repo  TEXT NOT NULL,
        ext_id        TEXT NOT NULL,
        level         TEXT CHECK (level IN ('S1', 'S2', 'S3', 'S4')),
        area          TEXT,
        section       TEXT,
        finding       TEXT NOT NULL,
        evidence      TEXT,
        origin        TEXT,
        status        TEXT NOT NULL DEFAULT 'parked'
                      CHECK (status IN ('parked', 'open', 'promoted', 'closed', 'expired')),
        work_item_id  INTEGER REFERENCES work_items(id),
        source_path   TEXT,
        source_line   INTEGER,
        source_sha256 TEXT,
        parked_at     TEXT NOT NULL,
        expires_at    TEXT,
        UNIQUE (records_repo, ext_id))""",
    "CREATE INDEX findings_due ON findings(status, expires_at)",
    """CREATE TABLE gate_jobs (
        job_id        TEXT PRIMARY KEY,
        repo_path     TEXT,
        head_sha      TEXT,
        label         TEXT,
        command       TEXT,
        state         TEXT NOT NULL CHECK (state IN ('queued', 'running', 'exit', 'cut', 'lost')),
        exit_code     INTEGER,
        started_at    TEXT,
        ended_at      TEXT,
        seconds       REAL,
        log_path      TEXT,
        result_json   TEXT,
        land_on_green INTEGER NOT NULL DEFAULT 0,
        caller        TEXT)""",
    """CREATE TABLE checkout_leases (
        checkout_path TEXT PRIMARY KEY,
        session_id    TEXT NOT NULL,
        purpose       TEXT,
        acquired_at   TEXT NOT NULL,
        expires_at    TEXT NOT NULL)""",
    """CREATE TABLE ask_batches (
        id            INTEGER PRIMARY KEY,
        nonce_sha256  TEXT NOT NULL UNIQUE,
        session_id    TEXT NOT NULL,
        created_at    TEXT NOT NULL,
        expires_at    TEXT NOT NULL,
        consumed_at   TEXT,
        questions     TEXT NOT NULL)""",
    """CREATE TABLE review_artifacts (
        id            INTEGER PRIMARY KEY,
        work_item_id  INTEGER REFERENCES work_items(id) ON DELETE CASCADE,
        path          TEXT NOT NULL UNIQUE,
        sha256        TEXT NOT NULL,
        bytes         INTEGER NOT NULL,
        keep_until    TEXT,
        created_at    TEXT NOT NULL)""",
    """CREATE TABLE import_runs (
        id            INTEGER PRIMARY KEY,
        started_at    TEXT NOT NULL,
        finished_at   TEXT,
        source_root   TEXT NOT NULL,
        dry_run       INTEGER NOT NULL,
        counts        TEXT)""",
    """CREATE TABLE import_issues (
        id            INTEGER PRIMARY KEY,
        run_id        INTEGER NOT NULL REFERENCES import_runs(id) ON DELETE CASCADE,
        kind          TEXT NOT NULL,
        path          TEXT NOT NULL,
        detail        TEXT)""",
    "CREATE INDEX import_issues_kind ON import_issues(run_id, kind)",
    """CREATE TABLE search_docs (
        id            INTEGER PRIMARY KEY,
        kind          TEXT NOT NULL CHECK (kind IN ('artifact', 'finding', 'work_item')),
        ref_id        INTEGER NOT NULL,
        UNIQUE (kind, ref_id))""",
    """CREATE VIRTUAL TABLE search USING fts5(
        title, body,
        content = '', contentless_delete = 1, tokenize = 'unicode61 remove_diacritics 2')""",
)
_MIGRATIONS = {1: _V1}
_NOTES = {1: "version 1: hq ADR 138's tables"}


def iso(t: float) -> str:
    """Epoch seconds as UTC ISO-8601 text to the second."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def probe() -> tuple:
    """(the linked SQLite's version tuple, whether FTS5 is compiled in)."""
    c = sqlite3.connect(":memory:")
    try:
        opts = {r[0] for r in c.execute("PRAGMA compile_options")}
    finally:
        c.close()
    return tuple(sqlite3.sqlite_version_info), "ENABLE_FTS5" in opts


def _refusal(found) -> str | None:
    version, fts5 = found
    if tuple(version) < MIN_SQLITE:
        return "SQLite %s is below %s" % (".".join(map(str, version)),
                                          ".".join(map(str, MIN_SQLITE)))
    if not fts5:
        return "SQLite %s has no FTS5" % ".".join(map(str, version))
    return None


def _version(conn) -> int:
    has = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                       "AND name = 'schema_version'").fetchone()
    if not has:
        return 0
    v = conn.execute("SELECT max(version) FROM schema_version").fetchone()[0]
    return int(v or 0)


@contextlib.contextmanager
def _immediate(conn):
    """One write transaction, taken at its start (`BEGIN IMMEDIATE`)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def open(path, *, readonly: bool = False, probe=probe) -> sqlite3.Connection:  # noqa: A001
    """A connection to the store at `path`, schema version 1 made where it is absent.

    `readonly` opens `mode=ro` and never migrates. `probe` returns (version tuple, has FTS5);
    tests inject it. Nothing creates a folder: an absent one is `Unavailable`."""
    why = _refusal(probe())
    if why:
        raise Unavailable(why)
    path = os.path.abspath(os.fspath(path))
    try:
        if readonly:
            uri = "file:%s?mode=ro" % urllib.parse.quote(path)
            conn = sqlite3.connect(uri, uri=True, isolation_level=None)
        else:
            conn = sqlite3.connect(path, isolation_level=None)
        conn.execute("PRAGMA busy_timeout = %d" % BUSY_TIMEOUT_MS)
    except sqlite3.Error as err:
        raise Unavailable("cannot open %s: %s" % (path, err)) from None
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        if readonly:
            conn.execute("PRAGMA query_only = ON")
            v = _version(conn)
            if v > SCHEMA_VERSION:
                raise TooNew("schema version %d is above %d" % (v, SCHEMA_VERSION))
            return conn
        mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        if str(mode).lower() != "wal":
            raise Unavailable("journal mode is %s, not wal" % mode)
        _migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _migrate(conn) -> None:
    with _immediate(conn):
        v = _version(conn)
        if v > SCHEMA_VERSION:
            raise TooNew("schema version %d is above %d" % (v, SCHEMA_VERSION))
        for n in range(v + 1, SCHEMA_VERSION + 1):
            for stmt in (_V1 if n == 1 else _MIGRATIONS[n]):
                conn.execute(stmt)
            conn.execute("INSERT INTO schema_version (version, applied_at, note) "
                         "VALUES (?, ?, ?)", (n, iso(time.time()), _NOTES[n]))
