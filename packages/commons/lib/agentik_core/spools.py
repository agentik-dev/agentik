"""agentik_core.spools: heartbeat files and worker spool folders (hq ADRs 138, 147).

A hook never opens the state store (hq ADR 138): it writes one heartbeat file, the
`agentik.heartbeat/1` object, by a temp file in the same folder (`O_CREAT|O_EXCL`, 0600) and
`os.replace`, with no `fsync`, so a reader sees the old object or the new one. A sandboxed
worker writes into a spool folder its supervisor made: a per-user 0700 `mkdtemp` folder
(hq ADR 147). This module never imports the store.

Python 3.9 floor; standard library alone.
"""
from __future__ import annotations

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
    """Replace `path` with the heartbeat built from `payload`; the folder must exist."""
    path = os.fspath(path)
    data = json.dumps(heartbeat(payload), separators=(",", ":")).encode("utf-8")
    folder, name = os.path.split(path)
    tmp = os.path.join(folder, ".%s.%d.%s.tmp" % (name, os.getpid(), secrets.token_hex(4)))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            os.write(fd, data)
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
            if not ((isinstance(v, int) and not isinstance(v, bool))
                    or (isinstance(v, float) and math.isfinite(v))):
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
    swapped in after the `lstat` is checked again by `fstat`, and at most `MAX_BYTES` are
    read. Decode and parse errors in `READ_ERRORS` (a file nested past `MAX_JSON_DEPTH`
    included) and any mistyped field return None; unexpected errors propagate."""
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
        data = os.read(fd, MAX_BYTES + 1)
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
