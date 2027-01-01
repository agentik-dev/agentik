#!/usr/bin/python3
"""Row tw35-fanout-cli: the lane's check start and two CLI outputs, rows n293, n335, n336, n267,
n343 (n303 is in `test_tw22_stop_run.py`, n345 is docstrings only).

n293: the run starts each check command where its `check_probe` returned a pass, whatever the
probe record holds. n335: a pass the plan keeps is taken only by a run of the same job, and any
other run drops it. n336: `fanout JOB --detach --json` that times out before its child's start
record prints one error object. n267: `watch --json` never leaves half a line on ^C. n343: the
start's kept placeholder folder is gone when `check_starts` returns, so a SIGKILL or a default
SIGTERM after it leaves none.

Run as `python3 tests/test_tw35_fanout_cli.py [Class]`. No test starts the real claude: every
turn and detached child is a stand-in, every home and state root a temp folder. Stdlib, 3.9.
"""
import concurrent.futures
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al28_check_start as al28  # noqa: E402  (its made-up commands and stand-in wall)
import test_tw30_run_followups as tw30  # noqa: E402  (the plain detach's world)
from apilane import check as C  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from _timing import scaled  # noqa: E402

SH = al28.SH
LIB = os.path.dirname(os.path.dirname(os.path.realpath(F.__file__)))


class _Starts(al28.Bin, al28.al21b.Checks):
    def setUp(self):
        super().setUp()
        self.make_bin()
        self.started = []
        self.addCleanup(lambda: F._STARTED.clear())

    def start(self, argv, **k):
        self.started.append(list(argv))
        return C.start(argv, wrap=al28.open_wrap, **k)

    def plan(self, job):
        with mock.patch.object(F, "check_on_file", return_value=[]):
            return F.plan(job, lane=self.lane(), roots=self.roots,
                          check_dirs=lambda d, home: list(d), start=self.start)


# -- n293: the run starts on its own probe's verdict ---------------------------------------------
class RunVerdictTest(_Starts):
    def test_a_pass_the_call_returns_starts_with_no_record(self):
        with mock.patch.object(F, "check_on_file", return_value=None):
            self.fan(self.cjob({"commands": [[SH, "-c", "exit 0"]]}), check_start=self.start)
        self.assertEqual(len(self.started), 1)

    def test_a_pass_the_record_holds_but_the_call_did_not_return_starts_nothing(self):
        with mock.patch.object(F, "check_on_file", return_value=[]):
            code, fields = al28.code_of(self.fan, self.cjob({"commands": [[SH, "-c", "exit 0"]]}),
                                        check_probe=lambda roots, wrap: ["environ"],
                                        check_start=self.start)
        self.assertEqual((code, fields), ("check.unproved", {"failed": "environ"}))
        self.assertEqual(self.started, [])


# -- n335: a kept pass goes only to a run of its own job -----------------------------------------
class KeptForItsJobTest(_Starts):
    def test_a_slow_earlier_plan_cannot_replace_a_later_one(self):
        entered, release = threading.Event(), threading.Event()
        calls = []

        def start(argv, **kwargs):
            calls.append(argv)
            if not entered.is_set():
                entered.set()
                self.assertTrue(release.wait(scaled(10)))
            return {"exit": 0}

        first = self.cjob({"commands": [[SH, "-c", "true"]]})
        second = self.cjob({"commands": [[SH, "-c", "true"]]}, id="c2")
        check = {"shards": [[[SH, "-c", "true"]]]}
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as worker:
            slow = worker.submit(F.check_starts, first, self.roots, check, start=start, keep=True)
            try:
                self.assertTrue(entered.wait(scaled(10)))
                F.check_starts(second, self.roots, check, start=start, keep=True)
            finally:
                release.set()
            slow.result()
        F.check_starts(second, self.roots, check, start=start)
        self.assertEqual(len(calls), 2)

    def test_a_run_of_another_job_starts_again_and_drops_the_pass(self):
        self.plan(self.cjob({"commands": [[SH, "-c", "exit 0"]]}))
        self.assertEqual((len(self.started), len(F._STARTED)), (1, 1))
        self.fan(self.cjob({"commands": [[SH, "-c", "exit 0"]]}, id="c2"), check_start=self.start)
        self.assertEqual((len(self.started), F._STARTED), (2, {}))

    def test_a_later_plan_replaces_an_unrun_plans_pass(self):
        self.plan(self.cjob({"commands": [[SH, "-c", "exit 0"]]}))
        job = self.cjob({"commands": [[SH, "-c", "exit 0"]]}, id="c2")
        self.plan(job)
        self.assertEqual(len(F._STARTED), 1)
        self.fan(job, check_start=self.start)
        self.assertEqual((len(self.started), F._STARTED), (2, {}), "c2's run takes c2's pass")


# -- n343: no kept placeholder folder outlives check_starts --------------------------------------
class KeptFolderTest(_Starts):
    def test_the_plan_leaves_no_kept_folder(self):
        tops = []
        real = C._keep

        def keep(tree, top, scan):
            tops.append(top)
            return real(tree, top, scan)
        with mock.patch.object(C, "_keep", keep):
            self.plan(self.cjob({"commands": [[SH, "-c", "exit 0"]]}))
        self.assertEqual(len(tops), 1, "the start kept its placeholders")
        self.assertEqual(C._KEPT, [])
        self.assertFalse(os.path.lexists(tops[0]))


CHILD = r"""import os, signal, sys, types
sys.path.insert(0, sys.argv[1])
from apilane import check as C, fanout as F
F._start_base = lambda job, shard: "made-up-base"
F._start_tree = lambda job, base: [("100755", "scripts/check"), ("100644", "README")]
job = types.SimpleNamespace(shards=[object()], dirs=[], check={})
roots = types.SimpleNamespace(home=sys.argv[2])
start = lambda argv, **k: C.start(argv, wrap=lambda a, **_k: list(a), **k)
F.check_starts(job, roots, {"shards": [[["/bin/sh", "-c", "exit 0"]]]}, start=start)
os.kill(os.getpid(), getattr(signal, sys.argv[3]))
"""


class SignalLeavesNoneTest(unittest.TestCase):
    """The review's probes `term` and `kill`: a process ended by SIGKILL, or by a default
    SIGTERM, after `check_starts` leaves no `apilane-start-` folder in its temp folder."""

    def test_term_and_kill_leave_none(self):
        for sig in ("SIGKILL", "SIGTERM"):
            tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw35-"))
            self.addCleanup(shutil.rmtree, tmp, True)
            env = dict(os.environ, TMPDIR=tmp)
            p = subprocess.run([sys.executable, "-I", "-c", CHILD, LIB, tmp, sig], env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=scaled(60))
            self.assertEqual(p.returncode, -getattr(signal, sig), p.stderr)
            self.assertEqual([n for n in os.listdir(tmp) if n.startswith("apilane-start-")], [],
                             sig)


# -- n336: the detach's timeout under --json -----------------------------------------------------
class DetachTimeoutTest(tw30.PlainDetachTest):
    """A child that never writes its start record: rc 124, one error object under --json."""

    def slow(self, *flags):
        with mock.patch.object(RUNS, "START_SEC", 0.3):
            rc, out, err = self.main(*flags, child=["/bin/sh", "-c", "cat >/dev/null; exec sleep 30"])
        kid = (RUNS.read(self.roots, "p1") or {}).get("child") or {}
        if kid.get("pid"):
            try:
                os.killpg(kid["pid"], signal.SIGKILL)   # its own session
            except OSError:
                pass
        shutil.rmtree(RUNS.folder(self.roots, "p1"), True)
        return rc, out, err

    def test_json_prints_one_error_object(self):
        rc, out, _err = self.slow("--json")
        lines = out.splitlines()
        self.assertEqual((rc, len(lines)), (124, 1), out)
        got = json.loads(lines[0])
        self.assertEqual(sorted(got), ["code", "fields", "fix", "schema", "text"])
        self.assertEqual((got["schema"], got["code"], got["fields"]),
                         (CLI.ERROR_SCHEMA, "run.starting", {"exit": 124, "id": "p1"}))
        self.assertIn("p1", got["text"])

    def test_plain_prints_the_id_as_before(self):
        rc, out, _err = self.slow()
        self.assertEqual((rc, out), (124, "p1\n"))

    test_a_child_that_ends_first_answers_one_detach_ended = None
    test_a_child_that_reserves_then_ends_answers_one_detach_lost = None
    test_without_json_a_child_that_ends_first_prints_nothing = None
    test_the_normal_detach_prints_what_it_printed_at_the_pin = None


# -- n267: watch --json under ^C -----------------------------------------------------------------
class _Torn(object):
    """A stdout whose first write is cut by a ^C halfway through the line."""

    def __init__(self):
        self.got, self.flushed = [], 0

    def write(self, s):
        half = len(s) // 2
        self.got.append(s[:half])
        if len(self.got) == 1:
            signal.raise_signal(signal.SIGINT)
        self.got.append(s[half:])

    def flush(self):
        self.flushed += 1


class WatchLineTest(unittest.TestCase):
    def setUp(self):
        before = signal.getsignal(signal.SIGINT)
        self.addCleanup(signal.signal, signal.SIGINT, before)
        signal.signal(signal.SIGINT, signal.default_int_handler)

    def test_a_sigint_in_the_write_ends_after_the_whole_line(self):
        events = [("event", {"event": "plan", "n": 1}), ("event", {"event": "done", "n": 2})]
        out = _Torn()
        parts = types.SimpleNamespace(alive=lambda pid, started: True)
        with mock.patch.object(RUNS, "watch", lambda *a, **k: iter(events)), \
                mock.patch.object(CLI.os, "kill") as kill:
            rc = CLI.watch(None, "w1", None, None, True, parts, out, lambda *a: None)
        self.assertEqual(rc, 130)
        self.assertEqual("".join(out.got), json.dumps(events[0][1], sort_keys=True) + "\n")
        self.assertGreaterEqual(out.flushed, 1)
        self.assertEqual(kill.call_args[0][1], signal.SIGINT)

    def test_a_sigint_held_over_a_failing_write_still_ends_by_sigint(self):
        # review 1 F1: a ^C held while the write then fails (EPIPE) wins over the write's error
        class Broken(_Torn):
            def write(self, s):
                signal.raise_signal(signal.SIGINT)
                raise BrokenPipeError(32, "Broken pipe")
        out = Broken()
        parts = types.SimpleNamespace(alive=lambda pid, started: True)
        events = [("event", {"event": "plan", "n": 1})]
        with mock.patch.object(RUNS, "watch", lambda *a, **k: iter(events)), \
                mock.patch.object(CLI.os, "kill") as kill:
            rc = CLI.watch(None, "w1", None, None, True, parts, out, lambda *a: None)
        self.assertEqual(rc, 130)
        self.assertEqual(kill.call_args[0][1], signal.SIGINT)


if __name__ == "__main__":
    unittest.main()
