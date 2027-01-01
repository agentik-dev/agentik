#!/usr/bin/python3
"""Fill row tw54-start-record: the start's group record bounds and the test helpers' kill after
tw51, n419, n420, n421, n422.

n419: both test helpers' `end_group` read the leader's start time before their one SIGKILL and
send none where it differs or is not read: tw44's against the time the test read when it learnt
the group, tw42's against the record's `at` to `by`. n420: `check._group_runs` ages a record by
the later of its mtime and ctime, a time past now not read, so a future mtime keeps no folder
past `check.START_KEEP_SEC`; a record over `check.RECORD_MAX` is a group that runs, with no day
bound. n421: `check._same(path, b"")` matches only an empty regular file, so `_unmark` never
removes an empty FIFO planted at the record's path. n422: a FIFO planted at the run folder's tag
files (`check-tag/other`, a command's tag) is refused at once, and the check still runs.

Run as `python3 tests/test_tw54_start_record.py [Class]`. No test starts the real claude or the
real wall: the checks run `/bin/sh` under a list's copy for a wall, in a temp folder of their
own. Stdlib, 3.9.
"""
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
import test_tw42_start_tests as tw42  # noqa: E402  (its helper `end_group`, its lib path)
import test_tw44_start_sweep as tw44  # noqa: E402  (its helper `end_group`)
from apilane import check as C, proc  # noqa: E402
from _timing import scaled  # noqa: E402

PS = "%a %b %d %H:%M:%S %Y"     # `ps -o lstart=` under LC_ALL=C and TZ=UTC


def fake():
    """A `killpg` that keeps each signal and finds the group gone at its fifth call."""
    sent = []

    def killpg(pg, sig):
        sent.append(sig)
        if len(sent) > 4:
            raise ProcessLookupError
    return sent, killpg


class Tw44EndGroupTest(unittest.TestCase):
    """n419: tw44's `end_group(pg, born)` sends its one SIGKILL only where `ps` still reads
    `born` for the leader."""

    def ends(self, now):
        sent, killpg = fake()
        with mock.patch.object(tw44.os, "killpg", killpg), \
                mock.patch.object(proc, "started", lambda pid: now):
            self.assertTrue(tw44.end_group(4242, "Thu Dec 10 10:00:00 2026"))
        return sent.count(signal.SIGKILL)

    def test_the_same_leader_is_killed_once(self):
        self.assertEqual(self.ends("Thu Dec 10 10:00:00 2026"), 1)

    def test_another_leader_is_not_killed(self):
        self.assertEqual(self.ends("Thu Dec 10 10:00:07 2026"), 0)

    def test_a_leader_not_read_is_not_killed(self):
        self.assertEqual(self.ends(None), 0)


class Tw42EndGroupTest(unittest.TestCase):
    """n419: tw42's `end_group` sends its one SIGKILL only where `ps` dates the leader within the
    record's `at` to `by`."""

    def ends(self, now):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw54-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "apilane-start-1-x", "run"))
        t = time.time()
        with open(C.group_at(os.path.join(tmp, "apilane-start-1-x", "run")), "wb") as f:
            f.write(C._record(4242, 60, t, t))
        sent, killpg = fake()
        text = None if now is None else time.strftime(PS, time.gmtime(t + now))
        with mock.patch.object(tw42.os, "killpg", killpg), \
                mock.patch.object(proc, "started", lambda pid: text):
            tw42.KilledStartTest("test_a_live_owners_folder_and_another_name_stay").end_group(
                tmp, "apilane-start-1-x")
        return sent.count(signal.SIGKILL)

    def test_a_leader_within_the_record_is_killed_once(self):
        self.assertEqual(self.ends(0), 1)

    def test_a_leader_started_later_is_not_killed(self):
        self.assertEqual(self.ends(30), 0)

    def test_a_leader_not_read_is_not_killed(self):
        self.assertEqual(self.ends(None), 0)


# n422: one check through `check.run` with the wall a list's copy taken for macOS's own (so the
# run tags its command), and `secrets.token_hex` fixed so the test knows the tag's path
TAGGED = r"""import json, os, secrets, sys
sys.path.insert(0, sys.argv[1])
from apilane import check as C, wall
wall.wrap = lambda a, **_k: list(a)
secrets.token_hex = lambda n=None: "a" * 32
wt, run_dir, home = sys.argv[2:5]
rec = C.run([["/bin/sh", "-c", "exit 0"]], worktree=wt, run_dir=run_dir, dirs=[], wall_sec=30,
            memory_mb=1024, round_no=1, home=home, path="/usr/bin:/bin", grace_sec=1,
            wrap=wall.wrap, python=sys.executable)[0]
print(json.dumps([rec["exit"], rec.get("swept")]))
"""


@unittest.skipUnless(sys.platform == "darwin", "the run tags a command only under macOS's wall")
class FifoTagTest(unittest.TestCase):
    """n422: a FIFO at the run folder's `check-tag/other` or at a command's tag is refused at
    once (`_new_file` opens with O_NONBLOCK), so the check runs, untagged, and never waits."""

    def go(self, leaf):
        top = os.path.realpath(tempfile.mkdtemp(prefix="tw54-"))
        self.addCleanup(shutil.rmtree, top, True)
        wt, run_dir, home = (os.path.join(top, n) for n in ("wt", "run", "home"))
        for d in (wt, run_dir, home):
            os.mkdir(d, 0o700)
        os.mkdir(os.path.join(run_dir, C.TAG), 0o700)
        os.mkfifo(os.path.join(run_dir, C.TAG, leaf), 0o600)
        try:
            p = subprocess.run([sys.executable, "-I", "-c", TAGGED, tw42.LIB, wt, run_dir, home],
                               stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=scaled(20))
        except subprocess.TimeoutExpired:
            self.fail("the check waited on the FIFO at check-tag/%s" % leaf)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout.splitlines()[-1]), [0, None])

    def test_a_fifo_at_other(self):
        self.go(C.OTHER)

    def test_a_fifo_at_the_commands_tag(self):
        self.go("a" * 32)


class AgeTest(unittest.TestCase):
    """n420: what `_group_runs` reads of a planted record's age, the clock moved on by `later`."""

    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="tw54-"))
        self.addCleanup(shutil.rmtree, self.top, True)
        os.mkdir(os.path.join(self.top, "run"))
        self.path = C.group_at(os.path.join(self.top, "run"))

    def plant(self, data, mtime=None):
        with open(self.path, "wb") as f:
            f.write(data)
        if mtime is not None:
            os.utime(self.path, (mtime, mtime))

    def runs(self, later=0):
        now = time.time() + later
        with mock.patch.object(C.time, "time", lambda: now):
            return C._group_runs(self.top)

    def test_a_future_mtime_ages_from_its_ctime(self):
        for data in (b"", C._record(4242, 60, time.time(), time.time())):
            self.plant(data, time.time() + 10 * C.START_KEEP_SEC)
            with mock.patch.object(C.os, "killpg", side_effect=PermissionError):
                self.assertTrue(self.runs())
                self.assertFalse(self.runs(C.START_KEEP_SEC + 60), data)

    def test_a_past_mtime_ages_from_its_later_ctime(self):
        self.plant(b"", time.time() - 10 * C.START_KEEP_SEC)
        self.assertTrue(self.runs())
        self.assertFalse(self.runs(C.START_KEEP_SEC + 60))

    def test_a_record_over_the_cap_runs_with_no_bound(self):
        self.plant(b" " * (C.RECORD_MAX + 1))
        self.assertTrue(self.runs())
        self.assertTrue(self.runs(10 * C.START_KEEP_SEC))


class SameTest(unittest.TestCase):
    """n421: `_same(path, b"")` matches only an empty regular file; `_unmark` keeps a FIFO."""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="tw54-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "group.json")

    def test_an_empty_regular_file_matches_and_is_removed(self):
        open(self.path, "wb").close()
        self.assertTrue(C._same(self.path, b""))
        C._unmark(self.path, b"")
        self.assertFalse(os.path.lexists(self.path))

    def test_an_empty_fifo_does_not_match_and_stays(self):
        os.mkfifo(self.path, 0o600)
        self.assertFalse(C._same(self.path, b""))
        C._unmark(self.path, b"")
        self.assertTrue(os.path.lexists(self.path), "the planted FIFO was removed")

    def test_a_record_still_matches(self):
        rec = C._record(4242, 60, time.time(), time.time())
        with open(self.path, "wb") as f:
            f.write(rec)
        self.assertTrue(C._same(self.path, rec))
        self.assertFalse(C._same(self.path, b""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
