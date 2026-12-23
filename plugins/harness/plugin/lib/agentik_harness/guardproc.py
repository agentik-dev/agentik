"""A PreToolUse hook's deadline, held by a process that does not run the guard (row
s2-hook-timeout-fail-closed R13, R14). The same bytes in the session and the harness component.

A signal handler and a thread both wait for a C call in their own interpreter to end, so neither
can hold a deadline over a guard. `run` forks: the child runs the guard, the parent waits with the
time left and is the only writer to the host, which gets the child's answer whole or the denial.

The child alone reads stdin. Its descriptors 1 and 2 are /dev/null and Python's two streams are in
memory; they go to the parent as frames on one pipe, the exit last, so an answer is whole only
where that frame came. It leads a process group, which the parent ends at a cut and after an
answer, before it reaps the child, so the group's id is never another's. `tell` sends what the
parent may need for a denial or a log row as soon as the child knows it.
"""
import errno
import io
import json
import os
import select
import signal
import sys
import time

GRACE = 0.25        # seconds a denial may take to write: a channel still blocked is left then
CHUNK = 512         # what a descriptor `select` calls writable takes without blocking (PIPE_BUF)
DEADLINE, DIED = "deadline", "died"     # why a call is denied, as `denied` is told it
_ENDS = [getattr(signal, n) for n in ("SIGTERM", "SIGINT", "SIGHUP") if hasattr(signal, n)]
_TO_PARENT = None   # in the guard's process: the pipe's descriptor


def held():
    """Whether this process is a guard's, with a parent that holds its deadline."""
    return _TO_PARENT is not None


def _send(tag, body):
    data = memoryview(tag + len(body).to_bytes(8, "big") + body)
    while data:
        data = data[os.write(_TO_PARENT, data):]


def tell(note):
    """Send the parent `note`, a small dict; nothing outside a guard's process. Never raises."""
    try:
        if held():
            _send(b"n", json.dumps(note).encode("utf-8"))
    except Exception:       # noqa: BLE001 - a note lost costs the denial its words, never the call
        pass


def _high(fd):
    """`fd`, moved past 0 to 2 where a closed standard stream left it one of those."""
    if fd > 2:
        return fd
    import fcntl
    new = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 3)
    os.close(fd)
    return new


def _memory(old):
    return io.TextIOWrapper(io.BytesIO(), encoding=getattr(old, "encoding", None) or "utf-8",
                            errors=getattr(old, "errors", None) or "strict")


def _guard(body, wr):
    """The child: run `body` as a process runs its main, and send what it said and its exit."""
    global _TO_PARENT
    _TO_PARENT = wr
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 1)
    os.dup2(null, 2)
    sys.stdout, sys.stderr = out, err = _memory(sys.stdout), _memory(sys.stderr)
    try:
        code = body()
    except SystemExit as e:
        code = e.code
    except KeyboardInterrupt:
        _send(b"x", b"")
        return
    except BaseException:   # noqa: BLE001 - as the interpreter ends: the traceback, exit 1
        import traceback
        traceback.print_exc()
        code = 1
    if code is not None and not isinstance(code, int):
        print(code, file=sys.stderr)
        code = 1
    for tag, stream in ((b"o", out), (b"e", err)):
        stream.flush()
        _send(tag, stream.buffer.getvalue())
    _send(b"x", str(int(code or 0)).encode())


def _read_note(body):
    try:
        got = json.loads(body)
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def _listen(rd, end, note):
    """(why, code, stdout, stderr): why None for a whole answer, its code None for an interrupt."""
    buf, said = bytearray(), {b"o": b"", b"e": b""}
    while True:
        left = end - time.monotonic()
        if left <= 0:
            return DEADLINE, None, b"", b""
        if not select.select([rd], [], [], left)[0]:
            continue
        got = os.read(rd, 65536)
        if not got:
            return DIED, None, b"", b""
        buf += got
        while len(buf) >= 9 and len(buf) >= 9 + int.from_bytes(buf[1:9], "big"):
            size = int.from_bytes(buf[1:9], "big")
            tag, body = bytes(buf[:1]), bytes(buf[9:9 + size])
            del buf[:9 + size]
            if tag == b"n":
                note.update(_read_note(body))
            elif tag == b"x":
                return None, int(body) if body else None, said[b"o"], said[b"e"]
            else:
                said[tag] = body


def _say(out, err, until):
    """Write both of the host's channels, whichever is ready first; {descriptor: why it was not
    all written}, None where it was still blocked at `until`."""
    todo = {fd: memoryview(data) for fd, data in ((1, out), (2, err)) if data}
    lost = {}
    while todo:
        left = until - time.monotonic()
        if left <= 0:
            lost.update(dict.fromkeys(todo))
            break
        for fd in list(todo):
            try:
                if select.select([], [fd], [], 0 if len(todo) > 1 else left)[1]:
                    todo[fd] = todo[fd][os.write(fd, todo[fd][:CHUNK]):]
            except (OSError, ValueError) as e:
                lost[fd] = getattr(e, "errno", None) or errno.EBADF
                todo[fd] = b""
            if not todo[fd]:
                del todo[fd]
        if len(todo) > 1:
            select.select([], list(todo), [], left)
    return lost


def _end(pid):
    """Kill the guard's group, the guard in it."""
    for kill in (os.killpg, os.kill):
        try:
            kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _reap(pid):
    """Take the killed child's status; one the kernel still holds after GRACE is left to it."""
    until = time.monotonic() + GRACE
    try:
        while os.waitpid(pid, os.WNOHANG)[0] == 0 and time.monotonic() < until:
            time.sleep(0.0005)
    except OSError:
        pass


def run(body, end, denied, row=None, term=None, warm=None):
    """The exit of a hook whose guard is `body`, with the host answered by `end`, a
    `time.monotonic()` value.

    `denied(note, why)` gives the denial: its stdout, its stderr, its exit. `row(exit, note, cut)`
    writes the log's line, once, after the host is answered; `exit` is DEADLINE for one denied at
    the deadline. `term` is SIGTERM's exit, with a row; None for the signal's own death, with none,
    as SIGINT's and SIGHUP's always are. `warm` runs in the parent while the guard runs, and reads
    what `row` needs: a signal that comes meanwhile is held off and taken as it ends."""
    note, done = {}, []
    wrote = row or (lambda *a: None)
    rd, wr = [_high(fd) for fd in os.pipe()]
    held_off = signal.pthread_sigmask(signal.SIG_BLOCK, _ENDS)      # no signal between fork and _end
    try:
        pid = os.fork()
    except OSError:
        pid = -1
    if pid == 0:
        try:
            try:
                os.setpgid(0, 0)    # the child's call alone: macOS refuses one of two now and then
            except OSError:
                pass
            signal.pthread_sigmask(signal.SIG_SETMASK, held_off)
            os.close(rd)
            _guard(body, wr)
        finally:
            os._exit(0)     # no teardown, and nothing of the parent's is ever flushed here
    os.close(wr)

    def cut(signum, _frame):
        if done:            # the host is answered: the row is this hook's own
            return
        done.append(True)
        _end(pid)
        if signum == signal.SIGTERM and term is not None:
            try:
                wrote(term, note, True)
            finally:
                os._exit(term)          # whatever the row does
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)
        os._exit(128 + signum)

    old = {}
    try:
        if pid > 0:
            try:
                for s in _ENDS:
                    if signal.getsignal(s) != signal.SIG_IGN:
                        old[s] = signal.signal(s, cut)
            except ValueError:          # not the main thread: no hook process
                pass
        try:
            if pid > 0 and warm is not None:
                warm()
        except Exception:               # noqa: BLE001 - the row alone needs it
            pass
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, held_off)
        why, code, out, err = _listen(rd, end, note) if pid > 0 else (DIED, None, b"", b"")
        if pid > 0:
            _end(pid)
        if why is None and code is None:
            done.append(True)
            raise KeyboardInterrupt
        lost = {}
        if why is None:
            lost = _say(out, err, max(end, time.monotonic() + GRACE))
            if 1 in lost and lost[1] is None:       # half an answer is none
                why = DEADLINE
        done.append(True)
        if why is not None:
            out, err, code = denied(note, why)
            if not lost:
                _say(out.encode("utf-8"), err.encode("utf-8"), time.monotonic() + GRACE)
            wrote(DEADLINE if why == DEADLINE else code, note, True)
        elif lost.get(1) not in (None, errno.EBADF):
            code = 120              # a stdout no one reads: what the interpreter's own exit is
        else:
            wrote(code, note, False)
        return code
    finally:
        os.close(rd)
        if pid > 0:
            _reap(pid)
        for s, handler in old.items():
            signal.signal(s, handler)
