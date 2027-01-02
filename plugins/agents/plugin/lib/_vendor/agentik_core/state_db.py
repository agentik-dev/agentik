"""agentik_core.state_db: the machine's operational store (hq ADR 138), as a library.

One SQLite file holds work items, findings, check-queue jobs, checkout leases, the owner's
question batches and the review reports' index. No hook opens it (hq ADR 138); a hook writes a
heartbeat through `agentik_core.spools`, which never imports this module.

- `open` accepts the current schema only. Creation is explicit. `version` reads any schema.
  `migrate` and `restore` are the activation's only transitions between schema 2 and 3.
- Times are UTC ISO-8601 text to the second (`2025-12-13T10:00:00Z`); every accessor that
  reads the clock takes `now`, epoch seconds, from its caller.
- A connection is in autocommit mode; each accessor holds its own `BEGIN IMMEDIATE`.
- Schema 2 binds each records name to one repository (`records_names`, `repositories`):
  `import_hq` and `park_finding` bind a name on its first write and refuse it from another
  repository (`RecordsNameTaken`); five triggers keep a binding from changing.
- Schema 3 gives each repository that holds records a product (item 1.1): `product_id`, the
  first records name bound to it, is the same text on every machine, and `repositories`
  resolves it to this machine's path. A row's `product_id` is set by a trigger from its records
  name's binding, null where the name is held. A gate job's `target_repo_id` is the repository
  it ran in (`gate_target`), null where this machine cannot tell. A gate job whose result holds
  what its check covered (`COVERAGE`) has a `head_tree`, whatever its `base_tree` is: a null
  `base_tree` beside one means that every component was selected, and a null `head_tree` that
  the coverage is not known.
- `export_snapshot` writes one product's records as `agentik.snapshot/2`, this module's own: an
  object with `schema`, `product_id`, `work_items` (the open ones), `findings` (the parked S3
  ones) and `closed_findings`, each a list of rows by id, keys sorted, so an unchanged store
  gives the same bytes. `backup` alone writes the records of every product.
- `import_snapshot` restores such a file, with the `closed_tombstones` that `agentik state
  export` adds to it: what the store lacks is added, and nothing is reopened or refreshed.

Python 3.9 floor; standard library alone.
"""
from __future__ import annotations

import builtins
import calendar
import contextlib
import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import tempfile
import time
import urllib.parse
from collections import namedtuple

from .gitguard import GIT_LOCATION_VARS, IdentityRefused, identity_read

SCHEMA_VERSION = 3
IDENTITY_TIMEOUT = 10                   # seconds one `git rev-parse` may take
MIGRATE_BUDGET = 30.0                   # total seconds for gate target resolution
MIGRATE_LOCKS = 3                       # historical schema 1 fixture's limit
RUN_NAME_KEY = "records_repo"           # a schema 1 run's name, in its `counts`
GATE_ISSUE = "gate: unreadable result.json"
COVERAGE_ISSUE = "gate: what the check covered is not kept"
# What a check covered, by the keys of the session's result and by the columns: the tree its
# selection was counted from, its commit's tree, why it was selected so, the components completed.
COVERAGE = ("base_tree", "head_tree", "selection_reason", "completed_components")
MIN_SQLITE = (3, 54, 0)
BUSY_TIMEOUT_MS = 1500
S4_DAYS = 30
ARTIFACT_DAYS = 90
DAY = 86400
SNAPSHOT_SCHEMA = "agentik.snapshot/2"
SNAPSHOT_SCHEMA_1 = "agentik.snapshot/1"     # still read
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


class HandoffRefused(StateError):
    """`HANDOFF.md` cannot be joined to the row folders; `reason` names its line."""

    code = "handoff_refused"


class ProductUnresolved(StateError):
    """A repository or a name that no product of the store answers to."""

    code = "product_unresolved"


class ProductMismatch(StateError):
    """A snapshot of one product, given for the repository of another."""

    code = "product_mismatch"


class SchemaOld(StateError):
    """The store needs activation before any client may read or write it."""

    code = "schema_old"


class WritePending(Unavailable):
    """A cut write stands beside the store. `way` is the command that takes it in: a reader does a
    -wal, and only a writer clears a rollback journal whose header was never written."""

    way = "agentik work status"


class BackupRefused(StateError):
    """A backup's destination that cannot be written; `code` says which rule."""

    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code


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
# Version 3: the build order in the store (row s2-work-cutover, section 1, W7 to W11): a
# work item's number, position, parent and HANDOFF cells, and a finding's `parked_at` that may
# be null (a finding with no date never expires). A number is not unique: W9 holds it among
# open items at the import, and no index spans closed ones.
_V3_ITEM = ("number INTEGER", "position INTEGER", "parent_number INTEGER", "target_repo TEXT",
            "where_ref TEXT", "state_note TEXT", "depends_on TEXT", "statements TEXT",
            "landed_sha TEXT", "close_reason TEXT", "handoff_item TEXT", "handoff_level TEXT",
            "handoff_repo TEXT")
_V3 = tuple("ALTER TABLE work_items ADD COLUMN " + c for c in _V3_ITEM) + (
    "CREATE INDEX work_items_number ON work_items(records_repo, number)",
    "CREATE INDEX gate_jobs_repo ON gate_jobs(repo_path)",
    "CREATE INDEX gate_jobs_label ON gate_jobs(label)",
    _V1[3].replace("CREATE TABLE findings (", "CREATE TABLE findings_v3 (").replace(
        "parked_at     TEXT NOT NULL", "parked_at     TEXT"),
    "INSERT INTO findings_v3 SELECT * FROM findings",
    "DROP TABLE findings",
    "ALTER TABLE findings_v3 RENAME TO findings",
    _V1[4],
    # Item 1.1: the product each row belongs to, and the repository each gate job ran in.
    "ALTER TABLE repositories ADD COLUMN product_id TEXT",
    "CREATE UNIQUE INDEX repositories_product ON repositories(product_id)",
    "ALTER TABLE work_items ADD COLUMN product_id TEXT",
    "ALTER TABLE findings ADD COLUMN product_id TEXT",
    "ALTER TABLE gate_jobs ADD COLUMN target_repo_id INTEGER REFERENCES repositories(id)",
    *("ALTER TABLE gate_jobs ADD COLUMN %s TEXT" % c for c in COVERAGE),
    "CREATE INDEX work_items_product ON work_items(product_id, status)",
    "CREATE INDEX findings_product ON findings(product_id, status)",
    "CREATE INDEX gate_jobs_target ON gate_jobs(target_repo_id, label)",
)
# A new row takes its product from its records name's binding, whoever writes it and whatever
# product it was given, so that no writer can file a row under another product.
_V3_TRIGGERS = tuple("""CREATE TRIGGER %s_product AFTER INSERT ON %s
  BEGIN UPDATE %s SET product_id = (SELECT r.product_id FROM records_names n
          JOIN repositories r ON r.id = n.repo_id WHERE n.name = NEW.records_repo)
        WHERE id = NEW.id; END""" % (t, t, t) for t in ("work_items", "findings"))
_NO_PRODUCT = "product: a row of no product"
_NO_TARGET = "gate: a job of no known repository"
_MIGRATIONS = {1: _V1, 2: _V2, 3: _V3}
_NOTES = {1: "version 1: hq ADR 138's tables",
          2: "version 2: each records name bound to one repository",
          3: "version 3: the build order's cells; each row's product, each gate job's repository"}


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


def _state_home(env):
    return env.get("XDG_STATE_HOME") or os.path.join(env["HOME"], ".local", "state")


def default_path(env) -> str:
    """Only a frozen installation or plugin cache may infer the machine's store."""
    home = env.get("HOME")
    explicit = env.get("AGENTIK_STATE_DB")
    if explicit:
        if home and explicit.startswith("~/"):
            return os.path.join(home, explicit[2:])
        return explicit
    if home:
        cache = env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")
        roots = [os.path.join(cache, "plugins", "cache")]
        roots.extend(os.path.join(home, ".local", "share", "agentik-" + tool)
                     for tool in ("agents", "harness", "session"))
        here = os.path.realpath(__file__)
        if any(here.startswith(os.path.realpath(root) + os.sep) for root in roots):
            return os.path.join(_state_home(env), "agentik", "state.db")
    raise Unavailable("store unavailable outside an installation; give AGENTIK_STATE_DB or --db")


def _current(v):
    if not v:
        raise Unavailable("file holds no store (no schema_version table or version)")
    if v > SCHEMA_VERSION:
        raise TooNew("schema version %d is above %d" % (v, SCHEMA_VERSION))
    if v < SCHEMA_VERSION:
        raise SchemaOld("store unavailable at schema version %d, below %d; run "
                        "scripts/activate-store" % (v, SCHEMA_VERSION))


def _writable(path, create=False, timeout=BUSY_TIMEOUT_MS):
    mode = "rwc" if create else "rw"
    uri = "file:%s?mode=%s" % (urllib.parse.quote(os.path.abspath(path)), mode)
    try:
        return sqlite3.connect(uri, uri=True, isolation_level=None, timeout=timeout / 1000)
    except sqlite3.Error as err:
        raise Unavailable("cannot open %s: %s" % (path, err)) from None


def _create(conn):
    """Every table, index and trigger of this version's schema, in the caller's transaction."""
    for stmt in _V1 + _V2 + _V2_TRIGGERS:
        conn.execute(stmt)
    for n in (1, 2):
        conn.execute("INSERT INTO schema_version VALUES (?, ?, ?)",
                     (n, iso(time.time()), _NOTES[n]))
    _to_v3(conn, {})


def open(path, *, readonly: bool = False, create: bool = False,
         probe=probe) -> sqlite3.Connection:  # noqa: A001
    """Open the current schema. Only an explicit writable creation can initialize a store."""
    why = _refusal(probe())
    if why:
        raise Unavailable(why)
    path = os.path.abspath(path)
    stands = _regular(path)
    conn = _open_readonly(path, stands) if readonly else _writable(path, create, BUSY_TIMEOUT_MS)
    try:
        v = _version(conn)
        if v or readonly or not create:
            _current(v)
        if readonly:
            return conn
        conn.execute("PRAGMA foreign_keys = ON")
        mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        if str(mode).lower() != "wal":
            raise Unavailable("journal mode is %s, not wal" % mode)
        if not v:
            with _immediate(conn):
                current = _version(conn)
                if current:
                    _current(current)
                else:
                    _create(conn)
        return conn
    except BaseException as err:
        conn.close()
        if readonly and isinstance(err, sqlite3.Error):
            raise Unavailable("cannot read %s: %s" % (path, err)) from None
        raise


def _regular(path: str) -> bool:
    """Whether a regular file stands at `path`, a link followed. What stands there and is none
    is `Unavailable` before SQLite sees it: the library hangs on a FIFO. A path that cannot be
    read here is SQLite's to answer."""
    try:
        mode = os.stat(path).st_mode
    except (OSError, ValueError):
        return False
    if not stat.S_ISREG(mode):
        raise Unavailable("cannot open %s: it is not a regular file" % path)
    return True


def _open_readonly(path: str, stands: bool) -> sqlite3.Connection:
    """A `query_only` connection, `mode=ro`; where that cannot open the regular file that
    stands, `mode=rw`.

    Apple's SQLite opens a WAL store `mode=ro` only beside its `-wal` and `-shm` files, and
    Homebrew's removes them at its last close; a copied or restored store has none either.
    `mode=rw` makes those two files and no store. It is tried only where this user may write the
    file: SQLite gives the two the store's own mode. Both opens can fail as Unavailable."""
    for mode in ("ro", "rw") if stands else ("ro",):
        conn = None
        try:
            conn = sqlite3.connect("file:%s?mode=%s" % (urllib.parse.quote(path), mode), uri=True,
                                   isolation_level=None)
            conn.execute("PRAGMA busy_timeout = %d" % BUSY_TIMEOUT_MS)
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA query_only = ON")
            _version(conn)      # force the first read before accepting this mode
            return conn
        except BaseException as err:
            if conn is not None:
                conn.close()
            if not isinstance(err, sqlite3.Error):
                raise
            refused = isinstance(err, sqlite3.OperationalError)     # else no database: no retry
            if "locked" in str(err):
                raise Unavailable("cannot open %s: %s" % (path, err)) from None
            why = err
        if not refused:
            break
        if stands and mode == "ro" and not os.access(path, os.W_OK):
            why = "%s; this user may not write it, so no -wal and -shm are made beside it" % why
            break
    raise Unavailable("cannot open %s: %s" % (path, why)) from None


def schema_version(conn) -> int:
    """Read the version from an existing connection, zero where none is recorded."""
    return _version(conn)


def version(path) -> int:
    """Inspect any schema without creating a store or applying a client version check."""
    path = os.path.abspath(path)
    with contextlib.closing(_open_readonly(path, _regular(path))) as conn:
        try:
            return _version(conn)
        except sqlite3.Error as err:
            raise Unavailable("cannot read %s: %s" % (path, err)) from None


def _shape(conn) -> dict:
    """What the schema holds, by kind and name. A search index's own tables go by name alone."""
    shadow = {r[0] for r in conn.execute(
        "SELECT name FROM pragma_table_list WHERE schema = 'main' AND type = 'shadow'")}
    return {(kind, name): None if name in shadow else " ".join((sql or "").split())
            for kind, name, sql in conn.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'")}


@contextlib.contextmanager
def _observe(path):
    """A read-only connection that writes neither the store nor its `-wal`, and makes no file.

    `_open_readonly` may open for writing, which takes a `-wal` into the store, and some SQLite
    builds make the side files for a reader too. So a store without them is read as immutable, and
    refused where it changed meanwhile."""
    sides = all(os.path.lexists(path + end) for end in ("-wal", "-shm"))
    if not sides:
        for end in ("-wal", "-journal"):
            if os.path.lexists(path + end) and os.lstat(path + end).st_size:
                err = WritePending("a write was cut, and %s is not yet %s the store" % (
                    path + end, "in" if end == "-wal" else "cleared from"))
                if end == "-journal":
                    err.way = "agentik work import-rows"
                raise err
    uri = "file:%s?mode=ro%s" % (urllib.parse.quote(path), "" if sides else "&immutable=1")
    before = os.stat(path)
    with contextlib.closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as conn:
        conn.execute("PRAGMA busy_timeout = %d" % BUSY_TIMEOUT_MS)
        conn.execute("PRAGMA query_only = ON")
        yield conn
    after = os.stat(path)
    if not sides and (before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_ino, after.st_size, after.st_mtime_ns):
        raise Unavailable("it changed during the check")


def observed_version(path) -> int:
    """`version`, by a connection that writes nothing where one can read the store."""
    path = os.path.abspath(path)
    try:
        _regular(path)
        with _observe(path) as conn:
            return _version(conn)
    except (Unavailable, sqlite3.Error):
        return version(path)


def check(path) -> None:
    """Refuse a store that is not whole and exactly as this version makes one. Writes nothing.

    SQLite's integrity check leaves the CHECK constraints out on a read-only connection, so it
    runs on a copy in memory."""
    path = os.path.abspath(path)
    _regular(path)
    try:
        with contextlib.closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
            with _observe(path) as store, _one_moment(store):
                _current(_version(store))
                store.backup(conn)
            try:
                found = conn.execute("PRAGMA integrity_check").fetchone()[0]
            except sqlite3.DatabaseError as err:
                found = err
            if found != "ok":
                raise Unavailable("it does not pass SQLite's integrity check: %s"
                                  % str(found).splitlines()[0])
            shape = _shape(conn)
        with contextlib.closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
            _create(conn)
            ours = _shape(conn)
    except sqlite3.Error as err:
        raise Unavailable("it cannot be read: %s" % err) from None
    other = sorted(k for k in shape.keys() | ours.keys() if shape.get(k, "") != ours.get(k, ""))
    if other:
        raise Unavailable("its %s %s is not as schema version %d has it"
                          % (other[0] + (SCHEMA_VERSION,)))


def _distinct_roots(conn) -> list:
    return [bytes(r[0]) for r in conn.execute(
        "SELECT DISTINCT CAST(source_root AS BLOB) FROM import_runs "
        "WHERE source_root IS NOT NULL ORDER BY 1")]


def _root_text(raw: bytes):
    """A stored root as text, or None where it is not UTF-8 or holds a NUL."""
    try:
        text = bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if "\0" in text or not text else text


def _resolve_roots(roots, deadline: float, env=None) -> dict:
    """Each stored root (bytes) to its `Identity`, or `not text`, `gone` or `unreadable`: git
    once for each root that is text and a folder, while `deadline` (monotonic) has not come;
    after it the rest are `unreadable`. A call's timeout is `IDENTITY_TIMEOUT` or what is left
    of the deadline, the smaller. Never under a lock (phase A)."""
    out = {}
    for raw in roots:
        text = _root_text(raw)
        if text is None:
            out[raw] = "not text"
        elif not os.path.isdir(text):
            out[raw] = "gone"
        else:
            left = deadline - time.monotonic()
            if left <= 0:
                out[raw] = "unreadable"
                continue
            try:
                out[raw] = repo_identity(text, env=env, timeout=min(IDENTITY_TIMEOUT, left))
            except (RepoUnreadable, InvalidEncoding):
                out[raw] = "unreadable"
    return out


def _counts_name(counts):
    """A schema 1 run's records name from its `counts` (bytes), by `work_cli._run_name`'s
    rule: not UTF-8, not JSON, nested past `MAX_JSON_DEPTH`, no object or no text name is
    None."""
    if counts is None:
        return None
    try:
        text = bytes(counts).decode("utf-8")
        _check_json_depth(text)
        doc = json.loads(text)
    except (ValueError, RecursionError):
        return None
    name = doc.get(RUN_NAME_KEY) if isinstance(doc, dict) else None
    return name if isinstance(name, str) and name else None


def _run_kind(counts, finished_at, issue_kinds) -> str:
    try:
        text = bytes(counts).decode("utf-8") if counts is not None else ""
        _check_json_depth(text)
        doc = json.loads(text) if text else None
    except (ValueError, RecursionError):
        doc = None
    if isinstance(doc, dict) and set(doc) == {"gate_jobs"}:
        return "results"
    if finished_at is None and issue_kinds and all(k == GATE_ISSUE for k in issue_kinds):
        return "results"
    return "rows"


def _shown(raw: bytes) -> str:
    return bytes(raw).decode("utf-8", "backslashreplace").replace("\0", "\\x00")


def _to_v2(conn, resolved: dict) -> None:
    """Phase B's work under the lock, SQL alone: the DDL, each run's kind and name, each name
    holding rows bound or held, the triggers and version row 2."""
    applied = iso(time.time())
    for stmt in _V2:
        conn.execute(stmt)
    issues = {}
    for run_id, kind in conn.execute("SELECT run_id, kind FROM import_issues"):
        issues.setdefault(run_id, []).append(kind)
    runs = []   # (id, second, root bytes, kind, name)
    for rid, started, finished, root, counts in conn.execute(
            "SELECT id, started_at, finished_at, CAST(source_root AS BLOB), "
            "CAST(counts AS BLOB) FROM import_runs ORDER BY id").fetchall():
        kind = _run_kind(counts, finished, issues.get(rid))
        runs.append([rid, started, bytes(root or b""), kind,
                     _counts_name(counts) if kind == "rows" else None])
    name_seconds = _name_seconds(conn)
    seconds = {}   # second -> the names of the rows written then
    for name, second_set in name_seconds.items():
        for second in second_set:
            seconds.setdefault(second, set()).add(name)
    unnamed = {}
    for run in runs:
        if run[3] == "rows" and run[4] is None:
            unnamed.setdefault(run[1], []).append(run)
    for second, group in unnamed.items():
        names = seconds.get(second, set())
        if len(group) == 1 and len(names) == 1 and isinstance(next(iter(names)), str):
            group[0][4] = next(iter(names))
    repo_ids = {}

    def repo_id(ident) -> int:
        if ident.identity not in repo_ids:
            conn.execute("INSERT INTO repositories (identity, kind, first_seen_at) "
                         "VALUES (?, ?, ?)", (ident.identity, ident.kind, applied))
            repo_ids[ident.identity] = conn.execute(
                "SELECT id FROM repositories WHERE identity = ?", (ident.identity,)).fetchone()[0]
        return repo_ids[ident.identity]

    by_second = {}
    for rid, second, root, kind, name in runs:
        if kind == "rows":
            by_second.setdefault(second, []).append((root, name))
    for name, second_set in sorted(name_seconds.items(), key=lambda kv: str(kv[0])):
        if not isinstance(name, str) or not name:
            continue
        verdicts = [_second_verdict(by_second.get(s, []), name, s, resolved)
                    for s in sorted(second_set)]
        gone = [d for k, d in verdicts if k == "gone"]
        unknown = [d for k, d in verdicts if k == "unknown"]
        idents = sorted({d for k, d in verdicts if k == "repo"}, key=lambda i: i.identity)
        if gone:
            held = ("gone", gone[0])
        elif unknown:
            held = ("unknown", unknown[0])
        elif len(idents) > 1:
            held = ("shared", "\n".join(i.identity for i in idents))
        else:
            conn.execute("INSERT INTO records_names (name, repo_id, bound_at) VALUES (?, ?, ?)",
                         (name, repo_id(idents[0]), applied))
            continue
        conn.execute("INSERT INTO records_names (name, held, held_detail, bound_at) "
                     "VALUES (?, ?, ?, ?)", (name, held[0], held[1], applied))
    for rid, second, root, kind, name in runs:
        ident = resolved.get(root)
        rep = repo_id(ident) if kind == "rows" and isinstance(ident, Identity) else None
        conn.execute("UPDATE import_runs SET kind = ?, records_repo = ?, repo_id = ? "
                     "WHERE id = ?", (kind, name, rep, rid))
    for stmt in _V2_TRIGGERS:
        conn.execute(stmt)
    conn.execute("INSERT INTO schema_version (version, applied_at, note) VALUES (?, ?, ?)",
                 (2, applied, _NOTES[2]))


def _to_v3(conn, targets: dict) -> None:
    """Schema 3 inside the caller's transaction, SQL alone: every row kept (the findings table
    is made again so that `parked_at` may be null), each given its product or one
    `import_issues` line, as is each gate job whose repository `targets` does not tell."""
    now = time.time()
    for stmt in _V3:
        conn.execute(stmt)
    names = {}
    for rid, identity, name in conn.execute(
            "SELECT r.id, r.identity, n.name FROM records_names n JOIN repositories r "
            "ON r.id = n.repo_id ORDER BY n.bound_at, n.name").fetchall():
        names.setdefault((rid, identity), []).append(name)
    for (rid, identity), held in names.items():
        folder = os.path.basename(_top_of(identity))    # what a plain import names it
        conn.execute("UPDATE repositories SET product_id = ? WHERE id = ?",
                     (folder if folder in held else held[0], rid))
        for name in held:
            _own_rows(conn, name)
    for stmt in _V3_TRIGGERS:
        conn.execute(stmt)
    _set_targets(conn, targets, now)
    lost = [(_NO_PRODUCT, "%s/%s" % (name, key), "the records name is " + held) for
            name, key, held in conn.execute(
                "SELECT t.records_repo, t.key, coalesce('held: ' || n.held, 'not known') FROM ("
                "SELECT records_repo, key, 1 AS k, id FROM work_items WHERE product_id IS NULL "
                "UNION ALL SELECT records_repo, ext_id, 2, id FROM findings "
                "WHERE product_id IS NULL) t LEFT JOIN records_names n ON n.name = t.records_repo "
                "ORDER BY t.k, t.id").fetchall()]
    lost += [(_NO_TARGET, job, "") for (job,) in conn.execute(
        "SELECT job_id FROM gate_jobs WHERE target_repo_id IS NULL ORDER BY rowid")]
    if lost:
        # a run of kind `results`: it read no records folder, so it names none
        run_id = _run_start(conn, "", now, kind="results")
        for kind, path, detail in lost:
            _issue(conn, run_id, kind, path, detail)
        _run_end(conn, run_id, now, {"moved_to_schema": 3, "issues": len(lost)})
    conn.execute("INSERT INTO schema_version (version, applied_at, note) VALUES (?, ?, ?)",
                 (3, iso(now), _NOTES[3]))


def _name_seconds(conn) -> dict:
    out = {}
    for name, second in conn.execute(
            "SELECT records_repo, imported_at FROM work_items UNION "
            "SELECT records_repo, parked_at FROM findings").fetchall():
        out.setdefault(name, set()).add(second)
    return out


def _second_verdict(runs, name: str, second: str, resolved: dict) -> tuple:
    """What the runs of one second tell of the repository that wrote `name`'s rows then:
    ("repo", Identity), ("gone", the root as text) or ("unknown", one line of cause)."""
    mine = [root for root, n in runs if n == name or n is None]
    if not mine:
        return "unknown", "no import run started at %s" % second
    states = [(root, resolved.get(root, "unreadable")) for root in mine]
    for root, state in states:
        if state in ("gone", "not text"):
            return "gone", _shown(root)
    for root, state in states:
        if not isinstance(state, Identity):
            return "unknown", "git could not read the import root %s" % _shown(root)
    idents = {state for _, state in states}
    if len(idents) > 1:
        return "unknown", "runs of several repositories started at %s: %s" % (
            second, ", ".join(sorted(_shown(r) for r, _ in states)))
    return "repo", idents.pop()


def repo_identity(root, env=None, timeout=None) -> Identity:
    """The repository `root` belongs to (R3): kind `git`, the disk-spelled real path of
    `git rev-parse --git-common-dir` joined to Git's working directory (the parent for
    a direct .git query, otherwise `root`), so a linked worktree gives its main
    repository's and a standalone owned bare repository its folder. An enclosing repository
    rules out a bare source even through its working directory or a child.
    In that case separate Git metadata cannot be verified directly,
    so supply the working checkout. Kind `folder` gives the root's disk-spelled real
    path, only where git exits 128 with `not a git repository` and no `.git` entry is at the
    root or above it. Any other outcome raises `RepoUnreadable`; a root or a path that is not
    UTF-8 or holds a NUL raises `InvalidEncoding`. git runs with the caller's environment
    (`env`, else `os.environ`, not changed) less `GIT_LOCATION_VARS`, under `LC_ALL=C` and
    `GIT_NO_LAZY_FETCH=1`, for at most `timeout` seconds (`IDENTITY_TIMEOUT` where None)."""
    if timeout is None:
        timeout = IDENTITY_TIMEOUT
    root = os.fspath(root)
    if isinstance(root, bytes):
        try:
            root = root.decode("utf-8")
        except UnicodeDecodeError:
            raise InvalidEncoding("the root is not UTF-8: %s" % _shown(root)) from None
    _check_text("the root", root)
    try:
        proc, cwd, expected = identity_read(root, env, timeout)
    except IdentityRefused as err:
        raise RepoUnreadable("%s: %s" % (root, err)) from None
    except FileNotFoundError:
        raise RepoUnreadable("no git on PATH to read %s" % root) from None
    except subprocess.TimeoutExpired:
        raise RepoUnreadable("git took over %g s on %s" % (timeout, root)) from None
    except OSError as err:
        raise RepoUnreadable("git did not run on %s: %s" % (root, err)) from None
    if proc.returncode == 0:
        out = proc.stdout[:-1] if proc.stdout.endswith(b"\n") else proc.stdout
        try:
            text = out.decode("utf-8")
        except UnicodeDecodeError:
            raise InvalidEncoding("git names a path that is not UTF-8 for %s" % root) from None
        _check_text("the path git names", text)
        if not text:
            raise RepoUnreadable("git named no common directory for %s" % root)
        ident = _disk_path(os.path.join(cwd, text))
        _check_text("the repository's path", ident)
        if expected is not None:
            # Discovery must not silently substitute an ancestor's repository.
            try:
                matches = os.path.samestat(expected, os.stat(ident))
            except OSError:
                matches = False
            if not matches:
                raise RepoUnreadable("git could not confirm the requested metadata at %s" % root)
        return Identity(ident, "git")
    if expected is None and proc.returncode == 128 and b"not a git repository" in proc.stderr \
            and not _dot_git_above(root):
        ident = _disk_path(root)
        _check_text("the root's path", ident)
        return Identity(ident, "folder")
    why = proc.stderr.decode("utf-8", "backslashreplace").strip().splitlines()
    raise RepoUnreadable("git exited %d on %s: %s" % (proc.returncode, root,
                                                      why[-1] if why else ""))


def _text_bytes(text: str) -> bytes:
    """The bytes a text stands for: a lone surrogate in U+DC80..U+DCFF as its byte, and any
    other lone surrogate as its `\\uXXXX` escape, so that showing it never raises."""
    try:
        return text.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return text.encode("utf-8", "backslashreplace")


def _check_text(what: str, text: str) -> None:
    if "\0" in text:
        raise InvalidEncoding("%s holds a NUL: %s" % (what, _shown(_text_bytes(text))))
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidEncoding("%s is not UTF-8: %s" % (
            what, _text_bytes(text).decode("utf-8", "backslashreplace"))) from None


def _dot_git_above(root: str) -> bool:
    """Whether the root or any folder above it holds a `.git` entry, its real path's and its
    given path's."""
    for start in (os.path.abspath(root), os.path.realpath(root)):
        here = start
        while True:
            if os.path.lexists(os.path.join(here, ".git")):
                return True
            up = os.path.dirname(here)
            if up == here:
                break
            here = up
    return False


def _bind_name(conn, name: str, identity: Identity, claim: bool, now: float) -> int:
    """Under the caller's lock: the id of `identity`'s repository, `name` bound to it where it
    has no record (`INSERT ... SELECT ... WHERE NOT EXISTS`); a name bound to another
    repository raises `RecordsNameTaken`, and so does a held one unless `claim`, which binds
    it. The caller's transaction rolls back on the raise."""
    if not isinstance(identity, Identity):
        raise TypeError("identity is an Identity, from repo_identity")
    stamp = iso(now)
    conn.execute("INSERT INTO repositories (identity, kind, first_seen_at) SELECT ?, ?, ? "
                 "WHERE NOT EXISTS (SELECT 1 FROM repositories WHERE identity = ?)",
                 (identity.identity, identity.kind, stamp, identity.identity))
    rid = conn.execute("SELECT id FROM repositories WHERE identity = ?",
                       (identity.identity,)).fetchone()[0]
    conn.execute("INSERT INTO records_names (name, repo_id, bound_at) SELECT ?, ?, ? "
                 "WHERE NOT EXISTS (SELECT 1 FROM records_names WHERE name = ?)",
                 (name, rid, stamp, name))
    bound, held, detail = conn.execute(
        "SELECT repo_id, held, held_detail FROM records_names WHERE name = ?",
        (name,)).fetchone()
    if bound == rid or (bound is None and claim):
        conn.execute("UPDATE repositories SET product_id = ? WHERE id = ? AND product_id IS NULL",
                     (name, rid))
    if bound == rid:
        return rid
    if bound is None and claim:
        conn.execute("UPDATE records_names SET repo_id = ?, held = NULL, held_detail = NULL "
                     "WHERE name = ? AND repo_id IS NULL", (rid, name))
        _own_rows(conn, name)
        return rid
    other = None if bound is None else conn.execute(
        "SELECT identity FROM repositories WHERE id = ?", (bound,)).fetchone()[0]
    raise RecordsNameTaken(name, bound_identity=other, held=held, held_detail=detail,
                           identity=identity.identity)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(path: str) -> bytes:
    """A file's bytes (`open` is this module's own name)."""
    with builtins.open(path, "rb") as f:
        return f.read()


def _read_bounded(path: str, limit: int = MAX_RESULT_BYTES) -> bytes:
    """At most `limit` bytes of `path`, by one `limit + 1` read; a larger file raises
    `ValueError` naming `limit`."""
    with builtins.open(path, "rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("result.json exceeds %d bytes" % limit)
    return data


def _write_atomic(path: str, data: bytes, mode: int) -> None:
    """`data` to `path` by a temp file in its folder and `os.replace`; the folder must exist."""
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix="." + os.path.basename(path) + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), mode)
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# ---- Item 1.1: the product of a row, and the repository of a gate job ------------------------

def _own_rows(conn, name: str) -> None:
    """Give the rows under a records name the product of the repository it is bound to."""
    for table in ("work_items", "findings"):
        conn.execute("UPDATE %s SET product_id = (SELECT r.product_id FROM records_names n JOIN "
                     "repositories r ON r.id = n.repo_id WHERE n.name = ?) WHERE records_repo = ?"
                     % table, (name, name))


def _top_of(identity: str) -> str:
    """The folder a repository's identity stands for: a `.git` folder's parent, else itself."""
    return os.path.dirname(identity) if os.path.basename(identity) == ".git" else identity


def _known_product(conn, identity: Identity) -> str | None:
    got = conn.execute("SELECT product_id FROM repositories WHERE identity = ?",
                       (identity.identity,)).fetchone()
    return got[0] if got else None


def product_of(conn, identity: Identity) -> str:
    """The product whose records the repository `identity` holds, read from the store inside the
    caller's transaction. `ProductUnresolved` where the store knows none for it, and
    `SchemaOld` where the store has no products: neither is ever read as every product."""
    _current(_version(conn))
    got = _known_product(conn, identity)
    if got is None:
        raise ProductUnresolved("no product of the store has its records in the repository at "
                                "%s; import them first" % _top_of(identity.identity))
    return got


def default_name(conn, root: str, identity: Identity) -> str:
    """The records name an import of `root` takes where none is given: its folder's name, but
    the product's where the store has no record of that name, and `root` is the top of a
    repository whose product it knows (a clone in a folder of another name)."""
    folder = os.path.basename(root)
    if not os.path.lexists(os.path.join(root, ".git")) or conn.execute(
            "SELECT 1 FROM records_names WHERE name = ?", (folder,)).fetchone():
        return folder
    return _known_product(conn, identity) or folder


def gate_target(path, *, timeout=None) -> Identity | None:
    """The repository a gate job's `repo_path` lies in, or None where this machine cannot tell:
    the path's own, asked of git, or for a worktree that is gone from `<top>/.claude/worktrees/`
    the one at `<top>`. One git call at most; never under a lock."""
    if not isinstance(path, str) or not os.path.isabs(path) or "\0" in path:
        return None
    if not os.path.isdir(path):
        folder = os.path.dirname(path.rstrip(os.sep))
        top = os.path.dirname(os.path.dirname(folder))
        if os.path.relpath(folder, top) != os.path.join(".claude", "worktrees") \
                or not os.path.lexists(os.path.join(top, ".git")):
            return None
        path = top
    try:
        return repo_identity(path, timeout=timeout)
    except (RepoUnreadable, InvalidEncoding):
        return None


def _job_paths(conn) -> list:
    """The paths of the gate jobs whose repository is not known, each once."""
    where = "" if _version(conn) < 3 else " AND target_repo_id IS NULL"
    return [r[0] for r in conn.execute("SELECT DISTINCT repo_path FROM gate_jobs WHERE "
                                       "typeof(repo_path) = 'text'%s ORDER BY 1" % where)]


def resolve_targets(paths, deadline: float) -> dict:
    """Each path to its `gate_target`, while `deadline` (monotonic) has not come; the rest are
    left out."""
    out = {}
    for path in paths:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        out[path] = gate_target(path, timeout=min(IDENTITY_TIMEOUT, remaining))
    return out


def _set_targets(conn, targets: dict, now: float) -> None:
    """Under the caller's lock: the repository of each job at a path of `targets`."""
    for path, ident in targets.items():
        if ident is None:
            continue
        conn.execute("INSERT INTO repositories (identity, kind, first_seen_at) SELECT ?, ?, ? "
                     "WHERE NOT EXISTS (SELECT 1 FROM repositories WHERE identity = ?)",
                     (ident.identity, ident.kind, iso(now), ident.identity))
        conn.execute("UPDATE gate_jobs SET target_repo_id = (SELECT id FROM repositories "
                     "WHERE identity = ?) WHERE repo_path = ? AND target_repo_id IS NULL",
                     (ident.identity, path))


# ---- R3: findings ---------------------------------------------------------------------------

def park_finding(conn, *, records_repo: str, identity: Identity, ext_id: str,
                 level: str | None, finding: str, now: float, area: str | None = None, section: str | None = None,
                 evidence: str | None = None, origin: str | None = None,
                 source_path: str | None = None, source_line: int | None = None,
                 source_sha256: str | None = None) -> int:
    """A parked finding, keyed by (records_repo, ext_id); its id. An S4 expires 30 days after
    it was first parked (hq ADR 137); a second park updates the text and keeps `parked_at`.
    `identity` (from `repo_identity`) is the writer's repository: a name with no record is
    bound to it, and a name bound to another repository or held raises `RecordsNameTaken`,
    nothing written."""
    with _immediate(conn):
        _bind_name(conn, records_repo, identity, False, now)
        return _park(conn, records_repo, ext_id, level, finding, now, area, section, evidence,
                     origin, source_path, source_line, source_sha256)


def _park(conn, records_repo, ext_id, level, finding, now, area, section, evidence, origin,
          source_path, source_line, source_sha256, *, dated: bool = False,
          parked: str | None = None) -> int:
    """`dated`: `parked` is the finding's own date (W11), null where it has none, and an S4
    expires 30 days after it; else the finding is parked `now`."""
    if not dated:
        parked = iso(now)
    start = None if parked is None else calendar.timegm(time.strptime(parked,
                                                                       "%Y-%m-%dT%H:%M:%SZ"))
    expires = iso(start + S4_DAYS * DAY) if level == "S4" and start is not None else None
    conn.execute(
        "INSERT INTO findings (records_repo, ext_id, level, area, section, finding, evidence, "
        "origin, status, source_path, source_line, source_sha256, parked_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'parked', ?, ?, ?, ?, ?) "
        "ON CONFLICT (records_repo, ext_id) DO UPDATE SET level = excluded.level, "
        "area = excluded.area, section = excluded.section, finding = excluded.finding, "
        "evidence = excluded.evidence, origin = excluded.origin, "
        "source_path = excluded.source_path, source_line = excluded.source_line, "
        "source_sha256 = excluded.source_sha256, expires_at = CASE "
        "WHEN excluded.level = 'S4' THEN coalesce(findings.expires_at, "
        "strftime('%Y-%m-%dT%H:%M:%SZ', findings.parked_at, '+30 days')) ELSE NULL END",
        (records_repo, ext_id, level, area, section, finding, evidence, origin, source_path,
         source_line, source_sha256, parked, expires))
    return conn.execute("SELECT id FROM findings WHERE records_repo = ? AND ext_id = ?",
                        (records_repo, ext_id)).fetchone()[0]


def expire_findings(conn, now: float) -> list:
    """Mark each parked or open finding whose `expires_at` has come `expired`; their ids.
    No row is deleted."""
    with _immediate(conn):
        ids = [r[0] for r in conn.execute(
            "SELECT id FROM findings WHERE status IN ('parked', 'open') "
            "AND expires_at IS NOT NULL AND expires_at <= ? ORDER BY id", (iso(now),))]
        conn.executemany("UPDATE findings SET status = 'expired' WHERE id = ?",
                         [(i,) for i in ids])
    return ids


# ---- R4: gate jobs, the file first ------------------------------------------------------------

def _when(t):
    if isinstance(t, bool):
        return None
    if isinstance(t, (int, float)):
        if (isinstance(t, float) and not math.isfinite(t)) or not (TIME_MIN <= t < TIME_MAX):
            raise ValueError("timestamp %r is not finite or lies outside years 1..9999" % (t,))
        return iso(t)
    return t if isinstance(t, str) else None


EXIT_MIN, EXIT_MAX = -2 ** 63, 2 ** 63 - 1   # an exit code SQLite's INTEGER holds
SECONDS_SPAN = TIME_MAX - TIME_MIN          # the most a gate's `seconds` can be, either sign
_TREE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")     # a git tree's id, as `land.coverage` has it


def _refused(field: str, value, why: str) -> ValueError:
    """The `ValueError` for a value `field` cannot hold, naming the value's type and at most a
    short form of it: an integer is named by its bits, never by `repr`, so one of thousands
    of digits neither makes the message long nor fails it."""
    if isinstance(value, int) and not isinstance(value, bool) and value.bit_length() > 64:
        shown = "an integer of %d bits" % value.bit_length()
    else:
        shown = repr(value)
        shown = shown if len(shown) <= 40 else shown[:37] + "..."
    return ValueError("%s of type %s is %s: %s" % (field, type(value).__name__, why, shown))


def _coverage(result: dict) -> tuple:
    """(the row's four values of `COVERAGE`, why a result that holds any of them gives none).
    Four nulls where it holds none, and, with the reason, where it lacks one or one is of no
    form (the test of the session's `land.coverage`) or is what the store does not hold: text
    that `_check_text` refuses, or over `MAX_RESULT_BYTES` in all as stored."""
    none = (None,) * len(COVERAGE)
    lacks = [k for k in COVERAGE if k not in result]
    if len(lacks) == len(COVERAGE):
        return none, ""
    if lacks:
        return none, "it lacks " + ", ".join(lacks)
    base, head, reason, done = (result[k] for k in COVERAGE)

    def tree(x):
        return isinstance(x, str) and _TREE.fullmatch(x) is not None

    for name, whole in zip(COVERAGE, (
            base is None or tree(base), tree(head), isinstance(reason, str),
            isinstance(done, list) and all(isinstance(n, str) for n in done))):
        if not whole:
            return none, name + " is of the wrong form"
    try:
        for text in [reason] + done:
            _check_text("text", text)
    except InvalidEncoding:
        return none, "its text holds a NUL or is not UTF-8"
    row = (base, head, reason, json.dumps(done))
    if sum(len(v.encode("utf-8")) for v in row if v) > MAX_RESULT_BYTES:
        return none, "over %d bytes" % MAX_RESULT_BYTES
    return row, ""


def _gate_row(result: dict, path: str) -> tuple:
    """One `gate_jobs` row from a result's keys, before any write. `exit` is an integer of
    signed 64 bits (state `exit`, or `cut`) or `null`/absent (state `lost`), and any other
    value raises `ValueError`; a numeric `seconds` is finite and within `SECONDS_SPAN` or
    raises `ValueError`, and a non-number is NULL. The four of `COVERAGE` are last."""
    gid = result.get("id")
    if not isinstance(gid, str) or not gid:
        raise ValueError("a gate result without a string id")
    rc = result.get("exit")
    if rc is not None:
        if not isinstance(rc, int) or isinstance(rc, bool):
            raise _refused("exit", rc, "not an integer")
        if not EXIT_MIN <= rc <= EXIT_MAX:
            raise _refused("exit", rc, "outside signed 64 bits")
    state = "cut" if result.get("cut") else ("exit" if rc is not None else "lost")
    command = result.get("command")
    caller = result.get("caller")
    if caller is not None and not isinstance(caller, str):
        caller = json.dumps(caller, sort_keys=True)
    seconds = result.get("seconds")
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool):
        if (isinstance(seconds, float) and not math.isfinite(seconds)) \
                or abs(seconds) > SECONDS_SPAN:
            raise _refused("seconds", seconds, "not finite or beyond the clock's span")
    else:
        seconds = None
    text = lambda k: result.get(k) if isinstance(result.get(k), str) else None  # noqa: E731
    return (gid, text("repo"), text("head"), text("label"),
            json.dumps(command) if isinstance(command, list) else None, state, rc,
            _when(result.get("started")), _when(result.get("ended")), seconds, text("log"),
            path, 1 if result.get("land_on_green") is True else 0, caller) + _coverage(result)[0]


def _upsert_gate(conn, row: tuple) -> None:
    conn.execute(
        "INSERT INTO gate_jobs (job_id, repo_path, head_sha, label, command, state, exit_code, "
        "started_at, ended_at, seconds, log_path, result_json, land_on_green, caller, "
        "base_tree, head_tree, selection_reason, completed_components) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (job_id) DO UPDATE SET "
        "repo_path = excluded.repo_path, head_sha = excluded.head_sha, label = excluded.label, "
        "command = excluded.command, state = excluded.state, exit_code = excluded.exit_code, "
        "started_at = excluded.started_at, ended_at = excluded.ended_at, "
        "seconds = excluded.seconds, log_path = excluded.log_path, "
        "result_json = excluded.result_json, land_on_green = excluded.land_on_green, "
        "caller = excluded.caller, base_tree = excluded.base_tree, "
        "head_tree = excluded.head_tree, selection_reason = excluded.selection_reason, "
        "completed_components = excluded.completed_components, "
        "target_repo_id = CASE WHEN gate_jobs.repo_path IS excluded.repo_path "
        "THEN gate_jobs.target_repo_id END", row)


_ASK = object()                         # no repository was handed in: `gate_target` is asked


def _write_gate_row(conn, result: dict, row: tuple, path: str, target=_ASK) -> None:
    """The one write of a result's `gate_jobs` row, whichever writer made or found its file. The
    row's repository is `target`, or where none is given is read with git before the lock
    (`gate_target`). A result whose `COVERAGE` is not kept is one `import_issues` line, in a run
    of its own, and its row's other values are written."""
    targets = {row[1]: gate_target(row[1]) if target is _ASK else target}
    with _immediate(conn):
        now = time.time()
        _upsert_gate(conn, row)
        _set_targets(conn, targets, now)
        why = _coverage(result)[1]
        if why:
            run_id = _run_start(conn, "", now, kind="results")
            _coverage_issue(conn, run_id, row[0], path, why)
            _run_end(conn, run_id, now, {"gate_jobs": 1})


def record_gate_result(conn, result: dict, path) -> None:
    """Write `result` to `path` (0600, a temp file in its folder, `os.replace`) as the gate
    writes it, then upsert its `gate_jobs` row; a database failure raises after the file
    stands (hq ADR 138: both forms). The row is converted first, so a result `_gate_row`
    refuses (no string `id`, an `exit` or `seconds` the store cannot hold) raises
    `ValueError` and writes neither the file nor the row. The row is `_write_gate_row`'s."""
    path = os.fspath(path)
    row = _gate_row(result, path)
    _write_atomic(path, (json.dumps(result, indent=1) + "\n").encode("utf-8"), 0o600)
    _write_gate_row(conn, result, row, path)


def upsert_gate_result(conn, result: dict, path, *, target=_ASK) -> None:
    """Upsert the `gate_jobs` row of `result`, whose file stands at `path` already: the file is
    neither read nor written. A result `_gate_row` refuses raises `ValueError` before any
    write. The row is `_write_gate_row`'s, as `record_gate_result`'s is. `target` is what
    `gate_target` gave for the job's repository, from a caller that asked before: with it, None
    where it was not known, no git runs here."""
    path = os.fspath(path)
    _write_gate_row(conn, result, _gate_row(result, path), path, target)


def _run_start(conn, source_root: str, now: float, *, kind: str = "rows",
               records_repo: str | None = None, repo_id: int | None = None) -> int:
    """A run's row: `kind` `rows` with its bound name and repository (the trigger
    `import_runs_bound` checks the pair), or `results` with neither."""
    return conn.execute("INSERT INTO import_runs (started_at, source_root, dry_run, kind, "
                        "records_repo, repo_id) VALUES (?, ?, 0, ?, ?, ?)",
                        (iso(now), source_root, kind, records_repo, repo_id)).lastrowid


def _issue(conn, run_id: int, kind: str, path: str, detail: str = "") -> None:
    conn.execute("INSERT INTO import_issues (run_id, kind, path, detail) VALUES (?, ?, ?, ?)",
                 (run_id, kind, path, detail or None))


def _coverage_issue(conn, run_id: int, job_id: str, path: str, why: str) -> None:
    _issue(conn, run_id, COVERAGE_ISSUE, path, "%s: %s" % (job_id[:80], why))


def _run_end(conn, run_id: int, now: float, counts: dict) -> None:
    conn.execute("UPDATE import_runs SET finished_at = ?, counts = ? WHERE id = ?",
                 (iso(now), json.dumps(counts, sort_keys=True), run_id))


# What the store raises for one row's values alone (a constraint, a value it cannot bind or
# hold); any other `sqlite3.Error` (`OperationalError`, `DatabaseError` and the like) is the
# store's own and ends the run.
_ROW_REFUSED = (sqlite3.IntegrityError, sqlite3.DataError, sqlite3.InterfaceError,
                OverflowError, ValueError, TypeError)


class _BadResult(Exception):
    """One result file that does not read, parse or convert; `err` is the reason."""

    def __init__(self, err: BaseException):
        super().__init__(err)
        self.err = err


def _import_one(conn, p: str) -> tuple:
    """Read (at most `MAX_RESULT_BYTES`), convert and upsert one result file under its own
    SAVEPOINT, so a file that fails at any byte/value step leaves the run's other rows
    standing. It gives the job's id, and why its `COVERAGE` is not kept, else "": the caller
    writes that issue line, since this writes `gate_jobs` alone. Errors in `READ_ERRORS`
    (`RecursionError` from `_check_json_depth` and `ValueError` from `_read_bounded` or `_when`
    among them) and the store's refusal of the row's values raise `_BadResult`; a programming
    error or an error of the store itself propagates."""
    try:
        text = _read_bounded(p).decode("utf-8")
        _check_json_depth(text)
        data = json.loads(text)
        data = data if isinstance(data, dict) else {}
        row = _gate_row(data, p)
    except READ_ERRORS as err:
        raise _BadResult(err) from None
    conn.execute("SAVEPOINT gate_result")
    try:
        _upsert_gate(conn, row)
    except BaseException as err:
        conn.execute("ROLLBACK TO gate_result")
        conn.execute("RELEASE gate_result")
        if isinstance(err, _ROW_REFUSED):
            raise _BadResult(err) from None
        raise
    conn.execute("RELEASE gate_result")
    return row[0], _coverage(data)[1]


def import_results(conn, gate_root, *, now: float | None = None) -> int:
    """Upsert each `<gate_root>/<id>/result.json` into `gate_jobs`; the number read. A file
    that does not read, parse or convert (a number out of SQLite's or the clock's range among
    them, and a file nested past `MAX_JSON_DEPTH`) is one `import_issues` line naming it,
    and every good file of the run is still imported; an error of the store itself ends the
    run and rolls it back. An `exit` converts only as an integer of signed 64 bits, or as
    `null`/absent for state `lost`; a numeric `seconds` only where finite and within
    `SECONDS_SPAN`; any other `exit`, or such a `seconds`, is the file's issue line and
    writes no row, and an earlier row of that job stands. A file whose `COVERAGE` is partial or
    of a wrong form is one issue line too, and its row is written without it.
    A second run adds no row, and writes its own issue line for each file it refuses."""
    gate_root = os.fspath(gate_root)
    now = time.time() if now is None else now
    n = 0
    with _immediate(conn):
        run_id = _run_start(conn, gate_root, now, kind="results")
        for name in sorted(os.listdir(gate_root)):
            p = os.path.join(gate_root, name, "result.json")
            if not os.path.isfile(p):
                continue
            try:
                job_id, uncovered = _import_one(conn, p)
            except _BadResult as bad:
                _issue(conn, run_id, "gate: unreadable result.json", p,
                       ("%s: %s" % (type(bad.err).__name__, bad.err))[:200])
                continue
            if uncovered:
                _coverage_issue(conn, run_id, job_id, p, uncovered)
            n += 1
        _run_end(conn, run_id, now, {"gate_jobs": n})
    # The jobs' repositories, with git and no lock, then one short write: a run cut between the
    # two leaves them unknown, and the next run reads them.
    targets = resolve_targets(_job_paths(conn), time.monotonic() + MIGRATE_BUDGET)
    if any(targets.values()):
        with _immediate(conn):
            _set_targets(conn, targets, now)
    return n


# ---- R5: checkout leases --------------------------------------------------------------------

def _same_file(a: os.stat_result, b: os.stat_result) -> bool:
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _disk_path(path) -> str:
    """`os.path.realpath(path)` spelled as the disk spells it: each component replaced by the
    entry of its parent's `os.listdir()` that names the same file (equal `st_dev` and
    `st_ino`), so `.../Top` and `.../top` on a case-blind disk give one path. A component
    that does not exist, or whose parent cannot be listed, is kept as given, and so is the
    rest of the path after it."""
    real = os.path.realpath(os.fspath(path))
    out = os.sep
    parts = [p for p in real.split(os.sep) if p]
    for i, comp in enumerate(parts):
        here = os.path.join(out, comp)
        try:
            names = os.listdir(out)
            want = os.lstat(here)
        except OSError:
            return os.path.join(here, *parts[i + 1:])
        if comp not in names:
            folded = comp.casefold()
            for name in sorted(names, key=lambda n: n.casefold() != folded):
                try:
                    if _same_file(os.lstat(os.path.join(out, name)), want):
                        here = os.path.join(out, name)
                        break
                except OSError:
                    continue
        out = here
    return out


def _lease_key(checkout) -> str:
    """The lease's key: the checkout's real path as the disk spells it (hq ADR 138, one
    writer for one checkout however a caller spells it)."""
    return _disk_path(checkout)


def take_lease(conn, checkout, session_id: str, purpose: str | None, seconds: float,
               now: float) -> bool:
    """Hold the write lease on `checkout` (its real path, as the disk spells it) for
    `seconds`: True when it is free, expired or already this session's (renewed), False while
    another session holds it."""
    key = _lease_key(checkout)
    with _immediate(conn):
        row = conn.execute("SELECT session_id, expires_at FROM checkout_leases "
                           "WHERE checkout_path = ?", (key,)).fetchone()
        if row and row[0] != session_id and row[1] > iso(now):
            return False
        conn.execute("INSERT OR REPLACE INTO checkout_leases (checkout_path, session_id, "
                     "purpose, acquired_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                     (key, session_id, purpose, iso(now), iso(now + seconds)))
    return True


def release(conn, checkout, session_id: str) -> bool:
    """Drop the lease on `checkout` when `session_id` holds it; whether one was dropped."""
    with _immediate(conn):
        cur = conn.execute("DELETE FROM checkout_leases WHERE checkout_path = ? "
                           "AND session_id = ?", (_lease_key(checkout), session_id))
    return cur.rowcount > 0


def holder(conn, checkout, now: float | None = None) -> dict | None:
    """The live lease on `checkout` as a dict, or None (none, or expired at `now`)."""
    now = time.time() if now is None else now
    row = conn.execute("SELECT checkout_path, session_id, purpose, acquired_at, expires_at "
                       "FROM checkout_leases WHERE checkout_path = ? AND expires_at > ?",
                       (_lease_key(checkout), iso(now))).fetchone()
    if row is None:
        return None
    return dict(zip(("checkout_path", "session_id", "purpose", "acquired_at", "expires_at"),
                    row))


# ---- R5: the owner's question batches ----------------------------------------------------------

def _code_digest(code: str) -> str:
    return _sha256(code.strip().upper().encode("utf-8"))


def create_ask(conn, session_id: str, questions, seconds: float, now: float) -> tuple:
    """A batch of questions and its one-time code: (id, code). The code is returned here once;
    the store keeps its SHA-256 alone."""
    code = "".join(secrets.choice(ASK_ALPHABET) for _ in range(ASK_LENGTH))
    with _immediate(conn):
        aid = conn.execute(
            "INSERT INTO ask_batches (nonce_sha256, session_id, created_at, expires_at, "
            "questions) VALUES (?, ?, ?, ?, ?)",
            (_code_digest(code), session_id, iso(now), iso(now + seconds),
             json.dumps(questions, sort_keys=True))).lastrowid
    return aid, code


def redeem_ask(conn, code: str, now: float) -> int | None:
    """The batch's id when `code` is its unexpired, unused code, which this spends; else None."""
    if not isinstance(code, str) or not code.strip():
        return None
    with _immediate(conn):
        row = conn.execute("SELECT id FROM ask_batches WHERE nonce_sha256 = ? "
                           "AND consumed_at IS NULL AND expires_at > ?",
                           (_code_digest(code), iso(now))).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE ask_batches SET consumed_at = ? WHERE id = ?", (iso(now), row[0]))
    return row[0]


# ---- R5: review reports, kept 90 days ----------------------------------------------------------

def add_review_artifact(conn, path, work_item_id: int | None, now: float) -> int:
    """Index a review's report by its real path, SHA-256 and size, kept 90 days (hq ADR 138);
    its id. A second add of one path updates the digest and the term."""
    real = os.path.realpath(os.fspath(path))
    data = _read(real)
    with _immediate(conn):
        conn.execute(
            "INSERT INTO review_artifacts (work_item_id, path, sha256, bytes, keep_until, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (path) DO UPDATE SET "
            "work_item_id = excluded.work_item_id, sha256 = excluded.sha256, "
            "bytes = excluded.bytes, keep_until = excluded.keep_until",
            (work_item_id, real, _sha256(data), len(data), iso(now + ARTIFACT_DAYS * DAY),
             iso(now)))
        return conn.execute("SELECT id FROM review_artifacts WHERE path = ?",
                            (real,)).fetchone()[0]


def due_artifacts(conn, now: float) -> list:
    """The paths whose term has come, by id; nothing is deleted."""
    return [r[0] for r in conn.execute(
        "SELECT path FROM review_artifacts WHERE keep_until IS NOT NULL AND keep_until <= ? "
        "ORDER BY id", (iso(now),))]


# ---- R6: the snapshot in git, and the records importer -----------------------------------------

def product_rows(conn, product_id: str) -> tuple:
    """One product's open work items, parked S3 findings and closed findings, each a list of
    rows by id with no `product_id` (the snapshot names it once). A finding's item that is
    another product's is null."""
    if not isinstance(product_id, str) or not product_id:
        raise ProductUnresolved("no product named: `agentik state backup` alone reads every "
                                "product's records")

    def rows(sql: str) -> list:
        cur = conn.execute(sql, (product_id,))
        names = [d[0] for d in cur.description]
        out = [dict(zip(names, r)) for r in cur.fetchall()]
        for row in out:
            del row["product_id"]
        return out

    items = rows("SELECT * FROM work_items WHERE product_id = ? AND status = 'open' ORDER BY id")
    findings = rows("SELECT * FROM findings WHERE product_id = ? AND status = 'parked' "
                    "AND level = 'S3' ORDER BY id")
    closed = rows("SELECT * FROM findings WHERE product_id = ? AND status IN ('promoted', "
                  "'closed', 'expired') ORDER BY id")
    own = {r[0] for r in conn.execute("SELECT id FROM work_items WHERE product_id = ?",
                                      (product_id,))}
    for row in findings + closed:
        if row["work_item_id"] not in own:
            row["work_item_id"] = None
    return items, findings, closed


def export_snapshot(conn, product_repo, *, product_id: str | None = None) -> str:
    """Write one product's open work items, parked S3 findings and closed findings to
    `<product_repo>/state/snapshot-open.json` (format `agentik.snapshot/2`) by an atomic
    replace; its path. The product is `product_id`, else the one whose records `product_repo`
    holds (`product_of`). The `state` folder is made inside an existing product repo alone."""
    product_repo = os.fspath(product_repo)
    if not os.path.isdir(product_repo):
        raise FileNotFoundError(product_repo)
    if product_id is None:
        product_id = product_of(conn, repo_identity(product_repo))
    items, findings, closed = product_rows(conn, product_id)
    for it in items:
        it["owed"] = json.loads(it["owed"]) if it.get("owed") else []
    body = {"schema": SNAPSHOT_SCHEMA, "product_id": product_id, "work_items": items,
            "findings": findings, "closed_findings": closed}
    path = os.path.join(product_repo, SNAPSHOT_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = json.dumps(body, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    _write_atomic(path, data.encode("utf-8"), 0o644)
    return path


def digest(conn) -> dict:
    """Per-table hashes of one snapshot, excluding the rebuildable search index.

    SQLite's quote() truncates text at a NUL. Read text as bytes, with the storage class
    alongside each value to distinguish a blob from text, including malformed legacy text.
    """
    result = {}
    with _one_moment(conn):
        names = conn.execute("SELECT name FROM pragma_table_list WHERE schema='main' AND "
                             "type='table' AND name NOT GLOB 'sqlite_*' AND name != 'search_docs' "
                             "ORDER BY name").fetchall()
        for (name,) in names:
            table = '"' + name.replace('"', '""') + '"'
            columns = list(conn.execute("PRAGMA table_info(" + table + ")"))
            keys = [str(i + 1) for i, col in sorted(enumerate(columns), key=lambda p: p[1][5])
                    if col[5]]
            order = ", ".join(keys) or ", ".join(str(i + 1) for i in range(len(columns)))
            values = ['"' + col[1].replace('"', '""') + '"' for col in columns]
            kinds = ", ".join("typeof(%s)" % col for col in values)
            sql = "SELECT *, %s FROM %s ORDER BY %s" % (kinds, table, order)
            h = hashlib.sha256()
            factory = conn.text_factory
            try:
                conn.text_factory = bytes
                for row in conn.execute(sql):
                    h.update(repr(tuple(row)).encode("ascii") + b"\n")
            finally:
                conn.text_factory = factory
            result[name] = h.hexdigest()
    return result


def _sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _check_backup(copy):
    found = copy.execute("PRAGMA integrity_check").fetchone()[0]
    if found != "ok":
        raise BackupRefused("backup_damaged", "the copy does not pass SQLite's check: %s"
                            % str(found).splitlines()[0])


def _backup_folder(dest):
    """Check the publication directory before taking a migration lock. This asks git."""
    dest = os.path.abspath(os.fspath(dest))
    if os.path.lexists(dest):
        raise BackupRefused("backup_target_invalid", "%s stands already: a backup replaces "
                                                     "nothing" % dest)
    folder = os.path.realpath(os.path.dirname(dest))
    if not os.path.isdir(folder):
        raise BackupRefused("backup_target_invalid", "%s is no folder" % folder)
    try:
        kind = repo_identity(folder).kind
    except (RepoUnreadable, InvalidEncoding) as err:
        raise BackupRefused("backup_in_git", "whether %s is in a git repository cannot be told: "
                                             "%s" % (folder, err.reason)) from None
    if kind == "git":
        raise BackupRefused("backup_in_git", "%s is in a git repository, and a backup holds "
                                             "every product's records" % folder)
    return folder


def backup(conn, dest, *, _checked_folder=None) -> int:
    """Publish a verified, durable, private backup without replacing any existing file."""
    dest = os.path.abspath(dest)
    folder = _checked_folder or _backup_folder(dest)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".state-backup-", suffix=".tmp")
    os.close(fd)
    try:
        with contextlib.closing(sqlite3.connect(tmp, isolation_level=None)) as copy:
            with _one_moment(conn):
                original = digest(conn)
                conn.backup(copy)
            if copy.execute("PRAGMA journal_mode = DELETE").fetchone()[0] != "delete":
                raise BackupRefused("backup_damaged", "backup is not self-contained")
            _check_backup(copy)
            if digest(copy) != original:
                raise BackupRefused("backup_damaged", "copy differs from the store")
        _sync(tmp)
        size = os.stat(tmp).st_size
        try:
            os.link(tmp, dest)          # never over a file made meanwhile
        except FileExistsError:
            raise BackupRefused("backup_target_invalid", "%s stands already: a backup replaces "
                                                         "nothing" % dest) from None
        _sync(folder)
        return size
    finally:
        for left in (tmp, tmp + "-journal", tmp + "-wal", tmp + "-shm"):
            with contextlib.suppress(OSError):
                os.unlink(left)


def migrate(path, save_digest):
    """The activation's schema 2 to 3 move. Resolve git before reserving the writer."""
    path = os.path.abspath(path)
    why = _refusal(probe())
    if why:
        raise Unavailable(why)
    _regular(path)
    with contextlib.closing(_writable(path)) as conn:
        v = _version(conn)
        if v == 1:
            raise SchemaOld("schema version 1 needs the schema 2 release (harness 0.5.39) first")
        if v != 2:
            _current(v)
            return
        dest = path + ".pre-schema3.bak"
        folder = _backup_folder(dest)
        targets = resolve_targets(_job_paths(conn), time.monotonic() + MIGRATE_BUDGET)
        conn.execute("PRAGMA foreign_keys = ON")
        with _immediate(conn):
            if _version(conn) != 2:
                raise Unavailable("schema changed during activation")
            with contextlib.closing(_open_readonly(path, True)) as source:
                backup(source, dest, _checked_folder=folder)
            if _version(conn) != 2:
                raise Unavailable("schema changed during backup")
            _to_v3(conn, targets)
            save_digest(digest(conn))


RESTORE_SECONDS = 10.0


def restore(path, backup, expected, *, backup_digest=None, begin=None):
    """Keep the exclusive connection lock through comparison, copy and verification.

    SQLite needs the destination out of transaction for backup. Exclusive locking mode
    retains its lock after COMMIT, until close. SQLITE_DONE may arrive after commit.
    """
    deadline = time.monotonic() + RESTORE_SECONDS

    def progress(status, remaining, total):
        if status != getattr(sqlite3, "SQLITE_DONE", 101) and time.monotonic() >= deadline:
            raise Unavailable("restore timed out")

    _regular(path)
    backup = os.path.abspath(backup)
    try:
        with contextlib.closing(_open_readonly(backup, _regular(backup))) as src, _one_moment(src):
            if _version(src) != 2:
                raise Unavailable("restore needs a schema 2 backup")
            _check_backup(src)
            before = digest(src)
            if backup_digest is not None and before != backup_digest:
                raise Unavailable("backup differs from activation journal")
            timeout = max(0, int((deadline - time.monotonic()) * 1000))
            with contextlib.closing(_writable(path, timeout=timeout)) as dst:
                if dst.execute("PRAGMA locking_mode = EXCLUSIVE").fetchone()[0] != "exclusive":
                    raise Unavailable("cannot obtain exclusive restore lock")
                dst.execute("BEGIN EXCLUSIVE")
                actual = digest(dst)
                version_now = _version(dst)
                restored = version_now == 2 and actual == before
                # A crash after publishing the backup may leave no migrated digest.
                # Only an already restored store can be accepted in that window.
                if not restored and (version_now != 3 or actual != expected or backup_digest is None):
                    known = expected if isinstance(expected, dict) and expected else before
                    changed = sorted(k for k in actual.keys() | known.keys()
                                     if actual.get(k) != known.get(k))
                    if not changed:
                        raise Unavailable("missing or inconsistent activation evidence")
                    raise Unavailable("store changed: " + ", ".join(changed))
                if begin:
                    begin()
                if restored:
                    return
                dst.execute("COMMIT")
                progress(0, 1, 1)
                src.backup(dst, pages=64, progress=progress, sleep=0.025)
                if _version(dst) != 2 or digest(dst) != before:
                    raise Unavailable("restored store differs from backup")
    except sqlite3.Error as err:
        raise Unavailable("restore failed: %s" % err) from None


# What `_read_snapshot` takes in each column of an exported row: (its kind, whether it may be
# null). A kind is `int`, `text`, `key` (text with no NUL), `name` (a `key` that is not empty),
# `bool`, `owed`, or the texts the table takes. A NUL in other text is restored as it stands,
# since `import_hq` stores one it reads in a row file or the wish list.
_LEVELS = ("S1", "S2", "S3", "S4")
_CLOSED = ("landed", "pushed", "closed", "withdrawn", "dropped", "unknown")
_SNAP_ITEM = {
    "id": ("int", False), "records_repo": ("name", False), "key": ("key", False),
    "title": ("text", True), "level": (_LEVELS, True), "level_raw": ("text", True),
    "origin": ("text", True), "base": ("text", True), "branch": ("text", True),
    "shape": ("text", True), "status": (("open",), False), "done_date": ("text", True),
    "done_raw": ("text", True), "ruling": ("text", True), "owed": ("owed", False),
    "has_row_file": ("int", False), "source_path": ("text", True),
    "source_sha256": ("text", True), "imported_at": ("text", False), "closed_at": ("text", True)}
_SNAP_FINDING = {
    "id": ("int", False), "records_repo": ("name", False), "ext_id": ("key", False),
    "level": (("S3",), False), "area": ("text", True), "section": ("text", True),
    "finding": ("text", False), "evidence": ("text", True), "origin": ("text", True),
    "status": (("parked",), False), "work_item_id": ("int", True), "source_path": ("text", True),
    "source_line": ("int", True), "source_sha256": ("text", True), "parked_at": ("text", False),
    "expires_at": ("text", True)}
_SNAP_TOMBSTONE = {
    "id": ("int", False), "records_repo": ("name", False), "key": ("key", False),
    "status": (_CLOSED, False), "closed_at": ("text", True), "done_date": ("text", True)}
# A version 2 tombstone of a retired `handoff-<n>` alone has one key more (`retired_mark`).
_SNAP_RETIRED = dict(_SNAP_TOMBSTONE, where_ref=("text", False))
_SNAP_OWED = {"done": ("bool", False), "text": ("text", False)}
_SNAP_TOP = ("schema", "work_items", "findings", "closed_tombstones")
# `agentik.snapshot/2` (W10, W13): schema 3's columns, a finding with no date, and
# `closed_findings`, each finding's closure (the store's rows of a finding no longer parked).
_FINDING_CLOSED = ("promoted", "closed", "expired")
_SNAP_ITEM_2 = dict(_SNAP_ITEM, number=("int", True), position=("int", True),
                    parent_number=("int", True), **{c.split()[0]: ("text", True) for c in
                                                     _V3_ITEM if c.endswith("TEXT")})
_SNAP_FINDING_2 = dict(_SNAP_FINDING, parked_at=("text", True))
_SNAP_CLOSED_FINDING = dict(_SNAP_FINDING_2, level=(_LEVELS, True),
                            status=(_FINDING_CLOSED, False))
_SNAP_TOP_2 = _SNAP_TOP + ("closed_findings", "product_id")
_SNAP_FORMS = {SNAPSHOT_SCHEMA_1: (_SNAP_TOP, _SNAP_ITEM, _SNAP_FINDING, _SNAP_TOMBSTONE),
               SNAPSHOT_SCHEMA: (_SNAP_TOP_2, _SNAP_ITEM_2, _SNAP_FINDING_2, _SNAP_TOMBSTONE)}


class _Repeated(dict):
    """A JSON object that names the key `twice` more than once."""

    twice = ""


class _OddNumber:
    """A JSON number no column takes: a fraction, `NaN`, or an integer past 64 bits."""


def _json_object(pairs) -> dict:
    out = dict(pairs)
    if len(out) == len(pairs):
        return out
    out, seen = _Repeated(out), set()
    for key, _ in pairs:
        if key in seen:
            out.twice = key
            break
        seen.add(key)
    return out


def _json_integer(digits: str):
    """The integer where it can be one of 64 bits; `int` is never given thousands of digits,
    whose reading takes the square of their count (and raises on some Pythons)."""
    return int(digits) if len(digits) <= 20 else _OddNumber()


def _snap_object(place: str, value, columns: dict) -> None:
    """Refuse `value` unless it is an object of exactly `columns`, each of its kind."""
    if not isinstance(value, dict):
        raise SnapshotInvalid("%s: not an object" % place)
    if isinstance(value, _Repeated):
        raise SnapshotInvalid("%s.%s: a key given twice" % (place, value.twice)
                              if value.twice in columns else
                              "%s: an unknown key given twice" % place)
    for column, (kind, nullable) in columns.items():
        at = "%s.%s" % (place, column)
        if column not in value:
            raise SnapshotInvalid("%s: absent" % at)
        _snap_value(at, value[column], kind, nullable)
    if len(value) != len(columns):
        raise SnapshotInvalid("%s: holds a key that is not one of its %d columns"
                              % (place, len(columns)))


def _snap_value(at: str, value, kind, nullable: bool) -> None:
    if value is None:
        if nullable:
            return
        raise SnapshotInvalid("%s: null, where a value is needed" % at)
    if kind == "int":
        if type(value) is not int:
            raise SnapshotInvalid("%s: not an integer of 64 bits" % at)
        if not EXIT_MIN <= value <= EXIT_MAX:
            raise SnapshotInvalid("%s: an integer outside signed 64 bits" % at)
    elif kind == "bool":
        if type(value) is not bool:
            raise SnapshotInvalid("%s: not true or false" % at)
    elif kind == "owed":
        if not isinstance(value, list):
            raise SnapshotInvalid("%s: not a list" % at)
        for i, box in enumerate(value):
            _snap_object("%s[%d]" % (at, i), box, _SNAP_OWED)
    elif not isinstance(value, str):
        raise SnapshotInvalid("%s: not text" % at)
    elif isinstance(kind, tuple):
        if value not in kind:
            raise SnapshotInvalid("%s: not %s" % (at, " or ".join(kind)))
    else:
        if kind != "text" and "\0" in value:
            raise SnapshotInvalid("%s: text with a NUL" % at)
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise SnapshotInvalid("%s: text with a lone surrogate" % at) from None
        if kind == "name" and not value:
            raise SnapshotInvalid("%s: empty" % at)


def _read_snapshot(data: bytes) -> dict:
    """The snapshot a file's bytes hold, checked whole (row s2-state-import R2), or
    `SnapshotInvalid` with one line naming the first place at fault and never its value: the
    size, the encoding, the nesting, the three lists and their rows, each with exactly the
    columns the export writes. Reads no store. `closed_tombstones` stays absent where the file
    has none (`agentik milestone distill` once wrote none)."""
    if len(data) > MAX_SNAPSHOT_BYTES:
        raise SnapshotInvalid("the file: over %d bytes" % MAX_SNAPSHOT_BYTES)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as err:
        raise SnapshotInvalid("the file: not UTF-8 at byte %d" % err.start) from None
    try:
        _check_json_depth(text)
        doc = json.loads(text, object_pairs_hook=_json_object, parse_int=_json_integer,
                         parse_float=lambda _: _OddNumber(),
                         parse_constant=lambda _: _OddNumber())
    except RecursionError:
        raise SnapshotInvalid("the file: JSON nested deeper than %d" % MAX_JSON_DEPTH) from None
    except json.JSONDecodeError as err:
        raise SnapshotInvalid("the file: not JSON at line %d column %d"
                              % (err.lineno, err.colno)) from None
    if not isinstance(doc, dict):
        raise SnapshotInvalid("the file: its top is not an object")
    if isinstance(doc, _Repeated):
        raise SnapshotInvalid("%s: a key given twice" % doc.twice if doc.twice in _SNAP_TOP_2
                              else "the file: an unknown key given twice at its top")
    form = _SNAP_FORMS.get(doc.get("schema")) if isinstance(doc.get("schema"), str) else None
    if form is None:
        raise SnapshotInvalid("schema: not %s" % SNAPSHOT_SCHEMA)
    top, item_cols, finding_cols, tomb_cols = form
    if not set(doc) <= set(top):
        raise SnapshotInvalid("the file: an unknown key at its top, not one of %s"
                              % ", ".join(top))
    if "product_id" in top:
        if "product_id" not in doc:
            raise SnapshotInvalid("product_id: absent")
        _snap_value("product_id", doc["product_id"], "name", False)
    item_ids, item_keys = {}, {}        # one space for the open items and the closed ones
    found_ids, found_keys = {}, {}      # and one for the parked findings and the closed ones
    for name, columns, key, ids, keys in (
            ("work_items", item_cols, "key", item_ids, item_keys),
            ("findings", finding_cols, "ext_id", found_ids, found_keys),
            ("closed_tombstones", tomb_cols, "key", item_ids, item_keys),
            ("closed_findings", _SNAP_CLOSED_FINDING, "ext_id", found_ids, found_keys)):
        if name in ("closed_tombstones", "closed_findings") and name not in doc:
            continue
        if not isinstance(doc.get(name), list):
            raise SnapshotInvalid("%s: not a list" % name)
        for i, row in enumerate(doc[name]):
            place = "%s[%d]" % (name, i)
            if columns is _SNAP_TOMBSTONE and "product_id" in top and isinstance(
                    row, dict) and "where_ref" in row:
                _snap_object(place, row, _SNAP_RETIRED)
                if not retired_mark(row["key"], row["status"], row["where_ref"]):
                    raise SnapshotInvalid("%s.where_ref: not the row.md of another row's folder, "
                                          "of a withdrawn handoff item" % place)
            else:
                _snap_object(place, row, columns)
            first = keys.setdefault((row["records_repo"], row[key]), place)
            if first != place:
                raise SnapshotInvalid("%s: the same records name and key as %s" % (place, first))
            first = ids.setdefault(row["id"], place)
            if first != place:
                raise SnapshotInvalid("%s.id: the same id as %s" % (place, first))
    return doc


# What tells where and when a row was read, not what it says: no difference (`_differs`).
_SNAP_PLACE = ("id", "work_item_id", "source_path", "source_line", "source_sha256",
               "imported_at", "parked_at")
RESTORED = "restored from a snapshot by `agentik state import`"    # a held name's detail


def _held_row(conn, table: str, key: str, row: dict) -> dict | None:
    """The row of `table` with `row`'s records name and key, as the export writes it."""
    cur = conn.execute("SELECT * FROM %s WHERE records_repo = ? AND %s = ?" % (table, key),
                       (row["records_repo"], row[key]))
    got = cur.fetchone()
    if got is None:
        return None
    held = dict(zip([d[0] for d in cur.description], got))
    if table == "work_items":
        held["owed"] = json.loads(held["owed"]) if held["owed"] else []
    return held


def _differs(held: dict, row: dict) -> bool:
    return any(held[c] != v for c, v in row.items() if c not in _SNAP_PLACE)


def _add_rows(conn, table: str, rows: list) -> None:
    """Insert `rows`, each under its own id where the table has it free when this begins, else
    under a new one: the rows that keep theirs go first, so no new id takes one of them."""
    free = [conn.execute("SELECT 1 FROM %s WHERE id = ?" % table, (r["id"],)).fetchone() is None
            for r in rows]
    for keeps in (True, False):
        for row, is_free in zip(rows, free):
            if is_free is keeps:
                row = row if keeps else dict(row, id=None)
                conn.execute("INSERT INTO %s (%s) VALUES (%s)" % (
                    table, ", ".join(row), ", ".join("?" * len(row))), tuple(row.values()))


def import_snapshot(conn, snapshot: dict, now: float, *, records_repo: str | None = None,
                    identity: Identity | None = None, claim: bool = False,
                    in_window=None) -> dict:
    """Restore `snapshot`, an object `_read_snapshot` returned, in one transaction that any
    error rolls back: an open item or a parked finding the store lacks is added with the
    snapshot's values, and one it holds, in any status, is left as it is. A tombstone closes
    the open item it names; one whose item the store lacks adds it closed, so that a later
    `import_hq` does not reopen it.

    A row keeps the snapshot's id where the store has it free. A finding's `work_item_id` is
    the store's id of the item the snapshot's id names there, or null where neither of its
    lists has it. `records_repo`, the product repository's own name, is bound to `identity`
    where the snapshot uses it (`_bind_name`: `RecordsNameTaken`); any other name with no
    record gets one held `unknown`. An item or a tombstone whose `done_date` is no day of the
    calendar is restored without one, `closed_at` as the file has it, and is one `import_issues`
    line (W38); no other `import_runs` row is written.

    A file that names its product (version 2) is that product's alone: `records_repo` is its
    `product_id`, and each of its names is bound to `identity`. Where the store knows the
    repository as another product it is `ProductMismatch`, nothing written.

    The result: `counts`, `names_held` (the names this call gave a held record),
    `names_written` (those with a row added or closed) and `differ`, the (`work_item` or
    `finding`, records name, key) of each row left as it was that differs: one whose
    content does: its ids, its source's place and digest, and the second it was stamped
    (`imported_at`, `parked_at`) are left out.

    `in_window`, where given, is `(closed_at, done_date) -> bool`: a tombstone that names an
    item the store holds closed with no closure of its own in the window is compared with the
    store's stamps in place of its own, so it differs by its status alone. That is read here,
    inside the transaction, like every other read the import writes, counts or compares from."""
    odd = []

    def dated(rows: list) -> list:
        bad = [r["done_date"] is not None and _done_day(r["done_date"])[0] != r["done_date"]
               for r in rows]
        odd.extend(r for r, b in zip(rows, bad) if b)
        return [dict(r, done_date=None) if b else r for r, b in zip(rows, bad)]

    work_items = dated(snapshot["work_items"])
    tombstones = dated(snapshot.get("closed_tombstones", []))
    lists = (work_items, snapshot["findings"], tombstones)
    counts = dict.fromkeys((
        "work_items_added", "work_items_added_closed", "work_items_closed", "work_items_left",
        "work_items_differ", "findings_added", "findings_left", "findings_differ"), 0)
    names_held, written, differ = [], set(), []

    def left(table: str, kind: str, key: str, held: dict, row: dict) -> None:
        counts[table + "_left"] += 1
        if _differs(held, row):
            counts[table + "_differ"] += 1
            differ.append((kind, row["records_repo"], row[key]))

    product = snapshot.get("product_id")
    if product is not None and records_repo != product:
        raise ProductMismatch("the snapshot is of the product %s, not of %s"
                              % (product, records_repo))
    names = {r["records_repo"] for rows in lists for r in rows}
    with _immediate(conn):
        if product is not None:
            known = _known_product(conn, identity)
            if known not in (None, product):
                raise ProductMismatch("the snapshot is of the product %s, and the store knows "
                                      "this repository as %s" % (product, known))
            _bind_name(conn, product, identity, claim, now)     # first: it names the product
            names.update(r["records_repo"] for r in snapshot.get("closed_findings", []))
        for name in sorted(names):
            if name == records_repo or product is not None:
                _bind_name(conn, name, identity, claim, now)
            elif conn.execute(
                    "INSERT INTO records_names (name, held, held_detail, bound_at) "
                    "SELECT ?, 'unknown', ?, ? WHERE NOT EXISTS "
                    "(SELECT 1 FROM records_names WHERE name = ?)",
                    (name, RESTORED, iso(now), name)).rowcount:
                names_held.append(name)
        new = []
        for row in work_items:
            held = _held_row(conn, "work_items", "key", row)
            if held is None:
                new.append(dict(row, owed=json.dumps(row["owed"])))
                counts["work_items_added"] += 1
            else:
                left("work_items", "work_item", "key", held, row)
        for row in tombstones:
            held = _held_row(conn, "work_items", "key", row)
            if held is None:
                new.append(dict(row, imported_at=iso(now)))
                counts["work_items_added_closed"] += 1
            elif held["status"] == "open":
                conn.execute("UPDATE work_items SET status = ?, closed_at = ?, done_date = ?, "
                             "where_ref = coalesce(?, where_ref) WHERE id = ?",
                             (row["status"], row["closed_at"], row["done_date"],
                              row.get("where_ref"), held["id"]))
                written.add(row["records_repo"])
                counts["work_items_closed"] += 1
            else:
                if in_window is not None and not in_window(held["closed_at"],
                                                           held["done_date"]):
                    row = dict(row, closed_at=held["closed_at"], done_date=held["done_date"])
                left("work_items", "work_item", "key", held, row)
        _add_rows(conn, "work_items", new)
        written.update(r["records_repo"] for r in new)
        items = {r["id"]: r for r in work_items + tombstones}
        new = []
        for row in snapshot["findings"]:
            held = _held_row(conn, "findings", "ext_id", row)
            if held is None:
                item = items.get(row["work_item_id"])
                new.append(dict(row, work_item_id=None if item is None else
                                _held_row(conn, "work_items", "key", item)["id"]))
            else:
                left("findings", "finding", "ext_id", held, row)
        closed_findings = snapshot.get("closed_findings")
        if closed_findings is not None:
            counts.update(findings_added_closed=0, findings_closed=0)
        for row in closed_findings or []:
            held = _held_row(conn, "findings", "ext_id", row)
            if held is None:
                item = items.get(row["work_item_id"])
                new.append(dict(row, work_item_id=None if item is None else
                                _held_row(conn, "work_items", "key", item)["id"]))
                counts["findings_added_closed"] += 1
            elif held["status"] in ("parked", "open"):
                conn.execute("UPDATE findings SET status = ? WHERE id = ?",
                             (row["status"], held["id"]))
                written.add(row["records_repo"])
                counts["findings_closed"] += 1
            else:
                left("findings", "finding", "ext_id", held, row)
        _add_rows(conn, "findings", new)
        counts["findings_added"] = len(new) - counts.get("findings_added_closed", 0)
        written.update(r["records_repo"] for r in new)
        if odd:
            run_id = _run_start(conn, "", now, kind="results")
            for r in odd:
                _issue(conn, run_id, "snapshot: a done date that is no day of the calendar",
                       "%s/%s" % (r["records_repo"], r["key"]), r["done_date"][:40])
            _run_end(conn, run_id, now, {"issues": len(odd)})
    return {"counts": counts, "names_held": names_held, "names_written": sorted(written),
            "differ": differ}


ROW_TITLE = re.compile(r"^# Row (\S+?):?\s+(.*)$")
DATE = re.compile(r"\b([0-9]{4}-[0-9]{2}-[0-9]{2})\b")
NICE_HEADER = ["id", "level", "area", "finding", "evidence", "from"]


def split_cells(line: str) -> list:
    """A table line's cells: `|` splits outside backticks unless escaped (the prototype's)."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells, cur, tick, i = [], [], False, 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if c == "`":
            tick = not tick
        if c == "|" and not tick:
            cells.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    cells.append("".join(cur).strip())
    return cells


def _is_rule(cells: list) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c) for c in cells)


def _item_table(lines: list) -> dict | None:
    """The first table as a dict when its header is `| item | value |`, else None."""
    start = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("|")), None)
    if start is None:
        return None
    head = [c.strip("`").strip().lower() for c in split_cells(lines[start])]
    if head[:2] != ["item", "value"]:
        return None
    out = {}
    for ln in lines[start + 1:]:
        if not ln.lstrip().startswith("|"):
            break
        cells = split_cells(ln)
        if _is_rule(cells) or len(cells) < 2:
            continue
        out.setdefault(cells[0].strip("`").strip().lower(), " | ".join(cells[1:]).strip())
    return out


def _is_day(text: str) -> bool:
    """Whether a text of a date's shape is a day of the calendar (W24)."""
    try:
        time.strptime(text, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _done_day(text: str) -> tuple:
    """(the day, the date that is none) of a closure's text, by its first date: a later one is
    never taken in its place (W38)."""
    d = DATE.search(text)
    if d is None:
        return None, None
    return (d.group(1), None) if _is_day(d.group(1)) else (None, d.group(1))


def _status(done: str) -> tuple:
    """(status, done date, the date there that is no day) from the `done` cell alone: empty is
    open."""
    plain = done.replace("`", "").strip()
    if not plain:
        return "open", None, None
    low = plain.lower()
    kind = "withdrawn" if low.startswith("withdrawn") else (
        "dropped" if low.startswith("dropped") else "closed")
    return (kind,) + _done_day(plain)


def _parse_row(text: str, key: str) -> tuple:
    """(record, None) or (None, why). `done_raw` is the text of a `done` cell that closes the
    row: one that reads as open, of backticks alone too, gives none (`_put_item`).
    `no_day` is the cell's date where it is no day of the calendar: no column's."""
    lines = text.splitlines()
    first = next((ln for ln in lines if ln.strip()), "")
    m = ROW_TITLE.match(first)
    if not m:
        return None, "row: title is not `# Row <key>: <title>`"
    if m.group(1).rstrip(":") != key:
        return None, "row: title names another row than its folder"
    cells = _item_table(lines)
    if cells is None:
        return None, "row: no `| item | value |` table"
    if "done" not in cells:
        return None, "row: no done cell"
    level_raw = cells.get("level", "").replace("`", "").strip()
    status, done_date, no_day = _status(cells["done"])
    owed, sec = [], None
    for ln in lines:
        if ln.startswith("## "):
            sec = ln[3:].strip().lower()
            continue
        mm = re.match(r"^\s*- \[([ xX])\]\s*(.*)$", ln) if sec == "owed" else None
        if mm:
            owed.append({"done": mm.group(1) != " ", "text": mm.group(2).strip()})
    return {"key": key, "title": m.group(2).strip(),
            "level": level_raw if re.fullmatch(r"S[1-4]", level_raw) else None,
            "level_raw": level_raw or None, "origin": cells.get("from"),
            "base": cells.get("base"), "branch": cells.get("branch"),
            "shape": cells.get("shape"), "ruling": cells.get("ruling"), "status": status,
            "done_date": done_date, "no_day": no_day,
            "done_raw": None if status == "open" else cells["done"],
            "owed": json.dumps(owed), "target_repo": cells.get("repo"),
            "depends_on": next((cells[c] for c in ("depends on", "depends_on", "depends")
                                if c in cells), None),
            "statements": cells.get("statements"), "landed_sha": None,
            "close_reason": None}, None


def _put_item(conn, repo: str, rec: dict, rel: str, digest: str, now: float,
              has_row_file: int = 1) -> bool:
    """Insert or refresh one work item; whether a row was added. An unchanged file is left,
    unless a `handoff-done.md` line closes it now or gives it another sha or reason (W14),
    or its file-derived fields still need to be filled after the schema 2 upgrade.
    A closure the store made (status not open, no `done` cell stored) is kept while the
    file's `done` cell stays empty; a row its own file closed reopens when the cell empties."""
    old = conn.execute("SELECT id, source_sha256, status, done_raw, closed_at, done_date, "
                       "landed_sha, close_reason, handoff_level, target_repo, depends_on, statements "
                       "FROM work_items "
                       "WHERE records_repo = ? AND key = ?", (repo, rec["key"])).fetchone()
    line_news = old is not None and (
        (old[2] == "open" and rec["status"] != "open")
        or (rec["landed_sha"] is not None and old[6] != rec["landed_sha"])
        or (rec["close_reason"] is not None and old[7] != rec["close_reason"]))
    derived = (rec["target_repo"], rec["depends_on"], rec["statements"])
    if old and old[1] == digest and old[9:] == derived and not line_news:
        return False
    status, done_date = rec["status"], rec["done_date"]
    closed = None if status == "open" else (done_date or iso(now))
    if old and old[2] != "open" and old[3] is None and rec["done_raw"] is None:
        status, closed, done_date = old[2], old[4], old[5]
    sha = rec["landed_sha"] or (old[6] if old else None)
    reason = rec["close_reason"] or (old[7] if old else None)
    level = old[8] if old and old[8] in _LEVELS else rec["level"]   # the build order's (W25)
    vals = (rec["title"], level, rec["level_raw"], rec["origin"], rec["base"],
            rec["branch"], rec["shape"], status, done_date, rec["done_raw"],
            rec["ruling"], rec["owed"], rel, digest, iso(now), closed, rec["target_repo"],
            rec["depends_on"], rec["statements"], sha, reason, has_row_file)
    names = ("title", "level", "level_raw", "origin", "base", "branch", "shape", "status",
             "done_date", "done_raw", "ruling", "owed", "source_path", "source_sha256",
             "imported_at", "closed_at", "target_repo", "depends_on", "statements",
             "landed_sha", "close_reason", "has_row_file")
    if old:
        conn.execute("UPDATE work_items SET %s WHERE id = ?"
                     % ", ".join(n + " = ?" for n in names), vals + (old[0],))
        return False
    conn.execute("INSERT INTO work_items (%s, records_repo, key) VALUES (%s)"
                 % (", ".join(names), ", ".join("?" * (len(names) + 2))),
                 vals + (repo, rec["key"]))
    return True


# ---- The build order (row s2-work-cutover, section 1 and W7 to W14) ---------------------------

HANDOFF_FILE = "HANDOFF.md"
DONE_FILE = "history/handoff-done.md"
HANDOFF_HEADER = ["#", "item", "level", "repo", "where", "state"]
BUILD_MARKER = "<!-- " + "decision" + "s: build order -->"
ORDER_HEADING = re.compile(r"(?i)^(build order|open work|next work|next\b)")
EXACT_WHERE = re.compile(r"^(`?)history/rows/([^/`\s]+)/row\.md\1$")
# W26: what is `history/rows/<key>` or its `row.md` once its marks are set aside (`_near_where`).
NEAR_WHERE = re.compile(r"history/rows/[^/\s]+", re.I)
NEAR_WHERE_FILE = re.compile(r"history/rows/[^/,;]+/row\.md", re.I)
CELL_LINK = re.compile(r"\[([^\]]*)\](?:\s*\(([^)]*)\)|\[[^\]]*\])")
DONE_LINE = re.compile(r"^(?:- )?(?:[0-9]+[a-z]?\s+)?([A-Za-z0-9][A-Za-z0-9._-]*)[:,]\s+(.*)$")
DONE_WORD = re.compile(r"(?:^|,\s+)(done|dropped|withdrawn)\b\s*")
DONE_SHA = re.compile(r"^([0-9]{4}-[0-9]{2}-[0-9]{2})\s+([0-9a-f]{7,40})\b")
# W8, W27: a number of a `from` cell, whole with its one letter: no day, no part of a decimal.
_A_DAY = r"[0-9]{4}-[0-9]{2}-[0-9]{2}\b"
_REF_NUMBER = r"(?!" + _A_DAY + r")[0-9]+[a-z]?\b(?!\.[0-9])"
PARENT_REF = re.compile(r"\b(?:HANDOFF(?:\s+row)?|rows?)\s+(" + _REF_NUMBER
                        + r"(?:(?:\s*,\s*and\s*|\s*,\s*|\s*and\s*)" + _REF_NUMBER
                        + r")*)", re.I)
REF_RANGE = re.compile(r"\s*(?:\bto\b|\bthrough\b|[-/\u2013\u2014])\s*(?!" + _A_DAY + r")[0-9]",
                       re.I)
ROW_NUMBER = re.compile(r"[1-9][0-9]{0,17}")        # one that the store's 64 bits hold
HandoffRow = namedtuple("HandoffRow", "line number cells folder")


def done_lines(text: str) -> dict:
    """W14: each key a `handoff-done.md` line opens (alone or after a number) to its closure,
    `(status, done date, sha, reason)`; a later line of one key wins. `done <date> <sha>`
    closes with that sha, whatever word comes later (W28); else the last word the `done` cell is
    read by does (`dropped`, `withdrawn`, else closed), the text after it the reason."""
    return _done_table(text)[0]


def _done_table(text: str) -> tuple:
    """(`done_lines`' closures, each line whose closure's date is no day of the calendar as
    `(line, key, that date)`, W38). Such a line closes with no date."""
    out, odd = {}, []
    for i, ln in enumerate(text.splitlines(), 1):
        m = DONE_LINE.match(ln.strip())
        if not m:
            continue
        rest = m.group(2).strip()
        words = list(DONE_WORD.finditer(rest))
        if not words:
            out[m.group(1)] = ("closed", None, None, rest or None)
            continue
        word, after = words[-1].group(1), rest[words[-1].end():].strip()
        shas = [DONE_SHA.match(rest[w.end():]) for w in words if w.group(1) == "done"]
        sha = next((m for m in reversed(shas) if m), None)
        day, no_day = _done_day(sha.group(1) if sha else after)
        if no_day:
            odd.append((i, m.group(1), no_day))
        if sha:
            out[m.group(1)] = ("closed", day, sha.group(2), None)
        else:
            out[m.group(1)] = ("closed" if word == "done" else word, day, None, after or None)
    return out, odd


def read_handoff(text: str) -> list:
    """The build order's rows, in file order, from the table under the first `##` after the
    marker comment (else the first `##` whose title opens as a build order does): each a
    `HandoffRow` with its line, number, five cells whole (`item` to `state`) and the folder
    an exact `where` cell names, else None."""
    return _order_table(text)[0]


def _order_table(text: str) -> tuple:
    """(`read_handoff`'s rows, each line of a table there that gives none as `(line, kind,
    detail)`, W26). A table ends at a blank line, and the first alone is the build order's: under
    a header that differs, and in a second table, no row is taken."""
    lines = text.split("\n")
    marker = next((i for i, ln in enumerate(lines) if ln.strip() == BUILD_MARKER), None)
    start = None
    for i, ln in enumerate(lines):
        if ln.startswith("## ") and ((marker is not None and i > marker) or (
                marker is None and ORDER_HEADING.match(ln[3:].strip()))):
            start = i
            break
    if start is None:
        return [], []
    rows, left, header, tables, at = [], [], False, 0, None      # `at`: the line in its table
    for i in range(start + 1, len(lines)):
        ln = lines[i]
        if ln.startswith("#"):
            break
        piped = ln.lstrip().startswith("|")
        if not ln.strip() or (at is None and not piped):
            at = None
            continue
        at = 0 if at is None else at + 1
        cells = split_cells(ln)
        if at == 0:
            tables += 1
            header = tables == 1 and [c.lower() for c in cells] == HANDOFF_HEADER
            why = None if header else (
                "handoff: a second table under the build order" if tables > 1 else
                "handoff: the table's header differs from the six columns")
        elif at == 1 and all(re.fullmatch(r":?-+:?", c) for c in cells):
            why = None
        elif not header:
            why = "handoff: a line of a table that is not the build order's"
        elif not piped:
            why = "handoff: a line in the table with no pipe first"
        elif len(cells) != 6:
            why = "handoff: a row without six cells"
        elif not ROW_NUMBER.fullmatch(cells[0]):
            why = "handoff: the number is not digits alone, or opens with a zero"
        else:
            m = EXACT_WHERE.match(cells[4])
            rows.append(HandoffRow(i + 1, int(cells[0]), tuple(cells[1:]),
                                   m.group(2) if m else None))
            continue
        if why:
            left.append((i + 1, why, "%d cells, the first %.40s" % (len(cells), cells[0])))
    return rows, left


def _near_text(text: str) -> bool:
    """W26 for one text: a whole cell, or a link's text or target."""
    text = re.sub(r"\s+[\"'].*$", "", text)                    # a link's title
    text = re.sub(r"\s*/\s*", "/", re.sub(r"[<>()\[\]]", "", text).strip())
    text = re.sub(r"/(?:\.?/)+", "/", re.sub(r"^(?:\./+)+", "", text)).rstrip("/. ")
    return bool(NEAR_WHERE.fullmatch(text)
                or NEAR_WHERE_FILE.fullmatch(re.sub(r"\s+", "", text)))


def _near_where(cell: str) -> bool:
    """W26: whether a `where` cell is a row's folder or its `row.md` once blanks, backticks, link
    marks, `./`, a closing slash or dot and letter case are set aside. A cell of links alone, those
    marks around them, is near where each link's text or target is; with words, or with a link
    to another file, it is a reference."""
    cell = re.sub("[\u200b\ufeff]", "", cell.replace("`", "")).strip()
    if _near_text(cell):
        return True
    links, rest = CELL_LINK.findall(cell), CELL_LINK.sub(" ", cell).strip()
    return bool(links) and all(_near_text(a) or _near_text(b) for a, b in links) and (
        not re.sub(r"[\s./<>()\[\]]", "", rest) or _near_text(rest))


def _check_handoff(rows: list, folders: dict) -> None:
    """W9, W26 and section 1's refusals, before anything is written: two rows with one number; a
    `where` near the exact form; an exact one to a folder that is absent, not open, or claimed by
    two rows."""
    numbers, claims = {}, {}
    for r in rows:
        first = numbers.setdefault(r.number, r.line)
        if first != r.line:
            raise HandoffRefused("%s:%d: two open rows with number %d (the first at line %d); "
                                 "nothing written" % (HANDOFF_FILE, r.line, r.number, first))
        if r.folder is None:
            if _near_where(r.cells[3]):
                raise HandoffRefused("%s:%d: the where cell %.80r is near history/rows/<key>/"
                                     "row.md and is not that text; write it exactly to join the "
                                     "row's folder; nothing written"
                                     % (HANDOFF_FILE, r.line, r.cells[3]))
            continue
        where = "%s:%d: the where cell names history/rows/%s/row.md, which " % (
            HANDOFF_FILE, r.line, r.folder)
        if r.folder not in folders:
            raise HandoffRefused(where + "is absent (no readable row file); nothing written")
        if folders[r.folder][0]["status"] != "open":
            raise HandoffRefused(where + "is not open (%s); nothing written"
                                 % folders[r.folder][0]["status"])
        first = claims.setdefault(r.folder, r.line)
        if first != r.line:
            raise HandoffRefused(where + "two rows claim (the first at line %d); nothing "
                                         "written" % first)


def _set_cells(conn, repo: str, key: str, want: dict) -> None:
    """Write `want`'s columns of one item where they differ, so a second import changes no row."""
    cur = conn.execute("SELECT %s FROM work_items WHERE records_repo = ? AND key = ?"
                       % ", ".join(want), (repo, key))
    got = cur.fetchone()
    if got is None:
        return
    changed = {c: v for (c, v), g in zip(want.items(), got) if g != v}
    if changed:
        conn.execute("UPDATE work_items SET %s WHERE records_repo = ? AND key = ?"
                     % ", ".join(c + " = ?" for c in changed),
                     tuple(changed.values()) + (repo, key))


def _closed_by(rec: dict, line) -> dict:
    """`rec` with a `handoff-done.md` line's closure: the line wins over an empty `done` cell,
    and its sha is kept either way."""
    if line is None:
        return rec
    status, date, sha, reason = line
    rec = dict(rec, landed_sha=sha)
    if rec["status"] == "open":
        rec.update(status=status, done_date=date, close_reason=reason)
    return rec


def _parent_numbers(origin: str) -> tuple:
    """(the numbers a `from` cell names, W8; the text of a range among them, else None, W27)."""
    nums, ranged = set(), None
    for m in PARENT_REF.finditer(origin):
        nums.update(int(x) for x in re.findall(r"[0-9]+", m.group(1)))
        if ranged is None and REF_RANGE.match(origin, m.end()):
            ranged = origin[m.start():m.end() + 12]
    return nums, ranged


def _close_stored(conn, repo: str, closes: dict, read: set, now: float) -> None:
    """W25: a done line closes the stored item of its key too where this run `read` none, a
    `handoff-<n>` that left the file among them; a closed one takes the line's sha and reason."""
    for key, status in conn.execute("SELECT key, status FROM work_items WHERE records_repo = ?",
                                    (repo,)).fetchall():
        if key in read or key not in closes:
            continue
        closed, date, sha, reason = closes[key]
        want = {c: v for c, v in (("landed_sha", sha), ("close_reason", reason)) if v is not None}
        if status == "open":
            want.update(status=closed, done_date=date, closed_at=date or iso(now))
        if want:
            _set_cells(conn, repo, key, want)


def retired_mark(key: str, status: str, where_ref) -> dict:
    """`{"where_ref": <it>}` for a `handoff-<n>` the import itself withdrew as its number went to
    a folder (W25), else `{}`. The mark is that folder's `row.md` in `where_ref`, which no done
    line writes and no loose row has: an exact `where` cell joins the row to its folder. It opens
    again once the file gives the number back to a loose row; a tombstone carries it (W45)."""
    folder = EXACT_WHERE.fullmatch(where_ref or "")
    retired = (status == "withdrawn" and folder is not None and folder.group(2) != key
               and re.fullmatch(r"handoff-[0-9]+", key) is not None)
    return {"where_ref": where_ref} if retired else {}


def _settle_numbers(conn, run_id: int, repo: str, rows: list, now: float) -> None:
    """W25: an open item that left the file keeps its number until another row takes it. A
    `handoff-<n>` whose number is a folder's now is withdrawn, that folder's `row.md` its
    `where_ref` (`retired_mark`); any other loses the number."""
    by_number = {r.number: r for r in rows}
    for key, number in conn.execute(
            "SELECT key, number FROM work_items WHERE records_repo = ? AND status = 'open' AND "
            "position IS NULL AND number IS NOT NULL ORDER BY key", (repo,)).fetchall():
        r = by_number.get(number)
        if r is None:
            continue
        if r.folder and key == "handoff-%d" % number:
            _set_cells(conn, repo, key, {"status": "withdrawn", "closed_at": iso(now),
                                         "close_reason": "now " + r.folder,
                                         "where_ref": "history/rows/%s/row.md" % r.folder})
        else:
            _set_cells(conn, repo, key, {"number": None})
            _issue(conn, run_id, "handoff: an item that left the file, its number another row's",
                   "%s:%d" % (HANDOFF_FILE, r.line), "%s: %d is %s's" % (
                       key, number, r.folder or "handoff-%d" % number))


def _import_order(conn, run_id: int, repo: str, root: str, folders: dict, closes: dict,
                  rows: list, now: float) -> None:
    """The join (section 1, W7), the positions and the parents (W8), after `_check_handoff`. What
    the store holds counts beside the file (W25): with no row read, no number, position or parent
    changes, and the numbers a parent can have are those of the store's open items."""
    keys = []
    for pos, r in enumerate(rows, 1):
        item, level, target, where, state = r.cells
        lv = level if re.fullmatch(r"S[1-4]", level) else None
        at = "%s:%d" % (HANDOFF_FILE, r.line)
        if r.folder is None:
            key = "handoff-%d" % r.number
            rec = _closed_by({
                "key": key, "title": item, "level": lv, "level_raw": level or None,
                "origin": None, "base": None, "branch": None, "shape": None, "ruling": None,
                "status": "open", "done_date": None, "done_raw": None, "owed": "[]",
                "target_repo": target, "depends_on": None, "statements": None,
                "landed_sha": None, "close_reason": None}, closes.get(key))
            line = "|".join((str(r.number),) + r.cells).encode("utf-8")
            held = conn.execute("SELECT status, where_ref FROM work_items WHERE records_repo = ? "
                                "AND key = ?", (repo, key)).fetchone()
            if held and retired_mark(key, *held):
                _set_cells(conn, repo, key, {"status": "open", "closed_at": None,
                                             "close_reason": None})
            _put_item(conn, repo, rec, HANDOFF_FILE, _sha256(line), now, has_row_file=0)
        else:
            key, folder = r.folder, folders[r.folder][0]
            if folder["level_raw"] != level:
                _issue(conn, run_id, "handoff: the folder's level differs from the row's", at,
                       "%s: the folder's %s, the row's %s" % (key, folder["level_raw"], level))
            lv = lv or folder["level"]
        keys.append(key)
        _set_cells(conn, repo, key, {
            "number": r.number, "position": pos, "level": lv, "handoff_item": item,
            "handoff_level": level, "handoff_repo": target, "where_ref": where,
            "state_note": state, "parent_number": None})
    _close_stored(conn, repo, closes, set(folders) | set(keys), now)
    if not rows:
        return
    conn.execute("UPDATE work_items SET position = NULL WHERE records_repo = ? AND "
                 "position IS NOT NULL AND key NOT IN (%s)" % ", ".join("?" * len(keys)),
                 (repo,) + tuple(keys))
    _settle_numbers(conn, run_id, repo, rows, now)
    open_items = dict(conn.execute("SELECT key, number FROM work_items WHERE records_repo = ? "
                                   "AND status = 'open'", (repo,)))
    for key in sorted(set(folders) - set(keys)):
        rec, rel, _digest = folders[key]
        nums, ranged = _parent_numbers(rec["origin"] or "")
        live = sorted(nums & {n for k, n in open_items.items() if k != key})
        if (ranged or len(live) > 1) and key in open_items:
            _issue(conn, run_id, "handoff: the from cell names a range of numbers" if ranged else
                   "handoff: the from cell names two or more open numbers", rel,
                   "%s: %s" % (key, ranged or ", ".join(map(str, live))))
        _set_cells(conn, repo, key, {
            "parent_number": live[0] if len(live) == 1 and not ranged else None})


def _import_nice(conn, run_id: int, repo: str, root: str, now: float, seen: set) -> int:
    """Park each wish-list row, its id put in `seen`; how many the store lacked."""
    rel = "NICE_TO_HAVE.md"
    path = os.path.join(root, rel)
    if not os.path.isfile(path):
        return 0
    data = _read(path)
    digest = _sha256(data)
    added, section, header = 0, None, None
    for i, ln in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
        if ln.startswith("## "):
            section, header = ln[3:].strip(), None
            continue
        if not ln.lstrip().startswith("|"):
            header = None if not ln.strip() else header
            continue
        cells = split_cells(ln)
        if header is None:
            header = [c.lower() for c in cells]
            if header != NICE_HEADER:
                _issue(conn, run_id, "nice: table header differs from the six columns",
                       "%s:%d" % (rel, i))
            continue
        if header != NICE_HEADER or _is_rule(cells):
            continue
        where = "%s:%d" % (rel, i)
        if len(cells) != 6:
            _issue(conn, run_id, "nice: a row without six cells", where, str(len(cells)))
            continue
        fid, level, area, finding, evidence, origin = cells
        if not re.fullmatch(r"n\d+", fid):
            _issue(conn, run_id, "nice: id is not n<digits>", where, fid[:40])
            continue
        if level not in ("S1", "S2", "S3", "S4"):
            _issue(conn, run_id, "nice: level is not S1 to S4", where, level[:40])
            continue
        if fid in seen:
            _issue(conn, run_id, "nice: an id twice", where, fid)
            continue
        seen.add(fid)
        new = conn.execute("SELECT 1 FROM findings WHERE records_repo = ? AND ext_id = ?",
                           (repo, fid)).fetchone() is None
        days = DATE.findall(origin)
        odd = [d for d in days if not _is_day(d)]
        if odd:
            _issue(conn, run_id, "nice: a date that is no day of the calendar", where,
                   "%s: %s" % (fid, ", ".join(odd)))
        dated = next((d for d in days if d not in odd), None)
        _park(conn, repo, fid, level, finding, now, area, section, evidence, origin, rel, i,
              digest, dated=True, parked=dated + "T00:00:00Z" if dated else None)
        added += new
    return added


def import_hq(conn, root, now: float, *, records_repo: str | None = None,
              identity: Identity | None = None, claim: bool = False, check=None) -> dict:
    """Read `<root>/history/rows/*/row.md` into `work_items` and `<root>/NICE_TO_HAVE.md` into
    parked `findings`, each with its path (relative to `root`) and SHA-256; the counts. Open
    or closed comes from the `done` cell alone. A malformed record is an `import_issues` line;
    a second run over unchanged files adds nothing. `records_repo` defaults to
    `default_name`; one given is kept under that key in the run's stored counts, written in the
    transaction that writes the run.

    `identity` is the root's repository, `repo_identity(root)` read before the lock where none
    is given (`RepoUnreadable`, `InvalidEncoding`). Under the lock the name is
    bound to it (`_bind_name`): a name with no record is bound, a name bound to another
    repository raises `RecordsNameTaken`, and so does a held one unless `claim` (an import
    made with `--records-repo`), which binds it. Each refusal rolls back, nothing written. An
    empty name (a root with no folder name, `/`) raises `RecordsNameEmpty` before anything.

    `check(conn, run id, name, row keys, order numbers, finding ids)`, where given, is called
    last in the transaction with the ids this run read (`source_ids.Check`): what it raises
    rolls the run back."""
    root = os.path.realpath(os.fspath(root))
    repo = records_repo or os.path.basename(root)
    if not repo:
        raise RecordsNameEmpty("the root %s has no folder name to name its records; give "
                               "--records-repo" % root)
    if identity is None:
        identity = repo_identity(root)
    repo = records_repo or default_name(conn, root, identity)
    counts = {"work_items_added": 0, "findings_added": 0, "rows_read": 0}
    with _immediate(conn):
        repo_id = _bind_name(conn, repo, identity, claim, now)
        run_id = _run_start(conn, root, now, records_repo=repo, repo_id=repo_id)
        closes, odd = {}, []
        done_path = os.path.join(root, DONE_FILE)
        if os.path.isfile(done_path):
            closes, odd = _done_table(_read(done_path).decode("utf-8", "replace"))
        for line, key, no_day in odd:
            _issue(conn, run_id, "handoff-done: a done date that is no day of the calendar",
                   "%s:%d" % (DONE_FILE, line), "%s: %s" % (key, no_day))
        order, left = [], []
        handoff_path = os.path.join(root, HANDOFF_FILE)
        if os.path.isfile(handoff_path):
            text = _read(handoff_path).decode("utf-8", "replace")
            order, left = read_handoff(text), _order_table(text)[1]
        for line, why, detail in left:
            _issue(conn, run_id, why, "%s:%d" % (HANDOFF_FILE, line), detail)
        folders = {}
        rows = os.path.join(root, "history", "rows")
        for key in sorted(os.listdir(rows)) if os.path.isdir(rows) else []:
            if not os.path.isdir(os.path.join(rows, key)):
                continue
            rel = "history/rows/%s/row.md" % key
            path = os.path.join(root, rel)
            if not os.path.isfile(path):
                _issue(conn, run_id, "row: no row.md", rel)
                continue
            data = _read(path)
            counts["rows_read"] += 1
            try:
                rec, why = _parse_row(data.decode("utf-8"), key)
            except UnicodeDecodeError:
                rec, why = None, "row: not UTF-8"
            if rec is None:
                _issue(conn, run_id, why, rel)
                continue
            if rec["no_day"]:
                _issue(conn, run_id, "row: a done date that is no day of the calendar", rel,
                       "%s: %s" % (key, rec["no_day"]))
            folders[key] = (_closed_by(rec, closes.get(key)), rel, _sha256(data))
        _check_handoff(order, folders)
        for key, (rec, rel, digest) in folders.items():
            counts["work_items_added"] += _put_item(conn, repo, rec, rel, digest, now)
        _import_order(conn, run_id, repo, root, folders, closes, order, now)
        nice = set()
        counts["findings_added"] = _import_nice(conn, run_id, repo, root, now, nice)
        counts["issues"] = conn.execute("SELECT count(*) FROM import_issues WHERE run_id = ?",
                                        (run_id,)).fetchone()[0]
        _run_end(conn, run_id, now,
                 dict(counts, records_repo=records_repo) if records_repo else counts)
        if check is not None:
            check(conn, run_id, repo, list(folders), [r.number for r in order], nice)
    return counts
