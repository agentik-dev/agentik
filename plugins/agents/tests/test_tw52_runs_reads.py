#!/usr/bin/python3
"""Row tw52-runs-reads: a left check group's reads and the sweep's liveness read: n412, n418.

n412: `runs.left_checks` reaches `gone` by an unreadable `by`, a start-time read raising
OSError, a `ps` start text that does not parse and `getpgid` raising; its docstring names each,
and the comment above `messages.GONE` names `getpgid` raising. n418: `proc.presence` tells a
process that is absent from a read that failed, and `runs._sweep` removes a writer's temporary
name only where `ps` ran and named no process.

Run as `python3 tests/test_tw52_runs_reads.py [Class]`. No test starts the real claude and none
signals a process outside its own child. Stdlib, 3.9.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_tw40_check_group as tw40  # noqa: E402  (a check group's record)
from test_tw40_check_group import RUNS, C, MSG, PROC, GROUP  # noqa: E402
from test_tw49_unmark_sweep import dead_pid  # noqa: E402


class GoneCasesTest(tw40.Base):
    """n412: each way to `gone` reads `gone`, never signalled, and the child lives on."""

    def gone(self, fid, by=None, **k):
        kid, at = self.kid()
        self.job(fid)
        rec = {"pid": kid.pid, "at": at}
        rec.update({"by": by} if by is not None else {})
        self.plant(C.group_at(self.folder(fid + "-01")), rec)
        for end in (False, True):    # with `end` the record goes: it is read last
            got, sent = self.left(fid, end=end, **k)
            self.assertEqual((got, sent), ([{"run": fid + "-01", "pid": kid.pid,
                                             "state": "gone"}], []), (fid, end))
        self.assertIsNone(kid.poll())
        return kid

    def test_an_unreadable_by(self):
        self.gone("c1", by="x")

    def test_the_start_time_read_raising(self):
        def raising(pid):
            raise OSError("ps")
        self.gone("c2", started=raising)

    def test_a_start_text_that_does_not_parse(self):
        self.gone("c3", started=lambda pid: "not a time")

    def test_getpgid_raising(self):
        def raising(pid):
            raise ProcessLookupError(pid)
        self.gone("c4", getpgid=raising)


class WordsTest(unittest.TestCase):
    def test_n412_the_docstring_names_each_way_to_gone(self):
        doc = " ".join(RUNS.left_checks.__doc__.split())
        for case in ("another start time", "its own group", "`getpgid` raising", "`at` or `by`",
                     "start-time read raising OSError", "start text that does not parse"):
            self.assertIn(case, doc, case)

    def test_n412_the_comment_above_gone_names_getpgid_raising(self):
        with open(MSG.__file__, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
        at = next(i for i, line in enumerate(lines) if line.startswith("GONE = "))
        above = []
        for line in reversed(lines[:at]):
            if not line.startswith("#"):
                break
            above.insert(0, line.lstrip("# "))
        text = " ".join(" ".join(above).split())
        for case in ("another start time", "its own group", "`getpgid` raises", "`at` or `by`"):
            self.assertIn(case, text, case)


def answers(rc, text):
    """A `subprocess.run` that answers `ps` with this exit code and text."""
    return lambda argv, **k: subprocess.CompletedProcess(argv, rc, stdout=text)


class PresenceTest(unittest.TestCase):
    """n418: one read tells absence (`ps` ran and named no process) from a failed read."""

    def test_present_and_absent(self):
        self.assertEqual(PROC.presence(os.getpid()), "present")
        self.assertEqual(PROC.presence(str(dead_pid())), "absent")
        for pid in (0, -3, "x", None, "1" * 30):
            self.assertEqual(PROC.presence(pid), "absent", pid)

    def test_a_read_that_does_not_say_absent_is_failed(self):
        with mock.patch.object(PROC, "_PS", "/nonexistent/ps"):
            self.assertEqual(PROC.presence(os.getpid()), "failed")
        with mock.patch.object(PROC.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("ps", 10)):
            self.assertEqual(PROC.presence(os.getpid()), "failed")
        for rc, text in ((0, "not a time"), (0, ""), (1, "Thu Dec 10 01:02:03 2026"), (2, ""),
                         (-9, "")):
            with mock.patch.object(PROC.subprocess, "run", answers(rc, text)):
                self.assertEqual(PROC.presence(4242), "failed", (rc, text))
        with mock.patch.object(PROC.subprocess, "run", answers(0, " Thu Dec 10 01:02:03  2026\n")):
            self.assertEqual(PROC.presence(4242), "present")

    def test_started_keeps_its_contract(self):
        self.assertIsInstance(PROC.started(os.getpid()), str)
        self.assertIsNone(PROC.started(dead_pid()))
        with mock.patch.object(PROC.subprocess, "run", answers(0, "not a time")):
            self.assertEqual(PROC.started(4242), "not a time")
        with mock.patch.object(PROC.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("ps", 10)):
            self.assertIsNone(PROC.started(4242))


class SweepGapTest(unittest.TestCase):
    """n418: a `ps` that fails once, on the other pid's read, keeps a live writer's name."""

    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="tw52-")
        self.addCleanup(lambda: shutil.rmtree(self.td, True))
        self.roots = types.SimpleNamespace(state=self.td)
        self.runs = os.path.join(self.td, "runs")
        os.makedirs(self.runs)

    def name(self, pid):
        n = ".c9-01.%s.tmp.%d.1" % (GROUP, pid)
        with open(os.path.join(self.runs, n), "wb") as fh:
            fh.write(b"{}")
        return n

    def sweep(self):
        RUNS._sweep(self.roots, lambda pid, started: False, time.time())

    def test_one_failed_read_keeps_a_live_writers_name(self):
        kid = subprocess.Popen(["/bin/sh", "-c", "exec sleep 30"])
        self.addCleanup(kid.wait)
        self.addCleanup(kid.kill)
        n = self.name(kid.pid)
        real, runs = subprocess.run, []

        def once(*a, **k):      # the first `ps` times out, every later one works
            runs.append(a)
            if len(runs) == 1:
                raise subprocess.TimeoutExpired("ps", 10)
            return real(*a, **k)
        with mock.patch.object(PROC.subprocess, "run", once):
            self.sweep()
        self.assertEqual(os.listdir(self.runs), [n])
        self.sweep()            # `ps` names it: kept
        self.assertEqual(os.listdir(self.runs), [n])
        kid.kill()
        kid.wait()
        self.sweep()            # `ps` ran and named no process: it goes
        self.assertEqual(os.listdir(self.runs), [])

    def test_one_read_per_name(self):
        self.name(dead_pid())
        real, runs = subprocess.run, []
        with mock.patch.object(PROC.subprocess, "run",
                               lambda *a, **k: runs.append(a) or real(*a, **k)):
            self.sweep()
        self.assertEqual((os.listdir(self.runs), len(runs)), ([], 1))


if __name__ == "__main__":
    unittest.main()
