#!/usr/bin/python3
"""Row tw4-stop-plan's suite: a stopped helper booked at what its turn billed where that is
certain (n233), the owed check pass made once when jobs start together (n239), and three
defects of `fanout plan --json` and `fanout example` (n219, n221).
    python3 tests/test_tw4_stop_plan.py [Class]
No test starts claude, real or fake, but al24's stand-in CLI; a signal goes only to this
process, which the run under test holds.
"""
import io
import json
import os
import signal
import sys
import tempfile
import threading
import time
import types as pytypes
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al24_progress_events as al24  # noqa: E402  (its stand-in CLI's scripted stream)
import test_al26_harness_surface as al26  # noqa: E402  (its writers' world, the verbs)
import test_al21b_check_step as al21b  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import ledger as L  # noqa: E402
from apilane import probe as PROBE  # noqa: E402

REPO = os.path.dirname(HERE)


# -- n233: a turn cut after its own result line keeps the billed figure ---------------------------
class TurnTest(al24.Stream):
    def test_a_timeout_after_the_result_line_books_the_billed_figure(self):
        # ft1: the stand-in's start must reach its result line before the deadline; it took
        # past 1 s under a loaded check (gate job 7946), so the turn's clock stands still until
        # that line is read, then is past the 10 s deadline, inside the 60 s stall
        seen, start = [], time.monotonic()

        def now():
            return time.monotonic() + 11 if any("billed" in f for f in seen) else start
        clock = pytypes.SimpleNamespace(**dict(vars(time), monotonic=now))
        with mock.patch.object(al24.RUN, "time", clock):
            r = self.turn([al24.result(), "sleep 60"], timeout=10,
                          note=lambda **f: seen.append(f))
        self.assertEqual((r.state, r.cost_usd, r.estimated), ("timeout", 0.0421, False))
        self.assertIn({"billed": 0.0421}, seen)

    def test_a_timeout_before_any_result_line_books_the_grant(self):
        seen = []
        r = self.turn(["sleep 5", al24.result()], timeout=1, note=lambda **f: seen.append(f))
        self.assertEqual((r.state, r.cost_usd, r.estimated), ("timeout", 0.5, True))
        self.assertFalse([f for f in seen if "billed" in f])


# -- n233: a stop books the billed figure where the turn had ended, else the grant ----------------
def make_roots(tmp):
    home = os.path.join(tmp, "home")
    os.makedirs(home, exist_ok=True)
    return pytypes.SimpleNamespace(
        home=home, config=os.path.join(home, ".config/agentik/agents/config.yaml"),
        state=os.path.join(home, ".local/state/agentik-agents/api"),
        store=os.path.join(home, ".config/agentik/agents/secrets/k.sops.yaml"))


class StopTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.roots = make_roots(self._td.name)

    def test_a_stop_books_what_a_finished_turn_billed_and_the_grant_of_one_that_was_not(self):
        both = threading.Barrier(2, timeout=scaled(10))

        def run_shard(shard, **kw):
            if shard.label == "one":    # its result line was read: the CLI's figure is known
                kw["note"](billed=0.004)
            both.wait()
            if shard.label == "two":
                os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(1.0)
            return F.ShardResult(shard.label, shard.type, "ok", 0.004, False, None, None, "m")

        job = J.Job(id="t1", budget_usd=6.0, dirs=(), shards=(
            J.Shard("one", "review", "p"), J.Shard("two", "review", "p")),
            max_shard_usd=None, jobs=2, timeout_sec=900)
        lane = pytypes.SimpleNamespace(enabled=True, max_fanout_usd=10.0, max_day_usd=20.0,
                                       console_limit_usd=50.0, proxy=None, ca_file=None)
        res = F.run(job, lane=lane, roots=self.roots, session="s", claude="/bin/false",
                    run_shard=run_shard, wrap=lambda a, **k: list(a), key=lambda: "made-up",
                    ensure_probe=lambda c: {"ok": True, "restricted": True},
                    started=lambda pid: "x", emit=lambda *a, **k: None,
                    check_dirs=lambda d, home: list(d), models={"review": "m"})
        got = {r.label: (r.state, r.cost_usd, r.estimated, r.reason) for r in res.shards}
        grant = [r.cost_usd for r in res.shards if r.label == "two"][0]
        self.assertGreater(grant, 0.004)
        self.assertEqual(got, {"one": ("failed", 0.004, False, "signal:SIGTERM"),
                               "two": ("failed", grant, True, "signal:SIGTERM")})
        self.assertAlmostEqual(L.day(self.roots)["sum_usd"], 0.004 + grant)


# -- n239: jobs started together make the owed check pass once ------------------------------------
class ProbeLockTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.roots = make_roots(self._td.name)
        os.makedirs(self.roots.state)
        with open(os.path.join(self.roots.state, "probe.json"), "w") as fh:
            json.dump({"schema": PROBE.SCHEMA, "ok": True}, fh)

    def test_four_jobs_started_together_make_one_pass(self):
        made, go = [], threading.Barrier(4, timeout=scaled(10))

        def check_pass(roots, wrap=None):
            made.append(1)
            time.sleep(0.3)
            return {"platform": sys.platform, "backend": "stand-in", "version": "9.9.9",
                    "macos": PROBE.macos_version(),
                    "checks": [{"name": n, "ok": True} for n in PROBE.CHECK_CHECKS]}
        failed = []

        def job():
            go.wait()
            failed.append(F.check_probe(self.roots, None))
        with mock.patch.object(PROBE, "check_pass", check_pass), \
                mock.patch.object(PROBE, "plugin_version", lambda: "9.9.9"), \
                mock.patch.object(PROBE, "check_verdict", lambda rec: True), \
                mock.patch("apilane.wall.backend", lambda: "stand-in"):
            threads = [threading.Thread(target=job) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(scaled(10))
        self.assertEqual((len(made), failed), (1, [[]] * 4))

    def test_a_state_folder_with_no_lock_runs_the_pass_as_before(self):
        roots = make_roots(os.path.join(self._td.name, "none"))
        with PROBE.locked(roots) as held:
            self.assertIsNone(held.fd)


# -- n219: one fault is listed once -----------------------------------------------------------------
class PlanTest(al26.World):
    def refusals(self, check, shards=1, lane=None):
        path = self.file(al21b.obj(check, shards=shards, repo=self.repo))
        with mock.patch.object(F, "check_on_file", return_value=[]):
            rc, out, err = self.fan("plan", path, "--json", lane=lane)
        return rc, [r["code"] for r in json.loads(out)["refusals"]], json.loads(out)

    def test_a_wall_past_the_cap_is_one_refusal(self):
        rc, codes, _obj = self.refusals({"commands": [al21b.sh("true")], "wall_sec": 99999})
        self.assertEqual((rc, codes), (2, ["check.cap"]))

    def test_one_command_too_long_for_two_shards_is_one_refusal(self):
        rc, codes, _obj = self.refusals({"commands": [al21b.sh("x" * 2000000)]}, shards=2)
        self.assertEqual((rc, codes), (2, ["check.command"]))

    def test_a_clean_plan_exits_0(self):
        rc, codes, obj = self.refusals({"commands": [al21b.sh("true")]})
        self.assertEqual((rc, codes), (0, []))
        self.assertIsNotNone(obj["plan"]["bound"])


# -- n221: `fanout example`'s flags --------------------------------------------------------------
class ExampleTest(unittest.TestCase):
    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(CLI, "agents_cli", None):
            rc = CLI.main(["fanout"] + list(argv), roots=None, stdout=out, stderr=err)
        return rc, out.getvalue(), err.getvalue()

    def test_json_before_the_verb_is_the_example(self):
        rc, out, err = self.main("--json", "example", "explore")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.count("\n"), 1)
        self.assertEqual(json.loads(out)["job"]["shards"][0]["type"], "explore")
        self.assertEqual(self.main("example", "explore", "--json")[1], out)

    def test_help_is_its_usage_line_and_exits_0(self):
        for flag in ("--help", "-h"):
            rc, out, err = self.main("example", flag)
            self.assertEqual((rc, out, err),
                             (0, "usage: agentik agents fanout example [TYPE] [--json]\n", ""))

    def test_the_readme_says_a_clean_plan_exits_0_and_the_probes_are_the_records(self):
        with open(os.path.join(REPO, "README.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("exits 2 where it lists one and 0 where it lists none", text)
        self.assertIn("the probes as of the CLI version on record", text)


if __name__ == "__main__":
    unittest.main()
