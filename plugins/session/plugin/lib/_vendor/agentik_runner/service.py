"""agentik_runner.service: the process for one service session on the stream host.

One loop, one thread (design/53 section 4, the supervisor's list): it starts `claude -p` with
streamed input, with `stream_host`'s argument list and environment, in a session of its own;
keeps the child's output in the home folder's stream file; writes a message when the session
is idle; restarts it at a CHECKPOINT or EXIT line under the cap, the floor, the settle time and
the hold; and stops it. It has no verb, starts nothing under launchd and reads no file of a
session plugin or an inbox: the work, the hold and the stop are callables the consumer passes.
Everything it does to the world goes through `ServiceEffects`, which a test replaces.
"""

from __future__ import annotations

import dataclasses
import errno
import fcntl
import json
import os
import select
import signal
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import Any, NamedTuple, Protocol

from . import stream_host as sh
from .process import ProcessEffects, exit_status

# The launcher's guards, as the session plugin's chain has them (its DEFAULTS and the held
# respawn's ceiling), the stop's grace, and the wait for a start's `init` (review 1, N1).
DEFAULTS = {"settle": 60, "hold_max": 0, "floor": 600, "cap": 40, "grace": 30, "init_wait": 300}
DAY = 86400
EXCERPT = 4096                 # characters of a written message kept in the record
READ_SIZE = 64 * 1024          # bytes a pipe read or write takes at once
DRAIN_LIMIT = 64 * 1024 * 1024  # bytes after exit, even if another writer inherited the pipe
SEPARATOR = "\n\n"             # between texts joined into one message
# The home folder's files besides each session's `<id>.stream.jsonl` and `<id>.stderr`.
RECORD = "record.jsonl"
STATE = "state.json"
LOCK = "lock"
STATES = ("starting", "idle", "busy", "closing", "held", "stopped")
# The first failing reason of a held restart, in the order they are read; `record` is a start
# whose line could not be written to the record, so no child was started (review 1, B1).
HELD_REASONS = ("unanswered", "settle", "hold", "floor", "cap", "record")
GROUP_WAIT = 2.0               # seconds, at most `grace`, between the group's SIGTERM and SIGKILL
# Where `os.waitid` is (Linux under the 3.9 floor; macOS only from 3.13), the child's end is
# seen with WNOWAIT and it is reaped after its group's signals, so its zombie holds the id.
_WAITID = hasattr(os, "waitid") and hasattr(os, "WNOWAIT")
SIGNALS: dict[int, str] = {signal.SIGTERM: "terminated", signal.SIGINT: "interrupted", signal.SIGHUP: "hangup"}


class ServiceError(ValueError):
    """A configuration refused, or a home folder another process holds."""


@dataclass(frozen=True)
class ServiceSettings:
    """The host's configuration and the process's own: the child's folder (`cwd`), the home
    folder, the first message of every start (`prompt`), the guards and the stop's grace in
    seconds, and the loop's poll interval. The first start runs `host.session_id`; each
    restart takes a new id from the seam."""
    host: sh.ServiceConfig
    cwd: str
    home: str
    prompt: str
    program: str = "claude"
    settle: float = DEFAULTS["settle"]
    hold_max: float = DEFAULTS["hold_max"]
    floor: float = DEFAULTS["floor"]
    cap: int = DEFAULTS["cap"]
    grace: float = DEFAULTS["grace"]
    init_wait: float = DEFAULTS["init_wait"]
    poll: float = 0.5


class Outcome(NamedTuple):
    reason: str               # the consumer's stop reason, a signal's name, `ended`, `crash` or `stalled`
    status: int | None        # the child's status as `process.exit_status` gives it


def _seconds(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def check(s: ServiceSettings) -> None:
    """Raise ServiceError (or StreamHostError for the host's part), naming the value."""
    sh.check(s.host)
    for name in ("cwd", "home", "program"):
        v = getattr(s, name)
        if not isinstance(v, str) or not v or "\x00" in v:
            raise ServiceError(f"{name} {v!r}: not a path")
    try:
        sh.message(s.prompt)
    except sh.StreamHostError as e:
        raise ServiceError(f"prompt: {e}; every start writes the prompt first") from None
    for name in ("settle", "hold_max", "floor", "grace"):
        if not _seconds(getattr(s, name)):
            raise ServiceError(f"{name} {getattr(s, name)!r}: not a count of seconds")
    for name in ("poll", "init_wait"):
        if not _seconds(getattr(s, name)) or not getattr(s, name) > 0:
            raise ServiceError(f"{name} {getattr(s, name)!r}: not a positive count of seconds")
    if isinstance(s.cap, bool) or not isinstance(s.cap, int) or s.cap < 1:
        raise ServiceError(f"cap {s.cap!r}: not a positive whole number")


def _regular(path: str) -> bool:
    """Whether the path is absent or a regular file, read without following a link."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except FileNotFoundError:
        return True


def _not_regular(path: str) -> OSError:
    return OSError(errno.EINVAL, "not a regular file, never opened", path)


def _private(path: str, flags: int, create: bool = True) -> int:
    """A descriptor on a regular file for the user alone: created 0600, an existing one
    narrowed to 0600; a symbolic link, a FIFO, a directory or a device is refused before any
    open (review 2, N2 and N3), and again on the descriptor, so no open waits on a FIFO."""
    if not _regular(path):
        raise _not_regular(path)
    fd = os.open(path, flags | (os.O_CREAT if create else 0) | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise _not_regular(path)
        if create:
            os.fchmod(fd, 0o600)
    except OSError:
        os.close(fd)
        raise
    return fd


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if not written:
            raise OSError(errno.EIO, "write made no progress")
        view = view[written:]


class _Cursor(NamedTuple):
    device: int
    inode: int
    size: int
    modified: int
    complete: bool


class ServiceEffects(ProcessEffects):
    """The clock, the child and its pipes, the signals and the files, behind one seam."""

    def start(self, argv, env, cwd, stderr_path):
        """The child with input and output piped, standard error appended to the file, in a
        session of its own, so a signal to the supervisor's group is not the child's."""
        err = _private(stderr_path, os.O_WRONLY | os.O_APPEND)
        try:
            proc = subprocess.Popen(list(argv), env=env, cwd=cwd, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=err, bufsize=0,
                                    start_new_session=True, close_fds=True)
        finally:
            os.close(err)
        os.set_blocking(proc.stdin.fileno(), False)
        return proc

    def read(self, proc, timeout: float):
        """Output bytes; None when nothing came within `timeout`; b"" at the end of output."""
        try:
            ready, _, _ = select.select([proc.stdout], [], [], max(0.0, timeout))
        except (OSError, ValueError):
            return b""
        if not ready:
            return None
        try:
            return os.read(proc.stdout.fileno(), READ_SIZE)
        except BlockingIOError:
            return None
        except (OSError, ValueError):
            return b""

    def write(self, proc, data: bytes):
        """The bytes the child's input took, never blocking; None once the input is closed."""
        try:
            return os.write(proc.stdin.fileno(), data[:READ_SIZE])
        except BlockingIOError:
            return 0
        except (OSError, ValueError):
            return None

    def close_input(self, proc) -> None:
        try:
            proc.stdin.close()
        except OSError:
            pass

    def poll(self, proc):
        """The child's status once it has ended, else None. Where `os.waitid` is, the child is
        not reaped here: its zombie keeps its id, and so its group's, until `release`."""
        if not _WAITID or proc.returncode is not None:
            return proc.poll()
        try:
            info = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return proc.poll()
        if info is None:
            return None
        return -info.si_status if info.si_code in (os.CLD_KILLED, os.CLD_DUMPED) else info.si_status

    def wait(self, proc, timeout: float):
        if not _WAITID:
            return super().wait(proc, timeout)
        end = time.monotonic() + max(0.0, timeout)
        while True:
            rc = self.poll(proc)
            if rc is not None or time.monotonic() >= end:
                return rc
            time.sleep(min(0.01, max(0.0, end - time.monotonic())))

    def kill_group(self, proc, sig: int) -> None:
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def group_alive(self, proc) -> bool:
        """Whether the child's group has a member; one that is not this user's counts as none."""
        try:
            os.killpg(proc.pid, 0)
        except (ProcessLookupError, PermissionError):
            return False
        return True

    def release(self, proc) -> None:
        for f in (proc.stdin, proc.stdout):
            try:
                f.close()
            except OSError:
                pass
        proc.poll()                  # the reap, where `poll` only looked

    def trap(self, handler):
        return {sig: signal.signal(sig, handler) for sig in SIGNALS}

    def untrap(self, previous) -> None:
        for sig, handler in previous.items():
            signal.signal(sig, handler)

    def makedirs(self, path: str) -> None:
        if os.path.islink(path):
            raise ServiceError(f"home {path}: a symbolic link, refused")
        os.makedirs(path, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)

    def lock(self, path: str):
        """An open descriptor holding the lock, or None where another holds it."""
        fd = _private(path, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return None
        return fd

    def unlock(self, fd) -> None:
        os.close(fd)

    def append(self, path: str, data: bytes) -> None:
        fd = _private(path, os.O_WRONLY | os.O_APPEND)
        try:
            _write_all(fd, data)
        finally:
            os.close(fd)

    def append_line(self, path: str, data: bytes) -> None:
        """One line appended with one write; where the file's last byte is not a line feed (a
        line cut short), one goes first, so the new line stands alone (review 2, N6). A short
        write raises: the line is not counted as written."""
        fd = _private(path, os.O_RDWR | os.O_APPEND)
        try:
            size = os.fstat(fd).st_size
            if size and os.pread(fd, 1, size - 1) != b"\n":
                data = b"\n" + data
            if os.write(fd, data) != len(data):
                raise OSError(errno.EIO, "a short write", path)
        finally:
            os.close(fd)

    def regular(self, path: str) -> bool:
        """Whether the path is absent or a regular file (a link is not), looked at, not opened."""
        return _regular(path)

    def replace(self, path: str, data: bytes) -> None:
        """The file replaced whole: written beside it, then renamed over it."""
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".state-")
        try:
            try:
                _write_all(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, path)
        except OSError:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            raise

    def record_tail(self, path: str, previous: _Cursor | None):
        """Read only appended lines of the locked home's record. Rebuild after a
        replacement, truncation, same-size edit or continuation of a cut line."""
        try:
            fd = _private(path, os.O_RDONLY, create=False)
        except FileNotFoundError:
            return None, True, ""
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(fd)
            if previous and (previous.device, previous.inode) == (st.st_dev, st.st_ino):
                if (previous.size, previous.modified) == (st.st_size, st.st_mtime_ns):
                    return previous, False, ""
                if previous.complete and previous.size < st.st_size:
                    f.seek(previous.size)
            reset = f.tell() == 0
            data = f.read()
            if f.tell() != st.st_size:
                raise OSError(errno.EIO, "record changed during read", path)
        cursor = _Cursor(st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
                         not data or data.endswith(b"\n"))
        return cursor, reset, data.decode("utf-8")

    def read_text(self, path: str):
        """The file's text; None where it does not exist. Any other fault raises, and a path
        that is not a regular file (a link, a FIFO, a directory) raises before any open."""
        try:
            fd = _private(path, os.O_RDONLY, create=False)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, encoding="utf-8") as f:
            return f.read()


class _Child(Protocol):
    pid: int


@dataclass
class _Pending:
    remaining: int
    fields: dict[str, Any]


class Service:
    """One service session's loop. `work()` gives the texts that came in (asked only when the
    session is idle and no restart is armed); `hold()` and `stop()` give a reason or None.
    `run()` returns an Outcome; with `trap`, SIGTERM, SIGINT and SIGHUP end it too."""

    def __init__(self, settings: ServiceSettings, work, hold=None, stop=None, effects=None,
                 trap: bool = False):
        check(settings)
        self.s = settings
        self.work = work
        self.hold = hold
        self.stop = stop
        self.fx = effects if effects is not None else ServiceEffects()
        self.trap = trap
        self.proc: _Child | None = None
        self.sid = settings.host.session_id
        self.predecessor: str | None = None
        self.started: float | None = None
        self.reader: sh.StreamReader | None = None
        self.count = 0                # messages written and not seen answered
        self.inited = False
        self.armed: float | None = None
        self.last_event: float | None = None
        self.out = bytearray()        # message bytes the child's input has not taken yet
        self.pending: list[_Pending] = []
        self.cost_before = 0.0
        self.cost = 0.0
        self.faults = 0               # failed record, stream or snapshot writes
        self.group_done = False       # the ended child's group signalled
        self.input_closed = False     # the child's input found closed while it lives (B5)
        self._signal: int | None = None
        self._held: tuple[str, str | None] | None = None
        self._state: dict[str, Any] | None = None
        self._cursor: _Cursor | None = None
        self._attempts: list[tuple[float, bool]] = []
        self._latest: dict[str | None, int] = {}

    def path(self, name: str) -> str:
        return os.path.join(self.s.home, name)

    # ---- the loop -------------------------------------------------------------------------

    def run(self) -> Outcome:
        self.fx.makedirs(self.s.home)
        lock = self.fx.lock(self.path(LOCK))
        if lock is None:
            raise ServiceError(f"home {self.s.home}: its lock is held by another process")
        previous = self.fx.trap(self._on_signal) if self.trap else None
        try:
            return self._loop()
        finally:
            try:
                if self.proc is not None:            # an error left the child: stop it
                    self._stop_child()
            finally:
                if previous is not None:
                    self.fx.untrap(previous)
                self.fx.unlock(lock)

    def _on_signal(self, signum, _frame) -> None:
        if self._signal is None:
            self._signal = signum

    def _loop(self) -> Outcome:
        while True:
            why = self._stop_reason()
            if why is not None:
                return self._stopped(why)
            if self.proc is None:
                held = self._start_guard(self.fx.now())
                if not held and not self._record("start", session_id=self.sid, predecessor=self.predecessor):
                    held = ("record", None)
                if held:
                    self._hold(held)
                    self.fx.sleep(self.s.poll)
                    continue
                outcome = self._spawn(self.sid)
                if outcome is not None:
                    return outcome
                continue
            rc = self._pump(self.s.poll, write=True)
            if rc is not None:
                return self._ended(rc)
            if self.input_closed:                      # B5: it can take no message; no successor
                status = self._stop_child()
                self._record("child_exit", reason="input_closed", status=status)
                self._set("stopped", "input_closed")
                return Outcome("input_closed", status)
            assert self.started is not None
            if not self.inited and self.fx.now() - self.started >= self.s.init_wait:
                status = self._stop_child()            # N1: no `init`; no successor
                self._record("child_exit", reason="stalled", status=status)
                self._set("stopped", "stalled")
                return Outcome("stalled", status)
            if self.armed is not None:
                held = self._restart_guard(self.fx.now())
                if held:
                    self._hold(held)
                    continue
                why = self._stop_reason()
                if why is not None:
                    return self._stopped(why)
                outcome = self._restart()
                if outcome is not None:
                    return outcome
                continue
            if self.inited and self.count == 0 and not self.out and not self.input_closed:
                # Polling can finish a turn after a stop arrived. Asking for work can
                # acknowledge a delivery, so check before calling the queue owner.
                why = self._stop_reason()
                if why is not None:
                    return self._stopped(why)
                texts = self.work()
                if texts:
                    self._write(list(texts))
            self._set("busy" if self.count else "idle" if self.inited else "starting")

    def _stopped(self, why: str, status: int | None = None) -> Outcome:
        if self.proc is not None:
            status = self._stop_child()
        self._record("stop", reason=why, status=status)
        self._set("stopped", why)
        return Outcome(why, status)

    def _stop_reason(self):
        if self._signal is None and self.stop is not None:
            why = self.stop()
            if why:
                return str(why)
        # A signal can arrive while the callback is reading its stop request.
        if self._signal is not None:
            return SIGNALS.get(self._signal, "signal %d" % self._signal)
        return None

    # ---- the guards (R5) ------------------------------------------------------------------

    def _starts(self, now: float) -> tuple[int, float | None] | None:
        """(the record's starts from 24 hours before now on, its last start's time not later
        than now), or None where the record cannot be read; a line that is no JSON object is
        skipped."""
        try:
            cursor, reset, text = self.fx.record_tail(self.path(RECORD), self._cursor)
        except (OSError, ValueError):
            return None
        starts, last = self._attempts, self._latest
        if reset:
            starts.clear()
            last.clear()
        for line in text.splitlines():
            try:
                obj = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(obj, dict):
                continue
            sid = obj.get("session_id")
            if sid is not None and not isinstance(sid, str):
                continue
            if obj.get("kind") == "start" and _seconds(obj.get("at")):
                last[sid] = len(starts)
                starts.append((obj["at"], True))
            elif obj.get("kind") == "not_started" and sid in last:
                index = last.pop(sid)
                starts[index] = (starts[index][0], False)     # N1: no child, not for the cap
        self._cursor = cursor
        # N2: a start dated ahead of now counts for the cap and holds no floor
        return (sum(1 for t, counted in starts if counted and t > now - DAY),
                max((t for t, _ in starts if t <= now), default=None))

    def _start_guard(self, now: float):
        """Every start's guards, the first of a new supervisor process included: the floor
        from the record's last start, then the cap."""
        if not self.fx.regular(self.path(RECORD)):
            return ("record", None)            # review 2, N2 and N3: never opened
        starts = self._starts(now)
        if starts is not None and starts[1] is not None and now - starts[1] < self.s.floor:
            return ("floor", None)
        if starts is None or starts[0] >= self.s.cap:
            return ("cap", None)
        return None

    def _restart_guard(self, now: float):
        assert self.last_event is not None and self.armed is not None and self.started is not None
        if self.count:
            return ("unanswered", None)
        if now - self.last_event < self.s.settle:
            return ("settle", None)
        if self.hold is not None and not (self.s.hold_max > 0 and now - self.armed >= self.s.hold_max):
            why = self.hold()
            if why:
                return ("hold", str(why))
        if now - self.started < self.s.floor:
            return ("floor", None)
        if not self.fx.regular(self.path(RECORD)):
            return ("record", None)
        starts = self._starts(now)
        if starts is None or starts[0] >= self.s.cap:
            return ("cap", None)
        return None

    def _hold(self, held) -> None:
        if held != self._held:
            self._record("held", reason=held[0], detail=held[1])
            self._held = held
        self._set("held", held[0], held[1])

    # ---- the child ------------------------------------------------------------------------

    def _spawn(self, sid: str, status: int | None = None) -> Outcome | None:
        """Start a reserved child unless stopped. Retain the predecessor's
        identity and exit status if the reservation is cancelled."""
        host = dataclasses.replace(self.s.host, session_id=sid)
        argv = sh.argv(host, program=self.s.program)
        env = sh.environment(self.fx.environ(), host)
        why = self._stop_reason()
        if why is not None:
            self._record("not_started", session_id=sid, why=why)
            return self._stopped(why, status)
        if sid != self.sid:
            self.predecessor, self.sid = self.sid, sid
        try:
            self.proc = self.fx.start(argv, env, self.s.cwd, self.path(self.sid + ".stderr"))
        except OSError as e:
            self.proc = None
            self._record("not_started", session_id=self.sid, why=str(e)[:EXCERPT])
            self._set("stopped", "spawn")
            return Outcome("spawn", None)
        now = self.fx.now()
        self.started = self.last_event = now
        self.reader = sh.StreamReader()
        self.count, self.inited, self.armed, self._held = 0, False, None, None
        self.out, self.pending, self.group_done, self.input_closed = bytearray(), [], False, False
        self.cost_before, self.cost = self.cost_before + self.cost, 0.0
        assert self.proc is not None
        self._record("child_start", session_id=self.sid, pid=self.proc.pid)
        self._write([self.s.prompt])
        self._set("starting")
        return None

    def _restart(self) -> Outcome | None:
        """Reserve a start before stopping the predecessor. A failed reservation
        leaves it alive. Check again for stop after the shutdown grace period."""
        sid = self.fx.uuid()
        if not self._record("start", session_id=sid, predecessor=self.sid):
            self._hold(("record", None))
            return None
        status = self._stop_child()
        self._record("child_exit", reason="restart", status=status)
        return self._spawn(sid, status)

    def _ended(self, rc: int) -> Outcome:
        """The child ended unasked: no successor; the next start is the caller's."""
        self._drop("ended")
        self._finish()
        status = exit_status(rc)
        reason = "ended" if rc == 0 else "crash"
        self._record("child_exit", reason=reason, status=status)
        self._set("stopped", reason)
        return Outcome(reason, status)

    def _finish(self) -> None:
        self._end_group()
        assert self.reader is not None
        self._events(self.reader.close())
        self.fx.release(self.proc)
        self.proc, self.inited = None, False

    def _stop_child(self):
        """R6: input closed; SIGTERM after `grace`; the group's SIGKILL after `grace` more."""
        self._set("closing")
        self._drop("stop")
        self.fx.close_input(self.proc)
        rc = self._await(self.s.grace)
        if rc is None:
            self._record("signal", signal="SIGTERM")
            self.fx.send(self.proc, signal.SIGTERM)
            rc = self._await(self.s.grace)
        if rc is None:
            self._record("signal", signal="SIGKILL")
            self.fx.kill_group(self.proc, signal.SIGKILL)
            rc = self._await(max(self.s.grace, 5.0))
        self._finish()
        return exit_status(rc)

    def _end_group(self) -> None:
        """B3: once the child has ended, its group (its id the child's pid) is sent SIGTERM,
        then SIGKILL after a short wait where a member is left. With `os.waitid` the child is
        not reaped yet; without it this runs at once after the reap, and only while the group
        has a member, which keeps the group's id from any other process or group."""
        if self.group_done:
            return
        self.group_done = True
        if not self.fx.group_alive(self.proc):
            return
        self._record("group", signal="SIGTERM")
        self.fx.kill_group(self.proc, signal.SIGTERM)
        end = self.fx.now() + min(GROUP_WAIT, self.s.grace)
        while self.fx.group_alive(self.proc) and self.fx.now() < end:
            self.fx.sleep(min(self.s.poll, max(0.0, end - self.fx.now())))
        if self.fx.group_alive(self.proc):
            self._record("group", signal="SIGKILL")
            self.fx.kill_group(self.proc, signal.SIGKILL)

    def _await(self, seconds: float):
        end = self.fx.now() + seconds
        while True:
            rc = self._pump(min(self.s.poll, max(0.0, end - self.fx.now())), write=False)
            if rc is not None or self.fx.now() >= end:
                return rc

    def _pump(self, timeout: float, write: bool):
        """One pass on the pipes: the held input written as far as the child takes it, then
        output read for at most `timeout`, kept in the stream file and fed to the reader.
        The child's status where it has ended, its last output read first."""
        if write and self.out:
            n = self.fx.write(self.proc, bytes(self.out))
            if n is None:
                self._drop("input_closed", lower=False)      # B5: the count stays; the loop ends it
                self.input_closed = True
            else:
                del self.out[:n]
                self._delivered(n)
        data = self.fx.read(self.proc, timeout)
        if data:
            self._output(data)
        elif data == b"":
            rc = self.fx.wait(self.proc, timeout)
            if rc is not None:
                self._end_group()
            return rc
        rc = self.fx.poll(self.proc)
        if rc is not None:
            self._end_group()
            remaining = DRAIN_LIMIT
            while data := self.fx.read(self.proc, 0):
                if len(data) > remaining:
                    if remaining:
                        self._output(data[:remaining])
                    self.faults += 1
                    self._record("stream_truncated", session_id=self.sid, limit=DRAIN_LIMIT)
                    break
                self._output(data)
                remaining -= len(data)
        return rc

    def _output(self, data: bytes) -> None:
        try:
            self.fx.append(self.path(self.sid + ".stream.jsonl"), data)
        except OSError:
            self.faults += 1
        assert self.reader is not None
        self._events(self.reader.feed(data))

    def _events(self, events) -> None:
        now = self.fx.now()
        for e in events:
            self.last_event = now
            d = e.data
            if e.kind == "init":
                self.inited = True
            elif e.kind == "turn_end":
                if not d["self_started"]:
                    self.count = max(0, self.count - 1)
                if d["cost_usd"] is not None:
                    self.cost = d["cost_usd"]
                self._record("turn_end", self_started=d["self_started"], origin=d["origin"],
                             subtype=d["subtype"], is_error=d["is_error"], cost_usd=d["cost_usd"])
            elif e.kind == "denied":
                self._record("denied", tool=d["tool"], summary=d["summary"])
            elif e.kind in ("checkpoint", "exit"):
                self._record(e.kind, line=d["line"][:EXCERPT])
                if self.armed is None:
                    self.armed = now

    # ---- delivery (R4) --------------------------------------------------------------------

    def _write(self, texts) -> None:
        """The texts joined in order while they fit one message, the rest as the next; a text
        `message` refuses is recorded and dropped. Written as far as the child takes it now."""
        groups: list[list[str]] = []
        size = 0
        for text in texts:
            try:
                sh.message(text)
            except sh.StreamHostError as e:
                self._record("refused", why=str(e)[:EXCERPT])
                continue
            n = len(text.encode("utf-8", "surrogatepass"))
            if groups and size + len(SEPARATOR) + n <= sh.MESSAGE_LIMIT:
                groups[-1].append(text)
                size += len(SEPARATOR) + n
            else:
                groups.append([text])
                size = n
        for group in groups:
            text = SEPARATOR.join(group)
            data = sh.message(text).encode("ascii")
            self.out += data
            self.count += 1
            fields = dict(length=len(text.encode("utf-8", "surrogatepass")),
                          texts=len(group), text=text[:EXCERPT])
            self.pending.append(_Pending(len(data), fields))
        if groups and self.proc is not None:
            self._pump(0, write=True)

    def _delivered(self, n: int) -> None:
        """`n` more bytes taken by the child: a message's line is written at its last byte."""
        while n and self.pending:
            message = self.pending[0]
            take = min(n, message.remaining)
            message.remaining -= take
            n -= take
            if not message.remaining:
                self._record("message", **self.pending.pop(0).fields)

    def _drop(self, why: str, lower: bool = True) -> None:
        """The bytes the child never took, at a stop, an unasked end or a closed input: one
        `dropped` line with their count and the texts they held; at a stop or an end they leave
        the count, at a closed input they do not (B5: the child is stopped next)."""
        if self.out:
            self._record("dropped", why=why, bytes=len(self.out),
                         texts=sum(m.fields["texts"] for m in self.pending))
            if lower:
                self.count = max(0, self.count - len(self.pending))
        self.out, self.pending = bytearray(), []

    # ---- the record and the state (R3) ----------------------------------------------------

    def _record(self, kind: str, **fields) -> bool:
        """The line appended; False where it could not be written (counted in `faults`)."""
        line = json.dumps(dict({"at": self.fx.now(), "kind": kind}, **fields), sort_keys=False,
                          ensure_ascii=True) + "\n"
        try:
            self.fx.append_line(self.path(RECORD), line.encode("ascii"))
        except OSError:
            self.faults += 1
            return False
        return True

    def _set(self, state: str, reason=None, detail=None) -> None:
        obj = {"session_id": self.sid, "pid": None if self.proc is None else self.proc.pid,
               "started": self.started, "state": state, "reason": reason, "detail": detail,
               "unanswered": self.count, "last_event": self.last_event,
               "cost_usd": round(self.cost_before + self.cost, 6)}
        if obj != self._state:
            try:
                self.fx.replace(self.path(STATE), (json.dumps(obj) + "\n").encode("ascii"))
            except OSError:
                self.faults += 1
            else:
                self._state = obj
