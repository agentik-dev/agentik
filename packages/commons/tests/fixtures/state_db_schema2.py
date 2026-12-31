# Frozen schema 2 opener and DDL from 68222bf6c, used for empty and newer stores only.
from __future__ import annotations

import builtins
import contextlib
import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
from collections import namedtuple

SCHEMA_VERSION = 2
IDENTITY_TIMEOUT = 10                   # seconds one `git rev-parse` may take
MIGRATE_BUDGET = 30.0                   # seconds of git the move to schema 2 may spend, in all
MIGRATE_LOCKS = 3                       # phase B's locks at most (`_migrate`)
GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                     "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
                     "GIT_NAMESPACE")
RUN_NAME_KEY = "records_repo"           # a schema 1 run's name, in its `counts`
GATE_ISSUE = "gate: unreadable result.json"
MIN_SQLITE = (3, 54, 0)
BUSY_TIMEOUT_MS = 1500
S4_DAYS = 30
ARTIFACT_DAYS = 90
DAY = 86400
SNAPSHOT_SCHEMA = "agentik.snapshot/1"
SNAPSHOT_FILE = os.path.join("state", "snapshot-open.json")
ASK_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ASK_LENGTH = 10
MAX_RESULT_BYTES = 65536                # a gate result is a few KiB
MAX_JSON_DEPTH = 256                    # a gate result nests a few deep
MAX_SNAPSHOT_BYTES = 64 * 1024 * 1024   # the largest snapshot `agentik state` writes or reads
READ_ERRORS = (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError)
TIME_MIN = -62135596800                 # 0001-01-01T00:00:00Z
TIME_MAX = 253402300800                 # 10000-01-01T00:00:00Z


_JSON_TOKEN = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*(?:"|\\?$)|[\[\]{}]', re.S)


def _check_json_depth(text: str, limit: int = MAX_JSON_DEPTH) -> None:
    """Raise `RecursionError` when `text` nests arrays and objects past `limit`, before any
    parse: every Python 3 parses a file that shallow, and how deep a file 3.x's C scanner
    takes before it raises differs from one release to the next (3.15 raises on none).
    Brackets inside a JSON string, `\\"` escapes included, are not counted."""
    depth = 0
    for m in _JSON_TOKEN.finditer(text):
        c = m.group()
        if c in "[{":
            depth += 1
            if depth > limit:
                raise RecursionError("JSON nesting exceeds %d" % limit)
        elif c in "]}":
            depth -= 1


class StateError(Exception):
    """The store refused; `reason` says why in one line, `code` names it for a verb's JSON."""

    code = "store_unavailable"

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Unavailable(StateError):
    """No store here: SQLite too old, FTS5 absent, or the file cannot be opened."""


class TooNew(StateError):
    """The file's schema version is above `SCHEMA_VERSION`."""


class SnapshotInvalid(StateError):
    """The snapshot cannot be restored; `reason` names the place at fault, never its value."""

    code = "snapshot_invalid"


class SnapshotTooLarge(StateError):
    """The snapshot to write is over `MAX_SNAPSHOT_BYTES`; nothing was written."""

    code = "snapshot_too_large"


class RepoUnreadable(StateError):
    """git cannot tell which repository a root is (`repo_identity`)."""

    code = "repo_unreadable"


class InvalidEncoding(StateError):
    """A root, or the path git names for it, is not UTF-8 or holds a NUL."""

    code = "invalid_encoding"


class RecordsNameEmpty(StateError):
    """The records name is empty: no `records_repo` given, and the root has no folder name."""

    code = "records_repo_empty"


class RecordsNameTaken(StateError):
    """The records name is bound to another repository (`bound_identity`), or held
    (`held`, `held_detail`) and not claimed; `identity` is the writer's."""

    code = "records_repo_taken"

    def __init__(self, name: str, *, bound_identity, held, held_detail, identity: str):
        if held:
            why = "the records name %s is held (%s): %s" % (name, held, held_detail or "")
        else:
            why = ("the records name %s is bound to the repository at %s; this root's is %s"
                   % (name, bound_identity, identity))
        super().__init__(why)
        self.name = name
        self.bound_identity = bound_identity
        self.held = held
        self.held_detail = held_detail
        self.identity = identity


Identity = namedtuple("Identity", "identity kind")
Identity.__doc__ = """A repository: `identity` the disk-spelled real path of its common git
directory (`kind` `git`), or of a folder no git repository holds (`kind` `folder`)."""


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
# Version 2: a records name bound to one repository (the design record's section 2, as
# written). The tables and columns come before the back-fill, the triggers after it.
_V2 = (
    """CREATE TABLE repositories (
  id INTEGER PRIMARY KEY,
  identity TEXT NOT NULL UNIQUE CHECK (typeof(identity) = 'text' AND identity <> ''
                                      AND instr(identity, char(0)) = 0),
  kind TEXT NOT NULL CHECK (kind IN ('git', 'folder')),
  first_seen_at TEXT NOT NULL)""",
    """CREATE TABLE records_names (
  name TEXT NOT NULL PRIMARY KEY CHECK (typeof(name) = 'text' AND name <> ''),
  repo_id INTEGER REFERENCES repositories(id),
  held TEXT CHECK (held IN ('gone', 'shared', 'unknown')),
  held_detail TEXT CHECK (held_detail IS NULL OR typeof(held_detail) = 'text'),
  bound_at TEXT NOT NULL,
  CHECK ((repo_id IS NULL) <> (held IS NULL)),
  CHECK (held IS NOT NULL OR held_detail IS NULL))""",
    """ALTER TABLE import_runs ADD COLUMN kind TEXT NOT NULL DEFAULT 'rows'
  CHECK (kind IN ('rows', 'results'))""",
    "ALTER TABLE import_runs ADD COLUMN records_repo TEXT",
    "ALTER TABLE import_runs ADD COLUMN repo_id INTEGER REFERENCES repositories(id)",
)
_V2_TRIGGERS = (
    """CREATE TRIGGER import_runs_bound BEFORE INSERT ON import_runs
  WHEN (NEW.kind = 'rows' AND NOT EXISTS (SELECT 1 FROM records_names
          WHERE name = NEW.records_repo AND repo_id = NEW.repo_id))
    OR (NEW.kind = 'results' AND (NEW.records_repo IS NOT NULL OR NEW.repo_id IS NOT NULL))
  BEGIN SELECT RAISE(ABORT, 'agentik store schema 2: the run''s records name is not bound to its repository; update the agentik plugin'); END""",
    """CREATE TRIGGER import_runs_fixed BEFORE UPDATE OF kind, records_repo, repo_id ON import_runs
  BEGIN SELECT RAISE(ABORT, 'agentik store schema 2: a run''s kind, name and repository do not change'); END""",
    """CREATE TRIGGER records_names_once BEFORE INSERT ON records_names
  WHEN EXISTS (SELECT 1 FROM records_names WHERE name = NEW.name)
  BEGIN SELECT RAISE(ABORT, 'agentik store schema 2: the records name has a record'); END""",
    """CREATE TRIGGER records_names_fixed BEFORE UPDATE OF name, repo_id ON records_names
  WHEN OLD.repo_id IS NOT NULL OR NEW.name IS NOT OLD.name
  BEGIN SELECT RAISE(ABORT, 'agentik store schema 2: a bound records name does not change'); END""",
    """CREATE TRIGGER records_names_kept BEFORE DELETE ON records_names
  WHEN EXISTS (SELECT 1 FROM import_runs WHERE records_repo = OLD.name)
  BEGIN SELECT RAISE(ABORT, 'agentik store schema 2: a records name with runs is kept'); END""",
)
_MIGRATIONS = {1: _V1, 2: _V2}
_NOTES = {1: "version 1: hq ADR 138's tables",
          2: "version 2: each records name bound to one repository"}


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


@contextlib.contextmanager
def _one_moment(conn):
    """One read transaction over every read made within it, or the caller's where one is open."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def open(path, *, readonly: bool = False, probe=probe) -> sqlite3.Connection:  # noqa: A001
    """A connection to the store at `path`, schema version 2 made where it is absent and a
    version 1 store moved to it (`_migrate`).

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


def schema_version(conn) -> int:
    """The store's schema version: 0 for an empty file, 1 for a store no schema 2 library has
    written, 2 at this module's (a read-only open never migrates)."""
    return _version(conn)


def _migrate(conn) -> None:
    """Make the schema where it is absent; move a version 1 store to 2 in two phases.

    Phase A, with no lock, resolves each distinct import root to a repository with git
    (`_resolve_roots`). Phase B, one `BEGIN IMMEDIATE`, reads the version again (2: nothing to
    do), reads every run and row from the tables, and where a root the lock shows is not in
    phase A's map rolls back, resolves it, and locks again, `MIGRATE_LOCKS` locks at most, the
    last lock's missing roots `unreadable`. The DDL, the back-fill and version row 2 are one
    transaction: a failure leaves version 1 whole."""
    with _immediate(conn):
        v = _version(conn)
        if v > SCHEMA_VERSION:
            raise TooNew("schema version %d is above %d" % (v, SCHEMA_VERSION))
        if v == 0:
            for stmt in _V1 + _V2 + _V2_TRIGGERS:
                conn.execute(stmt)
            for n in (1, 2):
                conn.execute("INSERT INTO schema_version (version, applied_at, note) "
                             "VALUES (?, ?, ?)", (n, iso(time.time()), _NOTES[n]))
            return
        if v == SCHEMA_VERSION:
            return
        raise AssertionError("fixture used for a schema 1 migration")
