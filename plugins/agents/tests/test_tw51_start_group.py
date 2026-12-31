#!/usr/bin/python3
"""Fill row tw51-start-group: the start's group record and the test helpers after tw44, n397,
n398, n399, n400, n401 (n411 is `test_ux12_verbs`' own watch test under `trap '' INT`).

n397: a record whose group is another account's (EPERM) keeps its folder only while the record
is younger than `check.START_KEEP_SEC`; an older one is removed, and nothing is signalled. n400: a
start killed between its command's start and its record leaves the empty file `_one` makes
first, so the next start's sweep keeps the folder while that group runs, within the same bound;
an empty FIFO is still no group. n401: a record is read up to `check.RECORD_MAX` bytes; a longer
one is a group that runs, with no bound since tw54's n420, which ages a record by its ctime too.
n398: no line of `test_tw42_start_tests.py`'s module docstring is over 100 characters. n399: both test helpers' `end_group` send SIGKILL once and then
wait, so a pgid taken again while they wait is never killed.

Run as `python3 tests/test_tw51_start_group.py [Class]`. No test starts the real claude: the
starts run `/bin/sh` with no sandbox, in a temp folder of their own, and each group a test leaves
is ended in its cleanup. Stdlib, 3.9.
"""
import ast
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_tw42_start_tests as tw42  # noqa: E402  (its helper `end_group`, its lib path)
import test_tw44_start_sweep as tw44  # noqa: E402  (its helper `end_group`, `left`)
from apilane import check as C  # noqa: E402

# a start killed by SIGKILL between its command's start and the record of its group (n400):
# `_record` of a known pid ends the process, and its thread goes no step past the kill, which
# another thread may take; the command writes its pid to argv[3], then sleeps
KILLED = r"""import os, sys, time
sys.path.insert(0, sys.argv[1])
from apilane import check as C
def killed(*a):
    os.kill(os.getpid(), 9)
    while True:
        time.sleep(1)
C._record = killed
C.start(["/bin/sh", "-c", "echo $$ > %s; sleep 5; :" % sys.argv[3]], dirs=[], memory_mb=512,
        wrap=lambda a, **_k: list(a))
"""

# a start that runs `exit 0` once: its sweep runs first
PLAIN = r"""import sys
sys.path.insert(0, sys.argv[1])
from apilane import check as C
C.start(["/bin/sh", "-c", "exit 0"], dirs=[], memory_mb=512, wrap=lambda a, **_k: list(a))
"""


def run_child(code, tmp, *args):
    env = dict(os.environ, TMPDIR=tmp)
    return subprocess.run([sys.executable, "-I", "-c", code, tw42.LIB, tmp] + list(args),
                          env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=scaled(60))


def read_pid(path, within=5.0):
    """The pid the command wrote to `path`, waited for up to `within` seconds."""
    deadline = time.monotonic() + within
    while True:
        try:
            with open(path) as f:
                text = f.read().strip()
            if text.isdigit():
                return int(text)
        except (OSError, ValueError):
            pass
        if time.monotonic() > deadline:
            raise AssertionError("the command wrote no pid")
        time.sleep(0.02)


class RecordTest(unittest.TestCase):
    """n397, n401: what `_group_runs` reads of a planted record."""

    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="tw51-"))
        self.addCleanup(shutil.rmtree, self.top, True)
        os.mkdir(os.path.join(self.top, "run"))
        self.path = C.group_at(os.path.join(self.top, "run"))
        self.later = 0

    def plant(self, data, age=0):
        """n420 (tw54): a record is aged by its ctime too, which `utime` cannot set back, so `age`
        is how far the clock `runs` reads has moved on since the record was written."""
        with open(self.path, "wb") as f:
            f.write(data)
        self.later = age

    def runs(self):
        now = time.time() + self.later
        with mock.patch.object(C.time, "time", lambda: now):
            return C._group_runs(self.top)

    def test_another_accounts_group_is_kept_only_within_the_bound(self):
        self.plant(C._record(4242, 60, time.time(), time.time()))
        with mock.patch.object(C.os, "killpg", side_effect=PermissionError) as kp:
            self.assertTrue(self.runs())
            self.plant(C._record(4242, 60, time.time(), time.time()), C.START_KEEP_SEC + 60)
            self.assertFalse(self.runs())
        self.assertEqual({c.args[1] for c in kp.call_args_list}, {0}, "a signal was sent")

    def test_a_record_over_4096_bytes_of_a_live_group_is_read(self):
        rec = json.loads(C._record(os.getpgrp(), 60, time.time(), time.time()))
        rec["pad"] = "x" * 10000
        self.plant(json.dumps(rec).encode())
        self.assertTrue(self.runs())

    def test_a_record_over_the_cap_is_a_group_that_runs_with_no_bound(self):
        self.plant(b" " * (C.RECORD_MAX + 1))
        self.assertTrue(self.runs())
        self.plant(b" " * (C.RECORD_MAX + 1), C.START_KEEP_SEC + 60)
        self.assertTrue(self.runs())    # n420 (tw54): as tw51's brief said, kept

    def test_an_empty_record_is_kept_within_the_bound_and_no_record_is_removed(self):
        self.plant(b"")
        self.assertTrue(self.runs())
        self.plant(b"", C.START_KEEP_SEC + 60)
        self.assertFalse(self.runs())
        os.unlink(self.path)
        self.assertFalse(self.runs())
        os.mkfifo(self.path)
        self.assertFalse(self.runs())


class KilledBeforeRecordTest(unittest.TestCase):
    """n400: a start killed between `Popen` and `_mark` leaves its folder while its group runs."""

    def test_the_folder_stays_while_the_unrecorded_group_runs(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw51-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        pidf = os.path.join(tmp, "pid")
        p = run_child(KILLED, tmp, pidf)
        self.assertEqual(p.returncode, -signal.SIGKILL, p.stderr)
        pg = read_pid(pidf)
        self.addCleanup(tw44.end_group, pg, tw44.proc.started(pg))
        os.killpg(pg, 0)        # its `sleep 5` still runs in the folder
        (name,) = tw44.left(tmp)
        p = run_child(PLAIN, tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(tw44.left(tmp), [name], "the folder of a running group was removed")


class EndGroupTest(unittest.TestCase):
    """n399: each helper sends SIGKILL once, then waits for the group with signal 0."""

    def fake(self):
        sent = []

        def killpg(pg, sig):
            sent.append(sig)
            if len(sent) > 4:
                raise ProcessLookupError
        return sent, killpg

    def test_tw44_end_group_kills_once(self):
        sent, killpg = self.fake()
        born = "Thu Dec 10 10:00:00 2026"     # n419: the leader `ps` reads is the one learnt
        with mock.patch.object(tw44.os, "killpg", killpg), \
                mock.patch.object(tw44.proc, "started", lambda pid: born):
            self.assertTrue(tw44.end_group(4242, born))
        self.assertEqual(sent.count(signal.SIGKILL), 1, sent)

    def test_tw42_end_group_kills_once(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw51-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "apilane-start-1-x", "run"))
        t = time.time()
        with open(C.group_at(os.path.join(tmp, "apilane-start-1-x", "run")), "wb") as f:
            f.write(C._record(4242, 60, t, t))
        sent, killpg = self.fake()
        born = time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(t))   # n419: within the record
        with mock.patch.object(tw42.os, "killpg", killpg), \
                mock.patch.object(tw42.proc, "started", lambda pid: born):
            tw42.KilledStartTest("test_a_live_owners_folder_and_another_name_stay").end_group(
                tmp, "apilane-start-1-x")
        self.assertEqual(sent.count(signal.SIGKILL), 1, sent)


class DocTest(unittest.TestCase):
    """n398: `test_tw42_start_tests.py`'s module docstring holds no line over 100 characters."""

    def test_no_docstring_line_over_100(self):
        with open(tw42.__file__, encoding="utf-8") as f:
            doc = ast.get_docstring(ast.parse(f.read()), clean=False)
        self.assertEqual([(n, len(x)) for n, x in enumerate(doc.splitlines(), 1)
                          if len(x) > 100], [])


class FifoRecordTest(unittest.TestCase):
    """The coordinator's (review 1 F1): n400's empty record never waits on a FIFO at its path."""

    def test_a_fifo_at_the_record_path_does_not_block_the_create(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        fifo = os.path.join(tmp, "group.json")
        os.mkfifo(fifo)
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from apilane import check as C\n"
                "try:\n    C._new_file(sys.argv[2])\nexcept OSError:\n    pass\n")
        t0 = time.monotonic()
        try:
            subprocess.run([sys.executable, "-I", "-c", code, tw42.LIB, fifo],
                           stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=scaled(scaled(5)))
        except subprocess.TimeoutExpired:
            self.fail("the create waited on the FIFO")
        self.assertLess(time.monotonic() - t0, scaled(scaled(5)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
