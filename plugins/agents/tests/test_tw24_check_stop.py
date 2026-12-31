#!/usr/bin/python3
"""Row tw24-check-stop: the check runner's stop before a start, and a raise between two commands.
Run as `python3 tests/test_tw24_check_stop.py [Class]`. Every command runs in al21's temp home,
under this platform's real wall where one is proved. Stdlib, 3.9.

- n256: a stop set before a command's start starts no command: its record reads `cut` `stopped`,
  as a stop during a command reads, with no log, and no later command is run.
- n259: a raise after command n exited 0 and before `started(n+1)` ends command n's
  `check.start` with its real exit, not `exit: null`.
"""
import os
import sys
import threading
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al21_check_runner as al21  # noqa: E402  (its temp home and its runner's call)
from apilane import verify as V  # noqa: E402

check = al21.check


def writes(name):
    return ["/bin/sh", "-c", "echo made > %s" % name]


# -- n256: a stop set before a command's start ---------------------------------------------------
class StopTest(al21.Case):

    def setUp(self):
        super().setUp()
        if al21.BACKEND is None:
            self.skipTest("no wall is proved on %s" % sys.platform)

    def stopped(self, stop, started=None):
        recs = self.check_run([writes("one.txt"), writes("two.txt")], stop=stop, started=started)
        self.assertEqual(len(recs), 1, recs)
        r = recs[0]
        self.assertEqual((r["argv"], r["exit"], r["cut"], r["log"], r["tail"]),
                         (writes("one.txt"), None, "stopped", None, None), r)
        for name in ("one.txt", "two.txt"):
            self.assertFalse(os.path.lexists(os.path.join(self.wt, name)), name)
        self.assertFalse(os.path.lexists(os.path.join(self.run_dir, "log", "round-1-1.log")))
        return r

    def test_a_stop_set_in_the_first_commands_start_starts_no_command(self):
        stop, seen = threading.Event(), []

        def started(n, argv):
            seen.append(n)
            stop.set()
        self.stopped(stop, started)
        self.assertEqual(seen, [1])

    def test_a_stop_set_before_the_call_starts_no_command(self):
        stop = threading.Event()
        stop.set()
        self.stopped(stop)

    def test_a_stop_after_the_first_command_starts_no_second(self):
        stop = threading.Event()

        def started(n, argv):
            if n == 2:
                stop.set()
        recs = self.check_run([writes("one.txt"), writes("two.txt")], stop=stop, started=started)
        self.assertEqual([(r["exit"], r["cut"]) for r in recs], [(0, None), (None, "stopped")])
        self.assertTrue(os.path.exists(os.path.join(self.wt, "one.txt")))
        self.assertFalse(os.path.lexists(os.path.join(self.wt, "two.txt")))


# -- n259: a raise between two commands ----------------------------------------------------------
class _Ctx(object):
    def __init__(self, case):
        self.events = []
        self.check_run = check.run
        self.job = types.SimpleNamespace(dirs=[])
        self.reads = self.job.dirs      # verify's Context: the dirs and check.read
        self.env, self.wall_sec, self.memory_mb, self.key = {}, 30, 1024, None
        self.wrap, self.stop = al21.WRAP, threading.Event()
        self.roots = types.SimpleNamespace(home=case.home.root)

    def event(self, name, **f):
        self.events.append((name, f))


class RaisedTest(al21.Case):

    def setUp(self):
        super().setUp()
        if al21.BACKEND is None:
            self.skipTest("no wall is proved on %s" % sys.platform)

    def test_a_raise_before_the_second_start_keeps_the_first_commands_exit(self):
        ctx = _Ctx(self)
        started, _told, raised = V.teller(ctx, self.run_dir, 1, lambda argv: None)
        real = check._folders_hold

        def hold(given, worktree, check_dir, log_dir, n):
            if n == 2:
                raise KeyboardInterrupt
            return real(given, worktree, check_dir, log_dir, n)
        with mock.patch.object(check, "_folders_hold", hold):
            with self.assertRaises(KeyboardInterrupt):
                V.check_once(ctx, None, [writes("one.txt"), writes("two.txt")], self.wt,
                              self.run_dir, 1, started=started, raised=raised)
        names = [(n, f["command"]) for n, f in ctx.events]
        self.assertEqual(names, [("check.start", 1), ("check.end", 1)], ctx.events)
        end = ctx.events[1][1]
        self.assertEqual((end["exit"], end["cut"]), (0, None), end)
        self.assertEqual(end["log"], os.path.join(self.run_dir, "log", "round-1-1.log"))

    def test_a_raise_in_a_command_still_ends_it_with_no_exit(self):
        ctx = _Ctx(self)
        started, _told, raised = V.teller(ctx, self.run_dir, 1, lambda argv: None)

        def one(*a, **kw):
            raise KeyboardInterrupt
        with mock.patch.object(check, "_one", one):
            with self.assertRaises(KeyboardInterrupt):
                V.check_once(ctx, None, [writes("one.txt")], self.wt, self.run_dir, 1,
                              started=started, raised=raised)
        self.assertEqual([n for n, _f in ctx.events], ["check.start", "check.end"], ctx.events)
        self.assertEqual(ctx.events[1][1]["exit"], None)


if __name__ == "__main__":
    unittest.main()
