"""`cx3-session-wrapper`: same-pane supervisor with fake `agy` child scripts."""

import json
import os
import select
import signal
import subprocess
import sys
import termios
import threading
import time

from unittest import mock

from agentik_harness import cli, conversations_client, io_util, session_loop
from agentik_harness.band import patch_meter, read_meter
from agentik_harness.cli import HARNESS_ONLY_SUMMARIES, HARNESS_ONLY_VERBS, _insert_passthrough_separator
from agentik_harness.hooks import handle_hook_event
from agentik_harness.session_loop import (
    CLAUDE_PARK_PROMPT,
    HEADLESS_HOP_PROMPT,
    SessionSupervisor,
    bind_launch,
    launch_path,
    resolve_session_host,
    strip_pinning_flags,
)
from agentik_harness.statusline import render_statusline
from tests._timing import scaled
from tests.test_harness import SAMPLE_USAGE, HarnessBase

FAKE_AGY = r'''#!%(python)s
"""Fake agy: logs argv/env, binds its launch, applies the next plan step, exits."""
import json, os, sys, time
log = os.environ["FAKE_AGY_LOG"]
with open(os.environ["FAKE_AGY_PLAN"]) as fh:
    plan = json.load(fh)
n = 0
if os.path.exists(log):
    with open(log) as fh:
        n = sum(1 for _ in fh)
step = plan[min(n, len(plan) - 1)]
with open(log, "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "launch": os.environ.get("AGENTIK_LAUNCH_ID"),
                         "terminal": os.fstat(0).st_ino, "sup": os.environ.get("AGENTIK_SUPERVISOR_PID"),
                         "wrapper": os.environ.get("AGENTIK_INTERACTIVE_WRAPPER"),
                         "mode": os.environ.get("AGENTIK_SESSION_MODE"),
                         "start": os.environ.get("AGENTIK_START_PROMPT")}) + "\n")
base = os.path.join(os.environ["XDG_STATE_HOME"], "agentik-harness")
cid = step.get("cid")
if cid and step.get("bind", True):
    ldir = os.path.join(base, "launches")
    os.makedirs(ldir, exist_ok=True)
    lpath = os.path.join(ldir, os.environ["AGENTIK_LAUNCH_ID"] + ".json")
    doc = {}
    if os.path.exists(lpath):
        with open(lpath) as fh:
            doc = json.load(fh)
    doc.update({"conversation_id": cid, "agy_pid": os.getpid()})
    with open(lpath, "w") as fh:
        json.dump(doc, fh)
if cid:
    sdir = os.path.join(base, "sessions", cid)
    os.makedirs(sdir, exist_ok=True)
    meter = {}
    if os.path.isfile(os.path.join(sdir, "meter.json")):
        with open(os.path.join(sdir, "meter.json")) as fh:
            meter = json.load(fh)
    meter.update({"conversation_id": cid, "workspace": os.getcwd(), "agent_state": "idle"})
    if step.get("successor"):
        meter.update({"handover_state": "completed", "successor_cid": step["successor"],
                      "handover_path": "/x/handover.md"})
    meter.update(step.get("meter", {}))
    with open(os.path.join(sdir, "meter.json"), "w") as fh:
        json.dump(meter, fh)
time.sleep(float(step.get("sleep", 0)))
sys.exit(int(step.get("exit", 0)))
'''


class Collect(object):
    def __init__(self):
        self.parts = []

    def write(self, s):
        self.parts.append(s)

    def flush(self):
        pass

    def getvalue(self):
        return "".join(self.parts)


class SessionLoopTest(HarnessBase):

    def setUp(self):
        super().setUp()
        # The parallel interpreter runs its own supervisors with real checkout locks.
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(SAMPLE_USAGE)
        self.agy = os.path.join(self.tmp, "fake-agy")
        self.write(self.agy, FAKE_AGY % {"python": sys.executable})
        os.chmod(self.agy, 0o755)
        self.log = os.path.join(self.tmp, "agy.log")
        self.plan = os.path.join(self.tmp, "plan.json")
        os.environ["FAKE_AGY_LOG"] = self.log
        os.environ["FAKE_AGY_PLAN"] = self.plan

    def set_plan(self, steps):
        self.write(self.plan, json.dumps(steps))

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as fh:
            return [json.loads(line) for line in fh]

    def sup(self, args, **kw):
        self.out, self.err = Collect(), Collect()
        kw.setdefault("floor_seconds", 0)
        kw.setdefault("poll_interval", 0.05)
        kw.setdefault("kill_grace", 1.0)
        return SessionSupervisor(args, agy_bin=self.agy, out=self.out, err=self.err, **kw)

    def test_fresh_launch_binds_and_hops_with_flags_kept_and_pins_stripped(self):
        self.set_plan([
            {"cid": "conv-a", "successor": "conv-b", "exit": 0},
            {"cid": "conv-b", "exit": 0},
        ])
        s = self.sup(["--model", "pro", "--mode", "plan", "-i", "hello", "--add-dir", "/w"])
        self.assertEqual(s.run(), 0)
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["argv"], ["--model", "pro", "--mode", "plan", "-i", "hello", "--add-dir", "/w"])
        self.assertEqual(calls[1]["argv"], ["--model", "pro", "--mode", "plan", "--add-dir", "/w", "-r", "conv-b"])
        self.assertNotEqual(calls[0]["launch"], calls[1]["launch"])
        self.assertEqual(calls[0]["sup"], str(os.getpid()))
        self.assertIsNone(calls[0]["mode"])
        self.assertIn("Agentik: attached to successor conv-b from /x/handover.md\n", self.out.getvalue())
        with open(launch_path(s.launch_id)) as fh:
            doc = json.load(fh)
        self.assertEqual(doc["conversation_id"], "conv-b")
        self.assertEqual(doc["predecessor_cid"], "conv-a")
        self.assertEqual(len(doc["rotations"]), 1)

    def test_switch_failures_keep_prompt_and_recovery_without_another_hop(self):
        for i, (step, code) in enumerate(((None, 127), ({"exit": 7}, 7), ({"cid": "next-2", "exit": 9}, 9),
                                           ({"exit": 0}, 2), ({"cid": "wrong"}, 2))):
            with self.subTest(step=step):
                cid, succ = "old-%d" % i, "next-%d" % i
                patch_meter(succ, {"initial_prompt": "saved instruction"})
                self.set_plan([{"cid": cid, "successor": succ}, step or {}])
                # Observe the early return before a live-child polling tick.
                s = self.sup([], poll_interval=2)
                spawn = s.spawn

                def launch():
                    if step is None and self.calls():
                        raise FileNotFoundError("missing")
                    return spawn()

                with mock.patch.object(s, "spawn", side_effect=launch):
                    self.assertEqual(s.run(), code)
                self.assertEqual(len(self.calls()), 1 if step is None else 2)
                self.assertNotIn("attached to successor", self.out.getvalue())
                self.assertFalse(read_meter(cid).get("successor_attached_at"))
                self.assertFalse(read_meter(succ).get("initial_prompt_consumed"))
                self.assertIn("agy -r %s -i 'saved instruction'" % succ, self.err.getvalue())
                os.remove(self.log)

    def test_worker_or_attached_session_never_restarts(self):
        for key in ("parent_cid", "swarm_worker", "successor_attached_at"):
            self.set_plan([{"cid": key, "successor": "next", "meter": {key: "worker"}}, {}])
            self.assertEqual(self.sup([]).run(), 0)
            self.assertEqual(len(self.calls()), 1)
            os.remove(self.log)

    def test_clean_exit_without_successor_and_failed_exit_with_one(self):
        self.set_plan([{"cid": "conv-a", "exit": 0}])
        self.assertEqual(self.sup([]).run(), 0)
        self.assertEqual(len(self.calls()), 1)
        os.remove(self.log)
        self.set_plan([{"cid": "conv-c", "successor": "conv-d", "exit": 3}])
        self.assertEqual(self.sup([]).run(), 3)
        self.assertEqual(len(self.calls()), 1)

    def test_pinned_resume_is_used_when_no_binding_arrives(self):
        self.set_plan([{"cid": "conv-r", "successor": "conv-s", "bind": False, "exit": 0},
                       {"cid": "conv-s", "exit": 0}])
        self.assertEqual(self.sup(["-r", "conv-r"]).run(), 0)
        self.assertEqual(self.calls()[1]["argv"], ["-r", "conv-s"])

    def test_rotation_cap_refuses_and_prints_copy_safe_resume(self):
        self.set_plan([
            {"cid": "conv-a", "successor": "conv-b"},
            {"cid": "conv-b", "successor": "conv-c"},
            {"cid": "conv-c"},
        ])
        s = self.sup([], max_rotations=1)
        self.assertEqual(s.run(), 0)
        self.assertEqual(len(self.calls()), 2)
        err = self.err.getvalue()
        self.assertIn("not switching to conv-c: the launch reached 1 rotations in 24 h", err)
        self.assertIn("\n    cd %s && agy -r conv-c\n" % os.getcwd(), err)

    def test_rotations_older_than_24h_do_not_count(self):
        now = [1000000.0]
        s = self.sup([], max_rotations=1, clock=lambda: now[0])
        s.rotations = [now[0] - 90000]
        self.assertEqual(s.may_rotate(False), (True, None))
        s.rotations.append(now[0] - 10)
        self.assertFalse(s.may_rotate(False)[0])

    def test_auto_rotate_terminates_quiet_child_and_hops(self):
        self.set_plan([
            {"cid": "conv-a", "successor": "conv-b", "sleep": scaled(30)},
            {"cid": "conv-b"},
        ])
        s = self.sup(["--model", "pro"], auto_rotate=True, quiet_seconds=0.2)
        start = time.time()
        self.assertEqual(s.run(), 0)
        self.assertLess(time.time() - start, scaled(15))
        self.assertEqual([c["argv"] for c in self.calls()], [["--model", "pro"], ["--model", "pro", "-r", "conv-b"]])

    def test_auto_rotate_waits_for_idle_and_no_pending_approval(self):
        self.set_plan([
            {"cid": "conv-a", "successor": "conv-b", "sleep": 1.0,
             "meter": {"agent_state": "working", "tool_confirmation_pending": True}},
            {"cid": "conv-b"},
        ])
        s = self.sup([], auto_rotate=True, quiet_seconds=0.1)
        start = time.time()
        self.assertEqual(s.run(), 0)
        # A pending approval prevents the switch even on clean exit.
        self.assertGreaterEqual(time.time() - start, 0.9)
        self.assertEqual(len(self.calls()), 1)

    def test_auto_rotate_floor_parks_a_successor_until_manual_exit(self):
        self.set_plan([
            {"cid": "conv-a", "successor": "conv-b", "sleep": scaled(30)},
            {"cid": "conv-b", "successor": "conv-c", "sleep": 1.0},
            {"cid": "conv-c"},
        ])
        s = self.sup([], auto_rotate=True, quiet_seconds=0.05, floor_seconds=600)
        start = time.time()
        self.assertEqual(s.run(), 0)
        self.assertLess(time.time() - start, scaled(15))
        # The first conversation rotates freely; its successor re-hit the handover
        # inside the floor, so it parked and only its own clean exit hopped on.
        self.assertIn("auto-rotate stopped: the successor hit its handover inside the 600 s floor",
                      self.err.getvalue())
        self.assertEqual(len(self.calls()), 3)

    def test_floor_lifts_after_three_owner_turns(self):
        self.set_plan([
            {"cid": "conv-a", "successor": "conv-b", "sleep": scaled(30)},
            {"cid": "conv-b", "successor": "conv-c", "sleep": scaled(30), "meter": {"user_turns": 3}},
            {"cid": "conv-c"},
        ])
        s = self.sup([], auto_rotate=True, quiet_seconds=0.05, floor_seconds=600)
        start = time.time()
        self.assertEqual(s.run(), 0)
        self.assertLess(time.time() - start, scaled(15))
        self.assertNotIn("floor", self.err.getvalue())
        self.assertEqual(len(self.calls()), 3)

    def test_headless_loop_hops_with_successor_prompt_and_unattended_env(self):
        self.set_plan([{"cid": "conv-a", "successor": "conv-b"}, {"cid": "conv-b"}])
        s = self.sup(["-p", "Run Next act", "--output-format", "json"], headless=True, floor_seconds=600)
        self.assertEqual(s.run(), 0)
        calls = self.calls()
        self.assertEqual(calls[1]["argv"], ["--output-format", "json", "-r", "conv-b", "-p", HEADLESS_HOP_PROMPT])
        self.assertEqual(calls[0]["mode"], "unattended")
        self.assertIn("start no new work", HEADLESS_HOP_PROMPT)
        os.remove(self.log)
        self.set_plan([{"cid": "conv-x", "successor": "conv-y"},
                       {"cid": "conv-y", "successor": "conv-z"}, {"cid": "conv-z"}])
        s2 = self.sup(["-p", "go"], headless=True, floor_seconds=600)
        self.assertEqual(s2.run(), 0)
        self.assertEqual(len(self.calls()), 2)
        self.assertIn("not switching to conv-z: the successor hit its handover inside the 600 s floor",
                      self.err.getvalue())

    def test_headless_respawn_sends_next_act_once_even_inside_interactive_wrapper(self):
        for case in ("clean", "nested"):
            with self.subTest(case=case):
                parent = dict(os.environ, ANTIGRAVITY_PROJECT_ID="project")
                if case == "nested":
                    parent["AGENTIK_INTERACTIVE_WRAPPER"] = "1"
                original = parent.copy()
                pred, succ = case + "-before", case + "-after"
                path = conversations_client.ephemeral_handover_path(pred, parent)
                self.write(path, "## Goal\nVerify.\n## Completed\nSetup.\n"
                           "## Working tree and branches\nClean.\n## Next act\nRun the tests.\n")
                creates = []

                def service(method, payload, **kwargs):
                    if method == "CreateConversation":
                        creates.append(payload)
                        return {"conversation": {"id": succ}}, None
                    self.assertEqual(method, "UpdateConversation")
                    return {}, None

                def launch(argv, env):
                    cid = succ if creates else pred
                    bind_launch(cid, workspace=self.repo, env=env)
                    if cid == pred:
                        child = dict(env, ANTIGRAVITY_CONVERSATION_ID=cid)
                        err = Collect()
                        rc = cli.main(["respawn", "--ephemeral", "--mode", "unattended"],
                                      env=child, out=Collect(), err=err)
                        self.assertEqual(rc, 0, err.getvalue())
                    return mock.Mock(**{"wait.return_value": 0})

                args = ["-p", "First task", "--output-format", "json"]
                supervisor = self.sup(args, env=parent, headless=True, floor_seconds=600)
                with mock.patch.object(session_loop, "subprocess") as host, \
                        mock.patch.object(conversations_client, "call_conversation_service", service):
                    host.Popen.side_effect = launch
                    self.assertEqual(supervisor.run(), 0)
                self.assertEqual(len(creates), 1)
                prompts = creates[0].get("prompt", [])
                self.assertEqual(len(prompts), 1)
                self.assertEqual(prompts[0]["text"].count(path), 1)
                self.assertEqual(prompts[0]["text"].count("execute `Next act`"), 1)
                first, second = host.Popen.call_args_list
                self.assertEqual(first.args[0], [self.agy] + args)
                self.assertEqual(second.args[0], [self.agy, "--output-format", "json",
                                                  "-r", succ, "-p", HEADLESS_HOP_PROMPT])
                for call in (first, second):
                    self.assertNotIn("AGENTIK_INTERACTIVE_WRAPPER", call.kwargs["env"])
                    self.assertEqual(call.kwargs["env"]["AGENTIK_SESSION_MODE"], "unattended")
                self.assertTrue(read_meter(pred)["successor_attached_at"])
                self.assertNotIn("initial_prompt", read_meter(succ))
                self.assertEqual(parent, original)

    def test_headless_failed_create_reports_only_this_launch_without_replaying(self):
        from tests.test_respawn_handover import FakeLS, HANDOVER_TEXT
        for case, child_rc, expected in (("failed", 0, 2), ("missing-id", 0, 2), ("exit", 7, 7),
                                         ("signal", -signal.SIGTERM, 143), ("interactive", 0, 0)):
            with self.subTest(case=case):
                path = conversations_client.ephemeral_handover_path(case)
                self.write(path, HANDOVER_TEXT)
                service = FakeLS(new_cid="") if case == "missing-id" else FakeLS(fail_create="private reply")

                def launch(argv, env):
                    bind_launch(case, workspace=self.repo, env=env)
                    child = dict(env, ANTIGRAVITY_CONVERSATION_ID=case)
                    self.assertEqual(cli.main(["respawn", "--ephemeral"], env=child,
                                              out=Collect(), err=Collect()), 2)
                    return mock.Mock(**{"wait.return_value": child_rc})

                supervisor = self.sup([], headless=case != "interactive")
                with mock.patch.object(session_loop, "subprocess") as host, \
                        mock.patch.object(conversations_client, "call_conversation_service", service):
                    host.Popen.side_effect = launch
                    self.assertEqual(supervisor.run(), expected)
                self.assertEqual(host.Popen.call_count, 1)
                self.assertEqual(len(service.by_method("CreateConversation")), 1)
                meter = read_meter(case)
                self.assertEqual(meter["handover_state"], "written_unspawned")
                self.assertEqual(meter["handover_path"], path)
                with open(path) as fh:
                    self.assertEqual(fh.read(), HANDOVER_TEXT)
                error = self.err.getvalue()
                if expected == 2:
                    self.assertIn(path, error)
                    self.assertIn("before retrying", error)
                    self.assertNotIn("private reply", error + self.out.getvalue())
                    self.assertNotIn(meter["fallback_command"], error)
                else:
                    self.assertEqual(error, "")

    def test_headless_old_failure_survives_rebinding_without_failing_new_launch(self):
        for case in ("rebound", "pin-only", "legacy", "plain"):
            with self.subTest(case=case):
                supervisor = self.sup(["-r", case], headless=True)
                if case != "plain":
                    patch_meter(case, {"handover_state": "written_unspawned",
                                       "handover_error_launch_id": None if case == "legacy" else "old-launch"})
                # A new hook refreshes launch_id even if no new handover was attempted.
                refresh = {} if case == "pin-only" else {"launch_id": supervisor.launch_id}
                self.set_plan([{"cid": case, "bind": case != "pin-only", "meter": refresh}])
                self.assertEqual(supervisor.run(), 0)
                self.assertEqual(self.err.getvalue(), "")
                os.remove(self.log)

    def test_headless_failed_creation_resolved_before_clean_exit(self):
        from tests.test_respawn_handover import FakeLS, HANDOVER_TEXT
        for case in ("success", "done", "clear"):
            with self.subTest(case=case):
                supervisor = self.sup([], headless=True)
                child = dict(supervisor.child_env(), ANTIGRAVITY_CONVERSATION_ID=case)
                self.write(conversations_client.ephemeral_handover_path(case), HANDOVER_TEXT)
                service = FakeLS(fail_create="private reply")

                def command(*args):
                    return cli.main(list(args), env=child, out=Collect(), err=Collect())

                with mock.patch.object(conversations_client, "call_conversation_service", service):
                    self.assertEqual(command("respawn", "--ephemeral"), 2)
                    self.assertEqual(read_meter(case)["handover_error_launch_id"], supervisor.launch_id)
                    if case == "success":
                        service.fail_create = None
                        self.assertEqual(command("respawn", "--ephemeral"), 0)
                    elif case == "done":
                        self.assertEqual(command("respawn", "--done"), 0)
                    else:
                        self.assertEqual(command("handover", "clear", case), 0)
                self.assertNotIn("handover_error_launch_id", read_meter(case))
                self.set_plan([{"cid": case}, {"cid": service.new_cid}])
                self.assertEqual(supervisor.run(), 0)
                self.assertEqual(len(self.calls()), 2 if case == "success" else 1)
                self.assertEqual(self.err.getvalue(), "")
                os.remove(self.log)

    def test_headless_submitted_handoff_requires_new_binding_and_respects_cap(self):
        for case, binding, expected in (("absent", {}, 2), ("wrong", {"cid": "other"}, 2),
                                        ("cap", {"cid": "next-cap", "successor": "last"}, 0)):
            with self.subTest(case=case):
                succ = "next-" + case
                self.set_plan([{"cid": case, "successor": succ}, binding])
                supervisor = self.sup([], headless=True, max_rotations=1)
                self.assertEqual(supervisor.run(), expected)
                self.assertEqual(len(self.calls()), 2)
                self.assertEqual(bool(read_meter(case).get("successor_attached_at")), case == "cap")
                if case == "cap":
                    self.assertFalse(read_meter(succ).get("successor_attached_at"))
                    self.assertIn("1 rotations in 24 h", self.err.getvalue())
                self.assertIn("agy -r " + ("last" if case == "cap" else succ), self.err.getvalue())
                os.remove(self.log)

    def test_old_launch_bindings_are_pruned(self):
        ldir = os.path.join(self.state, "agentik-harness", "launches")
        old = os.path.join(ldir, "old-launch-0001.json")
        fresh = os.path.join(ldir, "new-launch-0001.json")
        self.write(old, "{}")
        self.write(fresh, "{}")
        os.utime(old, (time.time() - 8 * 86400,) * 2)
        self.set_plan([{"cid": "conv-a"}])
        self.sup([]).run()
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(fresh))

    def test_prune_rechecks_an_expired_binding_after_a_refresh(self):
        supervisor = self.sup([])
        env = supervisor.child_env()
        path = bind_launch("conv-a", env=env)
        os.utime(path, (time.time() - 8 * 86400,) * 2)
        getmtime = os.path.getmtime

        def refresh(candidate):
            observed = getmtime(candidate)
            if candidate == path and observed < time.time() - 7 * 86400:
                self.assertEqual(bind_launch("conv-b", env=env), path)
            return observed

        with mock.patch.object(os.path, "getmtime", refresh):
            supervisor.prune_launches()
        self.assertEqual(supervisor.bound_conversation(), "conv-b")

    def test_binding_ignores_invalid_supervisor_pid(self):
        env = dict(self.sup([]).child_env(), AGENTIK_SUPERVISOR_PID="unknown")
        with open(bind_launch("conv-a", env=env), encoding="utf-8") as fh:
            self.assertIsNone(json.load(fh)["supervisor_pid"])

    def test_interrupted_launch_write_preserves_previous_binding_and_cleans_up(self):
        env = self.sup([]).child_env()
        path = bind_launch("conv-a", env=env)
        folder = os.path.dirname(path)
        before = set(os.listdir(folder))
        with mock.patch.object(io_util.os, "replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                bind_launch("conv-b", env=env)
        self.assertEqual(set(os.listdir(folder)), before)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["conversation_id"], "conv-a")

    def test_launch_record_merges_hook_and_supervisor_updates(self):
        import fcntl
        from concurrent.futures import ThreadPoolExecutor

        supervisor = self.sup([])
        env = supervisor.child_env()
        path = bind_launch("conv-a", env=env)
        replacing = threading.Event()
        attempted = threading.Event()
        replace, flock = os.replace, fcntl.flock

        def pause_first(src, dst):
            if dst == path and not replacing.is_set():
                replacing.set()
                self.assertTrue(attempted.wait(scaled(5)))
            return replace(src, dst)

        def observe_lock(fd, operation):
            # Release the first writer only after the other contends or finishes.
            if replacing.is_set() and operation == fcntl.LOCK_EX:
                try:
                    return flock(fd, operation | fcntl.LOCK_NB)
                except BlockingIOError:
                    attempted.set()
            return flock(fd, operation)

        def hook():
            try:
                return bind_launch("conv-b", env=env)
            finally:
                attempted.set()

        with mock.patch.object(os, "replace", pause_first), mock.patch.object(fcntl, "flock", observe_lock):
            with ThreadPoolExecutor(max_workers=2) as pool:
                record = pool.submit(supervisor._record_launch, {"rotations": [42]})
                self.assertTrue(replacing.wait(scaled(5)))
                bound = pool.submit(hook)
                record.result(timeout=scaled(10))
                self.assertEqual(bound.result(timeout=scaled(10)), path)
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(doc["rotations"], [42])
        self.assertEqual(doc["conversation_id"], "conv-b")

    def test_launch_record_handles_non_object_and_failed_supervisor_write(self):
        supervisor = self.sup([])
        path = bind_launch("conv-a", env=supervisor.child_env())
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("[]")
        supervisor._record_launch({"rotations": [42]})
        folder = os.path.dirname(path)
        before = set(os.listdir(folder))
        with mock.patch.object(os, "replace", side_effect=OSError):
            supervisor._record_launch({"rotations": []})
        self.assertEqual(set(os.listdir(folder)), before)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"rotations": [42]})

    def test_worker_thread_leaves_signal_handlers_to_main(self):
        self.set_plan([{"cid": "conv-worker"}])
        supervisor = self.sup([])
        results = []
        worker = threading.Thread(target=lambda: results.append(supervisor.run()))
        worker.start()
        worker.join(timeout=scaled(10))
        self.assertEqual(results, [0])

    def test_child_handles_terminal_interrupt_after_exec(self):
        # Python installs its own handler on startup unless SIGINT was ignored.
        child = """
import os, signal
if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
    raise SystemExit(3)
signal.signal(signal.SIGINT, signal.SIG_DFL)
os.write(1, b'R')
signal.pause()
"""
        script = os.path.join(self.tmp, "interrupt.py")
        self.write(script, child)
        supervisor = SessionSupervisor([script], agy_bin=sys.executable)
        launch = subprocess.Popen
        wait = supervisor.wait_child

        def ready_then_interrupt():
            proc = supervisor.child
            try:
                with proc.stdout:
                    self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                    self.assertEqual(proc.stdout.read(1), b"R")
                    proc.send_signal(signal.SIGINT)
                    proc.wait(timeout=scaled(5))
                    return wait()
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=scaled(5))

        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, previous)
        with mock.patch.object(session_loop.subprocess, "Popen",
                               side_effect=lambda *a, **kw: launch(*a, stdout=subprocess.PIPE, **kw)), \
                mock.patch.object(supervisor, "wait_child", side_effect=ready_then_interrupt):
            self.assertEqual(supervisor.run(), 130)
        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)

    def test_termios_restored_and_child_ended_on_sigterm(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        saved = termios.tcgetattr(slave)
        self.set_plan([{"cid": "conv-a", "sleep": 30}])
        s = self.sup([], tty_fd=slave)
        main_ident = threading.get_ident()

        spawned = threading.Event()
        wait = s.wait_child

        def wait_ready():
            spawned.set()
            return wait()

        def mess_then_kill():
            if not spawned.wait(scaled(10)):
                return
            attrs = termios.tcgetattr(slave)
            attrs[3] &= ~(termios.ECHO | termios.ICANON)
            termios.tcsetattr(slave, termios.TCSANOW, attrs)
            # Target the main thread, as an outside SIGTERM to the single-threaded supervisor would.
            signal.pthread_kill(main_ident, signal.SIGTERM)

        t = threading.Thread(target=mess_then_kill)
        got = []
        done = threading.Event()
        reset = threading.Event()

        def drain():
            # A terminal reads its pty; TCSADRAIN waits on that.
            while not done.is_set():
                ready, _, _ = select.select([master], [], [], 0.05)
                if ready:
                    got.append(os.read(master, 4096))
                    if b"\033[?2004l" in b"".join(got):
                        reset.set()

        reader = threading.Thread(target=drain)
        reader.start()
        t.start()
        try:
            with mock.patch.object(s, "wait_child", side_effect=wait_ready), self.assertRaises(SystemExit) as ctx:
                s.run()
            self.assertTrue(reset.wait(scaled(5)))
        finally:
            done.set()
            reader.join()
            t.join()
        self.assertEqual(ctx.exception.code, 143)
        restored = termios.tcgetattr(slave)
        # The kernel may raise PENDIN when canonical mode comes back; it is not a setting.
        pendin = getattr(termios, "PENDIN", 0)
        restored[3] &= ~pendin
        saved[3] &= ~pendin
        self.assertEqual(restored, saved)
        self.assertIsNotNone(s.child.poll())
        self.assertIn(b"\033[?2004l", b"".join(got))
        self.assertIs(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)

    def test_two_transfers_same_terminal_for_both_hosts(self):
        from tests.test_auggie_session import FAKE
        lib = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "plugin", "lib"))
        auggie = os.path.join(self.tmp, "fake-auggie")
        self.write(auggie, FAKE.replace("{python}", sys.executable))
        os.chmod(auggie, 0o755)
        self.write(os.path.join(self.repo, "handover.md"), "## Next act\nFirst check.\n")
        env = dict(os.environ, AGY_BIN=self.agy, AUGGIE_BIN=auggie, PYTHONPATH=lib,
                   TEST_MODE="turns", TEST_CALLS=self.log)
        self.set_plan([{"cid": "a", "successor": "b"}, {"cid": "b", "successor": "c"}, {"cid": "c"}])
        for host, pin, workspace, prompt in (
                ("agy", ["--conversation-id", "a"], ["--workspace", "my folder"], ["-i", "original"]),
                ("agy", ["--session-id=a"], ["--workspace=my folder"], ["original"]),
                ("auggie", ["--session-id", "a"], ["--workspace", "my folder"], ["original"]),
                ("auggie", ["--conversation-id=a"], ["--workspace=my folder"], ["original"]),
                ("agy", ["--resume=a"], ["--cwd", "my folder"], ["--", "--original"]),
                ("auggie", ["--resume", "a"], ["--cwd=my folder"], ["--", "--original"])):
            flags = ["--model", "custom model", "--mode", "plan"] + workspace + ["--debug"]
            with self.subTest(host=host, pin=pin):
                for cid, task in (("a", None), ("b", "First check."), ("c", "Second check.")):
                    patch_meter(cid, {"initial_prompt": task, "initial_prompt_consumed": None,
                                      "successor_attached_at": None})
                master, slave = os.openpty()
                try:
                    argv = [sys.executable, os.path.join(lib, "agentik-harness"), "session",
                            "--driver", host, "--auto-rotate", "--"] + pin + flags + prompt
                    output = bytearray()
                    with subprocess.Popen(argv, cwd=self.repo, env=env, stdin=slave,
                                          stdout=slave, stderr=slave) as proc:
                        end = time.monotonic() + scaled(15)
                        while proc.poll() is None and time.monotonic() < end:
                            if select.select([master], [], [], 0.05)[0]:
                                output.extend(os.read(master, 4096))
                        if proc.poll() is None:
                            proc.terminate()
                        self.assertEqual(proc.wait(timeout=scaled(8)), 0, output)
                    calls = self.calls()
                    self.assertEqual(len(calls), 3)
                    self.assertEqual({c["terminal"] for c in calls}, {os.fstat(slave).st_ino})
                    self.assertEqual({c["sup"] for c in calls}, {str(proc.pid)})
                    args = [c["argv" if host == "agy" else "args"] for c in calls]
                    self.assertEqual(args[0], pin + flags + prompt)
                    for i, check in enumerate(("First check.", "Second check."), start=1):
                        self.assertEqual(args[i][:len(flags)], flags)
                        delimiter = ["--"] if "--" in prompt else []
                        if host == "auggie":
                            self.assertEqual(args[i][:-1], flags + delimiter)
                        else:
                            self.assertEqual(args[i][len(flags):], ["-r", "abc"[i], "-i", check] + delimiter)
                            self.assertTrue(read_meter("abc"[i])["initial_prompt_consumed"])
                        self.assertEqual(" ".join(args[i]).count(check), 1)
                        self.assertNotIn("original", " ".join(args[i]))
                    self.assertNotIn("First check.", " ".join(args[2]))
                finally:
                    os.close(master)
                    os.close(slave)
                    if os.path.exists(self.log):
                        os.remove(self.log)

    def test_native_arguments_are_unambiguous_before_launch(self):
        from agentik_harness.auggie_session import AuggieAdapter

        common = ["--model", "-m", "--add-dir", "--cwd", "--workspace", "--output-format",
                  "--input-format", "--mode"]
        for host, valued in (("agy", ["--permission-mode", "--settings", "--project-id",
                                       "--environment-id", "--effort"]),
                             ("auggie", ["--workspace-root", "--rules", "--print-file"])):
            def kept(args):
                if host == "agy":
                    return strip_pinning_flags(args)
                return AuggieAdapter(args, allow_prompt=True).flags

            for name in common + valued:
                for flag in ([name, "v"], [name + "=v"]):
                    with self.subTest(host=host, flag=flag):
                        self.assertEqual(kept(flag), flag)
            for name in ("--resume", "-r", "--conversation-id", "--session-id"):
                for pin in ([name, "a"], [name + "=a"]):
                    with self.subTest(host=host, pin=pin):
                        self.assertEqual(kept(pin + ["--debug", "original"]), ["--debug"])
            self.assertEqual(kept(["--unlisted=v", "original"]), ["--unlisted=v"])
            self.assertEqual(kept(["--debug", "--", "--original"]), ["--debug", "--"])
            with mock.patch("subprocess.Popen") as launch:
                rc, _, err = self.run_cli("session", "--driver", host, "--auto-rotate",
                                          "--", "--unlisted", "ambiguous")
                self.assertEqual(rc, 2)
                self.assertIn("--unlisted=value", err)
                launch.assert_not_called()

    def test_strip_pinning_flags(self):
        self.assertEqual(strip_pinning_flags(["--model", "pro", "original"]), ["--model", "pro"])
        self.assertEqual(strip_pinning_flags(["original", "--mode", "plan"]), ["--mode", "plan"])
        self.assertEqual(strip_pinning_flags(["-i=original", "--model=pro"]), ["--model=pro"])
        self.assertEqual(
            strip_pinning_flags(["-r", "x", "--resume=y", "--conversation", "z", "-c", "--continue",
                                 "-i", "hi", "--prompt-interactive", "yo", "-p", "q", "--print=w",
                                 "--model", "pro", "--mode", "plan", "--effort", "high", "--sandbox"]),
            ["--model", "pro", "--mode", "plan", "--effort", "high", "--sandbox"],
        )

    def test_cli_passthrough_separator(self):
        self.assertEqual(
            _insert_passthrough_separator(["session", "--auto-rotate", "--quiet-seconds", "5", "--model", "pro"]),
            ["session", "--auto-rotate", "--quiet-seconds", "5", "--model", "pro"],
        )
        self.assertEqual(
            _insert_passthrough_separator(["session", "--auto-rotate", "--model", "pro", "--mode", "plan"]),
            ["session", "--auto-rotate", "--model", "pro", "--", "--mode", "plan"],
        )
        self.assertEqual(_insert_passthrough_separator(["session", "--", "-r", "x"]), ["session", "--", "-r", "x"])
        self.assertEqual(_insert_passthrough_separator(["session", "--headless"]), ["session", "--headless"])

    def test_cli_session_runs_fake_agy(self):
        self.set_plan([{"cid": "conv-a", "exit": 4}])
        rc, _, err = self.run_cli("session", "--agy", self.agy, "--model", "pro")
        self.assertEqual(rc, 4, err)
        self.assertEqual(self.calls()[0]["argv"], ["--model", "pro"])

    def test_hooks_and_statusline_bind_the_launch(self):
        os.environ["AGENTIK_LAUNCH_ID"] = "0f8e2d52-aaaa-4bbb-8ccc-123456789abc"
        os.environ["AGENTIK_SUPERVISOR_PID"] = "4242"
        handle_hook_event("PreInvocation", {"conversationId": "conv-hook", "cwd": self.repo}, host="agy")
        path = launch_path(os.environ["AGENTIK_LAUNCH_ID"])
        with open(path) as fh:
            doc = json.load(fh)
        self.assertEqual(doc["conversation_id"], "conv-hook")
        self.assertEqual(doc["supervisor_pid"], 4242)
        render_statusline({"cwd": self.repo, "conversation_id": "conv-line"}, color=False)
        with open(path) as fh:
            self.assertEqual(json.load(fh)["conversation_id"], "conv-line")
        os.environ["AGENTIK_LAUNCH_ID"] = "../../evil"
        self.assertIsNone(bind_launch("conv-x"))
        self.assertIsNone(launch_path("../../evil"))

    def test_no_public_agy_verb_and_start_alias_works(self):
        self.assertNotIn("agy", HARNESS_ONLY_SUMMARIES)
        self.assertNotIn("agy", HARNESS_ONLY_VERBS)
        self.assertIn("session", HARNESS_ONLY_SUMMARIES)
        self.assertIn("start", HARNESS_ONLY_VERBS)
        rc_d, out_d, _ = self.run_cli("describe", "--json")
        self.assertEqual(rc_d, 0)
        verb_names = [v["name"] for v in json.loads(out_d)["verbs"]]
        self.assertIn("session", verb_names)
        self.assertNotIn("agy", verb_names)

        rc_h, out_h, err_h = self.run_cli("session", "--harness-help")
        self.assertEqual(rc_h, 0, err_h)
        self.assertIn("--host", out_h)
        self.assertIn("--exec", out_h)

        self.set_plan([{"cid": "conv-start", "exit": 0}])
        rc_s, _, err_s = self.run_cli("start", "--agy", self.agy, "--model", "pro")
        self.assertEqual(rc_s, 0, err_s)
        self.assertEqual(self.calls()[0]["argv"], ["--model", "pro"])
        self.assertEqual(self.calls()[0]["wrapper"], "1")

    def test_exec_reattach_and_meter_launch_id_binding_and_attached_guard(self):
        # Bind only via meter.json launch_id (no launches/<id>.json file) and hop via --exec
        s = self.sup(["--model", "pro", "-i", "init"], exec_reattach=True)
        self.set_plan([{
            "cid": "conv-m1",
            "bind": False,
            "successor": "conv-m2",
            "meter": {"launch_id": s.launch_id, "workspace": self.repo},
            "exit": 0,
        }])

        exec_calls = []

        def fake_execvpe(exe, argv, env):
            exec_calls.append((exe, list(argv), dict(env)))

        parent = dict(os.environ)
        s.env["ONLY_FOR_CHILD"] = "present"
        with mock.patch("agentik_harness.session_loop.os.execvpe", side_effect=fake_execvpe):
            rc = s.run()
        self.assertEqual(dict(os.environ), parent)
        self.assertEqual(exec_calls[0][2]["ONLY_FOR_CHILD"], "present")
        self.assertNotIn("AGENTIK_SUPERVISOR_PID", exec_calls[0][2])
        self.assertEqual(rc, 0)
        self.assertEqual(len(exec_calls), 1)
        self.assertEqual(exec_calls[0][0], self.agy)
        self.assertEqual(exec_calls[0][1], [self.agy, "--model", "pro", "-r", "conv-m2"])
        self.assertEqual(exec_calls[0][2].get("AGENTIK_LAUNCH_ID"), s.launch_id)
        self.assertNotIn("AGENTIK_INTERACTIVE_WRAPPER", exec_calls[0][2])
        self.assertIsNone(read_meter("conv-m1").get("successor_attached_at"))
        bind_launch("conv-m2", env=exec_calls[0][2])
        self.assertIsNotNone(read_meter("conv-m1").get("successor_attached_at"))

        # Already-attached successor_cid is not re-attached again on later exit
        self.set_plan([{"exit": 0}])
        s2 = self.sup(["-r", "conv-m1"])
        self.assertEqual(s2.run(), 0)
        self.assertEqual(self.calls()[-1]["argv"], ["-r", "conv-m1"])

    def test_start_prompt_goes_only_where_nothing_else_starts_the_work(self):
        """What agentik session run puts in the environment, and agy's own arguments beside it."""
        text = "Read the newest charter."
        sent = ["-i", text]
        cases = [
            ([], [], sent),
            (["--model", "pro"], [], ["--model", "pro"] + sent),
            ([], ["--effort", "high", "--sandbox"], ["--effort", "high", "--sandbox"] + sent),
            ([], ["--mode", "plan", "--"], ["--mode", "plan"] + sent),
            (["-i", "mine"], [], ["-i", "mine"]),
            (["-i", ""], [], []),
            ([], ["mine"], ["mine"]),
            ([], ["--", "--mine"], ["--", "--mine"]),
        ]
        cases += [([], own, own) for own in (
            ["-i", "mine"], ["--prompt-interactive=mine"], ["-p", "mine"], ["--print=mine"],
            ["--prompt", "mine"], ["-r", "conv-a"], ["--resume=conv-a"], ["--conversation", "conv-a"],
            ["--conversation-id", "conv-a"], ["--session-id", "conv-a"], ["-c"], ["--continue"],
            ["-rconv-a"], ["--help"])]
        for options, own, want in cases:
            with self.subTest(options=options, own=own):
                if os.path.exists(self.log):
                    os.remove(self.log)
                self.set_plan([{"cid": "conv-a"}])
                os.environ["AGENTIK_START_PROMPT"] = text
                rc, out, err = self.run_cli("session", "--agy", self.agy, "--auto-rotate", *options, "--", *own)
                self.assertEqual(rc, 0, out + err)
                call = self.calls()[0]
                self.assertEqual(call["argv"], want)
                self.assertIsNone(call["start"])

    def test_arguments_that_name_no_work(self):
        """The same lines as in Session's test_run_harness.py, whose dry run says what goes."""
        named = (
            ["mine"], ["--", "mine"], ["--model", "m", "mine"], ["-i", "mine"],
            ["--prompt-interactive=mine"], ["-p", "mine"], ["--print=mine"], ["--prompt", "mine"],
            ["-r", "id"], ["--resume=id"], ["--conversation", "id"], ["--conversation-id", "id"],
            ["--session-id", "id"], ["-c"], ["--continue"], ["-rid"], ["--help"])
        none = ([], ["--model", "m"], ["--model=m", "--debug"], ["--add-dir", "/w"], ["--debug", "--"])
        for host in ("agy", "auggie"):
            for words in named + none:
                with self.subTest(host=host, words=words):
                    self.assertEqual(session_loop._names_no_work(words, host), words in none)
        # Auggie's `--session LOG` opens a conversation; agy has no such option.
        for words in (["--session=/log"], ["--model", "m", "--session=/log"], ["--session", "/log"]):
            with self.subTest(words=words):
                self.assertFalse(session_loop._names_no_work(words, "auggie"))
        self.assertTrue(session_loop._names_no_work(["--session=/log"], "agy"))
        self.assertFalse(session_loop._names_no_work(["--session", "/log"], "agy"))
        for host in ("agy", "auggie"):
            self.assertTrue(session_loop._names_no_work(["--model", "--session=/log"], host))

    def test_start_prompt_is_sent_once_over_a_handover_and_not_headless(self):
        self.set_plan([{"cid": "conv-a", "successor": "conv-b"}, {"cid": "conv-b"}])
        os.environ["AGENTIK_START_PROMPT"] = "Read the newest charter."
        rc, out, err = self.run_cli("session", "--agy", self.agy, "--auto-rotate", "--model", "pro")
        self.assertEqual(rc, 0, out + err)
        first, second = self.calls()
        self.assertEqual(first["argv"], ["--model", "pro", "-i", "Read the newest charter."])
        self.assertEqual(second["argv"], ["--model", "pro", "-r", "conv-b"])
        self.assertEqual([first["start"], second["start"]], [None, None])
        os.remove(self.log)
        self.set_plan([{"cid": "conv-a"}])
        rc, out, err = self.run_cli("session", "--agy", self.agy, "--headless", "--", "--sandbox")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.calls()[0]["argv"], ["--sandbox"])

    def test_host_resolution_defaults_host_env_flag_and_dispatch(self):
        stubs = os.path.join(self.tmp, "host-stubs")
        os.makedirs(stubs, exist_ok=True)
        call_log = os.path.join(self.tmp, "host-calls.jsonl")

        def write_stub(name):
            p = os.path.join(stubs, name)
            self.write(
                p,
                "#!%s\nimport json, sys\n"
                "open(%r, 'a').write(json.dumps({'bin': %r, 'argv': sys.argv[1:]}) + '\\n')\n"
                % (sys.executable, call_log, name),
            )
            os.chmod(p, 0o755)
            return p

        write_stub("claude")
        write_stub("auggie")
        os.environ["PATH"] = stubs + os.pathsep + "/usr/bin:/bin"

        # 1. Auto-detects claude when only claude is on PATH
        self.assertEqual(resolve_session_host(None, prefs={}, env=os.environ), ("claude", "auto"))

        # 2. ~/.config/agentik/config.yaml `defaults.host: auggie` dispatches auggie
        user_cfg = os.path.join(self.config, "agentik", "config.yaml")
        self.write(user_cfg, "defaults:\n  host: auggie\n")
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        rc_a, _, err_a = self.run_cli("session", "--", "--print", "hi")
        self.assertEqual(rc_a, 0, err_a)

        # 3. Repo `.agentik/config.yaml` `defaults.host: claude` overrides user config;
        # without `agentik-session` on PATH, calls `claude` directly
        self.write(os.path.join(self.repo, ".agentik", "config.yaml"), "defaults:\n  host: claude\n")
        rc_c1, _, err_c1 = self.run_cli("session", "--resume", "sid-1")
        self.assertEqual(rc_c1, 0, err_c1)

        # 4. With `agentik-session` on PATH, `claude` host delegates to `agentik-session run ...`
        write_stub("agentik-session")
        rc_c2, _, err_c2 = self.run_cli("session", "--resume", "sid-2")
        self.assertEqual(rc_c2, 0, err_c2)

        # 5. `$AGENTIK_HOST=auggie` overrides repo `defaults.host: claude`, and `--host claude`
        # overrides `$AGENTIK_HOST`
        with mock.patch.dict(os.environ, {"AGENTIK_HOST": "auggie"}):
            rc_env, _, _ = self.run_cli("session", "--", "-q")
            self.assertEqual(rc_env, 0)
            rc_flg, _, _ = self.run_cli("session", "--host", "claude", "--resume", "sid-3")
            self.assertEqual(rc_flg, 0)

        # 6. `--host agy` runs the Antigravity TTY supervisor
        self.set_plan([{"cid": "conv-flag-agy", "exit": 0}])
        rc_agy, _, err_agy = self.run_cli("session", "--host", "agy", "--agy", self.agy, "--model", "pro")
        self.assertEqual(rc_agy, 0, err_agy)

        with open(call_log, encoding="utf-8") as fh:
            dispatched = [json.loads(ln) for ln in fh if ln.strip()]
        self.assertEqual(
            dispatched,
            [
                {"bin": "auggie", "argv": ["--print", "hi"]},
                {"bin": "claude", "argv": ["--resume", "sid-1"]},
                {"bin": "agentik-session", "argv": ["run", "--resume", "sid-2"]},
                {"bin": "auggie", "argv": ["-q"]},
                {"bin": "agentik-session", "argv": ["run", "--resume", "sid-3"]},
            ],
        )

        # 7. `describe config --json defaults.host` surfaces the configured repo value and choices
        rc_cfg, out_cfg, err_cfg = self.run_cli("describe", "config", "--json", "defaults.host")
        self.assertEqual(rc_cfg, 0, err_cfg)
        srow = json.loads(out_cfg)["settings"][0]
        self.assertEqual(srow["value"], "claude")
        self.assertEqual(srow["choices"], ["auto", "agy", "claude", "auggie"])

        # 8. Invalid `$AGENTIK_HOST` refuses cleanly with exit 2
        with mock.patch.dict(os.environ, {"AGENTIK_HOST": "bogus"}):
            rc_bad, _, err_bad = self.run_cli("session")
            self.assertEqual(rc_bad, 2)
            self.assertIn("invalid $AGENTIK_HOST", err_bad)

    def test_interactive_hop_passes_initial_prompt_once_and_marks_consumed(self):
        patch_meter("conv-b", {"initial_prompt": "Read /x/handover.md and orient."})
        self.set_plan([
            {"cid": "conv-a", "successor": "conv-b", "exit": 0},
            {"cid": "conv-b", "successor": "conv-c", "exit": 0,
             "meter": {"initial_prompt": "Read /x/handover.md and orient.",
                       "initial_prompt_consumed": True}},
            {"cid": "conv-c", "exit": 0},
        ])
        s = self.sup(["--model", "pro"])
        self.assertEqual(s.run(), 0)
        calls = self.calls()
        self.assertEqual(calls[0]["argv"], ["--model", "pro"])
        self.assertEqual(
            calls[1]["argv"],
            ["--model", "pro", "-r", "conv-b", "-i", "Read /x/handover.md and orient."],
        )
        # On the next hop, -i from conv-b is stripped and conv-c has no initial_prompt.
        self.assertEqual(calls[2]["argv"], ["--model", "pro", "-r", "conv-c"])

        # Even exec waits for the native hook to confirm the intended conversation.
        patch_meter("conv-d", {"initial_prompt": "Orient once."})
        self.set_plan([{"cid": "conv-x", "successor": "conv-d", "exit": 0}])
        os.remove(self.log)
        s2 = self.sup([], exec_reattach=True)
        with mock.patch("agentik_harness.session_loop.os.execvpe") as execute:
            self.assertEqual(s2.run(), 0)
        _, argv, child_env = execute.call_args.args
        self.assertEqual(argv, [self.agy, "-r", "conv-d", "-i", "Orient once."])
        self.assertFalse(read_meter("conv-d").get("initial_prompt_consumed"))
        bind_launch("conv-d", env=child_env)
        self.assertTrue(read_meter("conv-d")["initial_prompt_consumed"])

        os.remove(self.log)
        self.set_plan([
            {"cid": "conv-y", "successor": "conv-d", "exit": 0},
            {"cid": "conv-d", "exit": 0},
        ])
        s3 = self.sup([])
        self.assertEqual(s3.run(), 0)
        self.assertEqual(self.calls()[1]["argv"], ["-r", "conv-d"])

    def test_session_ergonomic_flags_profile_model_prompt_and_park(self):
        stubs = os.path.join(self.tmp, "erg-stubs")
        os.makedirs(stubs, exist_ok=True)
        call_log = os.path.join(self.tmp, "erg-calls.jsonl")

        def write_stub(name):
            p = os.path.join(stubs, name)
            self.write(
                p,
                "#!%s\nimport json, sys\n"
                "open(%r, 'a').write(json.dumps({'bin': %r, 'argv': sys.argv[1:]}) + '\\n')\n"
                % (sys.executable, call_log, name),
            )
            os.chmod(p, 0o755)
            return p

        write_stub("claude")
        write_stub("auggie")
        os.environ["PATH"] = stubs + os.pathsep + "/usr/bin:/bin"

        # Direct claude fallback (no agentik-session yet)
        rc0, _, err0 = self.run_cli(
            "session", "--host", "claude", "--profile", "orchestrator-opus", "--model", "opus", "--park",
        )
        self.assertEqual(rc0, 0, err0)

        # With agentik-session on PATH
        write_stub("agentik-session")
        self.assertEqual(
            self.run_cli("session", "--host", "claude", "--profile", "orchestrator-opus", "--model", "opus", "--park")[0],
            0,
        )
        self.assertEqual(
            self.run_cli("session", "--host", "claude", "--profile", "orchestrator", "--park")[0],
            0,
        )
        self.assertEqual(
            self.run_cli("session", "--host", "claude", "--profile", "orchestrator-opus", "--park", "-i", "custom task")[0],
            0,
        )
        self.assertEqual(
            self.run_cli("session", "--host", "claude", "-m", "opus", "--", "fix bug")[0],
            0,
        )
        self.assertEqual(
            self.run_cli("session", "--host", "claude", "--model", "opus", "--", "--rejoin", "--", "--effort", "high", "go")[0],
            0,
        )
        self.assertEqual(
            self.run_cli("session", "--host", "auggie", "-m", "sonnet", "-i", "review diff")[0],
            0,
        )

        with open(call_log, encoding="utf-8") as fh:
            dispatched = [json.loads(ln) for ln in fh if ln.strip()]
        self.assertEqual(
            dispatched,
            [
                {"bin": "claude", "argv": ["--model", "opus", CLAUDE_PARK_PROMPT]},
                {"bin": "agentik-session", "argv": ["run", "--profile", "orchestrator-opus", "--", "--model", "opus", CLAUDE_PARK_PROMPT]},
                {"bin": "agentik-session", "argv": ["run", "--profile", "orchestrator", "--", CLAUDE_PARK_PROMPT]},
                {"bin": "agentik-session", "argv": ["run", "--profile", "orchestrator-opus", "--", "custom task"]},
                {"bin": "agentik-session", "argv": ["run", "--", "--model", "opus", "fix bug"]},
                {"bin": "agentik-session", "argv": ["run", "--rejoin", "--", "--model", "opus", "--effort", "high", "go"]},
                {"bin": "auggie", "argv": ["--model", "sonnet", "review diff"]},
            ],
        )

        # Antigravity host passes --model and -i cleanly
        if os.path.exists(self.log):
            os.remove(self.log)
        self.set_plan([{"cid": "conv-erg", "exit": 0}])
        rc_agy, _, err_agy = self.run_cli(
            "session", "--host", "agy", "--agy", self.agy, "-m", "pro", "-i", "orient first",
        )
        self.assertEqual(rc_agy, 0, err_agy)
        self.assertEqual(self.calls()[0]["argv"], ["--model", "pro", "-i", "orient first"])

    def test_post_invocation_and_stop_clear_working_state_and_auto_rotate_reaps_with_deferred_prompt(self):
        # J3 R5(a): PostInvocation and Stop (ONLY when returning {"decision": "stop"}) clear
        # stale agent_state="working" and tool_confirmation_pending=True in meter.json.
        cid = "conv-r5-work"
        patch_meter(cid, {
            "estimated_tokens": 325000,
            "ceiling_tokens": 350000,
            "mark": "RESPAWN",
            "running_subagents": 0,
            "workspace": self.repo,
            "agent_state": "working",
            "tool_confirmation_pending": True,
        })
        # When Stop returns {"decision": "continue"}, it must NOT overwrite agent_state to idle
        cont = handle_hook_event(
            "Stop",
            {
                "conversationId": cid,
                "cwd": self.repo,
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
                "continuationActive": False,
            },
            host="agy",
        )
        self.assertEqual(cont["decision"], "continue")
        self.assertEqual(read_meter(cid)["agent_state"], "working")
        self.assertIs(read_meter(cid)["tool_confirmation_pending"], True)

        # PostInvocation clears working -> idle and tool_confirmation_pending -> False
        self.assertEqual(
            handle_hook_event("PostInvocation", {"conversationId": cid, "cwd": self.repo}, host="agy"),
            {},
        )
        self.assertEqual(read_meter(cid)["agent_state"], "idle")
        self.assertIs(read_meter(cid)["tool_confirmation_pending"], False)

        # Re-dirty meter as if statusline wrote working during handover turn, then Stop returns {"decision": "stop"}
        patch_meter(cid, {"agent_state": "working", "tool_confirmation_pending": True})
        stopped = handle_hook_event(
            "Stop",
            {
                "conversationId": cid,
                "cwd": self.repo,
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
                "continuationActive": True,
            },
            host="agy",
        )
        self.assertEqual(stopped, {"decision": "stop"})
        self.assertEqual(read_meter(cid)["agent_state"], "idle")
        self.assertIs(read_meter(cid)["tool_confirmation_pending"], False)

        # J3 R5(a)+(b) end-to-end with SessionSupervisor --auto-rotate:
        # child leaves agent_state="working", calls Stop (continuationActive=True) after unattended respawn,
        # supervisor reaps promptly and launches `agy --dangerously-skip-permissions -r <succ> -i <initial_prompt>`!
        if os.path.exists(self.log):
            os.remove(self.log)
        hook_agy = os.path.join(self.tmp, "fake-agy-r5")
        charter = os.path.join(self.repo, "history", "sittings", "2026-12-16-1.md")
        self.write(charter, "# Sitting\n\n## Next act\nShip J3.\n")
        self.write(
            hook_agy,
            "#!%s\n"
            "import io, json, os, sys, time\n"
            "from unittest import mock\n"
            "sys.path.insert(0, %r)\n"
            "from agentik_harness import conversations_client as cc\n"
            "from agentik_harness.band import patch_meter\n"
            "from agentik_harness.cli import main as cli_main\n"
            "from agentik_harness.hooks import handle_hook_event\n"
            "from agentik_harness.session_loop import bind_launch\n"
            "log = os.environ['FAKE_AGY_LOG']\n"
            "n = sum(1 for _ in open(log)) if os.path.exists(log) else 0\n"
            "with open(log, 'a') as fh:\n"
            "    fh.write(json.dumps({'argv': sys.argv[1:]}) + '\\n')\n"
            "if n == 0:\n"
            "    cid = 'conv-r5-pred'\n"
            "    bind_launch(cid, workspace=%r)\n"
            "    patch_meter(cid, {'workspace': %r, 'agent_state': 'working', 'tool_confirmation_pending': True})\n"
            "    os.environ['ANTIGRAVITY_CONVERSATION_ID'] = cid\n"
            "    os.environ['ANTIGRAVITY_LS_ADDRESS'] = '127.0.0.1:9'\n"
            "    os.environ['ANTIGRAVITY_CSRF_TOKEN'] = 't'\n"
            "    def fake_ls(method, payload, env=None, timeout=10):\n"
            "        if method == 'CreateConversation':\n"
            "            assert 'prompt' not in payload, payload\n"
            "            return {'conversation': {'id': 'conv-r5-succ'}}, None\n"
            "        return {'metadata': {'projectId': 'p1'}}, None\n"
            "    with mock.patch.object(cc, 'call_conversation_service', fake_ls):\n"
            "        assert cli_main(['respawn', '--charter', %r, '--mode', 'unattended'], out=io.StringIO(), err=io.StringIO()) == 0\n"
            "    handle_hook_event('Stop', {'conversationId': cid, 'cwd': %r, 'continuationActive': True}, host='agy')\n"
            "    time.sleep(%r)\n"
            "else:\n"
            "    bind_launch('conv-r5-succ')\n"
            "sys.exit(0)\n"
            % (
                sys.executable,
                os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, "plugin", "lib")),
                self.repo,
                self.repo,
                charter,
                self.repo,
                scaled(30),
            ),
        )
        os.chmod(hook_agy, 0o755)
        sup = SessionSupervisor(
            ["--dangerously-skip-permissions"],
            agy_bin=hook_agy,
            auto_rotate=True,
            quiet_seconds=0.1,
            floor_seconds=0,
            poll_interval=0.05,
            kill_grace=1.0,
            out=Collect(),
            err=Collect(),
        )
        t0 = time.time()
        self.assertEqual(sup.run(), 0)
        self.assertLess(time.time() - t0, scaled(10.0))
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["argv"], ["--dangerously-skip-permissions"])
        self.assertEqual(calls[1]["argv"][:3], ["--dangerously-skip-permissions", "-r", "conv-r5-succ"])
        self.assertEqual(calls[1]["argv"][3], "-i")
        self.assertIn("execute `Next act`", calls[1]["argv"][4])
        self.assertTrue(read_meter("conv-r5-succ").get("initial_prompt_consumed"))
