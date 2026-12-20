"""The places of a provider's server: one for each turn it serves at a time (design/64 4.5).

Every turn of a worker on an endpoint, a mend turn too, holds one of its provider's
`max_concurrency` places from before its process starts until its process group has ended. A place
is a kernel lock (`flock`) on a file of the lane's own, so every lane of this account shares the
places and a killed lane gives its own back by itself. A server is a scheme, a host and a port, as
the url writes them: `localhost` and `127.0.0.1` are two. The router's limit is in its own process,
and the two do not add up.

`<state>/places/`, 0700, holds for each server `<digest>.gate`, held while its places are counted,
and `<digest>.1`, `.2` and so on, one a place. A lane counts every place held, whichever job's
limit it was taken under, and takes one only where fewer than its own limit are. A file there that
is a link, another kind of file, another account's or one with a second name is refused
(`place.file`), and none is ever removed.

The lock is held by the lane and by a keeper, a process outside the wall that shares the open file.
A lane killed with SIGKILL leaves its worker for up to the watcher's grace (`run.WATCHER`); the
keeper then holds the place until that worker's group has ended, so no new worker starts beside it.
"""
import collections
import fcntl
import hashlib
import os
import re
import signal
import stat
import subprocess
import sys
import threading
import time

FOLDER = "places"
POLL_SEC = 0.1      # how often a turn that waits looks again, and reads the stop
# What the keeper adds to the watcher's grace for a turn whose process no record names yet.
MARGIN_SEC = 2

# argv: the turn's run.json, the process its record named before this turn, the seconds to wait
# where it names no new one. A byte on stdin: the lane gave the place back. Its end: the lane is
# gone, so the place is held until the group of the worker it left has ended.
KEEPER = r"""
import json, os, sys, time
path, was, most = sys.argv[1], sys.argv[2], time.time() + float(sys.argv[3])
while not os.read(0, 1):
    try:        # the worker writes that folder: no link is followed and no FIFO waited on
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd) as f:
            rec = json.load(f)
        pid = rec["pid"] if "%s %s" % (rec["pid"], rec["pid_started"]) != was else None
    except (OSError, ValueError, KeyError, TypeError):
        pid = None
    try:
        if pid is None and time.time() > most:
            break
        if pid is not None:
            os.killpg(int(pid), 0)
    except (OSError, ValueError):
        break
    time.sleep(0.1)
"""


class PlaceError(Exception):
    """A place that cannot be taken safely; `code` and `fields` as a fan-out's refusal has them."""

    def __init__(self, code, **fields):
        Exception.__init__(self, code)
        self.code, self.fields = code, fields


def server(endpoint):
    """The scheme, host and port of an endpoint's url, the port its scheme's own where none is
    written."""
    import agents_providers as table
    u = table.split(endpoint.url)
    host = (u.hostname or "").lower().rstrip(".")
    return "%s://%s:%d" % (u.scheme, host, table.port_of(u) or (443 if u.scheme == "https" else 80))


def _bad(path, why):
    return PlaceError("place.file", path=path, why=why)


class Places:
    """The places one job takes, for every thread of its lane."""

    def __init__(self, state):
        self.folder = os.path.join(state, FOLDER)
        self.lock = threading.Lock()
        self.lines = collections.defaultdict(collections.deque)     # who waits, a server each

    # -- the files --------------------------------------------------------
    def _dir(self):
        """The folder, opened: made 0700 where there is none, refused where it is not the lane's."""
        try:
            os.makedirs(os.path.dirname(self.folder), mode=0o700, exist_ok=True)
            try:
                os.mkdir(self.folder, 0o700)
            except FileExistsError:
                pass
            fd = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as e:
            raise _bad(self.folder, e.strerror or type(e).__name__)
        st = os.fstat(fd)
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o022:
            os.close(fd)
            raise _bad(self.folder, "a folder another account owns or may write")
        return fd

    def _open(self, at, name):
        """A lock's file, made where there is none."""
        path = os.path.join(self.folder, name)
        try:
            fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600,
                         dir_fd=at)
        except OSError as e:
            raise _bad(path, e.strerror or type(e).__name__)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid():
            os.close(fd)
            raise _bad(path, "not a regular file of this account's with one name")
        return fd

    def check(self, servers):
        """Refuse, before a job starts, what `take` would refuse at its first turn."""
        at = self._dir()
        try:
            for key in servers:
                for name in [_name(key) + ".gate", _name(key) + ".1"] + self._names(at, key):
                    os.close(self._open(at, name))
        finally:
            os.close(at)

    def _names(self, at, key):
        rule = re.compile(re.escape(_name(key)) + r"\.[1-9][0-9]*\Z")
        return sorted((n for n in os.listdir(at) if rule.match(n)),
                      key=lambda n: int(n.rpartition(".")[2]))

    def _try(self, key, most):
        """The open, locked file of a free place, or None where `most` are held or another lane
        is counting."""
        at = self._dir()
        gate = mine = None
        try:
            gate = self._open(at, _name(key) + ".gate")
            if not _flock(gate):
                return None
            held, names = 0, self._names(at, key)
            for name in names:
                fd = self._open(at, name)
                if not _flock(fd):
                    held += 1
                elif mine is None:
                    mine = fd
                    continue
                os.close(fd)
            if held >= most:
                return None
            if mine is None:        # every file there is held: one more, at the lowest free number
                free = next(n for n in range(1, len(names) + 2)
                            if "%s.%d" % (_name(key), n) not in names)
                mine = self._open(at, "%s.%d" % (_name(key), free))
                if not _flock(mine):
                    return None
            got, mine = mine, None
            return got
        finally:
            for fd in (mine, gate, at):
                if fd is not None:
                    os.close(fd)

    # -- a place ----------------------------------------------------------
    def take(self, key, most, *, record, stop, waiting=None):
        """A `Place` for one turn, or None on a stop, which ends the wait at once. The turns of
        this lane that wait for one server take its places in the order they came. `waiting()` is
        called once, where a second look finds none either. `record` is the turn's run.json."""
        me, tries = object(), 0
        with self.lock:
            line = self.lines[key]
            line.append(me)
        try:
            while not stop.is_set():
                with self.lock:
                    first = line[0] is me
                fd = self._try(key, most) if first else None
                if fd is not None:
                    return Place(fd, record)
                tries += 1      # the first miss may be a neighbour's count, over in a moment
                if tries == 2 and waiting is not None:
                    waiting()
                stop.wait(POLL_SEC if tries > 1 else POLL_SEC / 5)
            return None
        finally:
            with self.lock:
                line.remove(me)


class Place:
    """One held place, its keeper started: `free` gives it back."""

    def __init__(self, fd, record):
        from apilane import run
        self.fd, self.record = fd, record
        self.was = _process(record)
        try:
            self.keeper = subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", KEEPER, record, "%s %s" % self.was,
                 "%g" % (run.GRACE_SEC + MARGIN_SEC)], stdin=subprocess.PIPE, env={}, cwd="/",
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                pass_fds=(fd,))
        except OSError as e:
            os.close(fd)        # with none, a killed lane would free the place under its worker
            raise PlaceError("place.keeper", why=e.strerror or type(e).__name__)

    def free(self):
        """Give the place back once the turn's process group has ended: what the worker left
        running in its group is ended first, so none of it is beside the next worker."""
        from apilane import run
        if self.fd is None:
            return
        try:
            pid, started = _process(self.record)
            if pid is not None and (pid, started) != self.was:
                _end(pid, run.GRACE_SEC)
        finally:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)     # the keeper's share of it too
            finally:
                os.close(self.fd)
                self.fd = None
                try:
                    self.keeper.communicate(b"x")
                except (OSError, ValueError):
                    pass


def _name(key):
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def _flock(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _process(record):
    """(pid, its start time) as a run.json names them, (None, None) where none does."""
    from apilane import runs
    rec = runs._read_own(record) or {}
    pid = rec.get("pid")
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 1:
        return None, None
    return pid, rec.get("pid_started")


def _end(group, grace):
    """End what is left of a process group: TERM, the grace, KILL, and the group's own end."""
    for sig, sec in ((signal.SIGTERM, grace), (signal.SIGKILL, grace)):
        try:
            os.killpg(group, sig)
            end = time.monotonic() + sec
            while time.monotonic() < end:
                os.killpg(group, 0)
                time.sleep(0.02)
        except OSError:
            return
