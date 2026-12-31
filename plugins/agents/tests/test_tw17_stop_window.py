#!/usr/bin/python3
"""Row tw17-stop-window: two moments a stop could reach the lane and still cost money.

B2: a stop that lands while a writer's worktree step runs starts no turn; the helper is
`skipped` at 0, its grant settled at 0, and the first turn is given the run's stop, as a mend
turn is. B3: a stop signal (SIGTERM, SIGHUP) that lands between the reservation and the lane's
own handlers is caught: the job ends, settled at what it spent (0), with its end record, and
the caller's handlers are back once `run` returns or raises.

Run as `python3 tests/test_tw17_stop_window.py`. No test starts the real claude: every repo is
a throwaway in a temp folder, every turn a stand-in, every run a record under a temp state
root, every key made up. The signal tests run the lane in a child process, so a signal the lane
does not catch ends the child, never this run. Stdlib, 3.9.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
os.environ.update(GIT_AUTHOR_DATE="2026-01-01T00:00:00Z", GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
import test_al20_writers_job as al20  # noqa: E402
import test_al3_fanout as al3  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import ledger as L  # noqa: E402
from apilane import write as W  # noqa: E402
from _timing import scaled  # noqa: E402

CHILD_SEC = scaled(90)      # a bound for a child under load; the job itself takes well under a second


def kinds(roots):
    return [x["kind"] for x in al3.log_lines(roots)]


class _Caught:
    """A SIGTERM handler of the test's own while a test runs, so a stop the lane does not catch
    is a red line, never the end of the test run."""

    def setUp(self):
        super().setUp()
        self.stray = []
        self.before = signal.signal(signal.SIGTERM, lambda s, f: self.stray.append(s))

    def tearDown(self):
        signal.signal(signal.SIGTERM, self.before)
        super().tearDown()


class StopDuringWorktreeTest(_Caught, al20.Writers):
    """B2: `fanout stop` (SIGTERM to the lane) lands in `git worktree add`."""

    def fan_stopped(self, job):
        real_make = W.make
        self.turns = []

        def make(*a, **k):
            out = real_make(*a, **k)
            os.kill(os.getpid(), signal.SIGTERM)
            return out

        def run_shard(shard, **k):
            self.turns.append(k.get("number"))
            return al20.al9b.ShardResult(shard.label, shard.type, "ok", 0.02, False, None,
                                         None, "m")
        W.make = make
        try:
            return self.fan(job, run_shard=run_shard,
                            lane=self.lane(max_fanout_usd=20.0, max_day_usd=50.0))
        finally:
            W.make = real_make

    def test_no_turn_starts_and_the_helper_is_skipped_at_0(self):
        res = self.fan_stopped(self.job(id="ps1"))
        self.assertEqual(self.turns, [])
        self.assertEqual([(s.state, s.cost_usd, s.estimated, s.reason) for s in res.shards],
                         [("skipped", 0.0, False, "stopped")])
        self.assertEqual(res.spent_usd, 0.0)
        self.assertEqual(res.rc, 1)
        log = al3.log_lines(self.roots)
        self.assertEqual([x["kind"] for x in log], ["reserve", "settle"])
        self.assertEqual(log[-1]["spent_usd"], 0.0)
        self.assertEqual(L.day(self.roots)["held_usd"], 0.0)
        self.assertEqual(self.stray, [])

    def test_the_worktree_made_is_named_left_and_the_second_helper_never_starts(self):
        res = self.fan_stopped(self.job(id="ps2", kinds=("implement", "implement")))
        self.assertEqual(self.turns, [])
        self.assertEqual([(s.state, s.cost_usd) for s in res.shards],
                         [("skipped", 0.0), ("skipped", 0.0)])
        first = self.writes_of(res)[0]
        self.assertEqual((first["state"], first["commit"], first.get("left")),
                         ("skipped", "none", True))
        self.assertEqual(res.spent_usd, 0.0)


class FirstTurnStopTest(al20.Writers):
    """B2's other half: the first turn reads the run's stop, as a mend turn does."""

    def test_the_first_turn_is_given_the_runs_stop(self):
        seen = []

        def run_shard(shard, **k):
            seen.append(k.get("stop"))
            return al20.al9b.ShardResult(shard.label, shard.type, "ok", 0.02, False, None,
                                         None, "m")
        self.fan(self.job(id="fs1"), run_shard=run_shard)
        self.assertEqual(len(seen), 1)
        self.assertIsInstance(seen[0], type(threading.Event()))
        self.assertFalse(seen[0].is_set())

    def test_a_reading_turn_is_given_it_too(self):
        roots = al3.make_roots(self.tmp_dir())
        h = al3.Harness(roots)
        al3.run_fanout(al3.make_job(), roots, h)
        self.assertIsInstance(h.shard_kw[0].get("stop"), type(threading.Event()))

    def tmp_dir(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        return td.name


CHILD = r'''
import os, signal, sys
sys.path.insert(0, sys.argv[1])
sys.dont_write_bytecode = True
import test_al3_fanout as al3
from apilane import ledger as L, runs as RUNS
roots = al3.make_roots(sys.argv[2])
sig, moment = getattr(signal, sys.argv[3]), sys.argv[4]
h = al3.Harness(roots)
job = al3.make_job(budget=1.0, shards=(("a", "review", "p"), ("b", "review", "q")), id="sw1")
RUNS.make(roots, job.id)
real_reserve = L.reserve
def reserve(*a, **k):
    out = real_reserve(*a, **k)
    if moment == "reserve":
        os.kill(os.getpid(), sig)
    return out
L.reserve = reserve
def emit(event, **fields):
    h.emit(event, **fields)
    if event == "reserved" and moment == "reserved":
        os.kill(os.getpid(), sig)       # `fanout stop sw1`, the instant start.json is there
r = al3.run_fanout(job, roots, h, emit=emit)
print("returned", r.rc, r.spent_usd, len(h.shard_kw), [s.state for s in r.shards],
      signal.getsignal(sig) is signal.SIG_DFL, flush=True)
'''


class SignalBeforeHandlersTest(unittest.TestCase):
    """B3: a stop signal between the reservation and the lane's handlers."""

    def run_child(self, sig, moment):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = td.name
        p = subprocess.run([sys.executable, "-c", CHILD, HERE, base, sig, moment],
                           capture_output=True, text=True, timeout=CHILD_SEC)
        return p, al3.make_roots(base)

    def check(self, sig, moment):
        p, roots = self.run_child(sig, moment)
        self.assertEqual(p.returncode, 0, p.stderr[-400:])
        self.assertEqual(p.stdout.split("\n")[0],
                         "returned 1 0.0 0 ['skipped', 'skipped'] True")
        self.assertEqual(kinds(roots), ["reserve", "settle"])
        self.assertEqual(al3.log_lines(roots)[-1]["spent_usd"], 0.0)
        self.assertEqual(L.day(roots)["held_usd"], 0.0)

    def test_sigterm_at_the_reserved_line(self):
        self.check("SIGTERM", "reserved")

    def test_sighup_at_the_reserved_line(self):
        self.check("SIGHUP", "reserved")

    def test_sigterm_as_the_reservation_returns(self):
        self.check("SIGTERM", "reserve")


class HandlersBackTest(al3.Base):
    """The caller's handlers are back after a run, and after a reservation the day refuses."""

    def test_after_a_run_and_after_a_refused_reservation(self):
        mine = signal.getsignal(signal.SIGHUP)
        h = al3.Harness(self.roots)
        al3.run_fanout(al3.make_job(), self.roots, h)
        self.assertIs(signal.getsignal(signal.SIGHUP), mine)
        with mock.patch.object(L, "reserve", side_effect=F.FanoutError("day.cap")):
            with self.assertRaises(F.FanoutError):
                al3.run_fanout(al3.make_job(id="t2"), self.roots, al3.Harness(self.roots))
        self.assertIs(signal.getsignal(signal.SIGHUP), mine)


if __name__ == "__main__":
    unittest.main(verbosity=0)
