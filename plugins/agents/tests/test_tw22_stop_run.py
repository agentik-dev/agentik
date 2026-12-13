#!/usr/bin/python3
"""Row tw22-stop-run: the run and stop rows of the lane's fan-out (`fanout.py`).

n288: a stop caught before the run's handlers holds no helper's branch. n289: a stop caught
while the reservation raises leaves the caller's handlers, no name on it (n303). n290: a stop
that lands after the last stop check and before the turn's thread starts skips the turn at 0.
n291: a helper that never starts its turn still closes its check tool. n292: SIGINT as the
reservation returns, and a raise after the reservation, settle at 0 with the caller's handlers back.

Run as `python3 tests/test_tw22_stop_run.py`. No test starts the real claude: every repo is a
throwaway in a temp folder, every turn a stand-in, every run a record under a temp state root,
every key made up. The signal tests that end the job run it in a child process. Stdlib, 3.9.
"""
import os
import signal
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
os.environ.update(GIT_AUTHOR_DATE="2026-01-01T00:00:00Z", GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
import test_al20_writers_job as al20  # noqa: E402
import test_al3_fanout as al3  # noqa: E402
import test_tw17_stop_window as tw17  # noqa: E402
import test_tw6_trial as tw6  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import ledger as L  # noqa: E402


def term_at_reserve(raises=None):
    """`ledger.reserve` that sends the lane SIGTERM as it returns, or raises `raises` after."""
    real = L.reserve

    def reserve(*a, **k):
        out = real(*a, **k) if raises is None else None
        os.kill(os.getpid(), signal.SIGTERM)
        if raises is not None:
            raise raises
        return out
    return mock.patch.object(L, "reserve", reserve)


class HoldTest(tw17._Caught, al20.Writers):
    """n288: a stop caught at the reservation is replayed before the hold, which then holds
    nothing."""

    def test_a_stop_at_the_reservation_makes_no_branch(self):
        before = self.branches()
        with term_at_reserve():
            res = self.fan(self.job(id="hb1", kinds=("implement", "implement")))
        self.assertEqual(self.calls, ["probe"])
        self.assertEqual([(s.state, s.reason) for s in res.shards],
                         [("skipped", "stopped"), ("skipped", "stopped")])
        self.assertEqual([w.get("branch_left") for w in self.writes_of(res)], [None, None])
        self.assertEqual(self.branches(), before)
        self.assertEqual(tw17.kinds(self.roots), ["reserve", "settle"])
        self.assertEqual(self.stray, [])


class ReserveRaisesTest(tw17._Caught, al3.Base):
    """n289: the reservation refuses after a stop was caught; tw35 n303: the raise carries no
    signal's name, which nothing read."""

    def test_the_raise_is_the_reservations_own(self):
        mine = signal.getsignal(signal.SIGTERM)
        with term_at_reserve(raises=F.FanoutError("day.cap")):
            with self.assertRaises(F.FanoutError) as cm:
                al3.run_fanout(al3.make_job(), self.roots, al3.Harness(self.roots))
        self.assertEqual(cm.exception.code, "day.cap")
        self.assertFalse(hasattr(cm.exception, "signame"))
        self.assertEqual(cm.exception.fields, {})
        self.assertIs(signal.getsignal(signal.SIGTERM), mine)
        self.assertEqual(self.stray, [])

    def test_no_signal_no_name(self):
        with mock.patch.object(L, "reserve", side_effect=F.FanoutError("day.cap")):
            with self.assertRaises(F.FanoutError) as cm:
                al3.run_fanout(al3.make_job(), self.roots, al3.Harness(self.roots))
        self.assertIsNone(getattr(cm.exception, "signame", None))


class ThreadStartRaisesTest(al3.Base):
    """Review 1 B1: a shard thread whose start() raises still ends its slot (`shard.end`), and
    the day holds nothing; it never ran, so it is settled at 0."""

    def test_the_slot_ends_and_nothing_is_held(self):
        import threading
        real = threading.Thread.start

        def start(t):
            if t.name.startswith("shard-"):
                raise RuntimeError("can't start new thread")
            return real(t)

        h = al3.Harness(self.roots)
        with mock.patch.object(threading.Thread, "start", start):
            with self.assertRaises(RuntimeError):
                al3.run_fanout(al3.make_job(budget=1.0), self.roots, h)
        names = [x[0] if isinstance(x, tuple) else x for x in h.events]
        self.assertIn("shard.end", names)
        self.assertEqual(L.day(self.roots)["held_usd"], 0.0)


class StartWindowTest(tw17._Caught, al3.Base):
    """n290: SIGTERM at the `shard.start` line, after the last stop check, before `t.start()`."""

    def test_the_turn_is_skipped_and_books_nothing(self):
        h = al3.Harness(self.roots)

        def emit(event, **fields):
            h.emit(event, **fields)
            if event == "shard.start":
                os.kill(os.getpid(), signal.SIGTERM)
        r = al3.run_fanout(al3.make_job(budget=1.0), self.roots, h, emit=emit)
        self.assertEqual(h.shard_kw, [])
        self.assertEqual([(s.state, s.cost_usd, s.estimated, s.reason) for s in r.shards],
                         [("skipped", 0.0, False, "stopped")])
        self.assertEqual((r.spent_usd, r.rc), (0.0, 1))
        self.assertEqual(tw17.kinds(self.roots), ["reserve", "settle"])
        self.assertEqual(al3.log_lines(self.roots)[-1]["spent_usd"], 0.0)
        self.assertEqual(L.day(self.roots)["held_usd"], 0.0)
        self.assertEqual(self.stray, [])


class FakeServe:
    def __init__(self):
        self.closed = 0

    def close(self):
        self.closed += 1


def a_run(roots, job):
    return F._Run(job, al3.make_lane(), roots, "sess-1", lambda *a, **k: None, None,
                  lambda pid: "s", "s")


class SkippedServeTest(al3.Base):
    """n291: a helper that never starts its turn closes its check tool (a stand-in serve)."""

    def test_each_queued_helper_closes_its_serve_once(self):
        job = al3.make_job(shards=(("a", "review", "p"), ("b", "review", "q")))
        state = a_run(self.roots, job)
        slots = [F._Slot(n, s, "t1-%02d" % n, "m") for n, s in enumerate(job.shards, start=1)]
        serves = [FakeServe(), FakeServe()]
        for slot, serve in zip(slots, serves):
            slot.serve = serve
        state.stop.set()
        state.go(slots, lambda *a, **k: self.fail("no turn starts"), {})
        self.assertEqual([s.result.reason for s in slots], ["stopped", "stopped"])
        self.assertEqual([s.closed for s in serves], [1, 1])

    def test_a_helper_with_no_grant_closes_its_serve(self):
        job = al3.make_job(budget=0.0001)
        state = a_run(self.roots, job)
        slot = F._Slot(1, job.shards[0], "t1-01", "m")
        slot.serve = FakeServe()
        state.go([slot], lambda *a, **k: self.fail("no turn starts"), {})
        self.assertEqual(slot.result.state, "skipped")
        self.assertEqual(slot.serve.closed, 1)


# the handler the child started with is the one it must have back: a pass started in the
# background inherits SIGINT ignored (the gate's 3.9 floor pass), a terminal's child Python's own
CHILD = tw17.CHILD.replace(
    "sig, moment = getattr(signal, sys.argv[3]), sys.argv[4]\n",
    "sig, moment = getattr(signal, sys.argv[3]), sys.argv[4]\nbefore = signal.getsignal(sig)\n"
).replace("signal.getsignal(sig) is signal.SIG_DFL", "signal.getsignal(sig) is before")


class SigintTest(unittest.TestCase):
    """n292: SIGINT as the reservation returns ends the job settled at 0, its handler back."""

    def test_sigint_as_the_reservation_returns(self):
        self.assertNotEqual(CHILD, tw17.CHILD)
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        p = subprocess.run([sys.executable, "-c", CHILD, HERE, td.name, "SIGINT", "reserve"],
                           capture_output=True, text=True, timeout=tw17.CHILD_SEC)
        self.assertEqual(p.returncode, 0, p.stderr[-400:])
        self.assertEqual(p.stdout.split("\n")[0],
                         "returned 1 0.0 0 ['skipped', 'skipped'] True")
        roots = al3.make_roots(td.name)
        self.assertEqual(tw17.kinds(roots), ["reserve", "settle"])
        self.assertEqual(L.day(roots)["held_usd"], 0.0)


class RaiseAfterReserveTest(tw17._Caught, al3.Base):
    """n292: a raise after the reservation, before the run's handlers, with a stop caught."""

    def test_it_goes_up_settled_at_0_with_the_handlers_back(self):
        mine = signal.getsignal(signal.SIGTERM)
        h = al3.Harness(self.roots)

        def emit(event, **fields):
            h.emit(event, **fields)
            if event == "reserved":
                raise RuntimeError("a caller's line")
        with term_at_reserve():
            with self.assertRaises(RuntimeError):
                al3.run_fanout(al3.make_job(), self.roots, h, emit=emit)
        self.assertEqual(h.shard_kw, [])
        self.assertEqual(tw17.kinds(self.roots), ["reserve", "settle"])
        self.assertEqual(al3.log_lines(self.roots)[-1]["spent_usd"], 0.0)
        self.assertIs(signal.getsignal(signal.SIGTERM), mine)
        self.assertEqual(self.stray, [])


class ErrorBaseTest(al3.Base):
    """n258: the trial's error record names a resumed job's first base when `_merges` raises."""

    def test_from_sha_is_the_first_base(self):
        job = types.SimpleNamespace(id="c1", check=None, resume={"base": "b" * 40})
        w = {"repo": self.tmp, "from_sha": "f" * 40}
        with mock.patch.object(F, "_merges", side_effect=RuntimeError("x")):
            rec = F._trial_of(job, w, [], None, None, self.roots, None, None, False)
        self.assertEqual((rec["error"], rec["from_sha"]), ("error:RuntimeError", "b" * 40))


class TrialRaiseTest(tw6.World):
    """n244: a raise out of `_trial_of` or `_base` reads as the trial's error; the job ends with
    its `done`, settled once."""

    def ends(self, res, obj):
        self.assertEqual(self.names()[-1], "done", self.names())
        self.assertEqual(self.names().count("trial"), 1, self.names())
        self.assertEqual((res.trial["error"], res.trial["verify"]["why"]),
                         ("error:RuntimeError", "error:RuntimeError"))
        self.assertEqual(obj["trial"]["error"], "error:RuntimeError")
        self.assertEqual(tw17.kinds(self.roots)[-1], "settle")
        self.assertEqual(tw17.kinds(self.roots).count("settle"), 1)

    def test_a_raise_out_of_the_trial(self):
        with mock.patch.object(F, "_trial_of", side_effect=RuntimeError("x")):
            res, obj = self.run_job(tw6.two())
        self.ends(res, obj)
        self.assertEqual(sorted(res.trial["untried"]), sorted(w["branch"] for w in res.write))

    def test_a_raise_in_the_base(self):
        with mock.patch.object(F, "_base", side_effect=RuntimeError("x")):
            res, obj = self.run_job(tw6.two())
        self.ends(res, obj)
        self.assertIsNotNone(res.overlap)


class BeatTest(al3.Base):
    """n246: a `beat` every BEAT_SEC, while a helper's check command rewrites the live record each
    CHECK_BEAT_SEC too."""

    def beats(self, check):
        job = al3.make_job()
        said = []
        state = F._Run(job, al3.make_lane(), self.roots, "sess-1",
                       lambda e, **f: said.append(e), None, lambda pid: "s", "s")
        slot = F._Slot(1, job.shards[0], "t1-01", "m")
        slot.state, slot.check_t0 = "running", (time.monotonic() if check else None)
        state.slots = [slot]
        end = time.monotonic() + 1.0
        with mock.patch.object(F, "BEAT_SEC", 0.3), mock.patch.object(F, "CHECK_BEAT_SEC", 0.05):
            with state.cond:
                state.write_live()
            state.wait(lambda: time.monotonic() >= end)
        return said.count("beat")

    def test_beats_while_a_check_command_runs(self):
        self.assertGreaterEqual(self.beats(True), 2)

    def test_beats_with_no_check(self):
        self.assertGreaterEqual(self.beats(False), 2)


if __name__ == "__main__":
    unittest.main(verbosity=0)
