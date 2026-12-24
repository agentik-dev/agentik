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
keeper then holds the place until that worker's group has ended, so no new worker starts beside it,
and ends what is still in the group `MARGIN_SEC` after the grace. No place is held for good.
"""
import collections
import errno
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
OPEN_TRIES = 50     # of a lock's file that another process makes at the same moment
POLL_SEC = 0.1      # how often a turn that waits looks again, and reads the stop
# What the keeper adds to the watcher's grace before it acts, so the watcher's own KILL comes first.
MARGIN_SEC = 2

# argv: the seconds from the lane's end to the KILL, or to the place's end where no group was told.
# stdin, the lane's alone: the process group of the turn's worker, a space, its leader's start time
# as `proc.started` prints it, and a newline, once it is started; then a byte, where the lane gave the place back. Its end: the lane is gone, so whoever
# is left in that group after those seconds is ended with KILL, and the place goes with the group's
# end, or after as many seconds again where even that ends nothing. It reads no file, since the
# worker may write its run folder.
# It cannot end a stranger: the kernel gives a group's number to no new process while one of the
# group lives, and the keeper looks every 0.1 s from the moment it is told. A group it once saw
# gone is never signalled, and no number comes round again between two looks. Before its KILL it
# reads the start time of the process with the group's number, where there is one (S3): another
# than the one told, it signals nothing and gives the place back. Where the lane read no start time,
# since the leader had gone, only a number that no process has is the group's.
KEEPER = r"""
import os, select, sys, time
wait, group, lives, got, known = float(sys.argv[1]), 0, False, b"-", b""
def mine():
    # S3: the process of the group's number, where there is one, has the start time told; with
    # none, the group's number is given to no new process while one of the group lives
    import subprocess
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(group)], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=10,
                           env={"PATH": "/bin:/usr/bin", "LC_ALL": "C", "TZ": "UTC"})
    except Exception:
        return False
    now = b" ".join(r.stdout.split())
    return now == known if r.returncode == 0 and now else r.returncode == 1 and not now
def look():
    try:
        os.killpg(group, 0)
        return True
    except OSError:
        return False
while got and not got.endswith(b"x"):
    if select.select([0], [], [], 0.1 if lives else None)[0]:
        got = os.read(0, 64)
        if got.strip(b"x\n"):
            told = got.strip(b"x\n").split(b" ", 1)
            group, known = int(told[0]), b" ".join(told[1:]).strip()
            lives = True
    lives = lives and look()
if not got:
    end, killed = time.monotonic() + wait, False
    while lives or not group:
        if time.monotonic() >= end:
            if killed or not group or not mine():
                break
            try:
                os.killpg(group, 9)
            except OSError:
                break
            end, killed = time.monotonic() + wait, True
        time.sleep(0.1)
        lives = lives and look()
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
        """A lock's file, made where there is none. On macOS the open fails with ENOENT where
        another process makes the file at that moment, so it is then tried again."""
        path = os.path.join(self.folder, name)
        for left in reversed(range(OPEN_TRIES)):
            try:
                fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600,
                             dir_fd=at)
                break
            except OSError as e:
                if e.errno != errno.ENOENT or not left:
                    raise _bad(path, e.strerror or type(e).__name__)
                time.sleep(0.001)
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
    def take(self, key, most, *, stop, waiting=None):
        """A `Place` for one turn, or None on a stop, which ends the wait at once. The turns of
        this lane that wait for one server take its places in the order they came. `waiting()` is
        called once, where a second look finds none either."""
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
                    return Place(fd)
                tries += 1      # the first miss may be a neighbour's count, over in a moment
                if tries == 2 and waiting is not None:
                    waiting()
                stop.wait(POLL_SEC if tries > 1 else POLL_SEC / 5)
            return None
        finally:
            with self.lock:
                line.remove(me)


class Place:
    """One held place, its keeper started: `began` is told the turn's process, the group's leader,
    and `free` gives the place back."""

    def __init__(self, fd):
        from apilane import run
        self.fd, self.child = fd, None
        try:
            self.keeper = subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", KEEPER, "%g" % (run.GRACE_SEC + MARGIN_SEC)],
                stdin=subprocess.PIPE, env={}, cwd="/", bufsize=0, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=(fd,))
        except OSError as e:
            os.close(fd)        # with none, a killed lane would free the place under its worker
            raise PlaceError("place.keeper", why=e.strerror or type(e).__name__)

    def began(self, child):
        """The turn's worker is started, the leader of its process group: kept here, and told to
        the keeper in one write, so it has the whole of it or none."""
        from apilane import proc
        self.child = child
        try:
            self.keeper.stdin.write(b"%d %s\n" % (child.pid, (proc.started(child.pid) or "")
                                                   .encode()))
        except OSError:     # the keeper is gone; the turn runs on
            pass

    def free(self):
        """Give the place back once the turn's process group has ended: what the worker left
        running in its group is ended first, so none of it is beside the next worker."""
        from apilane import run
        if self.fd is None:
            return
        try:
            if self.child is not None:
                _end(self.child, run.GRACE_SEC)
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


def group_of(child):
    """The child's process group, or None where nothing of it is left. Once the child is reaped, a
    process with its number is another's, since a group's number goes to no new process while one
    of the group lives."""
    if child.returncode is not None:
        try:
            os.kill(child.pid, 0)
            return None
        except ProcessLookupError:
            pass
        except OSError:
            return None
        try:
            os.killpg(child.pid, 0)
        except OSError:
            return None
    return child.pid


def _end(child, grace):
    """End what is left of a child's process group: TERM, the grace, KILL, and the group's own
    end."""
    group = group_of(child)
    if group is None:
        return
    for sig, sec in ((signal.SIGTERM, grace), (signal.SIGKILL, grace)):
        try:
            os.killpg(group, sig)
            end = time.monotonic() + sec
            while time.monotonic() < end:
                child.poll()        # a leader not yet reaped would count as one of its group
                os.killpg(group, 0)
                time.sleep(0.02)
        except OSError:
            return
