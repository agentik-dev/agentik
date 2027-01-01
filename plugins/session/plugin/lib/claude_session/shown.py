"""Packet line-shown: the mark a hook keeps beside a line while it shows it.

A take moves a pointer and its hook prints it later. A hook cut between the two would leave a
line that reads as taken and that nobody saw. So the take first writes `<box>/showing/<id>.json`:
the folder the line is shown from, the hook's process, its host's limit. The hook takes its mark
off as its last act, after its output is written and flushed, and only inside that limit, since a
host drops what a later one prints. A mark left behind, whose hook is over, says that the line
waits again (`lines._unseen`).

A hook is over once its process is gone, or else, where its process id still answers, `SLACK`
after its host's limit, counted from the mark. A hook writes no mark where it takes no line, and
a take outside a hook writes none. Versions without this module read nothing here.
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import secrets
import stat
import time
from pathlib import Path
from typing import NamedTuple

from . import harness, store

DIR = "showing"
CODEX_WALL = 25.0           # Codex's generated file names no limit; a hook of 30 s was seen live
# A mark goes only where its hook ended this far inside the limit: the hook's own margin, so that
# one that ends before its own deadline, with its output taken, shows its line once (review 10, F2).
SPARE = harness.HOOK_MARGIN
SLACK = 10.0                # past the limit, a hook whose process id still answers is over
_NAME = re.compile(r"([0-9a-f]{12})\.json\Z")
_READ = 1024
_WALL_MAX = 86400


class Mark(NamedTuple):
    folder: str | None      # the folder the line is shown from; None where it cannot be read
    at: float
    over: bool


class _Run:
    """The hook that this process runs."""

    def __init__(self, wall: float, began: float):
        self.wall, self.began, self.marks = wall, began, []


_RUN: list = []             # at most one
_BEGAN: list = []           # the shim's start as a time.monotonic() value, where it is known


def started(t0) -> None:
    """The shim's start in ns, already checked by the caller: a hook's limit runs from there."""
    _BEGAN[:] = [time.monotonic() - max(time.time_ns() - int(t0), 0) / 1e9]


def begin(wall: float) -> None:
    """This process runs a hook that its host ends after `wall` seconds."""
    _RUN[:] = [_Run(wall, _BEGAN.pop() if _BEGAN else time.monotonic())]


def hook(wall):
    """A host's entry point, `dispatch(event)`, run as one hook: `wall(event)` is its limit."""
    def wrap(dispatch):
        @functools.wraps(dispatch)
        def run(event):
            begin(wall(event))
            try:
                return dispatch(event)
            finally:
                _RUN.clear()                # a mark that `done` did not take off stays
        return run
    return wrap


def _write(path: Path, doc: dict) -> None:
    store.write_private(path, json.dumps(doc))


def _file(b: Path, lid: str) -> Path:
    return b / DIR / f"{lid}.json"


def make(b: Path, lid: str, folder: str, line: str) -> None:
    """The mark of `line`, which this hook is about to show from `folder`. Raises OSError."""
    if not _RUN:
        return
    run, token = _RUN[0], secrets.token_hex(8)
    _write(_file(b, lid), {"id": lid, "folder": folder, "pid": os.getpid(), "at": time.time(),
                           "wall": run.wall, "token": token})
    run.marks.append((_file(b, lid), token, line))


def unmake() -> None:
    """The last mark made, off again: its line was not moved."""
    if _RUN and _RUN[0].marks:
        _off(*_RUN[0].marks.pop()[:2])


def give(b: Path, lid: str, folder: str) -> None:
    """A mark of no process, as a hook that is over leaves one. Raises OSError."""
    _write(_file(b, lid), {"id": lid, "folder": folder, "pid": None, "at": time.time()})


def done(text: str, out) -> None:
    """The hook's last act: its output `text` is written to `out`. A mark goes where its line is
    in the text, the flush went through and the hook is inside its host's limit. Never raises."""
    if not _RUN:
        return
    run = _RUN.pop()
    if not run.marks:
        return
    try:
        out.flush()
        for path, token, line in run.marks:
            if json.dumps(line)[1:-1] in text and time.monotonic() - run.began < run.wall - SPARE:
                _off(path, token)
    except (OSError, ValueError):
        pass


def _off(path: Path, token: str) -> None:
    doc = _doc(path)
    if doc is not None and doc.get("token") == token:
        drop(path.parent.parent, path.stem)


def drop(b: Path, lid: str) -> None:
    try:
        os.unlink(_file(b, lid))
    except OSError:
        pass


def _doc(path: Path) -> dict | None:
    """The mark's members, {} where the file holds none, None where there is no file."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        try:
            doc = json.loads(store.read_up_to(fd, _READ))
        except (OSError, ValueError, RecursionError):
            doc = None
        return dict(doc if isinstance(doc, dict) else {}, _mtime=st.st_mtime)
    finally:
        os.close(fd)


def _num(v, most=math.inf) -> bool:
    return type(v) in (int, float) and 0 < v < most


def _gone(pid) -> bool:
    """Whether no process answers to `pid`; one that another user runs answers."""
    if type(pid) is not int or pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError):
        return True
    except OSError:
        pass
    return False


def read(b: Path, lid: str) -> Mark | None:
    """The mark of the line `lid`, or None."""
    doc = _doc(_file(b, lid))
    if doc is None:
        return None
    at = doc.get("at") if _num(doc.get("at")) else doc["_mtime"]
    wall = doc.get("wall") if _num(doc.get("wall"), _WALL_MAX) else CODEX_WALL
    folder = doc.get("folder")
    return Mark(folder if isinstance(folder, str) else None, at,
                _gone(doc.get("pid")) or abs(time.time() - at) > wall + SLACK)


def names(b: Path) -> list:
    """The ids that a mark stands for: one listing."""
    try:
        return sorted(m[1] for n in os.listdir(b / DIR) if (m := _NAME.match(n)))
    except OSError:
        return []


def litter(b: Path, now: float, old: float) -> None:
    """What a cut write left in the folder, `old` seconds after."""
    try:
        for n in os.listdir(b / DIR):
            p = b / DIR / n
            if not _NAME.match(n) and now - os.lstat(p).st_mtime > old:
                os.unlink(p)
    except OSError:
        pass
