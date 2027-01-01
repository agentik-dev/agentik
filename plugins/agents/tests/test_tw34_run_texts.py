#!/usr/bin/python3
"""Row tw34-run-texts: the run's records and texts (`fanout.py`, `run.py`, `messages.py`).

n249: a fault of the lane's first live write goes up off the main thread as on it. n319: the
trial's error record lists the branches in `_merges`' order. n320: a slot the stop's bound ends
releases its grant and writes its `shard.end`. n321: `run.shown` escapes a lone surrogate. n322:
`keys_text` shows a later key that fits after one that does not. n324: a NaN need reads `$?`.

Run as `python3 tests/test_tw34_run_texts.py`. No test starts the real claude: every turn is a
stand-in, every home and state root a temp folder, every key made up. Stdlib, 3.9.
"""
import os
import signal
import sys
import threading
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
os.environ.update(GIT_AUTHOR_DATE="2026-01-01T00:00:00Z", GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
import test_al3_fanout as al3  # noqa: E402
import test_tw17_stop_window as tw17  # noqa: E402
import test_tw6_trial as tw6  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import progress as PROG  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from _timing import scaled  # noqa: E402


# -- n249: the lane's own thread keeps the raise, main thread or not -----------------------------
class LiveFaultOffMainTest(al3.Base):
    def blocked(self):
        os.makedirs(self.roots.state, exist_ok=True)
        with open(os.path.join(self.roots.state, "live"), "w") as fh:
            fh.write("x")   # the live folder's place is a file: the first write faults

    def run_on(self, thread):
        got = []

        def go():
            try:
                al3.run_fanout(al3.make_job(), self.roots, al3.Harness(self.roots))
                got.append("ok")
            except OSError as e:
                got.append(e)
        if thread:
            t = threading.Thread(target=go, name="caller")
            t.start()
            t.join(scaled(30))
        else:
            go()
        return got

    def test_the_first_writes_fault_goes_up_off_the_main_thread(self):
        self.blocked()
        got = self.run_on(thread=True)
        self.assertEqual(len(got), 1)
        self.assertIsInstance(got[0], OSError)

    def test_on_the_main_thread_as_before(self):
        self.blocked()
        got = self.run_on(thread=False)
        self.assertIsInstance(got[0], OSError)

    def test_a_shards_thread_still_raises_nothing(self):
        got = []
        real = F._Run.write_live

        def write_live(run_self, ended=None):   # the caller holds run_self.cond
            if threading.current_thread().name.startswith("shard-") and not got:
                def bad(ended=None):
                    raise OSError("no room")
                run_self._record = bad
                try:
                    real(run_self, ended)
                    got.append("ok")
                finally:
                    del run_self._record
                return
            real(run_self, ended)
        with mock.patch.object(F._Run, "write_live", write_live):
            res = al3.run_fanout(al3.make_job(), self.roots, al3.Harness(self.roots))
        self.assertEqual(got, ["ok"])
        self.assertEqual(res.rc, 0)


# -- n319: the error record in `_merges`' order --------------------------------------------------
class TrialErrorOrderTest(tw6.World):
    def test_the_untried_follow_the_first_jobs_shard_order(self):
        real = F._merges     # the first job's order, as a resumed job's `resume` names it

        def merges(job, done):
            return real(job._replace(resume={"order": ["s1", "s0", "s2"]}), done)
        with mock.patch.object(F, "_trial_of", side_effect=RuntimeError("x")), \
                mock.patch.object(F, "_kept", lambda job: [("s0", "c0-01")]), \
                mock.patch.object(F, "_merges", merges):
            res, _obj = self.run_job(tw6.two())
        self.assertEqual(res.trial["error"], "error:RuntimeError")
        b = [w["branch"] for w in res.write]
        self.assertEqual(res.trial["untried"], [b[0], "c0-01", b[1]])

    def test_with_no_order_the_kept_come_first_as_before(self):
        with mock.patch.object(F, "_trial_of", side_effect=RuntimeError("x")), \
                mock.patch.object(F, "_kept", lambda job: [("s0", "c0-01")]):
            res, _obj = self.run_job(tw6.two())
        self.assertEqual(res.trial["untried"], ["c0-01"] + [w["branch"] for w in res.write])


# -- n320: a slot the bound ends is booked and ended ---------------------------------------------
class BoundEndTest(tw17._Caught, al3.Base):
    def test_the_bound_releases_the_grant_and_writes_shard_end(self):
        os.makedirs(RUNS.folder(self.roots, "t1"), mode=0o700)
        h, hold, got = al3.Harness(self.roots), threading.Event(), []
        real = F._Run._work

        def late(run_self, slot, run_shard, kwargs):
            got.append(slot)
            hold.wait(scaled(20))
            real(run_self, slot, run_shard, kwargs)

        def emit(event, **fields):
            h.emit(event, **fields)
            if event == "shard.start":
                os.kill(os.getpid(), signal.SIGTERM)
        with mock.patch.object(F._Run, "_work", late), mock.patch.object(F, "STOP_GRACE_SEC", 0.2):
            res = al3.run_fanout(al3.make_job(budget=1.0), self.roots, h, emit=emit)
            ended = [e for e, _f, _l in h.events if e == "shard.end"]
            evs, _ = PROG.read(os.path.join(RUNS.folder(self.roots, "t1"), PROG.NAME))
            hold.set()
            got[0].thread.join(scaled(10))
        grant = got[0].grant
        self.assertGreater(grant, 0)
        self.assertEqual((res.shards[0].state, res.shards[0].cost_usd), ("failed", grant))
        self.assertEqual(res.spent_usd, round(grant, 6))
        self.assertEqual(ended, ["shard.end"])
        self.assertEqual([e["event"] for e in evs].count("shard.end"), 1)
        evs, _ = PROG.read(os.path.join(RUNS.folder(self.roots, "t1"), PROG.NAME))
        self.assertEqual([e["event"] for e in evs].count("shard.end"), 1)     # the late thread: none
        kinds = [x.get("kind") for x in al3.log_lines(self.roots)]
        self.assertEqual(kinds.count("settle"), 1)
        self.assertEqual(h.shard_kw, [])
        self.assertEqual(self.stray, [])


# -- n321: a lone surrogate is escaped -----------------------------------------------------------
class SurrogateTest(unittest.TestCase):
    def test_a_lone_surrogate_prints_escaped(self):
        out = RUN.shown("ab\ud800cd")
        self.assertEqual(out, "ab\\ud800cd")
        out.encode("utf-8")

    def test_ordinary_text_as_before(self):
        self.assertEqual(RUN.shown("a‍b \U0001F600"), "a‍b \U0001F600")


# -- n322: a later key that fits is shown ------------------------------------------------------
class KeysTextTest(unittest.TestCase):
    def test_a_later_key_that_fits_is_shown(self):
        self.assertEqual(M.keys_text(["x" * 200, "y"]), "y, and 1 more")

    def test_none_fits_reads_the_count(self):
        self.assertEqual(M.keys_text(["x" * 200, "z" * 200]), "2 keys")

    def test_keys_that_fit_read_as_before(self):
        self.assertEqual(M.keys_text(["a", "b"]), "a, b")
        self.assertEqual(M.keys_text(["a" * 110, "b"]), "a" * 110 + ", b")   # whole, no count
        keys = ["k%02d-%s" % (n, "v" * 10) for n in range(12)]
        text = M.keys_text(keys)
        self.assertTrue(text.startswith("k00-"), text)
        self.assertLessEqual(len(text.encode("utf-8")), M.KEYS_MAX)
        self.assertRegex(text, r", and \d+ more$")

    def test_no_keys_read_as_before(self):     # review 1 F2: 7398805 read "0 keys"
        self.assertEqual(M.keys_text([]), "0 keys")


# -- n324: a NaN need reads as unknown ---------------------------------------------------------
class NanNeedTest(unittest.TestCase):
    def need(self, v):
        return M._texts({"need_usd": v})["need_text"]

    def test_a_nan_need_reads_unknown(self):
        self.assertEqual(self.need(float("nan")), ", under the $? the helpers to resume need")

    def test_an_infinite_need_reads_unknown(self):     # review 1 F1: inf and -inf, as NaN
        for v in (float("inf"), float("-inf")):
            with self.subTest(v=v):
                self.assertEqual(self.need(v), ", under the $? the helpers to resume need")

    def test_others_as_before(self):
        self.assertEqual(self.need(0.001), "")
        self.assertEqual(self.need(0.0), "")
        self.assertEqual(self.need(1.5), ", under the $1.50 the helpers to resume need")


if __name__ == "__main__":
    unittest.main()
