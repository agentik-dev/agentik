#!/usr/bin/python3
"""Row tw28-check-start-notes: the check start's and the sweep's rows n294, n295, n296, n301.

Run as `python3 tests/test_tw28_check_start_notes.py [Class]`. No test starts the real claude or
reads the live state: every repo is a throwaway in a temp folder, every turn a stand-in, the
probe's verdict injected; the start's commands are real child processes in temp folders under a
list's copy for a wall, and the sweep's processes are made-up pids behind stand-in calls. Stdlib,
3.9.
"""
import os
import signal
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al28_check_start as al28  # noqa: E402  (its made-up commands and stand-in wall)
from apilane import check as C  # noqa: E402
from apilane import fanout as F  # noqa: E402

SH = al28.SH
open_wrap = al28.open_wrap


class ShownTest(unittest.TestCase):
    """n296: `shown_bytes` keeps a lone surrogate as its escape, never drops it."""

    def test_a_lone_surrogate_is_shown_as_its_escape(self):
        self.assertEqual(C.shown_bytes(["a\udc80b"]), "a\\udc80b")

    def test_the_cut_stays_on_a_character_boundary(self):
        got = C.shown_bytes(["é" * 150])
        self.assertEqual(got, "é" * 100)
        got = C.shown_bytes(["x" * 197 + "\udc80"])
        self.assertEqual(got, "x" * 197)     # n326: never a part of the escape


class RemoveTest(al28.Bin, unittest.TestCase):
    """n295: the start's temporary folder is gone after a check made a folder in it unreadable;
    a failure to remove it is written to stderr, never raised."""

    def setUp(self):
        self.make_bin()

    def start(self, text):
        return C.start([SH, "-c", text], dirs=[], env={}, memory_mb=1024, home=self.fake_home,
                       path="/usr/bin:/bin", wrap=open_wrap)

    @staticmethod
    def top_of(rec):
        return os.path.dirname(os.path.dirname(os.path.dirname(rec["log"])))

    def test_a_folder_made_unreadable_is_removed(self):
        rec = self.start("mkdir -p d/e e && : > d/e/f && : > e/g && chmod 000 d/e d && "
                         "chmod 500 e && exit 0")
        self.assertEqual((rec["exit"], rec["cut"]), (0, None))
        top = self.top_of(rec)
        self.assertTrue(os.path.basename(top).startswith("apilane-start-"), top)
        self.assertFalse(os.path.lexists(top))

    def test_a_failure_to_remove_is_logged_not_raised(self):
        def fails(path, *a, **k):
            raise PermissionError(13, "made-up refusal", path)
        made = []
        real = C.tempfile.mkdtemp

        def mkdtemp(**k):
            made.append(real(**k))
            return made[-1]
        with mock.patch.object(C.shutil, "rmtree", fails), \
                mock.patch.object(C.tempfile, "mkdtemp", mkdtemp), \
                mock.patch.object(C.sys, "stderr") as err:
            rec = self.start("exit 0")
        self.addCleanup(C.shutil.rmtree, made[0], True)
        self.assertEqual(rec["exit"], 0)
        said = "".join(c.args[0] for c in err.write.call_args_list)
        self.assertIn("made-up refusal", said)
        self.assertIn(os.path.basename(made[0]), said)


class SweepTest(unittest.TestCase):
    """n301: the sweep scans until `SWEEP_QUIET_SCANS` scans in a row found nothing new, at most
    `SWEEP_SCANS` scans; a raise in the recheck returns the count already ended."""

    def setUp(self):
        self.tag = "/made/up/check-tag/" + "c" * 32
        self.sent = []

    def kill(self, pid, sig):
        self.sent.append((pid, sig))

    def says(self, pids, *, raises=()):
        def says(pid, path):
            if pid == os.getpid() or pid not in pids:
                return 0
            if pid in raises and any(p == pid and s == signal.SIGSTOP for p, s in self.sent):
                raise RuntimeError("a made-up fault in the recheck")
            return 0 if path == self.tag else 1
        return says

    def chain(self):
        """A fork chain: 6001 at the first scan, nothing new at the second, its child 6002 at
        the third."""
        lists = [[6001], [6001], [6001, 6002]]
        return lambda: lists.pop(0) if len(lists) > 1 else list(lists[0])

    def test_a_chain_seen_after_a_quiet_scan_is_ended(self):
        n = C.sweep(self.tag, says=self.says([6001, 6002]), pids=self.chain(), kill=self.kill)
        self.assertEqual(n, 2)
        self.assertEqual(self.sent, [(6001, signal.SIGSTOP), (6002, signal.SIGSTOP),
                                     (6001, signal.SIGKILL), (6002, signal.SIGKILL)])

    def test_at_one_quiet_scan_the_sweep_stops_at_a_scan_with_nothing_new(self):
        with mock.patch.object(C, "SWEEP_QUIET_SCANS", 1):
            n = C.sweep(self.tag, says=self.says([6001, 6002]), pids=self.chain(),
                        kill=self.kill)
        self.assertEqual(n, 1)
        self.assertEqual(self.sent, [(6001, signal.SIGSTOP), (6001, signal.SIGKILL)])

    def test_the_scans_stay_bounded(self):
        scans = []

        def pids():
            scans.append(1)
            return [7001]
        with mock.patch.object(C, "SWEEP_QUIET_SCANS", 3600):
            self.assertEqual(C.sweep(self.tag, says=self.says([7001]), pids=pids,
                                     kill=self.kill), 1)
        self.assertEqual(len(scans), C.SWEEP_SCANS)

    def test_a_raise_in_the_recheck_returns_the_count_already_ended(self):
        n = C.sweep(self.tag, says=self.says([8001, 8002, 8003], raises=[8002]),
                    pids=lambda: [8001, 8002, 8003], kill=self.kill)
        self.assertEqual(n, 1)
        self.assertEqual(self.sent[3:], [(8001, signal.SIGKILL), (8002, signal.SIGCONT),
                                         (8003, signal.SIGCONT)])


class ReuseTest(al28.Bin, al28.al21b.Checks):
    """n294: in one process the run reuses the plan's passing start for the same base and
    command, once; a refused start is never kept."""

    def setUp(self):
        super().setUp()
        self.make_bin()
        self.started = []
        patch = mock.patch.object(F, "check_on_file", return_value=[])
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: getattr(F, "_STARTED", {}).clear())

    def start(self, argv, **k):
        self.started.append(list(argv))
        return C.start(argv, wrap=open_wrap, **k)

    def plan(self, job):
        return F.plan(job, lane=self.lane(), roots=self.roots,
                      check_dirs=lambda d, home: list(d), start=self.start)

    def test_the_run_after_the_plan_starts_nothing_again(self):
        job = self.cjob({"commands": [[SH, "-c", "exit 0"]]})
        self.plan(job)
        self.assertEqual(len(self.started), 1)
        self.fan(job, check_start=self.start)
        self.assertEqual(len(self.started), 1)
        self.fan(self.cjob({"commands": [[SH, "-c", "exit 0"]]}, id="c2"), check_start=self.start)
        self.assertEqual(len(self.started), 2, "a kept start is used once")

    def test_a_refused_start_is_never_kept(self):
        job = self.cjob({"commands": [[self.shim]]})
        refs = []
        F.plan(job, lane=self.lane(), roots=self.roots, check_dirs=lambda d, home: list(d),
               start=self.start, refusals=refs)
        self.assertEqual([r.code for r in refs], ["check.start"])
        code, _f = al28.code_of(self.fan, job, check_start=self.start)
        self.assertEqual(code, "check.start")
        self.assertEqual(len(self.started), 2)
        self.assertEqual(F._STARTED, {})


if __name__ == "__main__":
    unittest.main()
