#!/usr/bin/python3
"""Row tw49-unmark-sweep: NICE n407 (`check._unmark` puts a record it set aside back only where
no record was written meanwhile) and n409 (`runs._sweep` takes the temporary names a check's
group record leaves in `runs/` once their writer is no longer alive), each as a test.

Run as `python3 tests/test_tw49_unmark_sweep.py [Class]`. No test starts the real claude and none
signals a process. Stdlib, 3.9.
"""
import os
import shutil
import subprocess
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
from test_tw40_check_group import RUNS, C, GROUP, PROC, beside  # noqa: E402

MINE = b'{"pid": 4241, "at": 1.0, "by": 1.0, "wall_sec": 5}'
B = b'{"pid": 4242, "at": 2.0, "by": 2.0, "wall_sec": 5}'
LATER = b'{"pid": 4243, "at": 3.0, "by": 3.0, "wall_sec": 5}'


def put(path, data):
    tmp = path + ".w"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def got(path):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def dead_pid():
    """A pid whose process has ended and been reaped (no signal is sent to learn it)."""
    p = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
    p.wait()
    return p.pid


class UnmarkTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="tw49-")
        self.addCleanup(lambda: shutil.rmtree(self.td, True))
        self.group = os.path.join(self.td, ".r." + GROUP)
        put(self.group, MINE)

    def unmark(self, while_aside=None):
        """`_unmark` of MINE, where B is renamed in right after its first read, and
        `while_aside` runs right after B is taken aside (the fault injected)."""
        group, real_read, real_rename, hook = self.group, os.read, os.rename, []

        class Os:
            def __getattr__(self, name):
                return getattr(os, name)

            @staticmethod
            def read(fd, k):
                out = real_read(fd, k)
                if not hook:
                    hook.append(1)
                    put(group, B)
                return out

            @staticmethod
            def rename(a, b):
                real_rename(a, b)
                if a == group and while_aside:
                    while_aside()
        with mock.patch.object(C, "os", Os()):
            C._unmark(group, MINE)

    def asides(self):
        return [n for n in os.listdir(self.td) if ".unmark." in n]

    def test_n407_a_record_written_while_another_is_aside_is_never_overwritten(self):
        self.unmark(lambda: put(self.group, LATER))
        self.assertEqual(got(self.group), LATER, "the record written meanwhile was overwritten")
        aside = self.asides()
        self.assertEqual(len(aside), 1, aside)
        self.assertEqual(got(os.path.join(self.td, aside[0])), B, "B is kept aside, not removed")

    def test_n407_a_record_aside_goes_back_where_the_path_is_absent(self):
        ino = []
        self.unmark(lambda: ino.append(os.lstat(os.path.join(self.td, self.asides()[0])).st_ino))
        self.assertEqual(got(self.group), B)
        st = os.lstat(self.group)
        self.assertEqual((st.st_ino, st.st_nlink), (ino[0], 1), "the same file, one link")
        self.assertEqual(os.listdir(self.td), [os.path.basename(self.group)])

    def test_n407_its_own_record_still_goes(self):
        C._unmark(self.group, MINE)
        self.assertEqual(os.listdir(self.td), [])


class SweepTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="tw49-")
        self.addCleanup(lambda: shutil.rmtree(self.td, True))
        self.roots = types.SimpleNamespace(state=self.td)
        self.runs = os.path.join(self.td, "runs")
        os.makedirs(self.runs)

    def file(self, name, data=MINE):
        path = os.path.join(self.runs, name)
        put(path, data)
        return path

    def sweep(self):
        RUNS._sweep(self.roots, lambda pid, started: False, time.time())

    def test_n409_a_gone_writers_temporary_names_go(self):
        dead = dead_pid()
        for kind in ("tmp", "unmark"):
            self.file(".c9-01.%s.%s.%d.123" % (GROUP, kind, dead))
        self.sweep()
        self.assertEqual(os.listdir(self.runs), [])

    def test_n409_a_live_writers_names_and_other_names_are_kept(self):
        me = os.getpid()
        kept = [".c9-01.%s.tmp.%d.1" % (GROUP, me), ".c9-01.%s.unmark.%d.1" % (GROUP, me),
                ".c9-01.%s.w" % GROUP, ".notes.tmp.%d.1" % dead_pid(), "c9-02.tmp.1.2"]
        for name in kept:
            self.file(name)
        kept.append(".c9-03.%s.tmp.%d.1" % (GROUP, dead_pid()))     # a folder, not a file
        os.makedirs(os.path.join(self.runs, kept[-1]))
        self.sweep()
        self.assertEqual(sorted(os.listdir(self.runs)), sorted(kept))

    def test_n409_the_start_time_read_is_the_only_proof(self):
        """A pid `ps` names is alive whatever the file's age; no process is signalled. n418: the
        read is `proc.presence`, once per name."""
        path = self.file(".c9-01.%s.unmark.77.1" % GROUP)
        old = time.time() - RUNS.WEEK * 52
        os.utime(path, (old, old))
        asked = []
        with mock.patch.object(PROC, "presence", lambda pid: asked.append(pid) or "present"), \
                mock.patch.object(os, "kill") as kill, mock.patch.object(os, "killpg") as killpg:
            self.sweep()
        self.assertTrue(os.path.exists(path))
        self.assertEqual(asked, ["77"])
        self.assertEqual((kill.call_count, killpg.call_count), (0, 0))

    def test_f1_a_failed_liveness_read_keeps_every_temporary_name(self):
        """Review 1 F1: `ps` missing, or timed out, is never "dead": the sweep's own file and a
        gone writer's are each kept."""
        names = [".c9-01.%s.tmp.%d.1" % (GROUP, os.getpid()),
                 ".c9-01.%s.unmark.%d.1" % (GROUP, dead_pid())]
        for name in names:
            self.file(name)
        with mock.patch.object(PROC, "_PS", "/nonexistent/ps"):
            self.sweep()
        self.assertEqual(sorted(os.listdir(self.runs)), sorted(names))
        with mock.patch.object(PROC.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("ps", 10)):
            self.sweep()
        self.assertEqual(sorted(os.listdir(self.runs)), sorted(names))

    def test_f1_a_live_writer_is_writing_while_ps_times_out(self):
        group = beside(os.path.join(self.runs, "c9-01"))
        real = os.replace

        def replace(a, b):
            if b == group:
                with mock.patch.object(PROC.subprocess, "run",
                                       side_effect=subprocess.TimeoutExpired("ps", 10)):
                    self.sweep()
            return real(a, b)
        with mock.patch.object(C.os, "replace", replace):
            self.assertTrue(C._mark(group, MINE), "the live writer's record was not written")
        self.assertEqual(got(group), MINE)

    def test_f2_only_a_regular_file_goes(self):
        target = os.path.join(self.td, "keep")
        put(target, MINE)
        link = ".c9-01.%s.tmp.%d.1" % (GROUP, dead_pid())
        os.symlink(target, os.path.join(self.runs, link))
        fifo = ".c9-02.%s.unmark.%d.1" % (GROUP, dead_pid())
        os.mkfifo(os.path.join(self.runs, fifo))
        self.sweep()
        self.assertEqual(sorted(os.listdir(self.runs)), sorted([link, fifo]))
        self.assertEqual(got(target), MINE)

    def test_f3_only_ascii_digits_are_a_pid(self):
        names = [".c9-01.%s.tmp.٩٩٩٩٩٩.1" % GROUP,
                 ".c9-02.%s.unmark.%d.١" % (GROUP, dead_pid())]
        for name in names:
            self.file(name)
        self.sweep()
        self.assertEqual(sorted(os.listdir(self.runs)), sorted(names))

    def test_n409_a_record_a_live_writer_is_writing_is_kept(self):
        """The sweep runs inside `_write_log`'s window, between its new name and its rename."""
        group = beside(os.path.join(self.runs, "c9-01"))
        real, seen = os.replace, []

        def replace(a, b):
            if b == group:
                self.sweep()
                seen.append(sorted(os.listdir(self.runs)))
            return real(a, b)
        with mock.patch.object(C.os, "replace", replace):
            self.assertTrue(C._mark(group, MINE))
        self.assertEqual(seen, [[".c9-01.%s.tmp.%d.%d" % (GROUP, os.getpid(),
                                                          threading.get_ident())]])
        self.assertEqual(got(group), MINE)


if __name__ == "__main__":
    unittest.main(verbosity=1)
