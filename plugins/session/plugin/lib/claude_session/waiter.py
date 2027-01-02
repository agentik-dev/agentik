"""Packet lr5-wake (design/42 §3 E, items 17 and 18): the waiter that wakes an idle session.

`agentik session line wait` is the second command of SessionStart and of Stop, put in the
background by its `asyncRewake` key. Under `lines.wake: on` it looks at its checkout's box every
EVERY seconds and, where a line for the session has waited WAITED seconds, records what it saw,
prints one line on stderr and exits WAKE, which the shim turns into the engine's 2. Every other
end is exit 0 and no wake: no taker, the key off, a live waiter at the box, the session's record
or process gone, its sitting closed, the shim gone. While the session's turn runs it waits on:
that turn's hooks take the line, or the look after its end wakes. It renames nothing and prints no head: the take prints a line.

One waiter a box: an flock on `<box>/waiter.lock`, which names the waiter's session, the
profile its launch named and whether a chain launched it; the lock leaves with its process, however it ends, and the file stays. A shim the engine cuts leaves its
child, so the waiter asks for the shim's process each STEP and ends with it. The wakes of a
session are in `<box>/wakes/<session>.json`, `{"session", "at": [...], "ids": [...]}`: a line wakes
a session once, and at most MOST wakes are in any HOUR, by stamps on either side of now, since a
clock may be set back. It is written before the wake is said, so
a record that cannot be written is no wake. The modules are read at the start, since the folder of
an updated plugin may go while a waiter runs.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

from . import gate, harness, hooks, lines, records, resolver, shown, standing, store

WAKE = 90                                   # the tool's own code for a wake (A2): the shim's 2
EVERY = 30.0                                # seconds between two looks
STEP = 1.0                                  # seconds between two reads of the shim's process
WAITED = 60.0                               # a line wakes once it has waited this long
MOST = 4                                    # wakes of a session in an HOUR (item 18)
HOUR = 3600.0
LOCK = "waiter.lock"
_LOCK_MAX = 4096
WAKES = "wakes"
USED = "used.lock"                          # design/71 section 5: in WAKES, one for each checkout
SHIM = "AGENTIK_SESSION_WAITER"             # the shim's process id, as the shim exports it
_READ = 1 << 20                             # the read bound of a record of wakes
_PID = re.compile(r"^[1-9][0-9]{0,9}\Z")


def alive(env):
    """Whether what started this process is still there: the shim by its exported id, else the
    parent this process began with."""
    raw = env.get(SHIM) or ""
    if _PID.match(raw):
        return lambda: gate._alive(int(raw))
    began = os.getppid()
    return lambda: os.getppid() == began


def wait(root, payload: dict, env, every=EVERY, clock=time.time, sleep=time.sleep,
         there=None) -> int:
    """Item 17: WAKE where a line wakes this session, its one line printed on stderr; else 0."""
    sid = payload.get("session_id")
    if not isinstance(sid, str) or not standing._SID.match(sid):
        return 0
    there = alive(env) if there is None else there
    # This waiter runs only from Claude's hooks, even inside an inherited Codex environment.
    payload = dict(payload, _agentik_host="claude")
    t = lines.taker(payload, env)
    if t is None or not on(t, sid, env, *_launch(env)):
        return 0
    pid = harness.claude_process()
    if pid is None:                         # no record is written for it either
        return 0
    rec = _stands(root, t, sid, pid)        # none yet, where SessionStart is still to write it
    if rec is not None and _closed(root, rec):
        return 0                            # a closed one's successor takes the line
    fd = _hold(root, t, sid, sleep, env)
    if fd is None:
        return 0
    try:
        while _nap(every, sleep, there):
            if lines.taker(payload, env) != t or not on(t, sid, env, *_launch(env)):
                return 0
            rec = _stands(root, t, sid, pid)
            if rec is None or _closed(root, rec):
                return 0
            now = clock()
            if standing.running(root, rec, now):
                continue
            n = _wake(root, t, sid, now, there)
            if n:
                print(f"{n} lines wait for this checkout ({lines.LABEL}): {lines.LIST}",
                      file=sys.stderr, flush=True)
                return WAKE
        return 0
    finally:
        os.close(fd)


def _launch(env) -> tuple[str | None, bool]:
    """What the launch settles of a session's settings: the profile it named, and whether a
    chain's launcher started it, which picks the profile where none is named."""
    return hooks.launch_profile(env), resolver.chained(env)


def on(t: str, sid: str, env, profile: str | None, chain: bool) -> bool:
    """A4: `lines.wake` as it resolves now for a session launched so (`_launch`); what cannot be
    resolved is off."""
    try:
        s = resolver.resolve(t, sid, env, profile=profile, chain=chain).sections["session"]
        return s["lines"]["wake"] == "on"
    except (resolver.ResolveError, OSError, RecursionError):
        return False


def _nap(every, sleep, there) -> bool:
    """One interval slept; False once the shim is gone."""
    left = every
    while left > 0:
        if not there():
            return False
        sleep(min(STEP, left))
        left -= STEP
    return there()


def _stands(root, t: str, sid: str, pid: int) -> dict | None:
    """The session's record, where it is there, its process is, and it is this waiter's own: the
    same session opened by another process has waiters of its own."""
    rec = standing._read(standing._file(root, t, sid))
    return rec if rec is not None and rec["pid"] == pid and not standing._gone(rec) else None


def _closed(root, rec: dict) -> bool:
    """The session's sitting has closed since it stands here: its confirmed mark is newer than
    its record. One opened again after its mark is an open one; a mark with no time is no close."""
    sid = rec["session"]
    mark = store.small_json(resolver.session_dir(Path(root), sid) / gate.MARKER)
    at = mark.get("written") if mark else None
    return standing._num(at) and at > rec["at"] and gate.sitting_closed(root, sid)


# ---- the box's lock ----

def _open(p: Path, flags: int) -> int | None:
    """A regular file at `p`, opened; None for a link, another kind of file or a refusal."""
    try:
        fd = os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError:
        return None
    if stat.S_ISREG(os.fstat(fd).st_mode):
        return fd
    os.close(fd)
    return None


def _no_file(p: Path) -> bool:
    """Whether what stands at `p` is a link, a folder or any other entry but a regular file."""
    try:
        return not stat.S_ISREG(os.lstat(p).st_mode)
    except OSError:
        return False


def _hold(root, t: str, sid: str, sleep, env) -> int | None:
    """The box's lock, taken, its holder written in it; None where another holds it. It is tried
    three times, since `armed` holds it for a moment while it asks."""
    b = lines.box(root, t)
    if os.path.islink(b):
        return None
    try:
        lines._mkdir(b)
    except OSError:
        return None
    fd = _open(b / LOCK, os.O_RDWR | os.O_CREAT)
    if fd is None:
        return None
    for left in (2, 1, 0):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.ftruncate(fd, 0)
            profile, chain = _launch(env)
            data = json.dumps({"session": sid, "pid": os.getpid(), "profile": profile,
                               "chain": chain}).encode()
            if len(data) > _LOCK_MAX:
                break
            offset = 0
            while offset < len(data):
                written = os.pwrite(fd, data[offset:], offset)
                if not written:
                    raise OSError("waiter record write made no progress")
                offset += written
            return fd
        except OSError:
            if left:
                sleep(0.05)
    os.close(fd)
    return None


def holder(root, t: str) -> str | None:
    """The session whose live waiter holds `t`'s box, or None."""
    d = _held(root, t)
    return d["session"] if d else None


def _held(root, t: str) -> dict | None:
    """What the live waiter that holds `t`'s box wrote in its lock, its session's id good."""
    fd = _open(lines.box(root, t) / LOCK, os.O_RDONLY)
    if fd is None:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return None                     # nobody's; the close lets it go
        except BlockingIOError:
            pass
        data = store.read_up_to(fd, _LOCK_MAX + 1)
        if len(data) > _LOCK_MAX:
            return None
        d = json.loads(data)
        sid = d.get("session") if isinstance(d, dict) else None
        return d if isinstance(sid, str) and standing._SID.match(sid) else None
    except (OSError, ValueError, RecursionError):
        return None
    finally:
        os.close(fd)


def armed(root, t: str, now: float, live, env) -> bool:
    """A3: whether a wake is armed at `t`'s box: a live waiter holds it, its session is one of
    `live`, the records that stand there but the sender's, its bound is not spent, its sitting
    is open and the key is on by the files now, under the waiter's own launch and not the
    sender's: else it ends at its next look."""
    d = _held(root, t)
    rec = None if d is None else next((r for r in live if r["session"] == d["session"]), None)
    if rec is None:
        return False
    sid, profile = rec["session"], d.get("profile")
    return not _spent(_wakes(root, t, sid)["at"], now) and not _closed(root, rec) \
        and on(t, sid, env, profile if isinstance(profile, str) else None, d.get("chain") is True)


# ---- the wakes ----

def _wakes_file(root, t: str, sid: str) -> Path:
    return lines.box(root, t) / WAKES / f"{sid}.json"


def _wakes(root, t: str, sid: str) -> dict:
    """The record of `sid`'s wakes, its good members alone; none read is no wake. A line that a
    hook took after the last one, and was cut, is not among its `ids`."""
    d = None
    fd = _open(_wakes_file(root, t, sid), os.O_RDONLY)
    if fd is not None:
        try:
            with os.fdopen(fd, "rb") as f:
                d = json.loads(f.read(_READ))
        except (OSError, ValueError, RecursionError):
            pass
    d = d if isinstance(d, dict) else {}
    at, ids = (d.get(k) if isinstance(d.get(k), list) else [] for k in ("at", "ids"))
    at = [v for v in at if standing._num(v)]
    ids = {v for v in ids if isinstance(v, str)
           and (lines.ID.match(v) or gate.ID.match(v))}      # a job: codex_work alone
    if ids:                                 # line-shown: one shown in vain since may wake again
        b = lines.box(root, t)
        ids -= {p.stem for p in lines._unseens(b)
                if (m := shown.read(b, p.stem)) and m.at > max(at, default=0)}
    return {"at": at, "ids": ids}


def _recent(at, now: float) -> list:
    """The stamps within an HOUR of now: one ahead is a wake before the clock was set back, and
    one further ahead is none."""
    return [v for v in at if abs(now - v) < HOUR]


def _spent(at, now: float) -> bool:
    return len(_recent(at, now)) >= MOST


def hold(root, t: str) -> int | None:
    """design/71 section 5: the checkout's lock in `wakes/` over the read of the used lines and
    their record, for every sender of a wake, the Codex supervisor's offer and this waiter alike;
    the descriptor that holds it, or None where it cannot be had now."""
    b = lines.box(root, t)
    d = b / WAKES
    try:
        if not b.is_dir() or os.path.islink(b) or os.path.islink(d):
            return None
        lines._mkdir(d)
    except OSError:
        return None
    fd = _open(d / USED, os.O_RDWR | os.O_CREAT)
    if fd is None:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        os.close(fd)
        return None


def used(root, t: str, sid: str, own: str | None = None) -> set:
    """design/71 F1: the lines a session of the box was woken for already, `sid`'s own and those
    of any other session that still stands there with its sitting open; one that ended keeps no
    line from its successor. An Auggie supervisor's record counts while that supervisor lives
    (design/73 section 4 item 2); `own`, the record of the supervisor that looks for
    conversation `sid`, gives only that conversation's lines, since an earlier one has ended."""
    from . import line_wake
    ids = set(_wakes(root, t, sid)["ids"]) if own is None else line_wake.mine(root, t, own, sid)
    d = lines.box(root, t) / WAKES
    if os.path.islink(d):
        return ids
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return ids
    for name in names:
        other = name[:-5] if name.endswith(".json") else None
        if not other or other == sid or not standing._SID.match(other):
            continue
        if other.startswith(line_wake.PREFIX):
            if other != own and line_wake.lives(other):
                ids |= _wakes(root, t, other)["ids"]
            continue
        try:
            rec = standing._read(standing._file(root, t, other))
            if rec is None or standing._gone(rec) or _closed(root, rec):
                continue
        except (OSError, ValueError, RecursionError):
            pass                            # a record that cannot be read keeps its lines used
        ids |= _wakes(root, t, other)["ids"]
    return ids


def due(root, t: str, sid: str, now: float, skip) -> tuple:
    """(the lines that have waited WAITED, by the take's own question; the others, still to be
    asked; the names in the box): none in `skip`, a close back, a tool's or `sid`'s own. A line
    whose hook was cut waits with the rest (line-shown)."""
    ps = lines._waiting(lines.box(root, t))
    ready, rest = [], []
    for p in ps:
        ptr = lines._load(p)
        if p.stem in skip or not isinstance(ptr, dict) or "closes" in ptr \
                or ptr.get("tool") or ptr.get("by") == sid:
            continue
        at = lines._sent_at(p, ptr, now)
        (ready if at is not None and now - at >= WAITED else rest).append((p, ptr))
    return _takable(ready, t), rest, {p.stem for p in ps}


def record(root, t: str, sid: str, now: float, ids, here) -> bool:
    """`sid`'s record of wakes with one more at `now` for `ids`; False where it is not written."""
    had = _wakes(root, t, sid)
    f = _wakes_file(root, t, sid)
    try:
        if os.path.islink(f.parent):
            return False
        store.write_private(f, json.dumps(
            {"session": sid, "at": _recent(had["at"], now) + [now],
             "ids": sorted((had["ids"] & here) | set(ids))}))
    except OSError:
        return False
    return True


def _wake(root, t: str, sid: str, now: float, there) -> int:
    """How many lines wake `sid` now, recorded; 0 for none. Those that came together are one
    wake: with the first that has waited WAITED go all that could wake it."""
    if _spent(_wakes(root, t, sid)["at"], now):
        return 0
    ready, _, _ = due(root, t, sid, now, used(root, t, sid))
    if not ready or not there():
        return 0                            # nothing to record: no lock is taken, nothing made
    fd = hold(root, t)
    if fd is None and not _no_file(lines.box(root, t) / WAKES / USED):
        return 0                            # another sender is between its read and its record
    try:
        # Read again under the lock, which spans this read and the record (design/71 section 5).
        ready, rest, here = due(root, t, sid, now, used(root, t, sid))
        if not ready:
            return 0
        ids = ready + _takable(rest, t)
        return len(ids) if record(root, t, sid, now, ids, here) else 0
    finally:
        if fd is not None:
            os.close(fd)


def _takable(found, t: str) -> list:
    """Those the take would print, by its own question. A resolver that gave no answer is asked
    again at the next look (its answers are kept for the process's life)."""
    records.drop_failed()
    return [p.stem for p, ptr in found if lines._take_why(p, ptr, t) is None]


def prune(b: Path, now: float) -> None:
    """The records of wakes leave with the box's other files: one not written for KEEP, whose
    session has no record beside it."""
    d = b / WAKES
    if os.path.islink(d):
        return
    try:
        names = os.listdir(d)
    except OSError:
        return
    for name in names:
        if name == USED:
            continue                        # a lock unlinked under its holder is no lock
        try:
            if now - os.lstat(d / name).st_mtime > lines.KEEP \
                    and not os.path.lexists(b / standing.DIR / name):
                os.unlink(d / name)
        except OSError:
            pass
