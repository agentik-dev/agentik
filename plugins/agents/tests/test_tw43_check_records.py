#!/usr/bin/python3
"""Row tw43-check-records: NICE n377 (`runs._sweep` and a check group's record beside a run
folder), n378 (`check._one`'s windows between `Popen` and the `try`, and in `_mark`) and n379
(`_unmark` removes only its own record), each as a test.

Run as `python3 tests/test_tw43_check_records.py [Class]`. No test starts the real claude: each
check command is `/bin/sh` in a temp folder of its own. Stdlib, 3.9.
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_tw40_check_group as tw40  # noqa: E402
from test_tw40_check_group import RUNS, C, GROUP, beside, one  # noqa: E402

OLD = time.time() - RUNS.WEEK - 3600


class SweepTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="tw43-")
        self.addCleanup(lambda: shutil.rmtree(self.td, True))
        self.roots = types.SimpleNamespace(state=self.td)
        self.runs = os.path.join(self.td, "runs")
        os.makedirs(self.runs)

    def folder(self, run, when=OLD, pid=4242):
        path = os.path.join(self.runs, run)
        os.makedirs(path)
        rec = os.path.join(path, "run.json")
        with open(rec, "w") as fh:
            fh.write('{"pid": %d, "pid_started": "x"}' % pid)
        for p in (rec, path):
            os.utime(p, (when, when))
        return path

    def record(self, run, when=OLD):
        path = beside(os.path.join(self.runs, run))
        with open(path, "w") as fh:
            fh.write('{"pid": 4242, "at": 1.0, "by": 1.0, "wall_sec": 5}')
        os.utime(path, (when, when))
        return path

    def sweep(self, alive=lambda pid, started: False):
        RUNS._sweep(self.roots, alive, time.time())

    def test_n377_a_swept_folder_takes_its_record(self):
        self.folder("c9-01")
        rec = self.record("c9-01")
        self.sweep()
        self.assertFalse(os.path.lexists(os.path.join(self.runs, "c9-01")))
        self.assertFalse(os.path.lexists(rec), "the record outlived its run folder")

    def test_n377_a_record_whose_run_is_gone_goes(self):
        rec = self.record("c9-02")
        self.sweep()
        self.assertFalse(os.path.lexists(rec))

    def test_n377_a_record_a_live_run_may_still_write_is_kept(self):
        """A fresh record (its folder gone or swept), and a week-old one beside a folder that is
        kept (its pid alive, or the folder fresh), are each kept."""
        self.folder("c9-01")
        fresh = [self.record("c9-01", time.time()), self.record("c9-03", time.time())]
        self.folder("c9-04", pid=os.getpid())
        self.folder("c9-05", when=time.time())
        kept = [self.record("c9-04"), self.record("c9-05")]
        self.sweep(alive=lambda pid, started: pid == os.getpid())
        self.assertFalse(os.path.lexists(os.path.join(self.runs, "c9-01")))
        for path in fresh + kept:
            self.assertTrue(os.path.exists(path), path)

    def test_n377_other_dot_names_are_kept(self):
        for name in (".c9-01.check-group.json.tmp.1.2", ".notes", "." + GROUP):
            path = os.path.join(self.runs, name)
            with open(path, "w") as fh:
                fh.write("{}")
            os.utime(path, (OLD, OLD))
        self.sweep()
        self.assertEqual(sorted(os.listdir(self.runs)),
                         sorted([".c9-01.check-group.json.tmp.1.2", ".notes", "." + GROUP]))


class Cut(BaseException):
    pass


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="tw43-")
        self.addCleanup(lambda: shutil.rmtree(self.td, True))
        self.group = os.path.join(self.td, ".r." + GROUP)
        self.made = []
        real = C.subprocess.Popen

        def popen(*a, **k):
            self.made.append(real(*a, **k))
            self.addCleanup(lambda p=self.made[-1]: tw40.Base._killpg(p.pid))
            return self.made[-1]
        patch = mock.patch.object(C.subprocess, "Popen", popen)
        patch.start()
        self.addCleanup(patch.stop)

    def ended(self):
        for p in self.made:
            self.assertIsNotNone(p.poll(), "the group runs on")
        self.assertFalse(os.path.lexists(self.group), "the record outlived the group")

    def test_n378_a_thread_that_cannot_be_made_ends_the_group_and_its_record(self):
        class Thread(threading.Thread):
            def __init__(self, *a, **k):
                if k.get("target") in (C._drain, C._sample):
                    raise RuntimeError("can't make a thread")
                super().__init__(*a, **k)
        with mock.patch.object(C.threading, "Thread", Thread):
            with self.assertRaises(RuntimeError):
                one(self.td, self.group)
        self.ended()

    def test_n378_an_event_that_cannot_be_made_leaves_no_group(self):
        def event():
            raise RuntimeError("can't make an event")
        with mock.patch.object(C.threading, "Event", event):
            with self.assertRaises(RuntimeError):
                one(self.td, self.group)
        self.ended()

    def test_n378_a_base_exception_after_the_records_rename_ends_the_group_and_the_record(self):
        real = C._write_log

        def write(path, data):
            real(path, data)
            if path == self.group:
                raise Cut()
        with mock.patch.object(C, "_write_log", write):
            with self.assertRaises(Cut):
                one(self.td, self.group)
        self.assertEqual(len(self.made), 1)
        self.ended()


class UnmarkTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="tw43-")
        self.addCleanup(lambda: shutil.rmtree(self.td, True))
        self.group = os.path.join(self.td, ".r." + GROUP)
        self.mine = b'{"pid": 4241, "at": 1.0, "by": 1.0, "wall_sec": 5}'
        self.newer = b'{"pid": 4242, "at": 2.0, "by": 2.0, "wall_sec": 5}'
        with open(self.group, "wb") as fh:
            fh.write(self.mine)

    def test_n379_a_record_replaced_after_the_read_is_kept(self):
        """The next check's record, written by a rename right after `_unmark` read its own."""
        newer, group = self.newer, self.group
        hook = []

        class Os:
            def __getattr__(self, name):
                return getattr(os, name)

            @staticmethod
            def read(fd, n):
                got = os.read(fd, n)
                if not hook:
                    hook.append(1)
                    tmp = group + ".next"
                    with open(tmp, "wb") as fh:
                        fh.write(newer)
                    os.replace(tmp, group)
                return got
        with mock.patch.object(C, "os", Os()):
            C._unmark(self.group, self.mine)
        with open(self.group, "rb") as fh:
            self.assertEqual(fh.read(), self.newer)
        self.assertEqual(os.listdir(self.td), [os.path.basename(self.group)])

    def test_n379_its_own_record_is_removed_and_nothing_is_left(self):
        C._unmark(self.group, self.mine)
        self.assertEqual(os.listdir(self.td), [])

    def test_n379_another_record_is_kept_as_it_was(self):
        st = os.stat(self.group)
        C._unmark(self.group, self.newer)
        self.assertEqual(os.stat(self.group).st_ino, st.st_ino)
        self.assertEqual(os.listdir(self.td), [os.path.basename(self.group)])


if __name__ == "__main__":
    unittest.main(verbosity=1)
