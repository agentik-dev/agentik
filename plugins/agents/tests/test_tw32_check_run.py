#!/usr/bin/python3
"""Row tw32-check-run: the check's start, run and probe rows n251, n297, n315, n316, n317, n326.

Run as `python3 tests/test_tw32_check_run.py [Class]`. No test starts the real claude or reads the
live state: every command runs in a temp home under this platform's real wall where one is proved
(the start's under a list's copy for a wall), the probe's CLI is al2's fake. Stdlib, 3.9.

- n251: under a `TMPDIR` the wall refuses whole (`/private/tmp`), the probe's outside canary is
  made in the account's own temp folder, so `restricted` reads the CLI's restriction; al2's
  `own_temp()` refuses a folder this process cannot write, naming it.
- n297: a start of the same tree object takes the placeholders the last start left, where its
  command changed nothing in them; else they are built again. The kept folder goes at exit.
- n315: a signal after command n's record and before the next command's start ends command n's
  `check.start` with its exit, not `exit: null`.
- n316: a stop set before the call makes no folder, so the shard counts no round.
- n317: a stop already set wins over a later refusal of the next command.
- n326: `shown_bytes` cuts at 200 bytes and never inside an escape.
"""
import os
import subprocess
import stat
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al2_wall as al2  # noqa: E402  (the probe's fake CLI and own_temp)
import test_al21_check_runner as al21  # noqa: E402  (its temp home and its runner's call)
import test_al28_check_start as al28  # noqa: E402  (its made-up commands and stand-in wall)
from apilane import verify as V  # noqa: E402

C = al21.check
SH = al28.SH


def writes(name):
    return [SH, "-c", "echo made > %s" % name]


class _Ctx(object):
    def __init__(self, case):
        self.events = []
        self.check_run = C.run
        self.job = types.SimpleNamespace(dirs=[])
        self.reads = self.job.dirs      # verify's Context: the dirs and check.read
        self.env, self.wall_sec, self.memory_mb, self.key = {}, 30, 1024, None
        self.wrap, self.stop = al21.WRAP, threading.Event()
        self.roots = types.SimpleNamespace(home=case.home.root)

    def event(self, name, **f):
        self.events.append((name, f))


class WalledCase(al21.Case):

    def setUp(self):
        super().setUp()
        if al21.BACKEND is None:
            self.skipTest("no wall is proved on %s" % sys.platform)


# -- n326 ------------------------------------------------------------------------------------------
class ShownTest(unittest.TestCase):

    def test_the_cut_never_splits_an_escape(self):
        self.assertEqual(C.shown_bytes(["x" * 197 + "\udc80"]), "x" * 197)
        self.assertEqual(C.shown_bytes(["x" * 194 + "\udc80y"]), "x" * 194 + "\\udc80")
        self.assertEqual(C.shown_bytes(["é" * 150]), "é" * 100)
        self.assertEqual(C.shown_bytes(["a\udc80b"]), "a\\udc80b")
        for n in range(190, 201):
            got = C.shown_bytes(["x" * n + "\udc80" * 3])
            self.assertLessEqual(len(got.encode("utf-8")), 200, n)
            self.assertEqual(got.replace("\\udc80", ""), "x" * n, (n, got))


# -- n316, n317 ------------------------------------------------------------------------------------
class StopTest(WalledCase):

    def test_a_stop_set_before_the_call_makes_no_folder_and_counts_no_round(self):
        stop, seen = threading.Event(), []
        stop.set()
        slot = types.SimpleNamespace(check_runs=0)
        ctx = _Ctx(self)
        recs, code = V.check_once(ctx, slot, [writes("one.txt")], self.wt, self.run_dir, 1,
                                   stop=stop, started=lambda n, argv: seen.append((n, argv)))
        self.assertIsNone(code)
        self.assertEqual([(r["argv"], r["exit"], r["cut"]) for r in recs],
                         [(writes("one.txt"), None, "stopped")])
        self.assertEqual(seen, [(1, writes("one.txt"))])
        self.assertEqual(os.listdir(self.run_dir), [])
        self.assertEqual(slot.check_runs, 0)

    def test_a_stop_set_before_a_refusal_of_the_next_command_wins(self):
        stop = threading.Event()
        real_one, real_hold = C._one, C._folders_hold

        def one(*a, **kw):
            rec = real_one(*a, **kw)
            stop.set()
            return rec

        def hold(given, worktree, check_dir, log_dir, n):
            if n == 2:
                raise C.CheckError("check.folder", path=worktree, why="a made-up refusal")
            return real_hold(given, worktree, check_dir, log_dir, n)
        with mock.patch.object(C, "_one", one), mock.patch.object(C, "_folders_hold", hold):
            recs = self.check_run([writes("one.txt"), writes("two.txt")], stop=stop)
        self.assertEqual([(r["exit"], r["cut"]) for r in recs], [(0, None), (None, "stopped")])
        self.assertFalse(os.path.lexists(os.path.join(self.wt, "two.txt")))


# -- n315 ------------------------------------------------------------------------------------------
class _Once(dict):
    """A record whose first read of `cut` raises the made-up signal: the check is past
    `out.append(rec)` and before the next command's start."""

    def __getitem__(self, k):
        if k == "cut" and not getattr(self, "fired", False):
            self.fired = True
            raise KeyboardInterrupt
        return dict.__getitem__(self, k)


class SignalTest(WalledCase):

    def one(self):
        real = C._one
        return lambda *a, **kw: _Once(real(*a, **kw))

    def test_a_signal_after_the_record_keeps_the_commands_exit(self):
        ctx = _Ctx(self)
        started, _told, raised = V.teller(ctx, self.run_dir, 1, lambda argv: None)
        with mock.patch.object(C, "_one", self.one()):
            with self.assertRaises(KeyboardInterrupt):
                V.check_once(ctx, None, [writes("one.txt"), writes("two.txt")], self.wt,
                              self.run_dir, 1, started=started, raised=raised)
        self.assertEqual([(n, f["command"]) for n, f in ctx.events],
                         [("check.start", 1), ("check.end", 1)], ctx.events)
        end = ctx.events[1][1]
        self.assertEqual((end["exit"], end["cut"]), (0, None), end)

    def test_the_raise_carries_the_records(self):
        with mock.patch.object(C, "_one", self.one()):
            with self.assertRaises(KeyboardInterrupt) as cm:
                self.check_run([writes("one.txt"), writes("two.txt")])
        self.assertEqual([(r["exit"], r["cut"]) for r in cm.exception.records], [(0, None)])


# -- n297 ------------------------------------------------------------------------------------------
class KeptTest(al28.Bin, unittest.TestCase):

    def setUp(self):
        self.make_bin()
        self.built = []
        real = C._placeholders

        def placeholders(worktree, tree):
            self.built.append(worktree)
            return real(worktree, tree)
        patcher = mock.patch.object(C, "_placeholders", placeholders)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(C.drop_kept)
        C.drop_kept()

    def start(self, text, tree):
        return C.start([SH, "-c", text], dirs=[], env={}, memory_mb=1024, home=self.fake_home,
                       path="/usr/bin:/bin", wrap=open_wrap, tree=tree)

    @staticmethod
    def top_of(rec):
        return os.path.dirname(os.path.dirname(os.path.dirname(rec["log"])))

    def test_an_acl_or_a_flag_a_command_set_is_a_changed_tree(self):     # review 1 F1
        tree = [("100755", "scripts/check"), ("100644", "src/a.py")]
        for mark in ("chmod +a 'everyone deny write' src/a.py", "chflags uchg src/a.py"):
            with self.subTest(mark=mark):
                C.drop_kept()
                del self.built[:]
                one = self.start(mark + " && exit 3", tree)
                if one["exit"] != 3:
                    self.skipTest("this volume takes no ACL or flag: %r" % (one,))
                self.addCleanup(subprocess.run, ["chflags", "-R", "nouchg", self.top_of(one)],
                                capture_output=True)
                two = self.start("echo x >> src/a.py && exit 5; exit 6", tree)
                self.assertEqual((two["exit"], len(self.built)), (5, 2))

    def test_a_second_start_of_the_same_tree_takes_the_kept_placeholders(self):
        tree = [("100755", "scripts/check"), ("100644", "src/a.py")]
        one = self.start("test -x scripts/check && exit 3", tree)
        two = self.start("test -x scripts/check && test -f src/a.py && exit 4", tree)
        self.assertEqual([(one["exit"], one["cut"]), (two["exit"], two["cut"])],
                         [(3, None), (4, None)])
        self.assertEqual(len(self.built), 1)
        top = self.top_of(two)
        self.assertEqual(top, self.top_of(one))
        self.assertTrue(os.path.isdir(top))
        C.drop_kept()
        self.assertFalse(os.path.lexists(top))

    def test_a_start_that_changed_the_tree_is_not_kept(self):
        tree = [("100755", "scripts/check")]
        for text in ("echo exit 127 > scripts/check; exit 0", ": > made-up-new; exit 0",
                     "chmod 644 scripts/check; exit 0"):
            one = self.start(text, tree)
            self.assertFalse(os.path.lexists(self.top_of(one)), text)
            two = self.start("test -x scripts/check && ! test -s scripts/check && "
                             "! test -e made-up-new && exit 5", tree)
            self.assertEqual((two["exit"], two["cut"]), (5, None), text)
            C.drop_kept()
        self.assertEqual(len(self.built), 6)

    def test_another_tree_removes_the_kept_one(self):
        one = self.start("exit 0", [("100644", "a")])
        two = self.start("test -f b && exit 6", [("100644", "b")])
        self.assertEqual(two["exit"], 6)
        self.assertFalse(os.path.lexists(self.top_of(one)))
        self.assertEqual(len(self.built), 2)

    def test_no_tree_keeps_nothing(self):
        rec = self.start("exit 0", None)
        self.assertFalse(os.path.lexists(self.top_of(rec)))


def open_wrap(argv, **_k):
    return list(argv)


# -- n251 ------------------------------------------------------------------------------------------
class ProbeTmpTest(al2.ProbeCase):

    def test_under_a_private_tmp_tmpdir_the_outside_canary_reads_the_clis_restriction(self):
        if sys.platform != "darwin":
            self.skipTest("the wall refuses /private/tmp on macOS alone")
        folder = os.path.realpath(tempfile.mkdtemp(prefix="tw32-tmp-", dir="/private/tmp"))
        self.addCleanup(al2.shutil.rmtree, folder, True)
        tempfile.tempdir = folder
        rec = self.run_probe("outside")
        self.assertIs(rec["restricted"], False, rec)
        rec = self.run_probe("good")
        self.assertIs(rec["restricted"], True, rec)
        self.assertEqual(os.listdir(folder), [])


class OwnTempTest(unittest.TestCase):

    def test_an_unwritable_temp_folder_is_refused_by_name(self):
        folder = os.path.realpath(tempfile.mkdtemp(prefix="tw32-own-"))
        self.addCleanup(al2.shutil.rmtree, folder, True)
        os.chmod(folder, stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(os.chmod, folder, 0o700)
        done = types.SimpleNamespace(returncode=0, stdout=folder + "/\n")
        with mock.patch.object(al2.sys, "platform", "darwin"), \
                mock.patch.object(al2.subprocess, "run", return_value=done):
            with self.assertRaises(OSError) as cm:
                al2.own_temp()
        self.assertIn(folder, str(cm.exception))
        self.assertIn("not writable", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
