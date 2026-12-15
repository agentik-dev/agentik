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
import os
import secrets
import tempfile

SCHEMA = "agentik.heartbeat/1"
FIELDS = ("session_id", "agent_id", "event", "tool", "at", "pid", "cwd", "run_id")
SPOOL_PREFIX = "agentik-spool-"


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


def read_heartbeat(path) -> dict | None:
    """The heartbeat object at `path`, or None when it is absent, unreadable or another format."""
    try:
        with open(os.fspath(path), "rb") as f:
            obj = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(obj, dict) or obj.get("schema") != SCHEMA:
        return None
    return obj


def make_spool(root) -> str:
    """A fresh spool folder under `root`, 0700 and this user's (`mkdtemp`); its path. The root
    must exist: no other folder is made."""
    return tempfile.mkdtemp(prefix="%s%d-" % (SPOOL_PREFIX, os.getuid()), dir=os.fspath(root))
