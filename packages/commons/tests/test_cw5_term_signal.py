#!/usr/bin/python3
"""Row cw5-term-signal: the live region's signal handlers never write inside its own write.

`LiveRegion` writes each frame through a buffered stream, and its handlers for SIGINT and
SIGTERM, for ^Z and for the continue wrote to that stream too. A signal that landed while a
frame's write was in flight made the handler write re-entrantly: `RuntimeError: reentrant call
inside <_io.BufferedWriter>`, and the caller exited 1. Now nothing is written inside the write:
the cursor a SIGINT or SIGTERM leaves owed is shown by `close`; a ^Z waits for the write to
return, shows the cursor, then stops; a continue leaves the hide owed, and the next draw pays it.
A SIGINT or SIGTERM whose action is the default ends the process at once: the end of an open
synchronized update and the cursor's show go straight to the descriptor, never blocking.
Outside a write each handler does what it did before.

Each held write is a real `BufferedWriter` over a stand-in raw stream that raises the signal
inside its own `write`, so the handler runs while the buffer's lock is held. ^Z and the continue
are sent to a recording handler set before the region installs its own, so no test stops this
process. Run as `python3 tests/test_cw5_term_signal.py [Class]`. Stdlib, 3.9.
"""
import io
import os
import select
import signal
import subprocess
import sys
import textwrap
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
if os.path.dirname(HERE) not in sys.path:
    sys.path.insert(0, os.path.dirname(HERE))
from agentik_term import term  # noqa: E402
from tests._timing import scaled  # noqa: E402

PY = "/usr/bin/python3" if os.access("/usr/bin/python3", os.X_OK) else sys.executable
SIGTSTP = getattr(signal, "SIGTSTP", None)
SIGCONT = getattr(signal, "SIGCONT", None)


class _Held(io.RawIOBase):
    """A raw stream whose next write, while armed, raises `sig` (one, or a tuple in turn) inside
    itself; with `fd`, each write also goes to that descriptor, so a child's parent reads what
    reached the terminal."""

    def __init__(self, sig, fd=None):
        io.RawIOBase.__init__(self)
        self.sig, self.armed, self.data, self.fd = sig, True, bytearray(), fd
        self.desc = fd  # what `fileno` gives: the descriptor a default end writes to directly

    def writable(self):
        return True

    def fileno(self):
        if self.desc is None:
            raise io.UnsupportedOperation("fileno")
        return self.desc

    def write(self, b):
        if self.armed:
            self.armed = False
            for sig in self.sig if isinstance(self.sig, tuple) else (self.sig,):
                signal.raise_signal(sig)
        self.data += bytes(b)
        if self.fd is not None:
            os.write(self.fd, bytes(b))
        return len(b)

    def text(self):
        return bytes(self.data).decode("utf-8")


def _last_cursor(text):
    """The last cursor escape in `text`: "show", "hide" or None."""
    show, hide = text.rfind(term.SHOW_CURSOR), text.rfind(term.HIDE_CURSOR)
    if show < 0 and hide < 0:
        return None
    return "show" if show > hide else "hide"


class _ClearHook(term.LiveRegion):
    """A region that, once armed, gets a ^Z just as its write clears its in-flight mark."""

    hook = False

    def __setattr__(self, name, value):
        object.__setattr__(self, name, value)
        if name == "_writing" and value is False and self.hook:
            object.__setattr__(self, "hook", False)
            signal.raise_signal(SIGTSTP)


def _region(sig, fd=None, cls=term.LiveRegion):
    raw = _Held(sig, fd)
    text = io.TextIOWrapper(io.BufferedWriter(raw), encoding="utf-8")
    stream = term._Stream(text, False)
    mode = term.Mode(surface=term.SURFACE_SCREEN, redraw=True)
    return raw, cls(stream=stream, mode=mode, cursor=True, install_signals=True)


class _Signals(unittest.TestCase):
    """Every handler the region touches is put back; ^Z and the continue go to recorders."""

    def setUp(self):
        sigs = [signal.SIGINT, signal.SIGTERM] + [s for s in (SIGTSTP, SIGCONT) if s is not None]
        for sig in sigs:
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
        signal.signal(signal.SIGINT, signal.default_int_handler)
        self.stops, self.conts = [], []
        self.raw = None
        if SIGTSTP is not None:
            signal.signal(SIGTSTP, lambda signum, _frame: self.stops.append(self.raw.text()))
        if SIGCONT is not None:
            signal.signal(SIGCONT, lambda signum, _frame: self.conts.append(self.raw.text()))

    def region(self, sig, armed=True, cls=term.LiveRegion):
        self.raw, region = _region(sig, cls=cls)
        self.raw.armed = armed
        return self.raw, region


class HeldWriteTest(_Signals):
    @unittest.skipIf(SIGTSTP is None or SIGCONT is None, "no job control here")
    def test_two_stop_resume_cycles_and_close_restore_the_callers_handlers(self):
        before = {s: signal.getsignal(s) for s in (SIGTSTP, SIGCONT, signal.SIGINT, signal.SIGTERM)}
        raw, region = self.region(SIGTSTP, armed=False)
        with region:
            region.draw(["row"])
            for cycle in range(2):
                signal.raise_signal(SIGTSTP)
                self.assertEqual(_last_cursor(self.stops[cycle]), "show")
                signal.raise_signal(SIGCONT)
                self.assertEqual(_last_cursor(self.conts[cycle]), "hide")
                self.assertEqual(signal.getsignal(SIGTSTP), region._on_sigtstp)
        self.assertEqual(_last_cursor(raw.text()), "show")
        self.assertEqual({s: signal.getsignal(s) for s in before}, before)

    def test_failed_draw_never_claims_new_rows_or_cursor(self):
        _, region = self.region(signal.SIGINT, armed=False)
        with region, mock.patch.object(region._stream, "put", side_effect=OSError):
            with self.assertRaises(OSError):
                region.draw(["not drawn"])
            self.assertEqual((region._drawn, region._hidden, region.frame), (0, False, 0))

    def test_a_sigint_in_the_draws_write_ends_by_keyboardinterrupt_and_close_shows(self):
        raw, region = self.region(signal.SIGINT)
        with self.assertRaises(KeyboardInterrupt):
            region.draw(["row one", "row two"])
        region.close()
        out = raw.text()
        self.assertIn("row two", out)
        self.assertTrue(out.endswith(term.SHOW_CURSOR), repr(out[-20:]))
        self.assertLess(out.index(term.HIDE_CURSOR), out.rindex(term.SHOW_CURSOR))
        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)

    def test_a_sigterm_in_the_draws_write_goes_to_the_previous_handler_and_close_shows(self):
        got = []
        signal.signal(signal.SIGTERM, lambda signum, _frame: got.append(signum))
        raw, region = self.region(signal.SIGTERM)
        region.draw(["row one"])
        self.assertEqual(got, [signal.SIGTERM])
        self.assertTrue(raw.text().endswith(term.SYNC_END), repr(raw.text()[-20:]))
        region.close()
        self.assertTrue(raw.text().endswith(term.SHOW_CURSOR))

    @unittest.skipIf(SIGTSTP is None, "no SIGTSTP here")
    def test_a_sigtstp_in_the_draws_write_stops_after_the_write_with_the_cursor_shown(self):
        raw, region = self.region(SIGTSTP)
        region.draw(["row one"])
        self.assertEqual(len(self.stops), 1)
        seen = self.stops[0]
        self.assertIn("row one", seen)
        self.assertTrue(seen.endswith(term.SYNC_END + term.SHOW_CURSOR), repr(seen[-20:]))
        self.assertNotEqual(signal.getsignal(SIGTSTP), region._on_sigtstp)
        n = len(raw.data)
        region.close()
        self.assertEqual(len(raw.data), n)

    @unittest.skipIf(SIGTSTP is None or SIGCONT is None, "no SIGTSTP or SIGCONT here")
    def test_a_sigcont_in_the_shows_write_leaves_the_hide_to_the_next_draw(self):
        raw, region = self.region(SIGCONT, armed=False)
        region.draw(["row one"])
        raw.armed = True
        signal.raise_signal(SIGTSTP)
        self.assertEqual(len(self.conts), 1)
        self.assertEqual(len(self.stops), 1)
        self.assertTrue(self.stops[0].endswith(term.SHOW_CURSOR), repr(self.stops[0][-20:]))
        self.assertTrue(raw.text().endswith(term.SHOW_CURSOR))
        region.draw(["row two"])
        out = raw.text()
        self.assertIn(term.HIDE_CURSOR, out[out.rindex(term.SHOW_CURSOR):])
        region.close()
        self.assertTrue(raw.text().endswith(term.SHOW_CURSOR))

    @unittest.skipIf(SIGCONT is None, "no SIGCONT here")
    def test_a_sigcont_in_closes_write_leaves_the_cursor_shown(self):
        raw, region = self.region(SIGCONT, armed=False)
        region.draw(["row one"])
        raw.armed = True
        region.close()
        self.assertEqual(len(self.conts), 1)
        self.assertTrue(raw.text().endswith(term.SHOW_CURSOR), repr(raw.text()[-20:]))

    @unittest.skipIf(SIGTSTP is None, "no SIGTSTP here")
    def test_a_sigtstp_and_a_sigint_in_one_write_go_to_the_callers_stop_handler(self):
        mine = signal.getsignal(SIGTSTP)
        default_stops, real = [], signal.raise_signal

        def guard(sig):     # a default stop would stop this test process: it is counted instead
            if sig == SIGTSTP and signal.getsignal(SIGTSTP) == signal.SIG_DFL:
                default_stops.append(sig)
                return
            real(sig)

        raw, region = self.region((SIGTSTP, signal.SIGINT))
        with mock.patch.object(signal, "raise_signal", guard):
            with self.assertRaises(KeyboardInterrupt):
                region.draw(["row one"])
        self.assertEqual((len(self.stops), default_stops), (1, []))
        self.assertIs(signal.getsignal(SIGTSTP), mine)
        self.assertTrue(self.stops[0].endswith(term.SHOW_CURSOR), repr(self.stops[0][-20:]))

    @unittest.skipIf(SIGTSTP is None, "no SIGTSTP here")
    def test_a_second_sigtstp_as_the_write_ends_joins_the_owed_stop(self):
        raw, region = self.region(SIGTSTP, cls=_ClearHook)
        region.hook = True
        region.draw(["row one"])
        self.assertEqual(len(self.stops), 1)
        self.assertTrue(self.stops[0].endswith(term.SHOW_CURSOR), repr(self.stops[0][-20:]))

    @unittest.skipIf(SIGTSTP is None, "no SIGTSTP here")
    def test_a_second_sigtstp_in_the_stops_own_show_joins_that_stop(self):
        raw, region = self.region(SIGTSTP, armed=False)
        region.draw(["row one"])
        raw.armed = True
        signal.raise_signal(SIGTSTP)
        self.assertEqual(len(self.stops), 1)
        self.assertTrue(self.stops[0].endswith(term.SHOW_CURSOR), repr(self.stops[0][-20:]))

    def _stop_then_continue(self):
        """The caller's ^Z handler stands in for the stop, and `fg` is a SIGCONT raised in it."""
        def stop(signum, _frame):
            self.stops.append(self.raw.text())
            signal.raise_signal(SIGCONT)
        signal.signal(SIGTSTP, stop)

    @unittest.skipIf(SIGTSTP is None or SIGCONT is None, "no SIGTSTP or SIGCONT here")
    def test_a_sigtstp_in_closes_write_then_fg_leaves_the_cursor_shown(self):
        self._stop_then_continue()
        raw, region = self.region(SIGTSTP, armed=False)
        region.draw(["row one"])
        raw.armed = True
        region.close()
        self.assertEqual((len(self.stops), len(self.conts)), (1, 1))
        self.assertEqual(_last_cursor(raw.text()), "show", repr(raw.text()[-20:]))

    @unittest.skipIf(SIGTSTP is None or SIGCONT is None, "no SIGTSTP or SIGCONT here")
    def test_a_sigtstp_in_a_with_blocks_closing_write_then_fg_leaves_the_cursor_shown(self):
        self._stop_then_continue()
        raw, region = self.region(SIGTSTP, armed=False)
        with region:
            region.draw(["row one"])
            raw.armed = True
        self.assertEqual((len(self.stops), len(self.conts)), (1, 1))
        self.assertEqual(_last_cursor(raw.text()), "show", repr(raw.text()[-20:]))

    def _child_ends_by(self, name):
        """A child whose previous handler for `name` is the default action gets that signal
        inside its draw's write: it ends by the signal, at once, and the last cursor escape it
        wrote to its stdout is a show (written to the descriptor, not through the stream)."""
        code = textwrap.dedent("""
            import signal, sys
            sys.path.insert(0, %r)
            sys.path.insert(0, %r)
            import test_cw5_term_signal as t
            sig = getattr(signal, %r)
            signal.signal(sig, signal.SIG_DFL)
            raw, region = t._region(sig, fd=1)
            region.draw(["row one"])
            sys.exit(3)
        """ % (LIB, HERE, name))
        p = subprocess.run([PY, "-c", code], capture_output=True, timeout=60)
        out, err = p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
        self.assertEqual(p.returncode, -getattr(signal, name), err)
        self.assertNotIn("reentrant", err)
        self.assertEqual(_last_cursor(out), "show", repr(out[-20:]))

    def test_a_default_sigterm_in_the_draws_write_shows_the_cursor_then_ends_by_the_signal(self):
        self._child_ends_by("SIGTERM")

    def test_a_default_sigint_in_the_draws_write_shows_the_cursor_then_ends_by_the_signal(self):
        self._child_ends_by("SIGINT")


_CHILD = textwrap.dedent("""
    import io, os, signal, sys, time
    sys.path.insert(0, %(lib)r)
    from agentik_term import term
    DESC = %(desc)r

    class Raw(io.RawIOBase):
        armed = True

        def writable(self):
            return True

        def fileno(self):
            if DESC is None:
                raise io.UnsupportedOperation("fileno")
            return DESC

        def write(self, b):
            b, n = bytes(b), len(b)
            if self.armed:      # half the frame reaches fd 1; then the signals, or the stall
                self.armed = False
                os.write(1, b[:n // 2])
                for name in %(sigs)r:
                    signal.raise_signal(getattr(signal, name))
                if %(stall)r:   # the reader has stopped: this write never returns
                    os.write(2, b"STALLED\\n")
                    while True:
                        time.sleep(60)
                b = b[n // 2:]
            os.write(1, b)
            return n

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, signal.SIG_DFL)
    text = io.TextIOWrapper(io.BufferedWriter(Raw()), encoding="utf-8")
    mode = term.Mode(surface=term.SURFACE_SCREEN, redraw=True)
    region = term.LiveRegion(stream=term._Stream(text, False), mode=mode, cursor=True,
                             install_signals=True)
    region.draw(["row one", "row two"])
    sys.exit(3)
""")

_PIPE_CHILD = textwrap.dedent("""
    import signal, sys
    sys.path.insert(0, %(lib)r)
    from agentik_term import term
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    mode = term.Mode(surface=term.SURFACE_SCREEN, redraw=True)
    region = term.LiveRegion(stream=term._Stream(sys.stdout, False), mode=mode, cursor=True,
                             install_signals=True)
    sys.stderr.write("READY\\n")
    sys.stderr.flush()
    i = 0
    while True:     # ~60 KB frames: with nobody reading, the pipe fills inside a frame's write
        i += 1
        region.draw(["%%06d " %% i + "x" * 150 for _ in range(400)])
""")


class DefaultEndTest(_Signals):
    """Brief 3: a SIGINT or SIGTERM whose action is the default, inside the region's own write,
    ends the process at once. It never waits on the stream: the end of an open synchronized
    update and the cursor's show go straight to the descriptor, without blocking, and a
    descriptor that would block, a closed pipe or a stream with no descriptor is skipped."""

    def _ends_within_a_second(self, code, ready):
        """Start `code`, wait for its `ready` line on stderr, send one SIGTERM, and give it 1 s
        (at factor 1) unread. Returns (rc or "alive after N s", stdout, stderr); a child still
        alive is killed by its pid."""
        limit = scaled(1)
        read_end, write_end = os.pipe()     # this process keeps the write end, to see it full
        self.addCleanup(os.close, read_end)
        try:
            p = subprocess.Popen([PY, "-c", code], stdout=write_end, stderr=subprocess.PIPE)
        except BaseException:
            os.close(write_end)
            raise
        try:
            line = p.stderr.readline()
            if ready == b"READY\n":
                # nobody reads: once the pipe is full the child is blocked inside a frame's write
                deadline = time.monotonic() + scaled(10)
                while line == ready and select.select([], [write_end], [], 0)[1]:
                    self.assertLess(time.monotonic(), deadline, "the pipe never filled")
                    time.sleep(0.01)
            if line == ready:
                p.send_signal(signal.SIGTERM)
            try:
                rc = p.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                rc = "alive after %g s" % limit
        finally:
            os.close(write_end)
            if p.poll() is None:
                p.kill()
            p.wait()
        # the child has ended and both write ends are closed: each read ends at the end of file
        with os.fdopen(os.dup(read_end), "rb") as fh:
            out = fh.read()
        with p.stderr:
            err = p.stderr.read()
        return rc, out.decode("utf-8", "replace"), (line + err).decode("utf-8", "replace")

    def _child(self, sigs=(), stall=False, desc=1):
        return _CHILD % {"lib": LIB, "sigs": list(sigs), "stall": stall, "desc": desc}

    def test_a_default_sigterm_in_a_stalled_write_ends_inside_a_second_with_the_cursor_shown(self):
        rc, out, err = self._ends_within_a_second(self._child(stall=True), b"STALLED\n")
        self.assertEqual(rc, -signal.SIGTERM, err)
        self.assertNotIn("Traceback", err)
        self.assertTrue(out.endswith(term.SYNC_END + term.SHOW_CURSOR), repr(out[-20:]))
        self.assertIn(term.SYNC_BEGIN, out)

    def test_a_default_sigterm_with_its_pipe_full_and_unread_ends_inside_a_second(self):
        rc, _out, err = self._ends_within_a_second(_PIPE_CHILD % {"lib": LIB}, b"READY\n")
        self.assertEqual(rc, -signal.SIGTERM, err)
        self.assertNotIn("Traceback", err)

    def test_a_default_sigterm_with_a_slow_reader_ends_with_the_cursor_shown(self):
        """The reader is slow but keeps reading, 4 KB each 10 ms, so the pipe is full when the
        signal comes; the show waits for the next read, inside its bound, and lands."""
        read_end, write_end = os.pipe()
        self.addCleanup(os.close, read_end)
        writer = os.fdopen(write_end, "wb")
        self.addCleanup(writer.close)
        p = subprocess.Popen([PY, "-c", _PIPE_CHILD % {"lib": LIB}], stdout=write_end,
                             stderr=subprocess.PIPE)
        self.addCleanup(p.stderr.close)
        buf = bytearray()

        def reader():
            while True:
                chunk = os.read(read_end, 4096)
                if not chunk:
                    return
                buf.extend(chunk)
                time.sleep(0.01)

        t = threading.Thread(target=reader, daemon=True)
        try:
            line = p.stderr.readline()
            self.assertEqual(line, b"READY\n")
            deadline = time.monotonic() + scaled(10)
            while select.select([], [write_end], [], 0)[1]:
                self.assertLess(time.monotonic(), deadline, "the pipe never filled")
                time.sleep(0.01)
            p.send_signal(signal.SIGTERM)
            t.start()
            try:
                rc = p.wait(timeout=scaled(1))
            except subprocess.TimeoutExpired:
                rc = "alive after %g s" % scaled(1)
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
            writer.close()
        t.join(30)
        self.assertFalse(t.is_alive())
        err = (line + p.stderr.read()).decode("utf-8", "replace")
        self.assertEqual(rc, -signal.SIGTERM, err)
        out = bytes(buf).decode("utf-8", "replace")
        self.assertEqual(_last_cursor(out), "show", repr(out[-20:]))

    def test_a_stream_with_no_descriptor_ends_by_the_signal_with_no_error(self):
        rc, out, err = self._ends_within_a_second(self._child(stall=True, desc=None),
                                                  b"STALLED\n")
        self.assertEqual(rc, -signal.SIGTERM, err)
        self.assertEqual(err, "STALLED\n")
        self.assertEqual(_last_cursor(out), "hide")     # nothing reached the descriptor

    def test_two_end_signals_in_one_write_end_with_the_cursor_shown(self):
        for first, second in (("SIGTERM", "SIGTERM"), ("SIGTERM", "SIGINT"),
                              ("SIGINT", "SIGTERM")):
            with self.subTest(first=first, second=second):
                p = subprocess.run([PY, "-c", self._child((first, second))],
                                   capture_output=True, timeout=60)
                out = p.stdout.decode("utf-8", "replace")
                err = p.stderr.decode("utf-8", "replace")
                self.assertEqual(_last_cursor(out), "show", repr(out[-20:]))
                self.assertEqual(p.returncode, -getattr(signal, first), err)
                self.assertTrue(out.endswith(term.SYNC_END + term.SHOW_CURSOR), repr(out[-20:]))

    def _end_in_write(self, desc):
        """A default SIGTERM inside the draw's write, its raise counted instead of ending this
        process: what was raised, and whether the write was still in flight when it was."""
        ended, real = [], signal.raise_signal
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        raw, region = self.region(signal.SIGTERM)
        raw.desc = desc

        def guard(sig):
            if signal.getsignal(sig) == signal.SIG_DFL:
                ended.append((sig, region._writing))
                return
            real(sig)

        with mock.patch.object(signal, "raise_signal", guard):
            region.draw(["row one"])
        return ended

    def _pipe(self):
        r, w = os.pipe()
        for fd in (r, w):
            self.addCleanup(os.close, fd)
        return r, w

    def test_in_process_the_end_is_raised_inside_the_write_after_the_bytes_reach_the_descriptor(self):
        r, w = self._pipe()
        with mock.patch.object(os, "set_blocking", wraps=os.set_blocking) as change:
            self.assertEqual(self._end_in_write(w), [(signal.SIGTERM, True)])
            change.assert_not_called()
        os.set_blocking(r, False)
        got = os.read(r, 64).decode("ascii")
        self.assertEqual(got, term.SYNC_END + term.SHOW_CURSOR)
        self.assertTrue(os.get_blocking(w))

    def test_nonwaiting_write_leaves_a_full_shared_pipe_alone(self):
        _, w = self._pipe()
        with os.fdopen(os.dup(w), "wb", buffering=0) as sink:
            stream = term._Stream(sink, False)
            os.set_blocking(w, False)
            with self.assertRaises(BlockingIOError):
                while True:
                    os.write(w, b"x" * 512)
            os.set_blocking(w, True)
            with mock.patch.object(os, "set_blocking", wraps=os.set_blocking) as change:
                self.assertEqual(stream.put(b"pending", wait=False), b"pending")
                change.assert_not_called()
            self.assertTrue(os.get_blocking(w))

    def test_blocking_terminal_uses_an_independent_descriptor(self):
        reader, tty = os.openpty()
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, tty)
        with mock.patch.object(os, "write", wraps=os.write) as write:
            self.assertEqual(term._write_ready(tty, b"cursor"), b"")
        private = write.call_args.args[0]
        self.assertNotEqual(private, tty)
        with self.assertRaises(OSError):
            os.fstat(private)
        self.assertTrue(os.get_blocking(tty))
        self.assertTrue(select.select([reader], [], [], scaled(1))[0])
        self.assertEqual(os.read(reader, 6), b"cursor")

    def test_terminal_reopen_mismatch_keeps_the_entire_buffer(self):
        reader, tty = os.openpty()
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, tty)
        with mock.patch.object(os, "ttyname", return_value=os.devnull), \
                mock.patch.object(os, "write") as write:
            self.assertEqual(term._write_ready(tty, b"cursor"), b"cursor")
            write.assert_not_called()
        self.assertTrue(os.get_blocking(tty))

    def test_zero_write_returns_remainder_after_interrupt_and_partial_write(self):
        _, w = self._pipe()
        with mock.patch.object(os, "write", side_effect=[InterruptedError, 1, 0]) as write:
            self.assertEqual(term._write_ready(w, b"show", 1), b"how")
            self.assertEqual(write.call_count, 3)

    @unittest.skipUnless(hasattr(select, "poll"), "no poll here")
    def test_high_descriptor_uses_poll(self):
        import fcntl
        r, w = self._pipe()
        try:
            high = fcntl.fcntl(w, fcntl.F_DUPFD, 1024)
        except OSError:
            self.skipTest("descriptor limit too low")
        self.addCleanup(os.close, high)
        self.assertEqual(term._write_ready(high, b"show"), b"")
        self.assertEqual(_drain(r), "show")

    def test_in_process_a_descriptor_that_would_block_is_skipped_and_left_blocking(self):
        r, w = self._pipe()
        os.set_blocking(w, False)
        try:
            while True:
                os.write(w, b"x" * 4096)
        except BlockingIOError:
            pass
        os.set_blocking(w, True)
        self.assertEqual(self._end_in_write(w), [(signal.SIGTERM, True)])
        self.assertTrue(os.get_blocking(w))

    def test_in_process_a_closed_pipe_and_no_descriptor_are_skipped_without_an_error(self):
        r, w = os.pipe()
        os.close(r)
        self.addCleanup(os.close, w)
        self.assertEqual(self._end_in_write(w), [(signal.SIGTERM, True)])
        self.assertEqual(self._end_in_write(None), [(signal.SIGTERM, True)])


def _guard():
    """A patch for `signal.raise_signal` that counts a raise whose action is the default instead
    of ending this process, and passes every other raise on; returns (the count, the patch)."""
    ended, real = [], signal.raise_signal

    def guard(sig):
        if signal.getsignal(sig) == signal.SIG_DFL:
            ended.append(sig)
            return
        real(sig)

    return ended, mock.patch.object(signal, "raise_signal", guard)


def _drain(fd):
    os.set_blocking(fd, False)
    try:
        return os.read(fd, 4096).decode("ascii")
    except BlockingIOError:
        return ""


class ShowInFlightEndTest(_Signals):
    """Brief 4, F1: a default end that comes while the write in flight carries the cursor's show
    (`close`, `close(final_lines)`, the show before a ^Z stop) owes that show, though the region
    already counts the cursor as shown: it reaches the descriptor, and the process ends shown."""

    def test_a_default_sigterm_in_closes_show_ends_the_child_with_the_cursor_shown(self):
        for call in ("region.close()", 'region.close(["done one", "done two"])'):
            with self.subTest(call=call):
                code = textwrap.dedent("""
                    import signal, sys
                    sys.path.insert(0, %r)
                    sys.path.insert(0, %r)
                    import test_cw5_term_signal as t
                    signal.signal(signal.SIGTERM, signal.SIG_DFL)
                    raw, region = t._region(signal.SIGTERM, fd=1)
                    raw.armed = False
                    region.draw(["row one", "row two"])
                    raw.armed = True    # the write that carries the show
                    %s
                    sys.exit(3)
                """) % (LIB, HERE, call)
                p = subprocess.run([PY, "-c", code], capture_output=True, timeout=60)
                out = p.stdout.decode("utf-8", "replace")
                err = p.stderr.decode("utf-8", "replace")
                self.assertEqual(p.returncode, -signal.SIGTERM, err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(_last_cursor(out), "show", repr(out[-20:]))

    @unittest.skipIf(SIGTSTP is None, "no SIGTSTP here")
    def test_a_default_sigterm_in_the_show_before_a_stop_shows_on_the_descriptor(self):
        r, w = os.pipe()
        for fd in (r, w):
            self.addCleanup(os.close, fd)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        raw, region = self.region(signal.SIGTERM, armed=False)
        raw.desc = w
        region.draw(["row one"])
        raw.armed = True    # the stop's own show
        ended, patch = _guard()
        with patch:
            signal.raise_signal(SIGTSTP)
        self.assertEqual(ended, [signal.SIGTERM])
        self.assertEqual(_drain(r), term.SHOW_CURSOR)


class _OnceSelect:
    """A stand-in for the `select` module whose first `select` call runs `first` (a ^C, or an
    exception, inside the end's bounded wait); every later call is the real one."""

    def __init__(self, first):
        self.first = first

    def select(self, *args):
        first, self.first = self.first, None
        if first is not None:
            first()
        return _real_select.select(*args)


import select as _real_select  # noqa: E402


class EndWaitTest(_Signals):
    """Brief 4, F2: nothing that happens in the default end's bounded wait cancels the end. A ^C
    through Python's own handler or any exception there still leaves the first signal raised
    with its default action, and the region's ending mark never outlives a handler that returns."""

    def test_a_python_sigint_inside_the_wait_leaves_the_child_to_end_by_the_sigterm(self):
        code = textwrap.dedent("""
            import signal, sys
            sys.path.insert(0, %r)
            sys.path.insert(0, %r)
            import test_cw5_term_signal as t
            from agentik_term import term
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            signal.signal(signal.SIGINT, signal.default_int_handler)
            term.select = t._OnceSelect(lambda: signal.raise_signal(signal.SIGINT))
            raw, region = t._region(signal.SIGTERM, fd=1)
            try:
                region.draw(["row one"])
            except KeyboardInterrupt:
                sys.stderr.write("KeyboardInterrupt caught\\n")
            raw.armed = True
            region.draw(["row two"])
            sys.stderr.write("survived a later SIGTERM\\n")
            sys.exit(7)
        """) % (LIB, HERE)
        p = subprocess.run([PY, "-c", code], capture_output=True, timeout=60)
        out = p.stdout.decode("utf-8", "replace")
        err = p.stderr.decode("utf-8", "replace")
        self.assertEqual(p.returncode, -signal.SIGTERM, err)
        self.assertEqual(err, "")
        self.assertTrue(out.endswith(term.SYNC_END + term.SHOW_CURSOR), repr(out[-20:]))

    def _ends_in_two_draws(self, first=None):
        """Two draws on one region, each with a default SIGTERM inside its write, the raises
        counted: what each draw raised, and the region's ending mark after each."""
        r, w = os.pipe()
        for fd in (r, w):
            self.addCleanup(os.close, fd)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        raw, region = self.region(signal.SIGTERM)
        raw.desc = w
        ended, patch = _guard()
        seen = []
        with patch, mock.patch.object(term, "select", _OnceSelect(first)):
            try:
                region.draw(["row one"])
            except KeyboardInterrupt:
                seen.append("KeyboardInterrupt")
            seen.append((list(ended), region._ending))
            raw.armed = True
            region.draw(["row two"])
            seen.append((list(ended), region._ending))
        return seen

    def test_an_end_that_returns_alive_leaves_a_later_in_write_end_to_end(self):
        self.assertEqual(self._ends_in_two_draws(), [
            ([signal.SIGTERM], False), ([signal.SIGTERM, signal.SIGTERM], False)])

    def test_an_exception_inside_the_wait_still_raises_the_end_and_clears_the_mark(self):
        def interrupt():
            raise KeyboardInterrupt

        self.assertEqual(self._ends_in_two_draws(interrupt), [
            "KeyboardInterrupt", ([signal.SIGTERM], False),
            ([signal.SIGTERM, signal.SIGTERM], False)])


class OutsideAWriteTest(_Signals):
    def test_a_sigint_between_draws_shows_the_cursor_at_once(self):
        raw, region = self.region(signal.SIGINT, armed=False)
        region.draw(["row one"])
        with self.assertRaises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGINT)
        self.assertTrue(raw.text().endswith(term.SHOW_CURSOR))
        n = len(raw.data)
        region.close()
        self.assertEqual(len(raw.data), n)

    def test_a_sigterm_between_draws_shows_the_cursor_then_goes_to_the_previous_handler(self):
        got = []
        signal.signal(signal.SIGTERM, lambda signum, _frame: got.append(self.raw.text()))
        raw, region = self.region(signal.SIGTERM, armed=False)
        region.draw(["row one"])
        signal.raise_signal(signal.SIGTERM)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].endswith(term.SHOW_CURSOR))

    @unittest.skipIf(SIGTSTP is None, "no SIGTSTP here")
    def test_a_sigtstp_between_draws_shows_the_cursor_then_stops(self):
        raw, region = self.region(SIGTSTP, armed=False)
        region.draw(["row one"])
        signal.raise_signal(SIGTSTP)
        self.assertEqual(len(self.stops), 1)
        self.assertTrue(self.stops[0].endswith(term.SYNC_END + term.SHOW_CURSOR))

    @unittest.skipIf(SIGTSTP is None or SIGCONT is None, "no SIGTSTP or SIGCONT here")
    def test_a_sigcont_between_draws_hides_the_cursor_at_once(self):
        raw, region = self.region(SIGCONT, armed=False)
        region.draw(["row one"])
        signal.raise_signal(SIGTSTP)
        signal.raise_signal(SIGCONT)
        self.assertEqual(len(self.conts), 1)
        self.assertTrue(self.conts[0].endswith(term.SHOW_CURSOR + term.HIDE_CURSOR))
        region.close()
        self.assertTrue(raw.text().endswith(term.SHOW_CURSOR))


if __name__ == "__main__":
    unittest.main()
