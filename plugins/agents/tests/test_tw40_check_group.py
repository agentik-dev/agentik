#!/usr/bin/python3
"""Row tw40-check-group: NICE n361, n362, n363, n364, n365, n369 (the record of a check's group
a killed lane left, `check-group.json`), n366, n367 (`resume.done`'s groups in the CLI) and
n358 (`messages.cents` on an int too large for a float), each as a test.
Run as `python3 tests/test_tw40_check_group.py [Class]`. No test starts the real claude: al25's
world, every repo a throwaway in a temp folder. Stdlib, 3.9.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_tw16_resume_next as tw16  # noqa: E402
from test_tw16_resume_next import al25, RUNS, RES  # noqa: E402
from apilane import check as C  # noqa: E402
from apilane import messages as MSG  # noqa: E402
from apilane import proc as PROC  # noqa: E402
from _timing import scaled  # noqa: E402

GROUP = "check-group.json"


def beside(run_dir):
    """n361: where the record of `run_dir`'s check is kept, in the folder that holds it."""
    return os.path.join(os.path.dirname(run_dir), ".%s.%s" % (os.path.basename(run_dir), GROUP))


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


class Base(tw16.Base):
    def job(self, fid):
        RUNS.make(self.roots, fid)
        RUNS.write(self.roots, fid, "start.json", {"schema": RUNS.START_SCHEMA, "id": fid,
                                                   "pid": 1, "pid_started": "x"})

    def folder(self, run):
        path = os.path.join(self.roots.state, "runs", run)
        os.makedirs(path, exist_ok=True)
        return path

    def plant(self, path, rec):
        with open(path, "w") as fh:
            json.dump(rec, fh)

    def kid(self, script="exec sleep 30"):
        """A group leader of this user, its start after `at`, as `check._one` starts one."""
        at = time.time()
        kid = subprocess.Popen(["/bin/sh", "-c", script], start_new_session=True)
        self.addCleanup(kid.wait)
        self.addCleanup(lambda: self._killpg(kid.pid))
        return kid, at

    @staticmethod
    def _killpg(pg):
        try:
            os.killpg(pg, signal.SIGKILL)
        except OSError:
            pass

    def left(self, fid, **k):
        sent = []

        def killpg(p, s):   # a signal sent; 0 only asks whether the group lives
            if s:
                sent.append((p, s))
            os.killpg(p, s)
        return RUNS.left_checks(self.roots, fid, PROC.alive, killpg=killpg, **k), sent


class PlantTest(Base):
    def test_n361_the_check_keeps_its_record_beside_the_run_folder(self):
        run_dir = self.folder("c9-01")
        self.assertEqual(C.group_at(run_dir), beside(run_dir))
        self.assertNotEqual(os.path.dirname(C.group_at(run_dir)), run_dir)

    def test_n361_a_record_planted_in_the_run_folder_signals_nothing(self):
        """A helper's turn writes its run folder: a record there naming a same-user group leader
        with its real start is never read, so nothing is signalled."""
        self.job("c9")
        kid, at = self.kid()
        time.sleep(0.2)
        self.plant(os.path.join(self.folder("c9-01"), GROUP), {"pid": kid.pid, "at": at})
        got, sent = self.left("c9")
        self.assertEqual((got, sent), ([], []))
        time.sleep(0.2)
        self.assertIsNone(kid.poll(), "the planted record's process was signalled")


class LifeTest(Base):
    def test_n362_an_ended_group_leaves_no_record_and_a_later_read_names_nothing(self):
        self.job("c9")
        kid, at = self.kid()
        time.sleep(0.2)
        path = beside(self.folder("c9-01"))
        self.plant(path, {"pid": kid.pid, "at": at})
        got, _sent = self.left("c9")
        self.assertEqual(got, [{"run": "c9-01", "pid": kid.pid, "state": "ended"}])
        kid.wait(scaled(5))
        self.assertFalse(os.path.lexists(path), "the record outlived its group")
        self.assertEqual(self.left("c9", end=False)[0], [])

    def test_n362_n363_a_group_already_over_is_not_named_and_its_record_goes(self):
        self.job("c9")
        kid, at = self.kid("exit 0")
        kid.wait(scaled(5))
        path = beside(self.folder("c9-01"))
        self.plant(path, {"pid": kid.pid, "at": at})
        self.assertEqual(self.left("c9", end=False), ([], []))
        self.assertTrue(os.path.lexists(path), "the plan only reads")
        self.assertEqual(self.left("c9"), ([], []))
        self.assertFalse(os.path.lexists(path))

    def test_n362_a_changed_start_time_is_named_once_then_dropped(self):
        self.job("c9")
        me = os.getpid()
        path = beside(self.folder("c9-01"))
        self.plant(path, {"pid": me, "at": time.time() + 3600})
        got, sent = self.left("c9", getpgid=lambda p: p)
        self.assertEqual((got, sent), ([{"run": "c9-01", "pid": me, "state": "gone"}], []))
        self.assertFalse(os.path.lexists(path))


class WordsTest(Base):
    def test_n363_a_gone_group_reads_not_proved_the_checks(self):    # tw46 n380: its words
        self.assertIn(" not signalled: its leader is not proved to be the check's process", MSG.say(
            "resume.done", id="c9", kept="s1",
            checks_left=[{"run": "c9-01", "pid": 7, "state": "gone"}]))
        text = MSG.say("resume.done", id="c9", kept="s1",
                       checks_left=[{"run": "c9-01", "pid": 7, "state": "leaderless"}])
        self.assertIn("; c9-01's check left process group 7 running without its leader: not "
                      "signalled.", text)
        self.assertNotIn("start time", text)

    def test_n363_a_group_whose_leader_exited_while_members_run_is_named_as_such(self):
        self.job("c9")
        kid, at = self.kid("sleep 30 & exit 0")
        kid.wait(scaled(5))
        time.sleep(0.2)
        self.plant(beside(self.folder("c9-01")), {"pid": kid.pid, "at": at})
        got, sent = self.left("c9")
        self.assertEqual((got, sent), ([{"run": "c9-01", "pid": kid.pid, "state": "leaderless"}],
                                       []))
        os.killpg(kid.pid, 0)   # the members run on, not signalled
        notes = [{"label": "s1", "note": "n"}]
        with mock.patch.object(RES._runs, "left_checks", return_value=got):
            RES.left(self.roots, "c9", PROC.alive, notes, {"c9-01": "s1"})
        self.assertEqual(notes[0]["note"], "n; c9-01's check left process group %d running "
                         "without its leader: not signalled" % kid.pid)


def one(td, group, argv=("/bin/sh", "-c", "exec sleep 30"), stop=None, **k):
    return C._one(list(argv), cmd=list(argv), worktree=td, log_path=os.path.join(td, "log"),
                  wall_sec=k.pop("wall_sec", 30), memory_mb=4096, key=None, stop=stop, grace=1,
                  sample_sec=0.2, popen_env={"PATH": "/bin:/usr/bin"}, group=group, **k)


class OneTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="tw40-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.td, True))
        self.group = os.path.join(self.td, ".r." + GROUP)

    def test_n364_a_thread_that_cannot_start_ends_the_group_and_its_record(self):
        made = []
        real = C.subprocess.Popen

        def popen(*a, **k):
            made.append(real(*a, **k))
            return made[-1]

        class Thread(threading.Thread):
            def start(self):
                if self._target is C._sample:
                    raise RuntimeError("can't start new thread")
                super().start()
        with mock.patch.object(C.subprocess, "Popen", popen), \
                mock.patch.object(C.threading, "Thread", Thread):
            with self.assertRaises(RuntimeError):
                one(self.td, self.group)
        pg = made[0].pid
        self.addCleanup(lambda: Base._killpg(pg))
        self.assertFalse(os.path.lexists(self.group), "the record outlived the group")
        self.assertIsNotNone(made[0].poll(), "the group runs on")

    def test_n365_the_record_another_check_wrote_is_kept(self):
        real = C.end_group
        newer = b'{"pid": 4242, "at": 1.0, "wall_sec": 5}'

        def end_group(pg, proc, grace):
            with open(self.group, "wb") as fh:    # the next check's record, while this one ends
                fh.write(newer)
            real(pg, proc, grace)
        with mock.patch.object(C, "end_group", end_group):
            rec = one(self.td, self.group, argv=("/bin/sh", "-c", "exit 3"))
        self.assertEqual(rec["exit"], 3)
        with open(self.group, "rb") as fh:
            self.assertEqual(fh.read(), newer)

    def test_n365_its_own_record_is_removed(self):
        rec = one(self.td, self.group, argv=("/bin/sh", "-c", "exit 3"))
        self.assertEqual(rec["exit"], 3)
        self.assertFalse(os.path.lexists(self.group))


class SlowForkTest(Base):
    def test_n369_a_fork_two_seconds_after_at_is_still_the_checks(self):
        """Under load the fork may come seconds after `at` is read: the check's own group is
        still found as its own, since the record also bounds the start from after."""
        self.job("c7")
        run_dir = self.folder("c7-01")
        group = C.group_at(run_dir) if hasattr(C, "group_at") else beside(run_dir)
        real, mark = C.subprocess.Popen, C._mark
        ready = threading.Event()

        def slow(*a, **k):
            if k.get("cwd") == run_dir and k.get("start_new_session"):
                time.sleep(2.2)
            return real(*a, **k)

        def marked(path, data):
            # The empty file already exists before Popen starts the check.
            written = mark(path, data)
            if written and path == group:
                ready.set()
            return written

        stop, out = threading.Event(), {}
        with mock.patch.object(C.subprocess, "Popen", slow), \
                mock.patch.object(C, "_mark", marked):
            t = threading.Thread(target=lambda: out.update(rec=one(run_dir, group, stop=stop)))
            t.start()
            try:
                self.assertTrue(ready.wait(scaled(10)), "check group was not recorded")
                with open(group) as fh:
                    record = json.load(fh)
                self.assertGreater(record["by"] - record["at"], 2)
                got, sent = self.left("c7", end=False)
            finally:
                stop.set()
                t.join(scaled(10))
                self.assertFalse(t.is_alive())
        self.assertEqual(out["rec"]["cut"], "stopped")
        self.assertFalse(os.path.lexists(group))
        self.assertEqual([g["state"] for g in got], ["running"], got)
        self.assertEqual(sent, [])


class DoneTest(Base):
    main = al25.JsonTest.main

    def trial(self):
        job = self.no_check()
        kid, at = self.kid()
        self.plant(beside(self.folder(job.id + "-trial")), {"pid": kid.pid, "at": at})
        return job, kid

    def test_n366_checks_left_is_a_string_as_every_other_non_scalar_field(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, "--dry-run", "--json")
        got = json.loads(lines[0])
        want = [{"run": job.id + "-trial", "pid": kid.pid, "state": "running"}]
        self.assertEqual((rc, got["fields"]["checks_left"]), (0, str(want)), err)
        self.assertIsNone(kid.poll())

    def test_n366_the_object_with_no_group_left_is_pinned(self):
        self.no_check()
        rc, lines, _err = self.main("c1", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(lines[0]), {
            "schema": "agentik.fanout.error/1", "code": "resume.done",
            "fields": {"id": "c1", "kept": "s1, s2"},
            "text": "agentik agents fanout resume: every helper of job c1 is kept (s1, s2). "
                    "Nothing to resume.",
            "fix": "agentik agents fanout --help"})

    def test_n367_a_fault_while_ending_says_nothing_was_ended(self):
        job, kid = self.trial()

        def fault(*a, **k):
            if k.get("end", True):
                raise OSError("injected")
            return real(*a, **k)
        real = RES._runs.left_checks
        with mock.patch.object(RES._runs, "left_checks", fault):
            rc, _lines, err = self.main(job.id, "--yes")    # tw55 n368: else it asks first
        self.assertEqual(rc, 0, err)
        self.assertNotIn("a resume that is not a dry run ends it", err)
        self.assertNotIn(": ended", err)
        self.assertIn("; %s-trial's check left process group %d running: not ended, the "
                      "resume's end of it failed" % (job.id, kid.pid), err)

    def test_n367_a_fault_keeps_a_group_the_lane_never_signals_as_the_plan_named_it(self):
        # review 1 F1: only a `running` group reads `unended`; a reused pid's stays `gone`
        job = self.no_check()
        kid, _at = self.kid()
        self.plant(beside(self.folder(job.id + "-trial")), {"pid": kid.pid, "at": time.time() - 3600})

        def fault(*a, **k):
            if k.get("end", True):
                raise OSError("injected")
            return real(*a, **k)
        real = RES._runs.left_checks
        with mock.patch.object(RES._runs, "left_checks", fault):
            rc, _lines, err = self.main(job.id)
        self.assertEqual(rc, 0, err)
        self.assertIn("process group %d not signalled: its leader is not proved to be the check's "
                      "process" % kid.pid, err)    # tw46 n380: its words
        self.assertNotIn("the resume's end of it failed", err)
        self.assertIsNone(kid.poll())


class CentsTest(unittest.TestCase):
    def test_n358_an_int_too_large_for_a_float_reads_as_not_a_figure(self):
        self.assertEqual(MSG.cents(10 ** 400), "$?")
        self.assertEqual(MSG.cents("x"), "$?")
        self.assertEqual(MSG.cents(1.5), "$1.50")
        text = MSG.say("resume.budget", id="c1", left_usd=1, budget_usd=3, spent_usd=2,
                       need_usd=10 ** 400)
        self.assertIn(", under the $? the helpers to resume need.", text)


if __name__ == "__main__":
    unittest.main()
