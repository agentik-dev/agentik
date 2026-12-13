"""agentik_runner.process: the launcher's process layer.

Children are `/bin/sleep`, run for at most a few seconds; fd 0 is pointed at the null
device where a test needs a stdin that is not a terminal, and put back after.
"""

import io
import os
import signal
import subprocess
import time
import unittest
import uuid
from unittest import mock

from agentik_runner import process


class Status(unittest.TestCase):
    def test_a_signal_reads_as_the_shell_does(self):
        for rc, want in ((0, 0), (3, 3), (-9, 137), (-15, 143)):
            with self.subTest(rc=rc):
                self.assertEqual(process._status(rc), want)


class OnTty(unittest.TestCase):
    def test_both_one_none(self):
        for ttys, want in (({0, 1}, True), ({0}, False), ({1}, False), (set(), False)):
            with self.subTest(ttys=ttys), mock.patch("os.isatty", lambda fd: fd in ttys):
                self.assertIs(process.on_tty(), want)


class Lstart(unittest.TestCase):
    def test_this_process_and_no_process(self):
        started = process._lstart(os.getpid())
        self.assertIsInstance(started, float)
        self.assertLessEqual(started, time.time() + 1)
        self.assertIsNone(process._lstart(2 ** 30))


class Effects(unittest.TestCase):
    def setUp(self):
        self.fx = process.ProcessEffects()

    def test_clock_uuid_environ(self):
        self.assertLess(abs(self.fx.now() - time.time()), 5)
        a = self.fx.monotonic()
        self.fx.sleep(0.01)
        self.assertGreaterEqual(self.fx.monotonic(), a + 0.005)
        u = self.fx.uuid()
        self.assertEqual(str(uuid.UUID(u)), u)
        env = self.fx.environ()
        self.assertEqual(env, dict(os.environ))
        self.assertIsNot(env, os.environ)

    def test_spawn_and_wait(self):
        proc = self.fx.spawn(("/bin/sleep", "0.1"), dict(os.environ))
        self.assertIsInstance(proc, subprocess.Popen)
        self.assertEqual(self.fx.wait(proc, 10), 0)

    def test_wait_past_its_timeout_is_none(self):
        proc = self.fx.spawn(["/bin/sleep", "30"], dict(os.environ))
        try:
            self.assertIsNone(self.fx.wait(proc, 0.1))
            self.fx.send(proc, signal.SIGTERM)
            self.assertEqual(self.fx.wait(proc, 10), -signal.SIGTERM)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_send_to_a_reaped_child_is_quiet(self):
        proc = self.fx.spawn(["/bin/sleep", "0"], dict(os.environ))
        self.assertEqual(self.fx.wait(proc, 10), 0)
        self.assertIsNone(self.fx.send(proc, 0))     # signal 0: touches no reused id

    def test_say_writes_one_line_to_stderr(self):
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.fx.say("one line")
        self.assertEqual(err.getvalue(), "one line\n")

    def test_tty_off_a_terminal(self):
        saved = os.dup(0)
        null = os.open(os.devnull, os.O_RDONLY)
        try:
            os.dup2(null, 0)
            self.assertIsNone(self.fx.tty_save())
            self.assertIsNone(self.fx.tty_restore(None))
        finally:
            os.dup2(saved, 0)
            os.close(saved)
            os.close(null)

    def test_tty_save_without_termios(self):
        with mock.patch.object(process, "termios", None):
            self.assertIsNone(self.fx.tty_save())
            self.assertIsNone(self.fx.tty_restore(None))


if __name__ == "__main__":
    unittest.main()
