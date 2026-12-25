"""agentik_core.work_cli: `agentik work` (R1), `agentik findings` (R2), and `agentik state` (R3).

Opens `state_db` with 1500 ms busy timeout (0 hook opens), refuses dirty historical paths
(exit 2) before `import_hq`, emits `agentik.rows/1` JSON (`list` and `show` the stored rows joined
live with worktree dirt and the newest `gate_jobs` row, `status` the stage `stage.py` derives),
answers a missing or unreadable store as unavailable and never as an empty list, enforces finding severity rules (S1/S2 reproducer,
control-char refusal exit 2, 20% S3 milestone cap with floor 1 when planned > 0), and writes
deterministic `state/snapshot-open.json` (`agentik.snapshot/2`), one product's records with its
90-day closure tombstones, which `agentik state import` restores into the store. `agentik state
backup` writes the whole store, every product's records, to a file outside git.

Python 3.9 floor; standard library + agentik_core + agentik_term.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from agentik_term import term

from . import repo_config, search_cli, source_ids, stage, state_db

__all__ = [
    "ROWS_SCHEMA",
    "ROWS_22_KEYS",
    "ROWS_KEYS",
    "BACKLOG_SCHEMA",
    "SNAPSHOT_SCHEMA",
    "TOMBSTONE_DAYS",
    "s3_milestone_cap",
    "run_work",
    "run_findings",
    "run_state",
    "cmd_work",
    "cmd_findings",
    "cmd_state",
]

ROWS_SCHEMA = "agentik.rows/1"
WORK_IMPORT_SCHEMA = "agentik.work.import/1"
WORK_CLOSE_SCHEMA = "agentik.work.close/1"
BACKLOG_SCHEMA = "agentik.decisions.backlog/1"
FINDINGS_LEVEL_SCHEMA = "agentik.findings.level/1"
SNAPSHOT_SCHEMA = state_db.SNAPSHOT_SCHEMA
STATE_IMPORT_SCHEMA = "agentik.state.import/1"
STATE_BACKUP_SCHEMA = "agentik.state.backup/1"
WORK_ORDER_SCHEMA = "agentik.work.order/1"

TOMBSTONE_DAYS = 90
DIFFER_SHOWN = 20       # how many rows that differ `state import` names on the screen
DAY = state_db.DAY
GIT_TIMEOUT = 10
_GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")

ROWS_22_KEYS = (
    "row",
    "repo",
    "level",
    "from",
    "depends_on",
    "waits",
    "state",
    "stale",
    "branch",
    "worktree",
    "tip",
    "dirty",
    "past",
    "record",
    "head",
    "gate",
    "ruling",
    "owed",
    "next",
    "cut",
    "asks",
    "statements",
)
# The item's records name, its stored state and its derived stage. `state` holds the stage too,
# as the old verb's key does, and is null, as `stage` is, where a verb derives none.
ROWS_KEYS = ROWS_22_KEYS + ("records_repo", "lifecycle_status", "stage")

# C0/C1 controls, DEL, U+2028/U+2029, zero-width/bidi controls, and UTF-16 surrogates
_CONTROL_BAD = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u061c\u180e\u200b-\u200f\u2028-\u202e"
    r"\u2060-\u2064\u2066-\u206f\ud800-\udfff\ufeff]"
)
_SURROGATE_BAD = re.compile(r"[\ud800-\udfff]")
_ROW_ID_RE = re.compile(r"[0-9]{1,18}")  # ASCII digits alone, within SQLite's INTEGER
_FROM_NICE_RE = re.compile(r"^(\S+)\s+n[0-9]+\b")
_EMPTY_REPRO = frozenset({"", "none", "n/a", "na", "-", "tbd"})
_LEVEL_ORDER = {"S1": 1, "S2": 2, "S3": 3, "S4": 4}
_VALID_LEVELS = ("S1", "S2", "S3", "S4")
_VALID_CLOSE_STATUSES = ("closed", "withdrawn", "dropped", "landed", "pushed")


def _make_term(out=None, err=None, env=None, flags: Optional[Dict[str, Any]] = None,
               json_mode: bool = False) -> term.Term:
    env_map = os.environ if env is None else env
    fl = flags if isinstance(flags, dict) else {}
    return term.Term(
        no_color=bool(fl.get("no_color", False)),
        quiet=bool(json_mode or fl.get("json_mode", False)),
        env=env_map,
        out=sys.stdout if out is None else out,
        err=sys.stderr if err is None else err,
        plain=bool(fl.get("plain", False)),
        force_color=bool(fl.get("force_color", False)),
        ascii_mode=bool(fl.get("ascii_mode", False)),
        accessible=bool(fl.get("accessible", False)),
        accessible_env="AGENTIK_ACCESSIBLE",
    )


def _default_db_path(env: Optional[Dict[str, str]] = None) -> str:
    env_map = os.environ if env is None else env
    if env_map.get("AGENTIK_STATE_DB"):
        return os.path.expanduser(env_map["AGENTIK_STATE_DB"])
    state_home = env_map.get("XDG_STATE_HOME")
    if not state_home:
        home = env_map.get("HOME") or os.path.expanduser("~")
        state_home = os.path.join(home, ".local", "state")
    return os.path.join(state_home, "agentik", "state.db")


def _emit_error(t: term.Term, schema: str, label: str, code: str, message: str,
                *, fix: str = "", json_mode: bool = False, exit_code: int = 2,
                extra: Optional[Dict[str, Any]] = None) -> int:
    if json_mode:
        err_obj: Dict[str, Any] = {"code": code, "message": message, "remedy": fix or None}
        if extra:
            err_obj.update(extra)
        t.json({"schema": schema, "ok": False, "error": err_obj})
        return exit_code
    t.refusal_card(
        label=label,
        state="refused" if exit_code == 2 else ("unknown" if exit_code == 3 else "failed"),
        why=message,
        fix=fix,
        next_command=bool(fix),
        err=True,
    )
    return exit_code


def _unavailable(t: term.Term, schema: str, label: str, exc: state_db.StateError,
                 json_mode: bool) -> int:
    """A read's one answer for a store that is missing or cannot be read: exit 2, `ok` false and
    the error's `state` `unavailable`, never an empty list."""
    return _emit_error(t, schema, label, "store_unavailable",
                       "the store is unavailable: %s" % exc.reason,
                       fix="agentik work import-rows", json_mode=json_mode, exit_code=2,
                       extra={"state": "unavailable"})


def _store_busy(exc: BaseException) -> bool:
    """A lock another connection held past the busy timeout, told from other store errors."""
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    text = str(exc).lower()
    return "locked" in text or "busy" in text


def _store_failure(ctx: Dict[str, Any], exc: BaseException) -> int:
    """One refusal for a store or file error a verb met past its parsing: exit 3 `store_busy`
    for a held lock, else exit 2 (`store_unavailable`, or the verb's code for a file error)."""
    t, json_mode, label, schema = ctx["t"], ctx["json_mode"], ctx["label"], ctx["schema"]
    db_path = ctx.get("db") or "the store"
    if _store_busy(exc):
        return _emit_error(
            t, schema, label, "store_busy",
            "the store %s is busy: another connection held its write lock past %d ms (%s); "
            "nothing written, run it again" % (db_path, state_db.BUSY_TIMEOUT_MS, exc),
            json_mode=json_mode, exit_code=3, extra={"state": "unavailable"},
        )
    if isinstance(exc, sqlite3.Error):
        return _emit_error(
            t, schema, label, "store_unavailable",
            "the store %s is unavailable: it cannot be used: %s" % (db_path, exc),
            json_mode=json_mode, exit_code=2, extra={"state": "unavailable"},
        )
    where = getattr(exc, "filename", None) or db_path
    return _emit_error(
        t, schema, label, ctx.get("os_code", "store_unavailable"),
        "%s: %s" % (where, getattr(exc, "strerror", None) or exc),
        json_mode=json_mode, exit_code=2,
    )


def _guarded(body, argv: Sequence[str], **kwargs: Any) -> int:
    """Run one verb's `body`; an `sqlite3.Error` or `OSError` it raises past its parsing ends
    in one refusal through `_emit_error`, never a traceback, and so does a `StateError`."""
    ctx: Dict[str, Any] = {}
    try:
        return body(argv, ctx, **kwargs)
    except state_db.StateError as exc:      # a product or a repository that does not resolve
        if "t" not in ctx:
            raise
        return _emit_error(ctx["t"], ctx["schema"], ctx["label"], exc.code,
                           "refused: %s; nothing written" % _printed(exc.reason),
                           json_mode=ctx["json_mode"], exit_code=2)
    except (sqlite3.Error, OSError) as exc:
        if "t" not in ctx:
            raise
        return _store_failure(ctx, exc)


def _git_env(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """A copy of `env` without git's location variables: a caller inside a git hook (which
    exports `GIT_DIR`) is answered for the folder it names, never for the hook's repository."""
    base = os.environ if env is None else env
    return {k: v for k, v in base.items() if k not in _GIT_LOCATION_VARS}


def _git_run(repo_dir: str, args: Sequence[str], env: Optional[Dict[str, str]] = None) -> Tuple[int, str, str]:
    cmd = ["git", "--no-optional-locks", "-C", repo_dir] + list(args)
    try:
        proc = subprocess.run(
            cmd,
            env=_git_env(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=GIT_TIMEOUT,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


def _dirty_historical_paths(root: str, env: Optional[Dict[str, str]] = None) -> List[str]:
    """Return any staged, unstaged, or untracked paths of what an import reads: history/,
    HANDOFF.md and NICE_TO_HAVE.md."""
    real_root = repo_config.disk_case(os.path.realpath(root))
    rc, top_out, _ = _git_run(real_root, ["rev-parse", "--show-toplevel"], env=env)
    if rc != 0 or not top_out.strip():
        return []
    top = repo_config.disk_case(os.path.realpath(top_out.strip()))
    rel_prefix = os.path.relpath(real_root, top).replace(os.sep, "/")
    targets = ["history", "HANDOFF.md", "NICE_TO_HAVE.md"]
    if rel_prefix != ".":
        targets = [rel_prefix + "/" + name for name in targets]
    rc2, out, _ = _git_run(
        top,
        ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames", "--"] + targets,
        env=env,
    )
    if rc2 != 0:
        return ["<git status failed>"]
    dirty: List[str] = []
    for entry in out.split("\0"):
        if len(entry) > 3:
            dirty.append(entry[3:])
    return sorted(set(dirty))


# `import_runs` has no column for the records name a run wrote under (schema version 1), so
# `state_db.import_hq`, given the name, keeps it in the run's `counts` JSON under this key, in
# the transaction that writes the run.
RUN_NAME_KEY = "records_repo"


def _run_name(counts: Any) -> Optional[str]:
    """The records name an import run recorded in its `counts`, or None where it holds none:
    a value that is no JSON object, a name that is no text, JSON nested past the parser's
    depth and bytes that are not UTF-8 leave the run unnamed (never a name holding a
    replacement character). The selects fetch `counts` as bytes, so no value of the column
    stops the read."""
    if isinstance(counts, (bytes, bytearray, memoryview)):
        try:
            counts = bytes(counts).decode("utf-8")
        except UnicodeDecodeError:
            return None
    try:
        doc = json.loads(counts) if isinstance(counts, str) else None
    except (ValueError, RecursionError):
        return None
    name = doc.get(RUN_NAME_KEY) if isinstance(doc, dict) else None
    return name if isinstance(name, str) and name else None


def _printed(text: Any) -> Optional[str]:
    """`text` (or bytes) as one printable line: bytes that are not UTF-8 and lone surrogates
    as backslash escapes, a NUL as `\\x00`."""
    if text is None:
        return None
    if isinstance(text, (bytes, bytearray, memoryview)):
        raw = bytes(text)
    else:
        try:
            raw = str(text).encode("utf-8", "surrogateescape")
        except UnicodeEncodeError:
            raw = str(text).encode("utf-8", "backslashreplace")
    return raw.decode("utf-8", "backslashreplace").replace("\0", "\\x00")


def _shown_name(text: str) -> str:
    """A stored name as one line of visible text, each control character a backslash escape."""
    return _CONTROL_BAD.sub(lambda m: m.group().encode("unicode_escape").decode("ascii"),
                            _printed(text))


def _stored_root(raw: Any) -> Optional[str]:
    """A stored `import_runs.source_root`, fetched as bytes (`CAST(source_root AS BLOB)`), as
    text; None where it is not strict UTF-8 or holds a NUL, so such a root never reaches
    `os.path`, `subprocess` or `git` (R12)."""
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = raw.encode("utf-8", "surrogateescape")
    try:
        text = bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if "\0" in text else text


def _not_text(path: str) -> Optional[str]:
    """Why `path` cannot be a stored root (holds a NUL, or is not UTF-8), or None."""
    if "\0" in path:
        return "holds a NUL"
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return "is not UTF-8"
    return None


def _refuse_encoding(t: term.Term, json_mode: bool, real_root: str, why: str) -> int:
    """R12: the given root's real path, or its repository's, is not text; nothing written."""
    return _emit_error(
        t, WORK_IMPORT_SCHEMA, "work import-rows", "invalid_encoding",
        "refused: %s (%s): the store keeps a root as UTF-8 text with no NUL; nothing written"
        % (_printed(why), _printed(real_root)),
        fix="rename the folder %s to a UTF-8 name with no NUL, then import it again"
        % _printed(real_root),
        json_mode=json_mode, exit_code=2,
    )


def _runs_of_one_second(conn: sqlite3.Connection, name: str) -> Optional[Tuple[str, List[str]]]:
    """The first second in which two import runs that recorded no name started where `name`
    holds rows of that second, and their roots as text; read after the rollback."""
    try:
        found = conn.execute(
            "SELECT started_at, CAST(source_root AS BLOB) FROM import_runs "
            "WHERE kind = 'rows' AND records_repo IS NULL AND started_at IN "
            "(SELECT imported_at FROM work_items WHERE records_repo = ? "
            "UNION SELECT parked_at FROM findings WHERE records_repo = ?) "
            "ORDER BY started_at, id", (name, name)).fetchall()
    except sqlite3.Error:
        return None
    by_second: Dict[str, List[str]] = {}
    for second, raw in found:
        by_second.setdefault(second, []).append(_printed(raw or b"") or "")
    for second in sorted(by_second):
        if len(by_second[second]) > 1:
            return second, by_second[second]
    return None


def _refuse_taken(t: term.Term, json_mode: bool, conn: sqlite3.Connection, real_root: str,
                  refused: "state_db.RecordsNameTaken", *, verb: str = "work import-rows",
                  schema: str = WORK_IMPORT_SCHEMA) -> int:
    """Section 5's `records_repo_taken`: a name bound to another repository (plain or by
    flag), or held (`gone`, `shared`, `unknown`; a plain import alone), each in its words.
    `verb` is the import that met it: `work import-rows`, or `state import`."""
    name, bound, held = refused.name, refused.bound_identity, refused.held
    detail = refused.held_detail
    root_q = shlex.quote(real_root)
    extra = {"records_repo": name, "bound_to": _printed(bound),
             "identity": _printed(refused.identity), "held": held,
             "held_detail": _printed(detail)}
    if not held:
        where = _printed(bound)
        if not os.path.isdir(bound):
            where += ", which no longer exists: moved, renamed or deleted"
        message = ("refused: the records name %s is bound to the repository at %s; this root's "
                   "is %s" % (name, where, _printed(refused.identity)))
        if bound == real_root:
            message += ("; the folder became a git repository after its first import, so its "
                        "repository is now read from git")
        return _emit_error(
            t, schema, verb, "records_repo_taken",
            message + "; import this root under another name",
            fix="agentik %s %s --records-repo <another name>" % (verb, root_q),
            json_mode=json_mode, exit_code=2, extra=extra,
        )
    pair = _runs_of_one_second(conn, name)
    if held == "gone":
        why = ("holds rows an import from %s wrote, and that folder no longer exists: a removed "
               "worktree, or a moved or deleted repository; the store cannot tell whether the "
               "rows are this root's" % _printed(detail))
    elif held == "shared":
        why = ("holds rows of two repositories, %s, written before a name was bound to one; "
               "the store cannot tell which is this root's"
               % " and ".join(_printed(line) for line in (detail or "").split("\n")))
    else:
        why = ("holds rows, and no import run tells which repository wrote them: %s"
               % _printed(detail))
    if pair is not None and pair[0] not in (detail or ""):
        why += ("; two import runs that recorded no name started in one second (%s): %s"
                % (pair[0], " and ".join(pair[1])))
    return _emit_error(
        t, schema, verb, "records_repo_taken",
        "refused: the records name %s %s; where the rows are this root's, import it once "
        "with --records-repo=%s, which claims the name, else import it under another name"
        % (name, why, shlex.quote(name)),
        fix="agentik %s %s --records-repo=%s" % (verb, root_q, shlex.quote(name)),
        json_mode=json_mode, exit_code=2, extra=extra,
    )


def _listed(item: Dict[str, Any], live: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """One `work_items` record as `work list` and `work show` print it: the stored cells, and
    beside them what `stage.live` read of an open item's worktree and gate job. `gate` holds
    `against_tip`: `current` (the job checked the tip), `stale` (it checked an older commit) or
    `unknown`, with the `candidates` it may be and no result. A stale or unknown check says
    nothing of the tip, so neither `head` nor `next` is read from it. The stage and what only
    its derivation knows (`state`, `waits`, `stale`, `cut`, `asks`) are null."""
    got = live or {}
    tip, gate = got.get("tip"), got.get("gate")

    raw_owed = item.get("owed")
    owed_boxes: List[Any] = []
    if isinstance(raw_owed, str) and raw_owed:
        with contextlib.suppress(ValueError):
            parsed = json.loads(raw_owed)
            if isinstance(parsed, list):
                owed_boxes = parsed
    elif isinstance(raw_owed, list):
        owed_boxes = raw_owed

    open_owed = [
        str(box.get("text") or "")
        for box in owed_boxes
        if isinstance(box, dict) and not box.get("done")
    ]
    owed_count = len(open_owed)

    status = item["status"]
    next_text = ""
    next_cmd = None
    if status != "open":
        next_text = status
    elif gate and gate["against_tip"] == stage.CURRENT and gate["exit"] not in (None, 0):
        next_text = "fix gate %s exit %s" % (gate["id"], gate["exit"])
    elif open_owed:
        next_text = open_owed[0]

    clean_branch = (item.get("branch") or "").strip("`").strip() or None

    row_obj = {
        "row": item["key"],
        "repo": item["records_repo"],
        "level": item.get("level") or item.get("level_raw") or "",
        "from": item.get("origin") or "",
        "depends_on": stage.stored_names(item.get("depends_on")),
        "waits": None,
        "state": None,
        "stale": None,
        "branch": clean_branch or got.get("branch"),
        "worktree": got.get("worktree"),
        "tip": tip,
        "dirty": got.get("dirty"),
        "past": got.get("past"),
        "record": item.get("source_path"),
        "head": tip,
        "gate": gate,
        "ruling": item.get("ruling"),
        "owed": owed_count,
        "next": {"text": next_text, "command": next_cmd},
        "cut": None,
        "asks": None,
        "statements": stage.stored_statements(item.get("statements")),
        "records_repo": item["records_repo"],
        "lifecycle_status": status,
        "stage": None,
    }
    return row_obj


def _named_scope(conn: sqlite3.Connection, name: str) -> Tuple[str, List[Any]]:
    """The rows `--repo <name>` selects, as a condition and its values: those of that records
    name and of the product it is bound to. A name the registry has no record of is
    `ProductUnresolved`; a held one has no product, and its rows are read by its name alone."""
    version = state_db.schema_version(conn)
    if version < 2:
        return "records_repo = ?", [name]
    got = conn.execute("SELECT %s FROM records_names n LEFT JOIN repositories r "
                       "ON r.id = n.repo_id WHERE n.name = ?"
                       % ("r.product_id" if version >= 3 else "NULL"), (name,)).fetchone()
    if got is None:
        raise state_db.ProductUnresolved("no product of the store has the records name %s"
                                         % _shown_name(name))
    if version < 3:
        return "records_repo = ?", [name]
    return "records_repo = ? AND product_id IS ?", [name, got[0]]


def _with_live(conn: sqlite3.Connection, items: Sequence[Dict[str, Any]],
               env: Dict[str, str]) -> List[Dict[str, Any]]:
    """`items` as `_listed` prints them, joined live by `stage.live`."""
    live = stage.live(conn, items, env=env)
    return [_listed(item, live.get(item["id"])) for item in items]


def _query_work_items(conn: sqlite3.Connection, *, status: Optional[str] = None,
                      all_items: bool = False, records_repo: Optional[str] = None,
                      key: Optional[str] = None) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if key is not None:
        clauses.append("key = ?")
        params.append(key)
    elif status is not None:
        clauses.append("status = ?")
        params.append(status)
    elif not all_items:
        clauses.append("status = 'open'")
    if records_repo is not None:
        clause, values = _named_scope(conn, records_repo)
        clauses.append(clause)
        params.extend(values)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    cur = conn.execute("SELECT * FROM work_items" + where + " ORDER BY id", tuple(params))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _open_store(db_path: str, *, readonly: bool = False, create_parent: bool = False) -> sqlite3.Connection:
    """The store at `db_path`. A read of one that is not there is `Unavailable`, as a read of a
    file that is no store: an empty answer is a healthy store's alone."""
    if readonly and not os.path.lexists(db_path):
        raise state_db.Unavailable("there is no store at %s" % db_path)
    if create_parent and not readonly:
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
    conn = state_db.open(db_path, readonly=readonly)
    if readonly:
        try:
            held = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                                "AND name = 'schema_version'").fetchone()
        except BaseException:
            conn.close()
            raise
        if not held:
            conn.close()
            raise state_db.Unavailable("%s holds no store (no schema_version table)" % db_path)
    return conn


def _open_order_store(db_path: str) -> sqlite3.Connection:
    """The store at `db_path`, to read what schema 3 brought: the build order and the products a
    stage is derived by. One below it has neither, which is no empty answer (W30, W36)."""
    conn = _open_store(db_path, readonly=True)
    try:
        version = state_db.schema_version(conn)
    except BaseException:
        conn.close()
        raise
    if version < 3:
        conn.close()
        raise state_db.SchemaOld("%s is at schema version %d, below 3; the next import moves it"
                                 % (db_path, version))
    return conn


def _has_surrogate(argv: Sequence[str]) -> bool:
    return any(isinstance(a, str) and bool(_SURROGATE_BAD.search(a)) for a in argv)


def _is_admitted_finding_origin(origin: Optional[str]) -> bool:
    if not origin:
        return False
    clean = origin.replace("`", "").strip()
    if "nice_to_have" in clean.casefold():
        return True
    return bool(_FROM_NICE_RE.match(clean))


def s3_milestone_cap(planned: int) -> int:
    """20% S3 milestone cap, with floor 1 when planned > 0 and 0 when planned <= 0."""
    if planned <= 0:
        return 0
    return max(1, planned // 5)


def _parse_local(parser: argparse.ArgumentParser, argv: Sequence[str]):
    cap_out, cap_err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(cap_out), contextlib.redirect_stderr(cap_err):
            ns = parser.parse_args(list(argv))
            return ns, None
    except SystemExit:
        msg = cap_err.getvalue().strip().splitlines()
        return None, (msg[-1] if msg else "invalid usage")


def _in_order(conn: sqlite3.Connection, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """`work list`'s order (section 1): by position, then the parent's position (a child sorts
    after its parent), then level, then key; an item with neither comes last."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(work_items)")}
    places = {} if "position" not in cols else {    # a store read below schema 3 has none
        (repo, num): pos for repo, num, pos in conn.execute(
            "SELECT records_repo, number, position FROM work_items WHERE status = 'open' "
            "AND number IS NOT NULL AND position IS NOT NULL")}

    def place(it: Dict[str, Any]) -> Tuple[Any, ...]:
        own = it.get("position")
        parent = places.get((it["records_repo"], it.get("parent_number")))
        at = own if own is not None else parent
        return (at is None, at or 0, own is None, _LEVEL_ORDER.get(it.get("level") or "", 9),
                it["key"])

    return sorted(items, key=place)


_ORDER_HEAD = ("# %s: open work\n\nThe build order, one row per item, in order; "
               "`agentik work order --markdown` printed it from the store.\n\n%s\n\n"
               "## Build order\n\n| # | item | level | repo | where | state |\n"
               "|---|---|---|---|---|---|\n")


def _md_cell(text: Optional[str]) -> str:
    """A cell as the table takes it: each `|` escaped, one inside backticks too, since the old
    reader and `recordlint` split there (W29)."""
    return (text or "").replace("|", "\\|")


def _order_state(cell: str, names: Sequence[str]) -> Dict[str, Any]:
    """A state cell as `agentik decisions backlog --json --order` reads it: its first word less one
    trailing `:`, the rest, and what a `waiting:` cell waits on (`the owner`, `owner`, `row`,
    `branch`, else null) with its number."""
    split = cell.split(None, 1)
    word = (split[0][:-1] if split[0].endswith(":") else split[0]) if split else None
    on, n = None, None
    if word == "waiting":
        head = cell.split(";", 1)[0].strip()[len("waiting:"):].strip()
        w = [x.rstrip(",.") for x in head.split()]
        if head.startswith("the owner:"):
            on = "the owner"
        elif len(w) >= 2 and w[0] in ("owner", "row") and w[1].isdigit():
            on, n = w[0], int(w[1])
        elif len(w) >= 2 and w[0] in names:
            on = "branch"
    after = "the owner:" if on == "the owner" else ";"
    return {"cell": cell, "word": word, "rest": split[1].strip() if len(split) > 1 else "",
            "on": on, "n": n, "text": cell.split(after, 1)[1].strip() if after in cell else ""}


def _work_order(t: term.Term, json_mode: bool, db_path: str, ns: argparse.Namespace) -> int:
    """`agentik work order [--json|--markdown]`: the open items that hold a place in the build
    order, by position, from the store alone (W12: the markdown carries the header paragraph
    and the marker, and imports again to the same items)."""
    label = "work order"
    try:
        conn = _open_order_store(db_path)
    except state_db.StateError as exc:
        return _unavailable(t, WORK_ORDER_SCHEMA, label, exc, json_mode)
    try:
        items = [it for it in _query_work_items(conn, records_repo=ns.repo)
                 if it.get("position") is not None]
    finally:
        conn.close()
    repos = sorted({it["records_repo"] for it in items})
    if len(repos) > 1:
        return _emit_error(t, WORK_ORDER_SCHEMA, label, "usage",
                           "the store holds the build orders of %s; pass --repo" % ", ".join(
                               _shown_name(r) for r in repos),
                           fix="agentik work order --repo %s" % shlex.quote(repos[0]),
                           json_mode=json_mode, exit_code=2)
    items.sort(key=lambda it: it["position"])
    name = repos[0] if repos else "records"
    head = _ORDER_HEAD % (name, state_db.BUILD_MARKER)
    lines = head.splitlines()
    first = len(lines) + 1
    body = "".join("| %s | %s | %s | %s | %s | %s |\n" % (
        it["number"], _md_cell(it["handoff_item"] or it["title"]),
        _md_cell(it["handoff_level"] or it["level"]), _md_cell(it["handoff_repo"]),
        _md_cell(it["where_ref"]), _md_cell(it["state_note"])) for it in items)
    if ns.markdown and not json_mode:
        t.verbatim((head + body).rstrip("\n"))
        return 0
    names = sorted({it["handoff_repo"] for it in items if it["handoff_repo"]})
    steps = [{"n": it["number"], "line": first + i,
              "title": (it["handoff_item"] or it["title"] or "")[:80],
              "done": (it["state_note"] or "").startswith("done"), "repo": it["handoff_repo"],
              "level": it["level"], "state": _order_state(it["state_note"] or "", names)}
             for i, it in enumerate(items)]
    if json_mode:
        t.json({"schema": WORK_ORDER_SCHEMA, "ok": True, "records_repo": repos[0] if repos
                else None, "order": {"line": lines.index("## Build order") + 1,
                                     "heading": "Build order", "open": len(steps)},
                "steps": steps})
        return 0
    if not steps:
        t.empty_section(label, start_cmd="agentik work import-rows", count_note="0 items")
        return 0
    t.reading(header=label, grade="healthy", rows=[
        ("ok", str(s["n"]), "  ".join((s["level"] or "-", s["repo"] or "-", s["title"],
                                       s["state"]["cell"]))) for s in steps],
        passed=len(steps), all_rows=True)
    return 0


STATUS_FLAGS = ("handbacks", "lines", "check", "closed")


def _status_usage(ns: argparse.Namespace, json_mode: bool) -> str:
    """Why `work status`'s flags do not go together, or ""."""
    alone = [flag for flag in ("handbacks", "lines", "check") if getattr(ns, flag)]
    if ns.status is not None:
        return ("work status derives the open items' stages and takes no --status; --closed adds "
                "the closed ones, and work list --status prints the stored states")
    if len(alone) > 1:
        return "work status takes one of --handbacks, --lines and --check a call"
    if json_mode and (ns.handbacks or ns.lines):
        return "work status: --handbacks and --lines print text; leave out --json"
    if ns.closed and alone:
        return "work status: --closed goes with --json alone, not with --%s" % alone[0]
    if ns.closed and not json_mode:
        return "work status: --closed goes with --json"
    return ""


def _work_status(t: term.Term, json_mode: bool, conn: sqlite3.Connection,
                 ns: argparse.Namespace, env: Dict[str, str], resolver: Any = None) -> int:
    """`agentik work status`: every open item's stage, derived by `stage.read` from its records,
    git and its gate job. Exit 1 where `--check` finds a row whose records contradict git."""
    items = _query_work_items(conn, all_items=True, records_repo=ns.repo)
    try:
        readings = stage.read(conn, items, _newest_import_roots(conn), env=env,
                              check=ns.check, resolver=resolver)
    except stage.Unreadable as exc:
        return _emit_error(t, ROWS_SCHEMA, "work status", "unreadable", str(exc),
                           json_mode=json_mode, exit_code=2)
    if json_mode:
        doc: Dict[str, Any] = {"schema": ROWS_SCHEMA, "ok": True}
        doc.update(stage.document(readings, env=env, check=ns.check, closed=ns.closed or ns.all))
        doc["summary"] = {
            "total": len(doc["rows"]),
            "dirty": sum(1 for r in doc["rows"] if r["dirty"]),
            "with_gate": sum(1 for r in doc["rows"] if r["gate"] is not None),
        }
        t.json(doc)
        return 1 if ns.check and doc["stale"] else 0
    red = False
    if ns.check:
        lines, red = stage.check_lines(readings)
    elif ns.handbacks:
        lines = stage.hand_back_lines(readings)
    elif ns.lines:
        lines = stage.landing_lines(readings, env=env)
    elif not readings:
        t.empty_section("work status", start_cmd="agentik work import-rows",
                        count_note="0 work items")
        return 0
    else:
        lines = stage.text_lines(readings, env=env)
        if ns.all:
            lines.append("closed: %d, each named by work list --all"
                         % sum(len(got.shut) for got in readings))
    for line in lines:
        t.verbatim(line)
    return 1 if red else 0


def _build_work_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentik work", add_help=False)
    p.add_argument("--json", action="store_true", default=False)
    subs = p.add_subparsers(dest="subcommand")

    p_imp = subs.add_parser("import-rows", add_help=False)
    p_imp.add_argument("root", nargs="?", default=None)
    p_imp.add_argument("--db", default=None)
    p_imp.add_argument("--records-repo", default=None)
    p_imp.add_argument("--dry-run", action="store_true", default=False)
    p_imp.add_argument("--replay", action="store_true", default=False)
    p_imp.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    # `--repo-dir` is still taken, so that no caller's line breaks, and finds no target by itself:
    # a repo cell resolves by the product's registry or a records name (`stage.Targets`).
    for sub_name in ("list", "status"):
        p_ls = subs.add_parser(sub_name, add_help=False)
        p_ls.add_argument("--all", action="store_true", default=False)
        p_ls.add_argument("--status", default=None)
        p_ls.add_argument("--repo", default=None)
        p_ls.add_argument("--repo-dir", action="append", dest="repo_dirs", default=None)
        p_ls.add_argument("--db", default=None)
        p_ls.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if sub_name == "status":
            for flag in STATUS_FLAGS:
                p_ls.add_argument("--" + flag, action="store_true", default=False)

    p_show = subs.add_parser("show", add_help=False)
    p_show.add_argument("key")
    p_show.add_argument("--repo", default=None)
    p_show.add_argument("--repo-dir", action="append", dest="repo_dirs", default=None)
    p_show.add_argument("--db", default=None)
    p_show.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_order = subs.add_parser("order", add_help=False)
    p_order.add_argument("--markdown", action="store_true", default=False)
    p_order.add_argument("--repo", default=None)
    p_order.add_argument("--db", default=None)
    p_order.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_close = subs.add_parser("close", add_help=False)
    p_close.add_argument("key")
    p_close.add_argument("--status", default="closed")
    p_close.add_argument("--repo", default=None)
    p_close.add_argument("--db", default=None)
    p_close.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    return p


def _render_work_rows(t: term.Term, header: str, rows: Sequence[Dict[str, Any]]) -> None:
    if not rows:
        t.empty_section(header, start_cmd="agentik work import-rows", count_note="0 work items")
        return
    display_rows = []
    for r in rows:
        parts = [r["level"] or "-", r["repo"], r["lifecycle_status"]]
        if r["dirty"] is not None:
            parts.append("dirty:%d" % r["dirty"])
        if r["gate"]:
            g = r["gate"]
            parts.append("gate:%s(%s)" % (g["id"], g["state"] if g["exit"] is None else "exit %d" % g["exit"]))
        status_tok = "ok"
        if r["gate"] and r["gate"].get("exit") not in (None, 0):
            status_tok = "fail"
        elif r["lifecycle_status"] == "unknown":
            status_tok = "unknown"
        display_rows.append((status_tok, r["row"], "  ".join(parts)))
    t.reading(header=header, grade="healthy", rows=display_rows, passed=len(rows))


def _emit_work_list(t: term.Term, projected: List[Dict[str, Any]], json_mode: bool) -> int:
    if json_mode:
        t.json({"schema": ROWS_SCHEMA, "ok": True, "rows": projected, "skipped": [],
                "trains": [], "asks": []})
        return 0
    _render_work_rows(t, "work list", projected)
    return 0


def run_work(argv: Sequence[str], *, out=None, err=None, env=None,
             now: Optional[float] = None, cwd: Optional[str] = None,
             global_flags: Optional[Dict[str, Any]] = None, resolver: Any = None) -> int:
    """Execute `agentik work (import-rows|list|status|show|close)`; a store or file error
    is one refusal. `resolver` is the records resolver's module, from a caller that carries it
    (`stage.records_home`)."""
    return _guarded(_run_work, argv, out=out, err=err, env=env, now=now, cwd=cwd,
                    global_flags=global_flags, resolver=resolver)


def _refuse_mismatch(t: term.Term, json_mode: bool, exc: source_ids.SourceMismatch) -> int:
    return _emit_error(
        t, WORK_IMPORT_SCHEMA, "work import-rows", exc.code, exc.reason,
        fix="agentik work import-rows --json", json_mode=json_mode, exit_code=2,
        extra=exc.as_json())


def _emit_import(t: term.Term, json_mode: bool, real_root: str, told: Dict[str, Any]) -> int:
    """The answer of an import that passed, of `--dry-run` and of `--replay`."""
    if json_mode:
        t.json(dict({"schema": WORK_IMPORT_SCHEMA, "ok": True, "root": real_root}, **told))
        return 0
    counts, sources = told["counts"], told["sources"]
    rows = [("ok", key, str(counts[key]))
            for key in ("rows_read", "work_items_added", "findings_added")]
    rows.append(("ok" if counts["issues"] == 0 else "warn", "issues", str(counts["issues"])))
    rows.append(("ok", "sources", "%d rows, %d in the build order, %d in the wish list; "
                 "each imported" % (sources["row"], sources["handoff"], sources["nice"])))
    rows += [("warn", w["kind"], "%s: %s" % (w["place"], w["detail"])) for w in told["warnings"]]
    if told["warnings"]:
        rows.append(("warn", "warnings", ", ".join(
            "%s %d" % kv for kv in told["warning_counts"].items())))
    if "steps" in told:
        rows.append(("ok", "replay", "%s; %d records are in no snapshot by its own rule"
                     % (", ".join(told["steps"]), len(told["not_in_a_snapshot"]))))
    if told.get("dry_run") or told.get("replay"):
        rows.append(("ok", "written", "nothing"))
    if told.get("search_index"):
        rows.append(("warn", "search_index", told["search_index"]))
    t.reading(header="work import-rows", grade="healthy", rows=rows, passed=counts["rows_read"],
              all_rows=True)
    return 0


def _run_work(argv: Sequence[str], ctx: Dict[str, Any], *, out=None, err=None, env=None,
              now: Optional[float] = None, cwd: Optional[str] = None,
              global_flags: Optional[Dict[str, Any]] = None, resolver: Any = None) -> int:
    """Execute `agentik work (import-rows|list|status|show|close)`."""
    env_map = os.environ if env is None else env
    now_ts = time.time() if now is None else now
    work_cwd = os.getcwd() if cwd is None else cwd
    if _has_surrogate(argv):
        json_mode = ("--json" in argv) or bool((global_flags or {}).get("json_mode", False))
        t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)
        return _emit_error(
            t, ROWS_SCHEMA, "work", "invalid_encoding",
            "arguments contain invalid UTF-8 bytes",
            json_mode=json_mode, exit_code=2,
        )
    parser = _build_work_parser()
    ns, err_msg = _parse_local(parser, argv)
    json_mode = bool(getattr(ns, "json", False)) or bool((global_flags or {}).get("json_mode", False))
    t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)

    if err_msg or ns is None or not ns.subcommand:
        return _emit_error(
            t, ROWS_SCHEMA, "work", "usage",
            err_msg or "expected subcommand: import-rows, list, status, show, or close",
            fix="agentik work --help", json_mode=json_mode, exit_code=2,
        )

    db_path = ns.db or _default_db_path(env_map)
    ctx.update(t=t, json_mode=json_mode, db=db_path, label="work " + ns.subcommand,
               schema={"import-rows": WORK_IMPORT_SCHEMA, "close": WORK_CLOSE_SCHEMA}.get(
                   ns.subcommand, ROWS_SCHEMA))

    if ns.subcommand == "import-rows":
        if ns.dry_run and ns.replay:
            return _emit_error(
                t, WORK_IMPORT_SCHEMA, "work import-rows", "usage",
                "--dry-run and --replay are two runs, and neither writes: give one",
                json_mode=json_mode, exit_code=2,
            )
        root = ns.root or work_cwd
        if not os.path.isdir(root):
            return _emit_error(
                t, WORK_IMPORT_SCHEMA, "work import-rows", "not_a_directory",
                "%s is not a directory" % root, json_mode=json_mode, exit_code=2,
            )
        # Section 4, before the lock: the root's real path as the disk spells it and its
        # repository (one git call), each refused where it is not text before anything
        # prints the root.
        real_root = os.path.realpath(root)
        bad = _not_text(real_root)
        if bad is None:
            real_root = repo_config.disk_case(real_root)
            bad = _not_text(real_root)
        if bad is not None:
            return _refuse_encoding(t, json_mode, real_root, "the root's real path %s" % bad)
        try:
            identity = state_db.repo_identity(real_root, env=env_map)
        except state_db.InvalidEncoding as exc:
            return _refuse_encoding(t, json_mode, real_root, exc.reason)
        except state_db.RepoUnreadable as exc:
            return _emit_error(
                t, WORK_IMPORT_SCHEMA, "work import-rows", "repo_unreadable",
                "refused: git cannot tell which repository %s belongs to (%s); nothing written"
                % (real_root, _printed(exc.reason)),
                fix="git -C %s rev-parse --git-common-dir" % shlex.quote(real_root),
                json_mode=json_mode, exit_code=2,
            )
        dirty_hist = _dirty_historical_paths(root, env=env_map)
        if dirty_hist:
            shown = ", ".join(dirty_hist[:5])
            if len(dirty_hist) > 5:
                shown += " (+%d more)" % (len(dirty_hist) - 5)
            return _emit_error(
                t, WORK_IMPORT_SCHEMA, "work import-rows", "dirty_history",
                "refused: dirty staged, unstaged, or untracked historical paths: %s" % shown,
                fix="git -C %s status -- history HANDOFF.md NICE_TO_HAVE.md" % shlex.quote(os.path.realpath(root)),
                json_mode=json_mode,
                exit_code=2,
                extra={"paths": dirty_hist},
            )
        if ns.replay:       # in stores of its own: what the machine's knows is not asked
            try:
                told = source_ids.replay(
                    real_root, now_ts, records_repo=ns.records_repo or os.path.basename(real_root),
                    identity=identity, claim=bool(ns.records_repo),
                    snapshot_to_write=snapshot_to_write,
                    in_window=lambda closed_at, done_date: _in_window(
                        closed_at, done_date, now_ts))
            except source_ids.SourceMismatch as exc:
                return _refuse_mismatch(t, json_mode, exc)
            except state_db.StateError as exc:
                return _emit_error(t, WORK_IMPORT_SCHEMA, "work import-rows", exc.code,
                                   exc.reason, json_mode=json_mode, exit_code=2)
            return _emit_import(t, json_mode, real_root, dict(told, replay=True))

        names = [ns.records_repo] if ns.records_repo else []

        def run(path: str, write: bool) -> Tuple[Optional[int], Dict[str, Any]]:
            """One import into the store at `path`: the exit code of a refusal it has printed,
            or None and the answer. The first run settles the records name for both."""
            try:
                conn = _open_store(path, readonly=False, create_parent=write)
            except state_db.StateError as exc:
                return _emit_error(
                    t, WORK_IMPORT_SCHEMA, "work import-rows", "store_unavailable", exc.reason,
                    json_mode=json_mode, exit_code=2,
                ), {}
            check = source_ids.Check(real_root)
            try:
                if not names:
                    names.append(state_db.default_name(conn, real_root, identity))
                # Under the lock the binding alone decides (`state_db._bind_name`): the name's
                # record, read by its key, against the identity read above; a refusal rolls back.
                try:
                    counts = state_db.import_hq(conn, real_root, now_ts, records_repo=names[0],
                                                identity=identity, claim=bool(ns.records_repo),
                                                check=check)
                except state_db.RecordsNameTaken as refused:
                    return _refuse_taken(t, json_mode, conn, real_root, refused), {}
                except source_ids.SourceMismatch as exc:
                    return _refuse_mismatch(t, json_mode, exc), {}
                except state_db.StateError as exc:
                    return _emit_error(t, WORK_IMPORT_SCHEMA, "work import-rows", exc.code,
                                       exc.reason, json_mode=json_mode, exit_code=2), {}
                told = dict(check.as_json(), counts=counts)
                # The rows are written from here on: a lock met at the index is no refusal.
                try:
                    if write:
                        search_cli.index_store(conn, records_repo=names[0])
                except sqlite3.OperationalError as exc:
                    if not _store_busy(exc):
                        raise
                    told["search_index"] = (
                        "not refreshed: the store was busy past %d ms (%s); the rows "
                        "are written, and the next import refreshes the index"
                        % (state_db.BUSY_TIMEOUT_MS, exc))
            finally:
                conn.close()
            return None, told

        # First into a copy of the store that is thrown away: what refuses the import is met
        # there, so a refused one makes no store and moves none to a newer schema.
        try:
            with source_ids.throwaway_copy(db_path) as copy:
                rc, told = run(copy, False)
        except state_db.StateError as exc:
            return _emit_error(
                t, WORK_IMPORT_SCHEMA, "work import-rows", "store_unavailable", exc.reason,
                json_mode=json_mode, exit_code=2,
            )
        if rc is None and ns.dry_run:
            told["dry_run"] = True
        elif rc is None:
            rc, told = run(db_path, True)
        return _emit_import(t, json_mode, real_root, told) if rc is None else rc

    if ns.subcommand in ("list", "status", "show"):
        why = _status_usage(ns, json_mode) if ns.subcommand == "status" else ""
        if why:
            return _emit_error(t, ROWS_SCHEMA, "work status", "usage", why,
                               json_mode=json_mode, exit_code=2)
        try:
            conn = (_open_order_store(db_path) if ns.subcommand == "status" else
                    _open_store(db_path, readonly=True))
        except state_db.StateError as exc:
            return _unavailable(t, ROWS_SCHEMA, "work " + ns.subcommand, exc, json_mode)
        try:
            if ns.subcommand == "status":
                return _work_status(t, json_mode, conn, ns, env_map, resolver)

            if ns.subcommand == "show":
                items = _query_work_items(conn, key=ns.key, records_repo=ns.repo)
                if not items:
                    return _emit_error(
                        t, ROWS_SCHEMA, "work show", "not_found",
                        "work item %r not found" % ns.key,
                        fix="agentik work list --all", json_mode=json_mode, exit_code=2,
                    )
                if len(items) > 1 and not ns.repo:
                    repos_found = ", ".join(sorted(i["records_repo"] for i in items))
                    return _emit_error(
                        t, ROWS_SCHEMA, "work show", "ambiguous_key",
                        "work item %r exists in multiple repos (%s); pass --repo" % (ns.key, repos_found),
                        fix="agentik work show %s --repo <repo>" % ns.key,
                        json_mode=json_mode, exit_code=2,
                    )
                row_22 = _with_live(conn, items[:1], env_map)[0]
                if json_mode:
                    t.json({
                        "schema": ROWS_SCHEMA,
                        "ok": True,
                        "row": row_22,
                        "rows": [row_22],
                        "skipped": [],
                        "trains": [],
                        "asks": [],
                    })
                    return 0
                _render_work_rows(t, "work show: %s" % ns.key, [row_22])
                return 0

            items = _query_work_items(
                conn,
                status=ns.status,
                all_items=bool(ns.all),
                records_repo=ns.repo,
            )
            return _emit_work_list(t, _with_live(conn, _in_order(conn, items), env_map),
                                   json_mode)
        finally:
            conn.close()

    if ns.subcommand == "order":
        return _work_order(t, json_mode, db_path, ns)

    if ns.subcommand == "close":
        if ns.status not in _VALID_CLOSE_STATUSES:
            return _emit_error(
                t, WORK_CLOSE_SCHEMA, "work close", "invalid_status",
                "status %r must be one of: %s" % (ns.status, ", ".join(_VALID_CLOSE_STATUSES)),
                json_mode=json_mode, exit_code=2,
            )
        try:
            conn = _open_store(db_path, readonly=False)
        except state_db.StateError as exc:
            return _emit_error(
                t, WORK_CLOSE_SCHEMA, "work close", "store_unavailable", exc.reason,
                json_mode=json_mode, exit_code=2,
            )
        try:
            items = _query_work_items(conn, key=ns.key, records_repo=ns.repo)
            if not items:
                return _emit_error(
                    t, WORK_CLOSE_SCHEMA, "work close", "not_found",
                    "work item %r not found" % ns.key,
                    fix="agentik work list --all", json_mode=json_mode, exit_code=2,
                )
            if len(items) > 1 and not ns.repo:
                repos_found = ", ".join(sorted(i["records_repo"] for i in items))
                return _emit_error(
                    t, WORK_CLOSE_SCHEMA, "work close", "ambiguous_key",
                    "work item %r exists in multiple repos (%s); pass --repo" % (ns.key, repos_found),
                    fix="agentik work close %s --repo <repo>" % ns.key,
                    json_mode=json_mode, exit_code=2,
                )
            target = items[0]
            closed_at = state_db.iso(now_ts)
            # The status is read and written in one write transaction: only an open row closes.
            conn.execute("BEGIN IMMEDIATE")
            try:
                stored = conn.execute(
                    "SELECT status, closed_at, done_date FROM work_items WHERE id = ?",
                    (target["id"],),
                ).fetchone()
                if stored is not None and stored[0] == "open":
                    conn.execute(
                        "UPDATE work_items SET status = ?, closed_at = ?, done_date = ? "
                        "WHERE id = ? AND status = 'open'",
                        (ns.status, closed_at, stored[2] or closed_at[:10], target["id"]),
                    )
                    conn.execute("COMMIT")
                else:
                    conn.execute("ROLLBACK")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            if stored is None:
                return _emit_error(
                    t, WORK_CLOSE_SCHEMA, "work close", "not_found",
                    "work item %r not found" % ns.key,
                    fix="agentik work list --all", json_mode=json_mode, exit_code=2,
                )
            unchanged = stored[0] != "open"
            if unchanged and stored[0] != ns.status:
                return _emit_error(
                    t, WORK_CLOSE_SCHEMA, "work close", "already_closed",
                    "work item %r is already %s (closed_at %s); nothing written"
                    % (target["key"], stored[0], stored[1] or stored[2] or "unknown"),
                    json_mode=json_mode, exit_code=2,
                    extra={"status": stored[0], "closed_at": stored[1]},
                )
            shown_at = stored[1] if unchanged else closed_at
            if json_mode:
                t.json({
                    "schema": WORK_CLOSE_SCHEMA,
                    "ok": True,
                    "key": target["key"],
                    "records_repo": target["records_repo"],
                    "status": ns.status,
                    "closed_at": shown_at,
                    "unchanged": unchanged,
                })
                return 0
            t.reading(
                header="work close: %s %s%s" % (
                    target["key"], ns.status, ", unchanged" if unchanged else ""),
                grade="healthy",
                rows=[("ok", target["key"], "%s at %s%s" % (
                    ns.status, shown_at, " (unchanged)" if unchanged else ""))],
                passed=1,
            )
            return 0
        finally:
            conn.close()

    return _emit_error(
        t, ROWS_SCHEMA, "work", "usage", "unknown subcommand %r" % ns.subcommand,
        fix="agentik work --help", json_mode=json_mode, exit_code=2,
    )


def _build_findings_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentik findings", add_help=False)
    p.add_argument("--json", action="store_true", default=False)
    subs = p.add_subparsers(dest="subcommand")

    p_list = subs.add_parser("list", add_help=False)
    p_list.add_argument("--repo", default=None)
    p_list.add_argument("--level", default=None)
    p_list.add_argument("--status", default=None)
    p_list.add_argument("--all", action="store_true", default=False)
    p_list.add_argument("--db", default=None)
    p_list.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_level = subs.add_parser("level", add_help=False)
    p_level.add_argument("finding_id")
    p_level.add_argument("level")
    p_level.add_argument("--reason", required=True)
    p_level.add_argument("--reproducer", default=None)
    p_level.add_argument("--planned", type=int, default=None)
    p_level.add_argument("--repo", default=None)
    p_level.add_argument("--db", default=None)
    p_level.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    return p


def _newest_import_roots(conn: sqlite3.Connection) -> Dict[str, str]:
    """Each records name's newest import root: the `source_root` of the newest import run that
    wrote under that name, read from the run's `records_repo` column at version 2 (`rows` runs
    alone) and from its `counts` on a version 1 store opened read-only (R14). A run that
    recorded no name tells no root, so its name's findings get null ranks rather than another
    repository's placement; a newest root that is not text gives its name no root (R12)."""
    if state_db.schema_version(conn) >= 2:
        found = [(raw, _stored_root(name)) for raw, name in conn.execute(
            "SELECT CAST(source_root AS BLOB), CAST(records_repo AS BLOB) FROM import_runs "
            "WHERE kind = 'rows' AND records_repo IS NOT NULL AND source_root IS NOT NULL "
            "ORDER BY id DESC").fetchall()]
    else:
        found = [(raw, _run_name(counts)) for raw, counts in conn.execute(
            "SELECT CAST(source_root AS BLOB), CAST(counts AS BLOB) FROM import_runs "
            "WHERE source_root IS NOT NULL ORDER BY id DESC").fetchall()]
    roots: Dict[str, Optional[str]] = {}
    for raw, name in found:
        if not name or name in roots:
            continue
        root = _stored_root(raw)
        if root == "":
            continue
        roots[name] = root
    return {name: root for name, root in roots.items() if root}


def _backlog_item(row: Dict[str, Any], placed: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One finding in the backlog schema: `rank`, `title`, `placed_as`, `after_step` and `span`
    are the backlog's where it holds the finding (`placed`), else no rank and the store's text;
    `level`, `level_from` and `line` are the store's."""
    lvl = row.get("level")
    got = placed or {}
    return {
        "id": row["ext_id"],
        "rank": got.get("rank"),
        "line": int(row["source_line"]) if row.get("source_line") is not None else 0,
        "title": got["title"] if "title" in got else row["finding"],
        "level": lvl,
        "placed_as": got["placed_as"] if "placed_as" in got else (lvl or "S4"),
        "level_from": "cell" if lvl else None,
        "after_step": got.get("after_step"),
        "span": got.get("span"),
        "area": row.get("area"),
        "section": row.get("section"),
        "evidence": row.get("evidence"),
        "origin": row.get("origin"),
        "status": row["status"],
        "parked_at": row["parked_at"],
        "expires_at": row.get("expires_at"),
    }


def run_findings(argv: Sequence[str], *, out=None, err=None, env=None,
                 now: Optional[float] = None, cwd: Optional[str] = None,
                 global_flags: Optional[Dict[str, Any]] = None) -> int:
    """Execute `agentik findings (list|level)`; a store or file error is one refusal."""
    return _guarded(_run_findings, argv, out=out, err=err, env=env, now=now, cwd=cwd,
                    global_flags=global_flags)


def _run_findings(argv: Sequence[str], ctx: Dict[str, Any], *, out=None, err=None, env=None,
                  now: Optional[float] = None, cwd: Optional[str] = None,
                  global_flags: Optional[Dict[str, Any]] = None) -> int:
    """Execute `agentik findings (list|level)`."""
    del cwd
    env_map = os.environ if env is None else env
    now_ts = time.time() if now is None else now
    if _has_surrogate(argv):
        json_mode = ("--json" in argv) or bool((global_flags or {}).get("json_mode", False))
        t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)
        return _emit_error(
            t, BACKLOG_SCHEMA, "findings", "invalid_encoding",
            "arguments contain invalid UTF-8 bytes",
            json_mode=json_mode, exit_code=2,
        )
    parser = _build_findings_parser()
    ns, err_msg = _parse_local(parser, argv)
    json_mode = bool(getattr(ns, "json", False)) or bool((global_flags or {}).get("json_mode", False))
    t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)

    if err_msg or ns is None or not ns.subcommand:
        return _emit_error(
            t, BACKLOG_SCHEMA, "findings", "usage",
            err_msg or "expected subcommand: list or level",
            fix="agentik findings --help", json_mode=json_mode, exit_code=2,
        )

    db_path = ns.db or _default_db_path(env_map)
    ctx.update(t=t, json_mode=json_mode, db=db_path, label="findings " + ns.subcommand,
               schema=FINDINGS_LEVEL_SCHEMA if ns.subcommand == "level" else BACKLOG_SCHEMA)

    if ns.subcommand == "list":
        if ns.level is not None and ns.level not in _VALID_LEVELS:
            return _emit_error(
                t, BACKLOG_SCHEMA, "findings list", "invalid_level",
                "--level must be one of S1, S2, S3, S4",
                json_mode=json_mode, exit_code=2,
            )
        try:
            conn = _open_store(db_path, readonly=True)
        except state_db.StateError as exc:
            return _unavailable(t, BACKLOG_SCHEMA, "findings list", exc, json_mode)
        try:
            clauses: List[str] = []
            params: List[Any] = []
            if ns.repo:
                clause, values = _named_scope(conn, ns.repo)
                clauses.append(clause)
                params.extend(values)
            if ns.level:
                clauses.append("level = ?")
                params.append(ns.level)
            if ns.status:
                clauses.append("status = ?")
                params.append(ns.status)
            elif not ns.all:
                clauses.append("status IN ('parked', 'open')")
            where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
            cur = conn.execute("SELECT * FROM findings" + where + " ORDER BY id", tuple(params))
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            rows.sort(key=lambda r: (_LEVEL_ORDER.get(r.get("level") or "", 5), r["id"]))

            by_repo: Dict[str, List[Dict[str, Any]]] = {}
            for r in rows:
                by_repo.setdefault(r["records_repo"], []).append(r)

            closed_lines: Dict[str, List[int]] = {}
            for crepo, cline in conn.execute(
                "SELECT records_repo, coalesce(source_line, id) FROM findings "
                "WHERE status IN ('closed', 'expired', 'promoted') ORDER BY id"
            ).fetchall():
                closed_lines.setdefault(crepo, []).append(int(cline))

            roots = _newest_import_roots(conn) if json_mode else {}
            repos_out: List[Dict[str, Any]] = []
            for repo_name in sorted(by_repo):
                view: Optional[Dict[str, Any]] = None
                root = roots.get(repo_name)
                if root and os.path.isdir(root):
                    view, why = stage.backlog(root)
                    if view is None:
                        (err if err is not None else sys.stderr).write(
                            "findings list: %s: no placement, ranks are null: %s\n"
                            % (repo_name, why))
                placed = {i["id"]: i for i in (view or {}).get("items", []) if "id" in i}
                items = [_backlog_item(row, placed.get(row["ext_id"])) for row in by_repo[repo_name]]
                # the backlog's order first; the findings it does not hold follow by level and id
                items.sort(key=lambda i: (i["rank"] is None, i["rank"] or 0))
                repos_out.append({
                    "repo": repo_name,
                    "nice": "NICE_TO_HAVE.md",
                    "handoff": view.get("handoff") if view else None,
                    "order": view.get("order") if view else None,
                    "steps": list(view["steps"]) if view else [],
                    "items": items,
                    "closed": list(closed_lines.get(repo_name, ())),
                })

            if json_mode:
                t.json({
                    "schema": BACKLOG_SCHEMA,
                    "ok": True,
                    "repos": repos_out,
                    "skipped": [],
                })
                return 0

            if not rows:
                t.empty_section("findings", start_cmd="agentik work import-rows", count_note="0 findings")
                return 0

            disp = [
                ("ok", "%s (%s)" % (r["ext_id"], r.get("level") or "S4?"), "%s  %s" % (r["records_repo"], r["finding"]))
                for r in rows
            ]
            t.reading(header="findings", grade="healthy", rows=disp, passed=len(rows))
            return 0
        finally:
            conn.close()

    if ns.subcommand == "level":
        fid = ns.finding_id
        new_level = ns.level
        reason = ns.reason
        reproducer = ns.reproducer

        if new_level not in _VALID_LEVELS:
            return _emit_error(
                t, FINDINGS_LEVEL_SCHEMA, "findings level", "invalid_level",
                "level %r must be one of S1, S2, S3, S4" % new_level,
                json_mode=json_mode, exit_code=2,
            )
        if not reason or not reason.strip():
            return _emit_error(
                t, FINDINGS_LEVEL_SCHEMA, "findings level", "missing_reason",
                "--reason must be non-empty text",
                json_mode=json_mode, exit_code=2,
            )
        for field_name, val in (("id", fid), ("reason", reason), ("reproducer", reproducer)):
            if val is not None and _CONTROL_BAD.search(val):
                return _emit_error(
                    t, FINDINGS_LEVEL_SCHEMA, "findings level", "control_character",
                    "%s contains a forbidden control or formatting character" % field_name,
                    json_mode=json_mode, exit_code=2,
                )
        if new_level in ("S1", "S2"):
            clean_repro = (reproducer or "").strip()
            if clean_repro.casefold() in _EMPTY_REPRO:
                return _emit_error(
                    t, FINDINGS_LEVEL_SCHEMA, "findings level", "reproducer_required",
                    "%s severity requires non-empty --reproducer text" % new_level,
                    fix="agentik findings level %s %s --reason %s --reproducer '<steps>'" % (
                        shlex.quote(fid), new_level, shlex.quote(reason.strip())
                    ),
                    json_mode=json_mode,
                    exit_code=2,
                )
        if ns.planned is not None and ns.planned < 0:
            return _emit_error(
                t, FINDINGS_LEVEL_SCHEMA, "findings level", "invalid_planned",
                "--planned must be non-negative",
                json_mode=json_mode, exit_code=2,
            )

        try:
            conn = _open_store(db_path, readonly=False)
        except state_db.StateError as exc:
            return _emit_error(
                t, FINDINGS_LEVEL_SCHEMA, "findings level", "store_unavailable", exc.reason,
                json_mode=json_mode, exit_code=2,
            )
        try:
            # The lookup, the S3 count, the cap and the write run in one write transaction, so
            # that a second admitter waits for the first and counts what it wrote.
            conn.execute("BEGIN IMMEDIATE")
            params: List[Any] = [fid]
            repo_clause, repo_params = "", []
            if ns.repo:
                clause, repo_params = _named_scope(conn, ns.repo)
                repo_clause = " AND " + clause
                params.extend(repo_params)
            cur = conn.execute(
                "SELECT * FROM findings WHERE ext_id = ?" + repo_clause + " ORDER BY id",
                tuple(params),
            )
            cols = [d[0] for d in cur.description]
            matches = [dict(zip(cols, r)) for r in cur.fetchall()]
            if not matches and _ROW_ID_RE.fullmatch(fid):
                cur2 = conn.execute(
                    "SELECT * FROM findings WHERE id = ?" + repo_clause,
                    tuple([int(fid)] + repo_params),
                )
                matches = [dict(zip(cols, r)) for r in cur2.fetchall()]
            if not matches:
                return _emit_error(
                    t, FINDINGS_LEVEL_SCHEMA, "findings level", "not_found",
                    "finding %r not found" % fid,
                    fix="agentik findings list --all", json_mode=json_mode, exit_code=2,
                )
            if len(matches) > 1 and not ns.repo:
                repos_found = ", ".join(sorted(m["records_repo"] for m in matches))
                return _emit_error(
                    t, FINDINGS_LEVEL_SCHEMA, "findings level", "ambiguous_finding",
                    "finding %r exists in multiple repos (%s); pass --repo" % (fid, repos_found),
                    fix="agentik findings level %s %s --repo <repo> --reason ..." % (fid, new_level),
                    json_mode=json_mode, exit_code=2,
                )

            target = matches[0]
            repo_name = target["records_repo"]
            prev_level = target.get("level")

            if new_level == "S3":
                if ns.planned is not None:
                    planned = ns.planned
                else:
                    open_wis = conn.execute(
                        "SELECT w.id, w.origin FROM work_items AS w "
                        "WHERE w.records_repo = ? AND w.status = 'open' "
                        "AND NOT EXISTS ("
                        "  SELECT 1 FROM findings AS f WHERE f.work_item_id = w.id"
                        ")",
                        (repo_name,),
                    ).fetchall()
                    planned = sum(
                        1 for _wid, orig in open_wis
                        if not _is_admitted_finding_origin(orig)
                    )
                cap = s3_milestone_cap(planned)
                current_s3 = int(conn.execute(
                    "SELECT count(*) FROM findings WHERE records_repo = ? AND level = 'S3' "
                    "AND status IN ('parked', 'open', 'promoted') AND id != ?",
                    (repo_name, target["id"]),
                ).fetchone()[0])
                if current_s3 >= cap:
                    return _emit_error(
                        t, FINDINGS_LEVEL_SCHEMA, "findings level", "s3_cap_exceeded",
                        "S3 milestone cap exceeded (%d/%d active S3 findings for %d planned items)"
                        % (current_s3, cap, planned),
                        fix="agentik findings list --level S3 --repo %s" % repo_name,
                        json_mode=json_mode,
                        exit_code=2,
                        extra={"current_s3": current_s3, "cap": cap, "planned": planned},
                    )

            new_expires = (
                target.get("expires_at") or state_db.iso(now_ts + state_db.S4_DAYS * DAY)
                if new_level == "S4"
                else None
            )
            new_evidence = reproducer.strip() if (reproducer and reproducer.strip()) else target.get("evidence")
            conn.execute(
                "UPDATE findings SET level = ?, evidence = ?, expires_at = ? WHERE id = ?",
                (new_level, new_evidence, new_expires, target["id"]),
            )
            conn.execute("COMMIT")

            search_cli.index_store(conn, records_repo=repo_name)

            if json_mode:
                t.json({
                    "schema": FINDINGS_LEVEL_SCHEMA,
                    "ok": True,
                    "id": target["ext_id"],
                    "records_repo": repo_name,
                    "previous_level": prev_level,
                    "level": new_level,
                    "reason": reason.strip(),
                    "reproducer": new_evidence,
                    "expires_at": new_expires,
                })
                return 0
            t.reading(
                header="findings level",
                grade="healthy",
                rows=[("ok", target["ext_id"], "%s -> %s (%s)" % (prev_level or "none", new_level, reason.strip()))],
                passed=1,
            )
            return 0
        finally:
            try:
                if conn.in_transaction:  # a refusal inside the transaction writes nothing
                    conn.execute("ROLLBACK")
            finally:
                conn.close()

    return _emit_error(
        t, BACKLOG_SCHEMA, "findings", "usage", "unknown subcommand %r" % ns.subcommand,
        fix="agentik findings --help", json_mode=json_mode, exit_code=2,
    )


def _build_state_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentik state", add_help=False)
    p.add_argument("--json", action="store_true", default=False)
    subs = p.add_subparsers(dest="subcommand")

    p_exp = subs.add_parser("export", add_help=False)
    p_exp.add_argument("product_repo", nargs="?", default=None)
    p_exp.add_argument("--db", default=None)
    p_exp.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_imp = subs.add_parser("import", add_help=False)
    p_imp.add_argument("product_repo", nargs="?", default=None)
    p_imp.add_argument("--records-repo", default=None)
    p_imp.add_argument("--db", default=None)
    p_imp.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_bak = subs.add_parser("backup", add_help=False)
    p_bak.add_argument("dest")
    p_bak.add_argument("--db", default=None)
    p_bak.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    return p


def _state_backup(ns: argparse.Namespace, ctx: Dict[str, Any], env_map: Dict[str, str],
                  work_cwd: str) -> int:
    """`agentik state backup <file>`: every product's records, the whole store as it stands, in
    one new file outside git (`state_db.backup`). The store is read, never moved to a newer
    schema."""
    t, json_mode = ctx["t"], ctx["json_mode"]
    db_path = ns.db or _default_db_path(env_map)
    ctx.update(db=db_path, label="state backup", schema=STATE_BACKUP_SCHEMA,
               os_code="backup_target_invalid")
    try:
        conn = _open_store(db_path, readonly=True)
    except state_db.StateError as exc:
        return _emit_error(t, STATE_BACKUP_SCHEMA, "state backup", "store_unavailable",
                           exc.reason, json_mode=json_mode, exit_code=2)
    dest = os.path.join(os.path.abspath(work_cwd), os.path.expanduser(ns.dest))
    try:
        size = state_db.backup(conn, dest)
        version = state_db.schema_version(conn)
    finally:
        conn.close()
    if json_mode:
        t.json({"schema": STATE_BACKUP_SCHEMA, "ok": True, "path": _printed(dest),
                "bytes": size, "schema_version": version})
        return 0
    t.reading(header="state backup", grade="healthy", rows=[
        ("ok", "path", _printed(dest)), ("ok", "bytes", str(size)),
        ("ok", "schema_version", str(version))], passed=1)
    return 0


class _SnapshotAbsent(state_db.StateError):
    """The product repository holds no snapshot file."""

    code = "snapshot_absent"


def _snapshot_bytes(real_prod: str) -> bytes:
    """The bytes of `<real_prod>/state/snapshot-open.json`, read once through one descriptor:
    a regular file in a folder, neither of them a link (`state export`'s rule), and at most
    one byte past `state_db.MAX_SNAPSHOT_BYTES`. The open never waits on a pipe."""
    folder, name = os.path.split(os.path.join(real_prod, state_db.SNAPSHOT_FILE))
    at, dir_fd, fd = folder, None, None
    try:
        if stat.S_ISLNK(os.lstat(at).st_mode):
            raise state_db.SnapshotInvalid("%s: a symbolic link" % _printed(at))
        dir_fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        at = os.path.join(folder, name)
        if stat.S_ISLNK(os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_mode):
            raise state_db.SnapshotInvalid("%s: a symbolic link" % _printed(at))
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=dir_fd)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise state_db.SnapshotInvalid("%s: not a regular file" % _printed(at))
        with os.fdopen(fd, "rb") as fh:
            fd = None       # the file object closes it
            return fh.read(state_db.MAX_SNAPSHOT_BYTES + 1)
    except FileNotFoundError:
        raise _SnapshotAbsent("no snapshot to restore: %s is absent" % _printed(at)) from None
    except OSError as exc:
        raise state_db.SnapshotInvalid(
            "%s: cannot be read: %s" % (_printed(at), exc.strerror or exc)) from None
    finally:
        for open_fd in (fd, dir_fd):
            if open_fd is not None:
                os.close(open_fd)


def _state_import(ns: argparse.Namespace, ctx: Dict[str, Any], env_map: Dict[str, str],
                  now_ts: float, work_cwd: str) -> int:
    """`agentik state import`: the file checked whole, then the store opened, then one
    transaction (`state_db.import_snapshot`), then the search index of the names written."""
    t, json_mode = ctx["t"], ctx["json_mode"]
    schema, label = STATE_IMPORT_SCHEMA, "state import"
    db_path = ns.db or _default_db_path(env_map)
    ctx.update(db=db_path, label=label, schema=schema)

    def refuse(code: str, message: str, fix: str = "") -> int:
        return _emit_error(t, schema, label, code, message, fix=fix, json_mode=json_mode,
                           exit_code=2)

    product_repo = ns.product_repo or work_cwd
    if not os.path.isdir(product_repo):
        return refuse("not_a_directory", "%s is not a directory" % product_repo)
    real_prod = repo_config.disk_case(os.path.realpath(product_repo))
    bad = _not_text(real_prod)
    if bad is not None:
        return refuse("invalid_encoding", "refused: the product repository's real path %s (%s); "
                                          "nothing written" % (bad, _printed(real_prod)))
    snap_path = os.path.join(real_prod, state_db.SNAPSHOT_FILE)
    try:
        data = _snapshot_bytes(real_prod)
        snapshot = state_db._read_snapshot(data)
    except _SnapshotAbsent as exc:
        return refuse(exc.code, exc.reason, "agentik state export %s" % shlex.quote(real_prod))
    except state_db.SnapshotInvalid as exc:
        return refuse(exc.code, "refused: %s is no snapshot to restore: %s; nothing written"
                      % (_printed(snap_path), exc.reason))
    # A file that names its product is restored under it, whatever this folder is called.
    product = snapshot.get("product_id")
    own_name = ns.records_repo or product or os.path.basename(real_prod)
    identity = None
    if product is not None or any(row["records_repo"] == own_name for rows in snapshot.values()
           if isinstance(rows, list) for row in rows):
        try:        # before the lock: one git call
            identity = state_db.repo_identity(real_prod, env=env_map)
        except state_db.InvalidEncoding as exc:
            return refuse(exc.code, "refused: %s; nothing written" % _printed(exc.reason))
        except state_db.RepoUnreadable as exc:
            return refuse(
                exc.code,
                "refused: git cannot tell which repository %s belongs to (%s); nothing written"
                % (_printed(real_prod), _printed(exc.reason)),
                "git -C %s rev-parse --git-common-dir" % shlex.quote(real_prod))
    try:
        conn = _open_store(db_path, readonly=False, create_parent=True)
    except state_db.StateError as exc:
        return refuse("store_unavailable", exc.reason)
    try:
        try:
            done = state_db.import_snapshot(
                conn, snapshot, now_ts, records_repo=own_name, identity=identity,
                claim=bool(ns.records_repo),
                in_window=lambda closed_at, done_date: _in_window(closed_at, done_date, now_ts))
        except state_db.RecordsNameTaken as refused:
            return _refuse_taken(t, json_mode, conn, real_prod, refused, verb=label,
                                 schema=schema)
        except state_db.ProductMismatch as exc:
            return refuse(exc.code, "refused: %s; nothing written" % _shown_name(exc.reason))
        # The rows are written from here on: a lock met at the index is no refusal.
        index_skipped = ""
        try:
            for name in done["names_written"]:
                search_cli.index_store(conn, records_repo=name)
        except sqlite3.OperationalError as exc:
            if not _store_busy(exc):
                raise
            index_skipped = ("not refreshed: the store was busy past %d ms (%s); the rows are "
                             "written, and `agentik search --reindex` refreshes the index"
                             % (state_db.BUSY_TIMEOUT_MS, exc))
    finally:
        conn.close()

    counts, names_held = done["counts"], done["names_held"]
    digest = hashlib.sha256(data).hexdigest()
    tombstones = "closed_tombstones" in snapshot
    # A row that differs is one the store held, and the store's text is always the one kept.
    differ = [{"kind": kind, "records_repo": _shown_name(repo), "key": _shown_name(key),
               "kept": "store"} for kind, repo, key in done["differ"]]
    if json_mode:
        doc = {"schema": schema, "ok": True, "path": _printed(snap_path), "sha256": digest,
               "product_id": product, "counts": counts, "names_held": names_held,
               "tombstones": tombstones,
               "differ": differ}
        if index_skipped:
            doc["search_index"] = index_skipped
        t.json(doc)
        return 0
    rows = [("ok", "path", _printed(snap_path)), ("ok", "sha256", digest)]
    rows += [("warn" if key.endswith("_differ") and n else "ok", key, str(n))
             for key, n in counts.items()]
    rows += [("warn", "differs", "%s %s of %s: the store's kept"
              % (d["kind"].replace("_", " "), d["key"], d["records_repo"]))
             for d in differ[:DIFFER_SHOWN]]
    if len(differ) > DIFFER_SHOWN:
        rows.append(("warn", "differs", "%d more, %d in all; `--json` names each"
                     % (len(differ) - DIFFER_SHOWN, len(differ))))
    rows.append(("warn" if names_held else "ok", "names_held", ", ".join(names_held) or "none"))
    rows.append(("ok", "tombstones", str(len(snapshot["closed_tombstones"]))) if tombstones else
                ("warn", "tombstones", "none in this file: it tells no closure"))
    if index_skipped:
        rows.append(("warn", "search_index", index_skipped))
    t.reading(header=label, grade="healthy", rows=rows, passed=1, all_rows=True)
    return 0


STANDING_REPLACED = "replaced unread, so no closure is carried from it: "


def _in_window(closed_at: Optional[str], done_date: Optional[str], now_ts: float) -> bool:
    """Whether a closure is stamped, and in the last `TOMBSTONE_DAYS` days."""
    cutoff_iso = state_db.iso(now_ts - TOMBSTONE_DAYS * DAY)
    stamp = closed_at or done_date
    return bool(stamp) and stamp >= (cutoff_iso if "T" in stamp else cutoff_iso[:10])


def _closure_tombstones(conn: sqlite3.Connection, now_ts: float,
                        product_id: str) -> List[Dict[str, Any]]:
    cur = conn.execute(
        "SELECT id, records_repo, key, status, closed_at, done_date, where_ref "
        "FROM work_items WHERE product_id = ? AND status != 'open' ORDER BY id", (product_id,)
    )
    tombstones: List[Dict[str, Any]] = []
    for wid, repo, key, status, closed_at, done_date, where_ref in cur.fetchall():
        if _in_window(closed_at, done_date, now_ts):
            tombstones.append({
                "id": wid,
                "records_repo": repo,
                "key": key,
                "status": status,
                "closed_at": closed_at,
                "done_date": done_date,
                **state_db.retired_mark(key, status, where_ref),
            })
    return tombstones


def _with_carried(conn: sqlite3.Connection, own: List[Dict[str, Any]],
                  standing: List[Dict[str, Any]], now_ts: float,
                  product_id: str) -> List[Dict[str, Any]]:
    """`own`, the store's tombstones, with each of `standing` (the file's that is replaced)
    whose closure the store does not tell: its item is not in the store, or is closed there
    with no tombstone in `own`. One the store holds open is open. A carried closure ages as the
    store's do, and has its item's id, status and mark of a retirement (`state_db.retired_mark`)
    where the store has the item, the standing file's stamps alone (R7: the file never says other
    than the store); else it keeps its own, or takes the lowest free one where a row of the
    product has that: a parked finding can name any of the product's items."""
    held = {(repo, key): (wid, status, where_ref) for wid, repo, key, status, where_ref in
            conn.execute("SELECT id, records_repo, key, status, where_ref FROM work_items "
                         "WHERE product_id = ?", (product_id,))}
    told = {(t["records_repo"], t["key"]) for t in own}
    used = {wid for wid, _status, _where in held.values()}
    carried, moved = [], []
    for row in standing:
        name = (row["records_repo"], row["key"])
        wid, status, where_ref = held.get(name, (None, None, None))
        if name in told or status == "open" or not _in_window(
                row["closed_at"], row["done_date"], now_ts):
            continue
        if wid is not None:
            row = {c: v for c, v in row.items() if c != "where_ref"}
            carried.append(dict(row, id=wid, status=status,
                                **state_db.retired_mark(row["key"], status, where_ref)))
        elif row["id"] in used:
            moved.append(row)
        else:
            carried.append(row)
    used.update(row["id"] for row in carried)
    free = 1
    for row in moved:
        while free in used:
            free += 1
        used.add(free)
        carried.append(dict(row, id=free))
    return sorted(own + carried, key=lambda row: row["id"])


def _standing_closures(conn: sqlite3.Connection, standing: Dict[str, Any],
                       product_id: str) -> List[Dict[str, Any]]:
    """The closures of a standing snapshot that are `product_id`'s. A version 1 file held the
    whole machine's: a name of it counts where it is bound to the product here. In the product's
    own file every name counts but one bound to another product here."""
    bound = dict(conn.execute("SELECT n.name, r.product_id FROM records_names n "
                              "JOIN repositories r ON r.id = n.repo_id"))
    unbound = product_id if standing.get("product_id") == product_id else None
    return [row for row in standing.get("closed_tombstones", [])
            if bound.get(row["records_repo"], unbound) == product_id]


def snapshot_to_write(conn: sqlite3.Connection, root: str, now_ts: float, *,
                      identity: Optional["state_db.Identity"] = None,
                      ) -> Tuple[bytes, Dict[str, Any], str]:
    """The snapshot of one product for `<root>/state/snapshot-open.json`, for `state export` and
    `milestone distill` both: its bytes, its object, and why the file that stands there could
    not be read ("" where it was, or there is none). `SnapshotTooLarge` where the bytes are over
    what `state import` reads. Writes nothing under `root`.

    The product is the one whose records the repository `identity` holds, else the repository
    `root` is in (`state_db.product_of`); one the store does not know is refused.

    The object is `state_db.export_snapshot`'s, rendered in a temporary folder, with
    `closed_tombstones`: the product's, and those of the product the standing file alone tells
    (`_with_carried`). One read transaction covers every list, the product's own lookup
    included, so an item closed meanwhile is in one alone."""
    if identity is None:
        identity = state_db.repo_identity(root)
    standing: Dict[str, Any] = {}
    unread = ""
    try:
        standing = state_db._read_snapshot(_snapshot_bytes(root))
    except _SnapshotAbsent:
        pass
    except state_db.SnapshotInvalid as exc:
        unread = exc.reason
    with state_db._one_moment(conn):
        product_id = state_db.product_of(conn, identity)
        if standing.get("product_id") not in (None, product_id):
            unread = "the snapshot is of the product %s, not of %s" % (
                _shown_name(standing["product_id"]), _shown_name(product_id))
            standing = {}
        with tempfile.TemporaryDirectory(prefix="agentik-state-export-") as stage:
            with open(state_db.export_snapshot(conn, stage, product_id=product_id), "rb") as fh:
                body = json.loads(fh.read().decode("utf-8"))
        body["closed_tombstones"] = _with_carried(
            conn, _closure_tombstones(conn, now_ts, product_id),
            _standing_closures(conn, standing, product_id), now_ts, product_id)
    data = (json.dumps(body, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    if len(data) > state_db.MAX_SNAPSHOT_BYTES:
        raise state_db.SnapshotTooLarge(
            "the snapshot is %d bytes, over the %d that `agentik state import` reads; "
            "nothing written" % (len(data), state_db.MAX_SNAPSHOT_BYTES))
    return data, body, unread


def _write_atomic_bytes(path: str, data: bytes, mode: int = 0o644) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix="." + os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            os.fchmod(fh.fileno(), mode)
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def run_state(argv: Sequence[str], *, out=None, err=None, env=None,
              now: Optional[float] = None, cwd: Optional[str] = None,
              global_flags: Optional[Dict[str, Any]] = None) -> int:
    """Execute `agentik state (export|import|backup)`; a store or file error is one refusal."""
    return _guarded(_run_state, argv, out=out, err=err, env=env, now=now, cwd=cwd,
                    global_flags=global_flags)


def _run_state(argv: Sequence[str], ctx: Dict[str, Any], *, out=None, err=None, env=None,
               now: Optional[float] = None, cwd: Optional[str] = None,
               global_flags: Optional[Dict[str, Any]] = None) -> int:
    """Execute `agentik state (export|import|backup)`."""
    env_map = os.environ if env is None else env
    now_ts = time.time() if now is None else now
    work_cwd = os.getcwd() if cwd is None else cwd
    if _has_surrogate(argv):
        json_mode = ("--json" in argv) or bool((global_flags or {}).get("json_mode", False))
        t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)
        return _emit_error(
            t, SNAPSHOT_SCHEMA, "state", "invalid_encoding",
            "arguments contain invalid UTF-8 bytes",
            json_mode=json_mode, exit_code=2,
        )
    parser = _build_state_parser()
    ns, err_msg = _parse_local(parser, argv)
    json_mode = bool(getattr(ns, "json", False)) or bool((global_flags or {}).get("json_mode", False))
    t = _make_term(out=out, err=err, env=env_map, flags=global_flags, json_mode=json_mode)

    if err_msg or ns is None or not ns.subcommand:
        return _emit_error(
            t, SNAPSHOT_SCHEMA, "state", "usage",
            err_msg or "expected subcommand: export, import or backup",
            fix="agentik state --help", json_mode=json_mode, exit_code=2,
        )
    if ns.subcommand == "import":
        ctx.update(t=t, json_mode=json_mode)
        return _state_import(ns, ctx, env_map, now_ts, work_cwd)
    if ns.subcommand == "backup":
        ctx.update(t=t, json_mode=json_mode)
        return _state_backup(ns, ctx, env_map, work_cwd)

    product_repo = ns.product_repo or work_cwd
    if not os.path.isdir(product_repo):
        return _emit_error(
            t, SNAPSHOT_SCHEMA, "state export", "not_a_directory",
            "%s is not a directory" % product_repo,
            json_mode=json_mode, exit_code=2,
        )
    real_prod = repo_config.disk_case(os.path.realpath(product_repo))
    try:
        prod_st = os.stat(real_prod)
    except OSError as exc:
        return _emit_error(
            t, SNAPSHOT_SCHEMA, "state export", "unreadable_directory",
            "cannot stat %s: %s" % (real_prod, exc.strerror or exc),
            json_mode=json_mode, exit_code=2,
        )
    state_dir = os.path.join(real_prod, "state")
    snap_candidate = os.path.join(state_dir, "snapshot-open.json")
    if (
        (os.path.lexists(state_dir) and (
            os.path.islink(state_dir) or not repo_config.within(os.path.realpath(state_dir), prod_st)
        ))
        or (os.path.lexists(snap_candidate) and os.path.islink(snap_candidate))
    ):
        return _emit_error(
            t, SNAPSHOT_SCHEMA, "state export", "symlink_escape",
            "refused: %s/state must not be a symbolic link or leave product repo" % real_prod,
            json_mode=json_mode, exit_code=2,
        )
    if (os.path.lexists(state_dir) and not os.path.isdir(state_dir)) or os.path.isdir(snap_candidate):
        return _emit_error(
            t, SNAPSHOT_SCHEMA, "state export", "export_target_invalid",
            "refused: %s must be a folder and %s a file" % (state_dir, snap_candidate),
            json_mode=json_mode, exit_code=2,
        )
    db_path = ns.db or _default_db_path(env_map)
    ctx.update(t=t, json_mode=json_mode, db=db_path, label="state export", schema=SNAPSHOT_SCHEMA,
               os_code="export_target_invalid")
    try:
        conn = _open_store(db_path, readonly=True)
    except state_db.StateError as exc:
        return _emit_error(
            t, SNAPSHOT_SCHEMA, "state export", "store_unavailable", exc.reason,
            fix="agentik work import-rows", json_mode=json_mode, exit_code=2,
        )

    # The whole file is rendered and measured before the one replace: no reader and no crash
    # sees a file that tells no closure, or one `state import` would refuse for its size.
    try:
        data, body, unread = snapshot_to_write(conn, real_prod, now_ts)
    except state_db.SnapshotTooLarge as exc:
        return _emit_error(
            t, SNAPSHOT_SCHEMA, "state export", exc.code, "refused: " + exc.reason,
            json_mode=json_mode, exit_code=2,
        )
    finally:
        conn.close()
    snap_path = os.path.join(real_prod, state_db.SNAPSHOT_FILE)
    os.makedirs(state_dir, exist_ok=True)
    _write_atomic_bytes(snap_path, data, mode=0o644)
    tombstones = body["closed_tombstones"]

    if json_mode:
        doc = {
            "schema": SNAPSHOT_SCHEMA,
            "ok": True,
            "path": snap_path,
            "product_id": body["product_id"],
            "work_items": len(body["work_items"]),
            "findings": len(body["findings"]),
            "closed_tombstones": len(tombstones),
        }
        if unread:
            doc["standing_snapshot"] = unread
        t.json(doc)
        return 0

    t.reading(
        header="state export",
        grade="healthy",
        rows=[
            ("ok", "path", snap_path),
            ("ok", "open_work_items", str(len(body["work_items"]))),
            ("ok", "parked_s3_findings", str(len(body["findings"]))),
            ("ok", "closed_tombstones", str(len(tombstones))),
        ] + ([("warn", "standing_snapshot", STANDING_REPLACED + unread)] if unread else []),
        passed=1,
    )
    return 0


def cmd_work(args, out, err) -> int:
    """Adapter for `agentik_harness.cli` dispatch, which hands its records resolver in as
    `args._resolver`."""
    argv: List[str] = []
    sub = getattr(args, "work_cmd", None)
    if sub:
        argv.append(sub)
    if sub == "import-rows":
        if getattr(args, "root", None):
            argv.append(args.root)
        if getattr(args, "records_repo", None):
            # One word, so a name starting with `-` is never read as an option.
            argv.append("--records-repo=" + args.records_repo)
        if getattr(args, "dry_run", False):
            argv.append("--dry-run")
        if getattr(args, "replay", False):
            argv.append("--replay")
    elif sub in ("list", "status"):
        if getattr(args, "all", False):
            argv.append("--all")
        if getattr(args, "status", None):
            argv.extend(["--status", args.status])
        if getattr(args, "repo", None):
            argv.extend(["--repo", args.repo])
        for rd in (getattr(args, "repo_dirs", None) or []):
            argv.extend(["--repo-dir", rd])
        if sub == "status":
            argv.extend("--" + flag for flag in STATUS_FLAGS if getattr(args, flag, False))
    elif sub == "show":
        argv.append(args.key)
        if getattr(args, "repo", None):
            argv.extend(["--repo", args.repo])
        for rd in (getattr(args, "repo_dirs", None) or []):
            argv.extend(["--repo-dir", rd])
    elif sub == "order":
        if getattr(args, "markdown", False):
            argv.append("--markdown")
        if getattr(args, "repo", None):
            argv.extend(["--repo", args.repo])
    elif sub == "close":
        argv.append(args.key)
        if getattr(args, "status", None):
            argv.extend(["--status", args.status])
        if getattr(args, "repo", None):
            argv.extend(["--repo", args.repo])
    if getattr(args, "db", None):
        argv.extend(["--db", args.db])
    if getattr(args, "json", False):
        argv.append("--json")
    return run_work(
        argv,
        out=out,
        err=err,
        env=getattr(args, "_env", None),
        global_flags=getattr(args, "_global_flags", None),
        resolver=getattr(args, "_resolver", None),
    )


def cmd_findings(args, out, err) -> int:
    """Adapter for `agentik_harness.cli` dispatch."""
    argv: List[str] = []
    sub = getattr(args, "findings_cmd", None)
    if sub:
        argv.append(sub)
    if sub == "list":
        if getattr(args, "repo", None):
            argv.extend(["--repo", args.repo])
        if getattr(args, "level", None):
            argv.extend(["--level", args.level])
        if getattr(args, "status", None):
            argv.extend(["--status", args.status])
        if getattr(args, "all", False):
            argv.append("--all")
    elif sub == "level":
        argv.append(args.finding_id)
        argv.append(args.level)
        argv.extend(["--reason", args.reason])
        if getattr(args, "reproducer", None) is not None:
            argv.extend(["--reproducer", args.reproducer])
        if getattr(args, "planned", None) is not None:
            argv.extend(["--planned", str(args.planned)])
        if getattr(args, "repo", None):
            argv.extend(["--repo", args.repo])
    if getattr(args, "db", None):
        argv.extend(["--db", args.db])
    if getattr(args, "json", False):
        argv.append("--json")
    return run_findings(
        argv,
        out=out,
        err=err,
        env=getattr(args, "_env", None),
        global_flags=getattr(args, "_global_flags", None),
    )


def cmd_state(args, out, err) -> int:
    """Adapter for `agentik_harness.cli` dispatch."""
    argv: List[str] = []
    sub = getattr(args, "state_cmd", None)
    if sub:
        argv.append(sub)
    if sub in ("export", "import") and getattr(args, "product_repo", None):
        argv.append(args.product_repo)
    if sub == "backup" and getattr(args, "dest", None):
        argv.append(args.dest)
    if sub == "import" and getattr(args, "records_repo", None):
        # One word, so a name starting with `-` is never read as an option.
        argv.append("--records-repo=" + args.records_repo)
    if getattr(args, "db", None):
        argv.extend(["--db", args.db])
    if getattr(args, "json", False):
        argv.append("--json")
    return run_state(
        argv,
        out=out,
        err=err,
        env=getattr(args, "_env", None),
        global_flags=getattr(args, "_global_flags", None),
    )
