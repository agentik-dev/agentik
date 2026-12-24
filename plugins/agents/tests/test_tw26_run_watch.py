#!/usr/bin/python3
"""Row tw26-run-watch: the run, detach and watch rows of the lane's fan-out.

n243: the owed check pass is made once under the probe's lock whatever `probe.json` holds.
n247: `fanout watch` reads a file cut in place from its start. n248: a no-check writer's live
phases give no `done` before `screen`. n249: `unrun` never writes through a link at its temp
name. n267: `fanout wait` ends on SIGINT by the signal, with no traceback. n304: the trial's
error record names a resumed job's kept branches untried. n305: a slot is ended once only.

Run as `python3 tests/test_tw26_run_watch.py`. No test starts the real claude: every turn is a
stand-in, every home and state root a temp folder, every key made up. Stdlib, 3.9.
"""
import json
import os
import signal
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
os.environ.update(GIT_AUTHOR_DATE="2026-01-01T00:00:00Z", GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
import test_al21b_check_step as al21b  # noqa: E402
import test_al3_fanout as al3  # noqa: E402
import test_tw13_progress_resume as tw13  # noqa: E402
import test_tw17_stop_window as tw17  # noqa: E402
import test_tw4_stop_plan as tw4  # noqa: E402
import test_tw6_trial as tw6  # noqa: E402
import test_tw8_live_status as tw8  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import probe as PROBE  # noqa: E402
from apilane import progress as PROG  # noqa: E402
from apilane import runs as RUNS  # noqa: E402


# -- n243: the owed pass once, whatever probe.json holds ----------------------------------------
class ProbeAnyRecordTest(unittest.TestCase):
    def passes(self, rec):
        """How many passes four jobs started together make over the record `rec` (None: none)."""
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        roots = tw4.make_roots(td.name)
        os.makedirs(roots.state)
        if rec is not None:
            with open(os.path.join(roots.state, "probe.json"), "w") as fh:
                json.dump(rec, fh)
        made, go, failed = [], threading.Barrier(4, timeout=10), []

        def check_pass(roots, wrap=None):
            made.append(1)
            time.sleep(0.3)
            return {"platform": sys.platform, "backend": "stand-in", "version": "9.9.9",
                    "macos": PROBE.macos_version(),
                    "checks": [{"name": n, "ok": True} for n in PROBE.CHECK_CHECKS]}

        def job():
            go.wait()
            failed.append(F.check_probe(roots, None))
        with mock.patch.object(PROBE, "check_pass", check_pass), \
                mock.patch.object(PROBE, "plugin_version", lambda: "9.9.9"), \
                mock.patch.object(PROBE, "check_verdict", lambda rec: True), \
                mock.patch("apilane.wall.backend", lambda: "stand-in"):
            threads = [threading.Thread(target=job) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(10)
        return len(made), failed

    def test_no_record_one_pass(self):
        self.assertEqual(self.passes(None), (1, [[]] * 4))

    def test_another_schema_one_pass(self):
        self.assertEqual(self.passes({"schema": "older/0", "ok": True}), (1, [[]] * 4))

    def test_the_probes_schema_one_pass_as_before(self):
        self.assertEqual(self.passes({"schema": PROBE.SCHEMA, "ok": True}), (1, [[]] * 4))


# -- n247: a file cut in place is read from its start -------------------------------------------
class WatchCutTest(tw8.Base):
    def test_a_file_cut_in_place_gives_its_new_events(self):
        self.start()
        path = os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME)
        ev = PROG.Events(path)
        for _ in range(3):
            ev.add("plan", plan={"pad": "x" * 40})
        ev.close()
        calls = []

        def sleep(_s):
            calls.append(1)
            if len(calls) == 1:     # the same inode, cut by the writer's own O_TRUNC
                again = PROG.Events(path)
                again.add("done", ok=1)
                again.close()
            else:
                RUNS.write(self.roots, "c1", "fanout.json", {"id": "c1", "rc": 0, "shards": []})
        got = list(RUNS.watch(self.roots, "c1", session="sess-1",
                              alive=lambda pid, started: True, sleep=sleep))
        events = [(o["n"], o["event"]) for kind, o in got if kind == "event"]
        self.assertEqual(events, [(1, "plan"), (2, "plan"), (3, "plan"), (1, "done")], events)


# -- n248: no `done` before `screen` --------------------------------------------------------------
class NoEarlyDoneTest(tw8.Base):
    def test_a_no_check_writer_says_done_once_last(self):
        caps, _res = self.captured(call=self.fan, job=self.cjob(None, shards=1),
                                   writes=lambda tree, n, turn: al21b.put(tree, "f.txt"))
        phases = []
        for c in caps:
            p = c["shards"][0]["phase"]
            if not phases or phases[-1] != p:
                phases.append(p)
        self.assertIn("screen", phases, phases)
        self.assertNotIn("done", phases[:phases.index("screen")], phases)
        self.assertEqual(phases[-1], "done", phases)
        self.assertEqual(caps[-1]["shards"][0]["state"], "ok", caps[-1])


# -- n249: unrun's temp name is never written through -------------------------------------------
class UnrunLinkTest(unittest.TestCase):
    def test_a_hard_link_at_the_end_name_is_not_written_through(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        folder = os.path.join(td.name, "state", "runs", "c1-01")
        os.makedirs(folder)
        path = os.path.join(folder, "run.json")
        with open(path, "w") as fh:
            json.dump({"id": "c1-01", "state": "running"}, fh)
        outside = os.path.join(td.name, "outside.txt")
        with open(outside, "w") as fh:
            fh.write("keep\n")
        os.link(outside, "%s.end.%d" % (path, os.getpid()))
        state = F._Run.__new__(F._Run)
        state.roots = types.SimpleNamespace(state=os.path.join(td.name, "state"))
        state.unrun(types.SimpleNamespace(run="c1-01"), RuntimeError("x"))
        with open(outside) as fh:
            self.assertEqual(fh.read(), "keep\n")
        with open(path) as fh:
            self.assertEqual(json.load(fh)["state"], "failed")
        self.assertEqual(os.stat(path).st_nlink, 1)


# -- n304: the error record names the kept branches untried -------------------------------------
class TrialErrorKeptTest(tw6.World):
    def test_a_raise_out_of_the_trial_names_the_kept_branch(self):
        with mock.patch.object(F, "_trial_of", side_effect=RuntimeError("x")), \
                mock.patch.object(F, "_kept", lambda job: [("s0", "c0-01")]):
            res, _obj = self.run_job(tw6.two())
        self.assertEqual(res.trial["error"], "error:RuntimeError")
        self.assertEqual(res.trial["untried"], ["c0-01"] + [w["branch"] for w in res.write])


# -- n305: a slot ended once ---------------------------------------------------------------------
class LateThreadTest(tw17._Caught, al3.Base):
    """A shard's thread not scheduled within the stop's bound: the lane ends its slot failed at
    its grant; the thread, when it runs, ends it no second time."""

    def test_the_late_thread_leaves_the_slot_as_the_lane_ended_it(self):
        h, hold, got = al3.Harness(self.roots), threading.Event(), []
        real = F._Run._work

        def late(run_self, slot, run_shard, kwargs):
            got.append(slot)
            hold.wait(20)
            real(run_self, slot, run_shard, kwargs)

        def emit(event, **fields):
            h.emit(event, **fields)
            if event == "shard.start":
                os.kill(os.getpid(), signal.SIGTERM)
        with mock.patch.object(F._Run, "_work", late), mock.patch.object(F, "STOP_GRACE_SEC", 0.2):
            al3.run_fanout(al3.make_job(budget=1.0), self.roots, h, emit=emit)
            first = got[0].result
            hold.set()
            got[0].thread.join(10)
        self.assertEqual((first.state, first.reason), ("failed", "signal:SIGTERM"))
        self.assertIs(got[0].result, first)
        self.assertEqual(h.shard_kw, [])


    def test_a_thread_scheduled_as_the_lane_writes_its_result_ends_nothing(self):
        """Review 1 B1: the lane's write of the bound's result and the thread's guard share the
        lock, so a thread released while the result is made sees it and ends the slot no time."""
        import time
        h, hold, got, ends = al3.Harness(self.roots), threading.Event(), [], []
        real, real_end, Real = F._Run._work, F._Run._end, F.ShardResult

        def late(run_self, slot, run_shard, kwargs):
            got.append(slot)
            hold.wait(20)
            real(run_self, slot, run_shard, kwargs)

        def end(run_self, slot, result, *a, **k):
            ends.append((result.state, result.reason))
            return real_end(run_self, slot, result, *a, **k)

        class Slow(Real):
            def __new__(cls, *a, **k):
                r = Real.__new__(cls, *a, **k)
                if str(r.reason or "").startswith("signal:") and not hold.is_set():
                    hold.set()
                    time.sleep(0.5)
                return r

        def emit(event, **fields):
            h.emit(event, **fields)
            if event == "shard.start":
                os.kill(os.getpid(), signal.SIGTERM)
        with mock.patch.object(F._Run, "_work", late), mock.patch.object(F._Run, "_end", end), \
                mock.patch.object(F, "ShardResult", Slow), mock.patch.object(F, "STOP_GRACE_SEC", 0.2):
            al3.run_fanout(al3.make_job(budget=1.0), self.roots, h, emit=emit)
            got[0].thread.join(10)
        self.assertEqual(ends, [])
        self.assertEqual((got[0].result.state, got[0].result.reason), ("failed", "signal:SIGTERM"))

# -- n267: fanout wait ends on SIGINT as watch does ---------------------------------------------
class WaitSigintTest(tw13.Fg):
    interrupted = tw13.WatchSigintTest.interrupted

    def test_a_sigint_ends_the_wait_by_the_signal_with_no_traceback(self):
        rc, _o, err = self.main(self.jobfile(), "--yes")
        self.assertIn(rc, (0, 1), err)
        os.unlink(os.path.join(RUNS.folder(self.roots, "c1"), "fanout.json"))
        wait = tw13.child_prefix(self, alive=True)
        wait = [wait[0], os.path.realpath(__file__)] + wait[2:] + ["fanout", "wait", "c1"]
        rc, _out, err = self.interrupted(wait)
        self.assertNotIn("Traceback", err)
        self.assertEqual(rc, -signal.SIGINT, err)
        rc, out, err = self.interrupted(["/bin/sh", "-c", '"$@"; echo AFTER', "sh"] + wait)
        self.assertNotIn("Traceback", err)
        self.assertNotIn(b"AFTER", out)
        self.assertEqual(rc, -signal.SIGINT, err)


def wait_child(spec, argv):
    """tw13's child, its `runs.wait` saying one line as it starts, and its sleep making the file
    `interrupted` looks for, so the test knows it waits."""
    real = RUNS.wait
    waits = os.path.join(os.path.dirname(spec), "watch-waits")

    def sleep(sec):
        open(waits, "w").close()
        time.sleep(sec)

    def wait(*a, **k):
        sys.stdout.write("waiting\n")
        sys.stdout.flush()
        return real(*a, **dict(k, sleep=sleep))
    with mock.patch.object(RUNS, "wait", wait):
        return tw13.child_main(spec, argv)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        sys.exit(wait_child(sys.argv[2], sys.argv[3:]))
    unittest.main()
