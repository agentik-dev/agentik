"""Packet lr3-standing (design/42 items 6 and 7): how the sessions of a checkout stand.

A session that can take (`lines.taker`) records itself at SessionStart in its box:
`lines/<address>/sessions/<session id>.json`, `{"session", "pid", "started", "at"}`, its
`claude` process's id and start time and the moment of the write. SessionEnd removes its own
record (`forget`), and any reader removes one whose process is gone (`live`): no process of
that id, or one whose start time is another. A start time `ps` cannot say is no gone process,
since a sandboxed shell may not run `ps`. A record that cannot be read, is no regular file or
is no record is read as gone. `send` reads the live ones and says the newest's state (`told`);
the state is a pure function of the record and of whether a wake is armed (`state`). Nothing
here blocks or raises in a hook.
"""
from __future__ import annotations

import os
import stat
import sys
import time
from pathlib import Path

from .ids import SESSION_ID as _SID
from . import gate, lines, store

DIR = "sessions"
LIVE = 600.0                                # a hook within ten minutes: it takes at its next
RUNS = 3600.0                               # a turn with no hook for this long has ended unsaid
AHEAD = 60.0                                # a stamp further ahead of now is no stamp
NOBODY = "no session"


def _num(v) -> bool:
    """A time: a number from 0 to a float's greatest, compared before any conversion (review 1,
    F1: an integer past it raises in one)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and 0 <= v <= sys.float_info.max


def _file(root, t: str, sid: str) -> Path:
    return lines.box(root, t) / DIR / f"{sid}.json"


def record(root, payload: dict, env) -> None:
    """A1: this session's record, where it can take and its process is found; else none, and
    one it left is removed. The gone records beside it are swept. Never raises."""
    import json
    from . import chain, harness
    try:
        sid = payload.get("session_id")
        if payload.get("agent_id") or not isinstance(sid, str) or not _SID.match(sid):
            return
        t = lines.taker(payload, env)
        pid = harness.claude_process() if t is not None else None
        started = chain.proc_started(pid) if pid is not None else None
        if started is None:
            forget(root, payload, env)
            return
        p = _file(root, t, sid)
        if os.path.islink(p.parent):
            return
        live(root, t, time.time(), but=sid)
        store.write_private(p, json.dumps({"session": sid, "pid": pid, "started": started,
                                            "at": time.time()}))
    except Exception:                                   # noqa: BLE001 - never a failed hook
        pass


def forget(root, payload: dict, env) -> None:
    """A1: SessionEnd removes the session's record where its process is this session's own or
    is gone: one another live process wrote, with the same session open, stays (review 1, F5).
    The checkout is the taker's without its tests, so a repo mapped since, or a changed
    environment, still loses it. Never raises."""
    from . import harness
    try:
        sid = payload.get("session_id")
        if payload.get("agent_id") or not isinstance(sid, str) or not _SID.match(sid):
            return
        t = lines.hook_checkout(payload, env)
        p = None if t is None else _file(root, t, sid)
        if p is None or os.path.islink(p.parent):
            return
        s = os.lstat(p)
        rec = _read(p)
        if rec is None or rec["pid"] == harness.claude_process() or _gone(rec):
            _drop(p, (s.st_ino, s.st_mtime_ns))
    except Exception:                                   # noqa: BLE001 - never a failed hook
        pass


def _read(p: Path) -> dict | None:
    """The record at `p`, or None: no regular file (a link is none), unreadable, no record."""
    try:
        if not stat.S_ISREG(os.lstat(p).st_mode):
            return None
    except OSError:
        return None
    d = store.small_json(p)                # bounded, and never blocks on a FIFO
    if d is None or d.get("session") != p.stem or not _num(d.get("started")) \
            or not _num(d.get("at")):
        return None
    pid = d.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or not 0 < pid < 1 << 31:
        return None
    return d


def _gone(rec: dict) -> bool:
    from . import chain
    if not gate._alive(rec["pid"]):
        return True
    started = chain.proc_started(rec["pid"])
    return started is not None and abs(started - rec["started"]) > 1


def _drop(p: Path, was) -> None:
    """Remove the file read as gone, unless another has been written there since."""
    try:
        s = os.lstat(p)
        if (s.st_ino, s.st_mtime_ns) == was:
            os.unlink(p)
    except OSError:
        pass                                # a folder at the path stays, and reads as gone


def _stamps(root, rec: dict, now: float) -> list[float]:
    """The record's own time and the stamps the session's hooks keep in its own folder,
    `activity.json`, `turn-ended.json` and `limited.json`, in that order; one that is no stamp
    is 0."""
    from . import hooks, resolver
    sdir = resolver.session_dir(Path(root), rec["session"])
    at = [rec["at"]]
    for name in (hooks.ACTIVITY, hooks.TURN_ENDED, hooks.LIMITED):
        d = store.small_json(sdir / name)
        at.append(d.get("at") if d else None)
    return [v if _num(v) and v <= now + AHEAD else 0.0 for v in at]


def _last(root, rec: dict, now: float) -> float:
    """The session's last hook: the newest of its first three stamps."""
    return max(_stamps(root, rec, now)[:3])


def running(root, rec: dict, now: float) -> bool:
    """lr5: whether the session's turn runs: a prompt or a tool call newer than its last turn's
    end, by a Stop or an API error (`limited.json`), and its start. A turn that Escape ended
    stamps nothing, so a call RUNS old with nothing after it is no running turn."""
    began, act, ended, limited = _stamps(root, rec, now)
    return act > max(began, ended, limited) and now - act < RUNS


def live(root, t: str, now: float, but: str | None = None) -> list[dict]:
    """The records of `t`'s box whose process is there, the one whose last hook is newest
    first, each with its `last`; a gone one is removed. `but`'s record is passed over."""
    d = lines.box(root, t) / DIR
    try:
        if os.path.islink(d):
            return []
        names = sorted(e.name for e in os.scandir(d))
    except OSError:
        return []
    found = []
    for name in names:
        p = d / name
        if p.suffix != ".json" or not _SID.match(p.stem) or p.stem == but:
            continue
        try:
            s = os.lstat(p)
        except OSError:
            continue
        rec = _read(p)
        if rec is None or _gone(rec):
            _drop(p, (s.st_ino, s.st_mtime_ns))
            continue
        found.append({**rec, "last": _last(root, rec, now)})
    return sorted(found, key=lambda r: -r["last"])


def state(rec: dict | None, now: float, armed: bool = False) -> str:
    """A2: how the session of `rec` stands, by its record alone; `armed`, a live waiter holds
    its box and may wake (lr5 A3)."""
    from . import mod
    if rec is None:
        return NOBODY
    age = max(0.0, now - rec["last"])
    if age <= LIVE:
        return "live"
    return f"idle {mod._ago(age)}, {'wake armed' if armed else 'nothing will wake it'}"


def told(root, ptr: dict, now: float, by: str | None = None) -> str:
    """A2: `send`'s one line on the pointer it wrote: the box, the answerer's rule where the
    map routed it, and the newest live record's state, with the count where there are several.
    The sender's own session (`by`) is left out: the take passes over what it sent itself."""
    from . import waiter
    recs = live(root, ptr["to"], now, but=by)
    wakes = waiter.armed(root, ptr["to"], now, recs, os.environ)
    routed = f", which answers for {ptr['for']} by the map" if "for" in ptr else ""
    many = f" (the newest of {len(recs)} sessions)" if len(recs) > 1 else ""
    waits = "" if recs else (" registered. Only Claude sessions register today, and a session"
                             " of another host takes the message at its next prompt. The"
                             " recipient can check agentik session line inbox")
    return lines._clean(f"line send: box of {ptr['to']}{routed}: "
                        f"{state(recs[0] if recs else None, now, wakes)}{many}{waits}")
