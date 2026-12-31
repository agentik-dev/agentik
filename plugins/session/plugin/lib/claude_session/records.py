"""Where a repo's working records are (packet rr5a R2; hq design/28 §3, commons GUIDE §12).

`answer(folder)` gives commons' `agentik.records/1` object for `folder`, read by the synced
`agentik_records.resolve` in a child of its own session, killed with its group at gitinfo's
bound, once a folder a process. None where `folder` stands in no git checkout (or no git is
there): the pin's behaviour. Past the bound, or on any fault, the state is FAILED with `why`
`timeout` or the fault's one line, which every caller reads as `broken` (`state`). Never raises.
Review 1's F1: inside a hook (`within`, set by `cli.cmd_hook`) the bound is the hook's own
remaining time less HOOK_MARGIN, so PostToolUse's 4.5 s deadline gives the child 2 s at most,
and the hook's cut and its TERM kill each child alive (`kill_live`) before they leave.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time

from . import gitinfo, guardproc

KEY = "agentik.records"
BOUND = gitinfo._TIMEOUT                  # session's git bound, 5 s
FAILED = "failed"
SET_LINE = f"git config {KEY} <folder>"
HOOK_MARGIN = 2.5                         # what a hook keeps after the child's bound (F1)
_LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CHILD = ("import json, sys\n"
          "sys.path.insert(0, sys.argv[1])\n"
          "import agentik_records as r\n"
          "try:\n"
          "    a = r.resolve(sys.argv[2])\n"
          "except r.NoRepo:\n"
          "    a = None\n"
          "v = r.values(sys.argv[2]) if a and a['state'] == 'broken' else []\n"
          "print(json.dumps({'answer': a, 'values': v}))\n")
_ANSWERS: dict = {}
_END: list = []                           # inside a hook: the monotonic time of its deadline
_LIVE: set = set()                        # the children alive now, by pid (their group's id)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def reset() -> None:
    """Forget every answer (tests, and a launcher that looks again)."""
    _ANSWERS.clear()


def drop_failed() -> None:
    """Retry only failed resolver calls at the next waiter poll."""
    for path, result in list(_ANSWERS.items()):
        if failed(result):
            del _ANSWERS[path]


def _one_line(text) -> str:
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    return _CONTROL.sub("?", lines[-1] if lines else str(text))[:200] or "fault"


def _failed(folder: str, why: str) -> dict:
    return {"schema": "agentik.records/1", "repo": folder, "records": None, "holder": None,
            "prefix": None, "state": FAILED, "why": why, "values": []}


def within(end) -> None:
    """F1: the hook's deadline as a `time.monotonic()` value, or None outside a hook."""
    _END[:] = [] if end is None else [float(end)]


def bound() -> float:
    """The child's bound: gitinfo's 5 s, and inside a hook its remaining time less HOOK_MARGIN."""
    if not _END:
        return BOUND
    return min(BOUND, _END[0] - time.monotonic() - HOOK_MARGIN)


def kill_live() -> None:
    """F1: kill each child alive with its group (the hook's cut and TERM call it). Never raises."""
    for pid in list(_LIVE):
        try:
            os.killpg(pid, signal.SIGKILL)
        except Exception:                               # noqa: BLE001 - a cut never raises
            pass


_CUTS = {getattr(signal, n) for n in ("SIGALRM", "SIGTERM") if hasattr(signal, n)}


def _start(argv):
    """The child, entered in _LIVE with the cut's signals held, so a cut never meets a child it
    does not know; OSError as Popen raises it. In a guard's process (guardproc) it starts in the
    guard's group, which the hook ends whole, instead of a session of its own."""
    try:
        held = signal.pthread_sigmask(signal.SIG_BLOCK, _CUTS)
    except Exception:                                   # noqa: BLE001 - no mask: as it is
        held = None
    try:
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                 errors="replace", start_new_session=not guardproc.held())
        _LIVE.add(child.pid)
        return child
    finally:
        if held is not None:
            try:
                signal.pthread_sigmask(signal.SIG_SETMASK, held)
            except Exception:                           # noqa: BLE001
                pass


def _read(folder: str):
    argv = [sys.executable or "/usr/bin/python3", "-I", "-S", "-c", _CHILD, _LIB, folder]
    limit = bound()
    if limit <= 0:                                      # F1: no time left to ask in
        return _failed(folder, "timeout")
    try:
        child = _start(argv)
    except OSError as e:
        return _failed(folder, _one_line(e))
    try:
        out, err = child.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        try:
            if guardproc.held():
                child.kill()        # what it started ends with the hook's group
            else:
                os.killpg(child.pid, signal.SIGKILL)
        except OSError:
            pass
        child.communicate()
        return _failed(folder, "timeout")
    finally:
        _LIVE.discard(child.pid)
    if child.returncode != 0:
        return _failed(folder, _one_line(err) if err.strip() else f"exit {child.returncode}")
    try:
        got = json.loads(out)
        a = got["answer"]
        if a is None:
            return None
        if a.get("state") not in ("own", "out", "unset", "broken"):
            return _failed(folder, f"state {a.get('state')!r}")
        recs = a.get("records")                         # F5: an absolute path, or none
        if not (recs is None and a["state"] != "out"
                or isinstance(recs, str) and os.path.isabs(recs)):
            return _failed(folder, _one_line(f"records is not an absolute path: {recs!r}"))
        a = dict(a)
        a["values"] = [str(v) for v in got.get("values") or []]
        return a
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return _failed(folder, _one_line(e))


def answer(folder) -> dict | None:
    """The object for `folder`, or None where it is in no git checkout; one read a folder."""
    if not isinstance(folder, (str, os.PathLike)) or not str(folder):
        return None
    try:
        key = os.path.realpath(folder)
        if not os.path.isdir(key):
            return None
        if key not in _ANSWERS:
            _ANSWERS[key] = _read(key)
        return _ANSWERS[key]
    except Exception as e:                              # noqa: BLE001 - never raises
        return _failed(str(folder), _one_line(e))


def state(a: dict | None) -> str:
    """`own` (also for None, the pin), `out`, `unset` or `broken` (FAILED reads as broken)."""
    if a is None:
        return "own"
    s = a.get("state")
    return "broken" if s == FAILED else s if s in ("own", "out", "unset", "broken") else "broken"


def failed(a: dict | None) -> bool:
    """Review 1's F1 and F4: the read got no usable answer (a timeout, a fault, garbage)."""
    return isinstance(a, dict) and a.get("state") == FAILED


def folder(a: dict | None, d: str) -> str | None:
    """The charter folder `d` under `out`'s records (an absolute `d` stands); None elsewhere."""
    if state(a) != "out" or not a.get("records"):
        return None
    return os.path.join(a["records"], d)


def _work_top(cwd) -> str | None:
    """The work tree `cwd` stands in, by the `.git` entry its top holds; no process."""
    d = os.path.realpath(cwd)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def _under_ids(path: str, ids: set):
    """True where `path`, its nearest existing folder or a folder above it up to the root is
    the same file as one of `ids` (device, inode); False where none is; None where no stat
    succeeded all the way up."""
    seen = False
    while True:
        try:
            st = os.stat(path)
            seen = True
            if (st.st_dev, st.st_ino) in ids:
                return True
        except OSError:
            pass
        up = os.path.dirname(path)
        if up == path:
            return False if seen else None
        path = up


def inside(a: dict | None, path, cwd) -> bool:
    """Review 1's F3, rr5b review 1's F2: whether `path` lies in the clone (the main checkout
    the answer names, or the work tree `cwd` stands in), judged by the file system as the
    resolver judges it, never by spelling: its spelled and its real path, and each folder above
    them, are compared with the tops by file identity, so another letter case, a link or the
    data volume's other path reads as inside. A path whose stat fails all the way up, tops
    none of which can be read, and a fault read as inside. Never raises."""
    try:
        tops = [t for t in ((a or {}).get("repo"), _work_top(cwd)) if isinstance(t, str) and t]
        if not tops:
            return False
        ids = set()
        for t in tops:
            try:
                st = os.stat(t)
            except OSError:
                continue
            ids.add((st.st_dev, st.st_ino))
        if not ids:
            return True
        spelled = os.path.abspath(os.path.join(cwd, path))
        said = {_under_ids(p, ids) for p in (spelled, os.path.realpath(spelled))}
        return True in said or said == {None}
    except Exception:                                   # noqa: BLE001 - never raises
        return True


# Packet rr5c R7b: the record names, as the vendored scanner (`scripts/hygiene`'s RECORD_DIRS
# and RECORD_FILES) holds them, each at the root and case-folded; a test holds the two equal.
RECORD_DIRS = ("history/", "design/packets/", "bugs/")
RECORD_FILES = ("HANDOFF.md", "NICE_TO_HAVE.md", "OPEN-QUESTIONS.md", "relay/queue.yaml",
                ".hygiene-live")


def record_name(rel: str) -> bool:
    """Whether `rel`, a path relative to a work tree's top, lies under a record name."""
    folded = rel.replace(os.sep, "/").casefold()
    return ((folded + "/").startswith(tuple(d.casefold() for d in RECORD_DIRS))
            or folded in {f.casefold() for f in RECORD_FILES})


def _shown(v) -> str:
    return _CONTROL.sub(lambda m: "\\u%04x" % ord(m.group()), str(v))


def line(a: dict | None) -> str:
    """The one line of `unset` and `broken`: the key to set, and for `broken` its value and the
    reason; "" in `own` and `out`."""
    s = state(a)
    if failed(a):                                       # F4: no key to set; git gave no answer
        return (f"{KEY} was not read: git did not answer "
                f"(reason {_shown(a.get('why'))}); the records folder is unknown this time")
    if s == "unset":
        return (f"this repo keeps its records outside its clone and {KEY} is not set; "
                f"set it: {SET_LINE}")
    if s == "broken":
        vals = ", ".join(_shown(v) for v in a.get("values") or []) or "(unread)"
        return (f"{KEY} does not resolve (value {vals}; reason {_shown(a.get('why'))}); "
                f"set it: {SET_LINE}")
    return ""
