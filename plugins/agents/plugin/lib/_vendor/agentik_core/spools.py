"""agentik_core.spools: heartbeat files and worker spool folders (hq ADRs 138, 147).

A hook never opens the state store (hq ADR 138): it writes one heartbeat file, the
`agentik.heartbeat/1` object, by a temp file in the same folder (`O_CREAT|O_EXCL`, 0600) and
`os.replace`, with no `fsync`, so a reader sees the old object or the new one. A sandboxed
worker writes into a spool folder its supervisor made: a per-user 0700 `mkdtemp` folder
(hq ADR 147). This module never imports the store.

Python 3.9 floor; standard library alone.
"""
from __future__ import annotations

import errno
import json
import math
import os
import re
import secrets
import stat
import tempfile

SCHEMA = "agentik.heartbeat/1"
FIELDS = ("session_id", "agent_id", "event", "tool", "at", "pid", "cwd", "run_id")
SPOOL_PREFIX = "agentik-spool-"
MAX_BYTES = 65536                       # a heartbeat is a few hundred bytes
MAX_JSON_DEPTH = 256                    # a heartbeat nests two deep
READ_ERRORS = (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError)
_STR_FIELDS = frozenset(FIELDS) - {"at", "pid"}
MAX_AT = 4102444800                     # 2100-01-01 UTC: the latest `at` a heartbeat may hold


def valid_at(v) -> bool:
    """True for an `int` or a finite `float` from 0 to `MAX_AT`, compared before any
    conversion to `float`, so an integer too large for a float never raises."""
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return 0 <= v <= MAX_AT
    return isinstance(v, float) and math.isfinite(v) and 0.0 <= v <= MAX_AT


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


def heartbeat(payload: dict) -> dict:
    """The heartbeat object: `schema` first, then each field in order, absent ones null."""
    obj = {"schema": SCHEMA}
    for k in FIELDS:
        obj[k] = payload.get(k)
    return obj


def write_heartbeat(path, payload: dict) -> None:
    """Replace `path` in its existing folder. Refuse oversized records before staging."""
    path = os.fspath(path)
    obj = heartbeat(payload)
    data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_BYTES:
        # A valid UTF-8 spool may grow when escaped or when missing fields become null.
        # Keep lone surrogates escaped even in the compact representation.
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        data = text.encode("utf-8", errors="backslashreplace")
        if len(data) > MAX_BYTES:
            raise OSError(errno.EFBIG, "heartbeat exceeds the reader size limit")
    folder, name = os.path.split(path)
    tmp = os.path.join(folder, ".%s.%d.%s.tmp" % (name, os.getpid(), secrets.token_hex(4)))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            remaining = memoryview(data)
            while remaining:
                written = os.write(fd, remaining)
                if written == 0:
                    raise OSError("heartbeat write made no progress")
                remaining = remaining[written:]
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _valid_heartbeat(obj) -> bool:
    if not isinstance(obj, dict) or obj.get("schema") != SCHEMA:
        return False
    for k in FIELDS:
        v = obj.get(k)
        if v is None:
            continue
        if k == "pid":
            if not (isinstance(v, int) and not isinstance(v, bool)):
                return False
        elif k == "at":
            if not valid_at(v):
                return False
        elif k in _STR_FIELDS and not isinstance(v, str):
            return False
    return True


def read_heartbeat(path) -> dict | None:
    """The heartbeat object at `path`, or None when it is absent, unreadable, another format,
    or not a regular file.

    A sandboxed worker writes the spool its supervisor reads, so the read never blocks: a
    FIFO, a socket, a device, a folder or a link (`os.lstat`) is no heartbeat and is not
    opened; the open itself refuses a link and never waits (`O_NOFOLLOW|O_NONBLOCK`), a file
    swapped in after the `lstat` is checked again by `fstat`, and an extra byte beyond
    `MAX_BYTES` rejects the file before decoding. Decode and parse errors in `READ_ERRORS`
    (including a file nested past `MAX_JSON_DEPTH`) and mistyped fields return None.
    Unexpected errors propagate."""
    path = os.fspath(path)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        # Only EOF ends the object. One extra byte distinguishes the exact limit.
        data = bytearray()
        while len(data) <= MAX_BYTES:
            chunk = os.read(fd, MAX_BYTES + 1 - len(data))
            if not chunk:
                break
            data.extend(chunk)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(data) > MAX_BYTES:
        return None
    try:
        text = data.decode("utf-8")
        _check_json_depth(text)
        obj = json.loads(text)
    except READ_ERRORS:
        return None
    if not _valid_heartbeat(obj):
        return None
    return obj


def make_spool(root) -> str:
    """A fresh spool folder under `root`, 0700 and this user's (`mkdtemp`); its path. The root
    must exist: no other folder is made."""
    return tempfile.mkdtemp(prefix="%s%d-" % (SPOOL_PREFIX, os.getuid()), dir=os.fspath(root))


_SAFE_KEY = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}\Z")


def _hb_at(hb: dict) -> float:
    v = hb.get("at")
    return float(v) if valid_at(v) else float("-inf")


def ingest_spools(spool_root, target_dir, *, tmp_root="/tmp") -> list:
    """Ingest valid `agentik.heartbeat/1` files from per-user 0700 `<tmp_root>/agentik-spool-*/`
    and `<spool_root>/<run_id>/` into `target_dir` via `read_heartbeat` and `write_heartbeat`,
    each as `<target_dir>/<name>.json`, `<name>` the spool folder's own entry name; the
    heartbeat's `session_id` and `run_id` are kept as data and never name a file. An `at` out
    of 0 to `MAX_AT` makes a heartbeat malformed, so no spool's content makes a pass raise.

    Skips symlinks, non-directories, foreign-owned folders, non-0700 folders under `tmp_root`,
    non-regular files, FIFOs, oversized (>65,536 B) or deeply nested (>256) JSON payloads, and
    invalid heartbeats. Never imports the state store and never calls `fsync`. Returns the list
    of ingested heartbeat dicts."""
    uid = os.getuid()
    candidates = []
    seen_roots = set()

    def _collect(base, require_tmp_spool: bool) -> None:
        if not base:
            return
        base_str = os.fspath(base)
        try:
            real_base = os.path.realpath(base_str)
            if real_base in seen_roots:
                return
            st_base = os.stat(real_base)
            if not stat.S_ISDIR(st_base.st_mode):
                return
            entries = sorted(os.listdir(real_base))
        except OSError:
            return
        seen_roots.add(real_base)
        for name in entries:
            if require_tmp_spool and not name.startswith(SPOOL_PREFIX):
                continue
            entry_path = os.path.join(real_base, name)
            try:
                st = os.lstat(entry_path)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                continue
            if st.st_uid != uid:
                continue
            if require_tmp_spool:
                if stat.S_IMODE(st.st_mode) != 0o700:
                    continue
            elif st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                continue
            # The folder's own name names the target, never a field of the file the
            # less-trusted writer controls (the fix row's R3); a name `_SAFE_KEY` refuses is
            # skipped.
            if not _SAFE_KEY.match(name):
                continue
            hb = read_heartbeat(os.path.join(entry_path, "heartbeat.json"))
            if hb is None:
                continue
            candidates.append((name, hb))

    _collect(tmp_root, True)
    _collect(spool_root, False)

    if not candidates:
        return []

    target_str = os.fspath(target_dir)
    try:
        if os.path.lexists(target_str):
            st_target = os.lstat(target_str)
            if stat.S_ISLNK(st_target.st_mode) or not stat.S_ISDIR(st_target.st_mode):
                return []
        else:
            os.makedirs(target_str, mode=0o700, exist_ok=True)
    except OSError:
        return []

    best: dict = {}
    for key, hb in candidates:
        prev = best.get(key)
        if prev is None or _hb_at(hb) >= _hb_at(prev):
            best[key] = hb

    written = []
    for key in sorted(best):
        hb = best[key]
        dest = os.path.join(target_str, "%s.json" % key)
        try:
            if os.path.lexists(dest) and stat.S_ISDIR(os.lstat(dest).st_mode):
                continue
        except OSError:
            continue
        existing = read_heartbeat(dest)
        if existing is not None and _hb_at(existing) > _hb_at(hb):
            written.append(existing)
            continue
        try:
            write_heartbeat(dest, hb)
        except OSError:
            continue
        written.append(hb)
    return written
