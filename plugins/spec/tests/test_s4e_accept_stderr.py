"""Packet s4e-accept-check, the line's own write: where stderr is closed, absent or a pipe with
no reader, or a stream whose write raises any exception but an interrupt or an exit, the
allocation's line is dropped in silence. `accept` and `accept --preview` give the exit code, the
stdout and the files of a copy of the checkout with no `requirements/` folder, where no line of
the allocation is printed, and `accept --preview` exits 0. A stream that takes text gets the line
whole, through `reqlint.write` as every other line of `accept`.

The runs with stderr closed or a pipe with no reader are child processes in a temp home, inside
a git checkout the test makes under its temp folder, with the user's git configuration switched
off, under the launcher's default interpreter and the one running the tests, with
`PYTHONUNBUFFERED` set and unset; the runs with a made stream run in this process, in the same
checkout.
"""

import io
import os
import shutil
import subprocess
import sys
from unittest import mock

from tests.test_s2_intake import LAUNCHER
from tests.test_s4e_accept_check import REWORD_2, Accepting
from tests._timing import scaled


class Refusing:
    """A made stderr whose every write of text raises `exc`."""

    def __init__(self, exc):
        self.exc = exc

    def write(self, text):
        if text:
            raise self.exc
        return 0

    def flush(self):
        pass


class Taking:
    """A made binary file that keeps every byte written to it."""

    def __init__(self, raw=None):
        self.data = b""
        if raw is not None:
            self.raw = raw

    def write(self, data):
        self.data += bytes(data)
        return len(data)

    def flush(self):
        pass


class NoWrite:
    """A raw file with no `write`."""


class OverABuffer:
    """A made stderr over a buffer whose raw file has no `write`."""

    def __init__(self):
        self.buffer = Taking(NoWrite())

    def write(self, text):
        return self.buffer.write(text.encode("utf-8"))

    def flush(self):
        pass

    def got(self):
        return self.buffer.data


class OverBytes(io.TextIOWrapper):
    """A `TextIOWrapper` over a `BytesIO`."""

    def __init__(self):
        io.TextIOWrapper.__init__(self, io.BytesIO(), encoding="utf-8")

    def got(self):
        self.flush()
        return self.buffer.getvalue()


class TheLinesOwnWrite(Accepting):
    def twin(self):
        """A copy of the checkout with no requirements folder: its path."""
        self.twins += 1
        twin = os.path.join(self.tmp, "twin-%d" % self.twins)
        shutil.copytree(self.repo, twin, symlinks=True, ignore=lambda folder, names: [
            "requirements"] if folder == self.repo else [])
        return twin

    def closed(self, argv, top):
        """`accept argv` in `top`, its descriptor 2 closed before it starts: exit and stdout."""
        p = subprocess.run(["/bin/sh", "-c", 'exec "$0" "$@" 2>&-', LAUNCHER, "accept"] + argv,
                           cwd=top, env=self.env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, timeout=scaled(60))
        return p.returncode, p.stdout

    def broken(self, argv, top):
        """`accept argv` in `top`, its stderr a pipe whose read end is closed: exit and stdout."""
        r, w = os.pipe()
        os.close(r)
        try:
            p = subprocess.run([LAUNCHER, "accept"] + argv, cwd=top, env=self.env,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=w,
                               timeout=scaled(60))
        finally:
            os.close(w)
        return p.returncode, p.stdout

    def made(self, exc):
        """A run in this process with a made stderr whose write raises `exc`."""
        def run(argv, top):
            return self.in_process(argv, top, Refusing(exc))
        return run

    def in_process(self, argv, top, err):
        """`accept argv` in this process in `top`, its stderr `err`: exit and stdout."""
        from spec import store
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True):
            code = store.main("accept", argv + ["--repo", top], out, err, env=dict(self.env))
        return code, out.getvalue().encode("utf-8")

    def both(self, run, argv):
        """`run(argv, top)` in the checkout and in a twin with no requirements folder: the two
        results and the files the two leave are equal; the result."""
        twin = self.twin()
        mine = run(argv, self.repo)
        self.assertEqual(mine, run(argv, twin))
        self.assertEqual(self.files(self.repo), self.files(twin))
        return mine

    def preview_then_accept(self, run, number):
        """`accept number --preview`, which exits 0 and writes nothing, then `accept number`:
        its exit code."""
        before = self.files(self.repo)
        code, out = self.both(run, [number, "--preview"])
        self.assertEqual(code, 0, out)
        self.assertTrue(out)
        self.assertEqual(self.files(self.repo), before)
        code, out = self.both(run, [number, "--source", "the product side"])
        self.assertIn(b"Recorded: spec record %s." % number.encode("ascii"), out)
        return code

    def test_stderr_closed_before_the_run_starts(self):
        self.allocated()
        self.preview_then_accept(self.closed, self.record(REWORD_2))

    def test_stderr_a_pipe_whose_read_end_is_closed(self):
        self.allocated()
        self.preview_then_accept(self.broken, self.record(REWORD_2))

    def test_a_made_stream_whose_write_raises(self):
        self.allocated()
        for n, exc in enumerate((BrokenPipeError(32, "Broken pipe"),
                                 ValueError("I/O operation on closed file."),
                                 AttributeError("'NoneType' object has no attribute 'write'")),
                                2):
            with self.subTest(exc=exc.__class__.__name__):
                # a code span, so that no warning is written to the stream before the line
                number = self.record("- %d.1 The desk MUST keep `loan_%d`.\n" % (n, n))
                self.assertEqual(number, str(n))
                self.assertEqual(self.preview_then_accept(self.made(exc), number), 0)

    def test_an_interrupt_or_an_exit_in_the_write_still_passes(self):
        self.allocated()
        two = self.record(REWORD_2)
        for exc in (KeyboardInterrupt(), SystemExit(3)):
            with self.subTest(exc=exc.__class__.__name__):
                with self.assertRaises(exc.__class__):
                    self.made(exc)([two, "--preview"], self.repo)

    def test_a_write_that_raises_another_exception_leaves_no_trace(self):
        self.allocated()
        for n, exc in enumerate((RuntimeError("reentrant call"),
                                 TypeError("write() argument must be str")), 2):
            with self.subTest(exc=exc.__class__.__name__):
                number = self.record("- %d.1 The desk MUST keep `loan_%d`.\n" % (n, n))
                self.assertEqual(number, str(n))
                self.assertEqual(self.preview_then_accept(self.made(exc), number), 0)

    def test_the_line_arrives_whole_on_a_stream_over_a_buffer(self):
        """A stream whose buffer's raw file has no `write`, and a `TextIOWrapper` over a
        `BytesIO`, take the bytes a `StringIO` takes, the allocation's line among them, for
        `accept --preview` and for the real run in a copy of the checkout."""
        self.allocated()
        for n, kind in enumerate((OverABuffer, OverBytes), 2):
            with self.subTest(stream=kind.__name__):
                number = self.record("- %d.1 The desk MUST keep `loan_%d`.\n" % (n, n))
                for argv in ([number, "--preview"], [number, "--source", "the product side"]):
                    self.twins += 1
                    copy = os.path.join(self.tmp, "copy-%d" % self.twins)
                    shutil.copytree(self.repo, copy, symlinks=True)
                    text = io.StringIO()
                    want = self.in_process(argv, copy, text)
                    err = kind()
                    self.assertEqual(self.in_process(argv, self.repo, err), want)
                    self.assertIn("accept: allocation: ", text.getvalue())
                    self.assertEqual(err.got(), text.getvalue().encode("utf-8"))

    def test_a_child_under_each_interpreter_buffered_and_not(self):
        """The runs with stderr closed and a pipe with no reader, under the launcher's default
        interpreter and the one running the tests, with `PYTHONUNBUFFERED` set and unset: the
        exit, the stdout and the files are the copy's, so that an exit one of the two alone gives
        fails."""
        self.allocated()
        base = dict(self.env)
        n = 1
        for python in sorted({"/usr/bin/python3", sys.executable}):
            for unbuffered in (False, True):
                for run in (self.closed, self.broken):
                    n += 1
                    with self.subTest(python=python, unbuffered=unbuffered, run=run.__name__):
                        self.env = dict(base, AGENTIK_PYTHON=python)
                        if unbuffered:
                            self.env["PYTHONUNBUFFERED"] = "1"
                        try:
                            number = self.record("- %d.1 The desk MUST keep `loan_%d`.\n" % (n, n))
                            self.assertEqual(number, str(n))
                            self.preview_then_accept(run, number)
                        finally:
                            self.env = base
