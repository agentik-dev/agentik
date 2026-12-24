"""Unit tests for `agentik harness exec` (`design/50` section 2.3)."""

import json
import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from agentik_harness.cli import HARNESS_ONLY_SUMMARIES, HARNESS_ONLY_VERBS
from agentik_harness.exec_run import RUN_SCHEMA, _script_from_cmd, runs_dir
from tests._timing import scaled
from tests.test_harness import HarnessBase

REPO_ROOT = Path(__file__).resolve().parents[1]

FAKE_BIN_PY = r'''#!%(python)s
import json, os, signal, sys, time

mode = os.environ.get("FAKE_MODE", "ok")
log_file = os.environ.get("FAKE_CALL_LOG")
entry = {
    "bin": os.path.basename(sys.argv[0]),
    "argv": sys.argv[1:],
    "cwd": os.getcwd(),
    "env": {
        "AGENTIK_PARENT_SID": os.environ.get("AGENTIK_PARENT_SID"),
        "ANTHROPIC_BASE_URL": os.environ.get("ANTHROPIC_BASE_URL"),
        "ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY"),
        "ANTHROPIC_AUTH_TOKEN": os.environ.get("ANTHROPIC_AUTH_TOKEN"),
        "OLLAMA_HOST": os.environ.get("OLLAMA_HOST"),
        "CLAUDE_CODE_ATTRIBUTION_HEADER": os.environ.get("CLAUDE_CODE_ATTRIBUTION_HEADER"),
    },
}
if log_file:
    with open(log_file, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")

if mode == "inspect_running":
    rdir = os.path.join(os.environ["XDG_STATE_HOME"], "agentik-harness", "runs")
    files = sorted(n for n in os.listdir(rdir) if n.endswith(".json") and not n.startswith("."))
    assert len(files) == 1, files
    rpath = os.path.join(rdir, files[0])
    with open(rpath, encoding="utf-8") as fh:
        rec = json.load(fh)
    with open(os.environ["FAKE_SNAPSHOT"], "w", encoding="utf-8") as fh:
        json.dump({"rec": rec, "pid": os.getpid(), "dir_mode": os.stat(rdir).st_mode, "file_mode": os.stat(rpath).st_mode}, fh)
    print("ran ok")
    sys.exit(0)

if mode == "wait_sigterm":
    ready = os.environ["FAKE_READY"]
    def on_term(signum, _frame):
        with open(os.environ["FAKE_SIG_LOG"], "w", encoding="utf-8") as fh:
            fh.write(str(signum))
        sys.exit(128 + signum)
    signal.signal(signal.SIGTERM, on_term)
    with open(ready, "w", encoding="utf-8") as fh:
        fh.write(str(os.getpid()))
    while True:
        time.sleep(0.05)

if mode == "api_ok":
    print(json.dumps({
        "schema": "agentik.fanout/1",
        "id": "f-test-1",
        "rc": 0,
        "spent_usd": 0.25,
        "total_cost_usd": 0.25,
        "shards": [{"label": "s1", "type": "review", "state": "ok", "cost_usd": 0.25, "model": "claude-sonnet-4-6"}],
    }))
    sys.exit(0)

if mode == "api_refusal":
    print(json.dumps({
        "schema": "agentik.fanout/1",
        "id": "f-test-2",
        "rc": 1,
        "spent_usd": 0.12,
        "shards": [{"label": "s1", "type": "review", "state": "failed", "cost_usd": 0.12, "reason": "provider.refused"}],
    }))
    sys.stderr.write("shard s1 failed (provider.refused)\n")
    sys.exit(1)

if mode == "fail":
    sys.stderr.write("boom\n")
    sys.exit(4)

print("hello from " + os.path.basename(sys.argv[0]))
sys.exit(0)
'''


class ExecRunTest(HarnessBase):

    def setUp(self):
        super().setUp()
        self.stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(self.stubs, exist_ok=True)
        self.call_log = os.path.join(self.tmp, "calls.jsonl")
        os.environ["FAKE_CALL_LOG"] = self.call_log
        os.environ["PATH"] = self.stubs + os.pathsep + "/usr/bin:/bin"

    def make_stub(self, name):
        path = os.path.join(self.stubs, name)
        self.write(path, FAKE_BIN_PY % {"python": sys.executable})
        os.chmod(path, 0o755)
        return path

    def calls(self):
        if not os.path.exists(self.call_log):
            return []
        with open(self.call_log, encoding="utf-8") as fh:
            return [json.loads(ln) for ln in fh if ln.strip()]

    def read_run_records(self):
        rdir = runs_dir(os.environ)
        if not os.path.isdir(rdir):
            return []
        out = []
        for name in sorted(os.listdir(rdir)):
            if name.endswith(".json") and not name.startswith("."):
                with open(os.path.join(rdir, name), encoding="utf-8") as fh:
                    out.append(json.load(fh))
        return out

    def test_help_and_registry_have_zero_side_effects(self):
        self.assertIn("exec", HARNESS_ONLY_VERBS)
        self.assertIn("exec", HARNESS_ONLY_SUMMARIES)
        for argv in (["exec", "--help"], ["help", "exec"]):
            rc, out, err = self.run_cli(*argv)
            self.assertEqual(rc, 0, err)
            self.assertIn("--lane", out)
            self.assertIn("--host", out)
            self.assertIn("--budget-usd", out)
        self.assertFalse(os.path.exists(runs_dir(os.environ)))

    def test_dry_run_text_and_json_write_no_state(self):
        self.make_stub("claude")
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "sid-parent-1", "AGENTIK_SCRIPT": "nightly.sh"}):
            rc_t, out_t, err_t = self.run_cli(
                "exec", "--host", "claude", "--lane", "subscription",
                "--cwd", self.repo, "--model", "sonnet", "--dry-run", "--", "check repo",
            )
            self.assertEqual(rc_t, 0, err_t)
            self.assertIn("host: claude", out_t)
            self.assertIn("lane: subscription", out_t)
            self.assertIn("label: nightly.sh", out_t)
            self.assertIn("parent_sid: sid-parent-1", out_t)

            rc_j, out_j, err_j = self.run_cli(
                "exec", "--host", "auto", "--lane", "api",
                "--cwd", self.repo, "--profile", "explore", "--budget-usd", "2.5",
                "--dry-run", "--json", "scan files",
            )
            self.assertEqual(rc_j, 0, err_j)
            plan = json.loads(out_j)
            self.assertTrue(plan["dry_run"])
            self.assertTrue(plan["ok"])
            self.assertEqual(plan["lane"], "api")
            self.assertEqual(plan["profile"], "explore")
            self.assertEqual(plan["budget_usd"], 2.5)
            self.assertEqual(plan["parent_sid"], "sid-parent-1")
            self.assertEqual(os.path.realpath(plan["repo"]), os.path.realpath(self.repo))
        self.assertEqual(self.calls(), [])
        self.assertFalse(os.path.exists(runs_dir(os.environ)))

    def test_subscription_claude_and_agy_host_resolution_and_parent_sid(self):
        self.make_stub("claude")
        self.make_stub("agy")
        user_cfg = os.path.join(self.config, "agentik", "config.yaml")
        self.write(user_cfg, "defaults:\n  host: agy\n")

        with mock.patch("agentik_harness.exec_run.resolve_script", return_value=None):
            with mock.patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": "conv-agy-1"}):
                rc_agy, out_agy, err_agy = self.run_cli(
                    "exec", "--cwd", self.repo, "--model", "flash", "--", "-prompt-with-dash",
                )
                self.assertEqual(rc_agy, 0, err_agy)
                self.assertIn("hello from agy", out_agy)

            with mock.patch.dict(
                os.environ,
                {
                    "AGENTIK_HOST": "claude",
                    "AGENTIK_PARENT_SID": "explicit-parent",
                    "CLAUDE_CODE_SESSION_ID": "ignored-sid",
                },
            ):
                rc_cl, out_cl, err_cl = self.run_cli(
                    "exec", "--cwd", self.repo, "--model", "sonnet", "summarize diff",
                )
                self.assertEqual(rc_cl, 0, err_cl)
                self.assertIn("hello from claude", out_cl)

        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["bin"], "agy")
        self.assertEqual(calls[0]["argv"], ["-p", "-prompt-with-dash", "-m", "flash"])
        self.assertEqual(calls[0]["env"]["AGENTIK_PARENT_SID"], "conv-agy-1")
        self.assertEqual(calls[1]["bin"], "claude")
        self.assertEqual(calls[1]["argv"], ["-p", "summarize diff", "--model", "sonnet"])
        self.assertEqual(calls[1]["env"]["AGENTIK_PARENT_SID"], "explicit-parent")

        recs = self.read_run_records()
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["host"], "agy")
        self.assertEqual(recs[0]["lane"], "subscription")
        self.assertEqual(recs[0]["state"], "done")
        self.assertEqual(recs[1]["host"], "claude")
        self.assertEqual(recs[1]["parent_sid"], "explicit-parent")
        self.assertEqual(recs[1]["label"], "summarize diff")

    def test_subscription_auggie_runs_print_and_passes_exit_code(self):
        self.make_stub("auggie")
        with mock.patch("agentik_harness.exec_run.resolve_script", return_value=None):
            rc, out, err = self.run_cli(
                "exec", "--host", "auggie", "--cwd", self.repo, "--model", "sonnet",
                "--", "review the diff",
            )
            self.assertEqual(rc, 0, err)
            self.assertIn("hello from auggie", out)

            with mock.patch.dict(os.environ, {"AGENTIK_HOST": "auggie"}):
                rc_env, _, err_env = self.run_cli("exec", "--cwd", self.repo, "second")
                self.assertEqual(rc_env, 0, err_env)

            with mock.patch.dict(os.environ, {"FAKE_MODE": "fail"}):
                rc_fail, _, _ = self.run_cli(
                    "exec", "--host", "auggie", "--lane", "subscription", "--cwd", self.repo, "third",
                )
                self.assertEqual(rc_fail, 4)

        calls = self.calls()
        self.assertEqual([c["bin"] for c in calls], ["auggie", "auggie", "auggie"])
        self.assertEqual(calls[0]["argv"], ["--print", "review the diff", "--model", "sonnet"])
        self.assertEqual(calls[1]["argv"], ["--print", "second"])
        self.assertEqual(os.path.realpath(calls[0]["cwd"]), os.path.realpath(self.repo))

        recs = self.read_run_records()
        self.assertEqual(len(recs), 3)
        for rec in recs:
            self.assertEqual(rec["schema"], RUN_SCHEMA)
            self.assertEqual(rec["host"], "auggie")
            self.assertEqual(rec["lane"], "subscription")
        by_label = {r["label"]: r for r in recs}
        self.assertEqual(by_label["review the diff"]["state"], "done")
        self.assertEqual(by_label["review the diff"]["exit_code"], 0)
        self.assertEqual(by_label["review the diff"]["model"], "sonnet")
        self.assertEqual(by_label["third"]["state"], "failed")
        self.assertEqual(by_label["third"]["exit_code"], 4)

    def test_auggie_refused_off_subscription_and_missing_binary_exits_127(self):
        self.make_stub("auggie")
        for lane in ("api", "local"):
            rc, _, err = self.run_cli("exec", "--host", "auggie", "--lane", lane, "hi there")
            self.assertEqual(rc, 2, lane)
            fix = [ln for ln in err.splitlines() if "agentik harness exec" in ln]
            self.assertEqual(len(fix), 1, err)
            self.assertTrue(
                fix[0].endswith("  agentik harness exec --host auggie --lane subscription -- 'hi there'"),
                fix[0],
            )
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read_run_records(), [])

        os.remove(os.path.join(self.stubs, "auggie"))
        with mock.patch("agentik_harness.exec_run.resolve_script", return_value=None):
            rc_miss, _, err_miss = self.run_cli("exec", "--host", "auggie", "--cwd", self.repo, "hi")
        self.assertEqual(rc_miss, 127)
        self.assertIn("command not found", err_miss)
        recs = self.read_run_records()
        self.assertEqual(recs[-1]["host"], "auggie")
        self.assertEqual(recs[-1]["state"], "failed")
        self.assertEqual(recs[-1]["exit_code"], 127)

    def test_agy_refused_off_subscription_and_claude_auto_still_reach_api_lane(self):
        self.make_stub("agy")
        self.make_stub("agentik-agents")
        for lane in ("api", "local"):
            rc, _, err = self.run_cli("exec", "--host", "agy", "--lane", lane, "hi there")
            self.assertEqual(rc, 2, lane)
            self.assertIn("agy runs on the subscription lane only (cannot use --lane %s)" % lane, err)
            fix = [ln for ln in err.splitlines() if "agentik harness exec" in ln]
            self.assertEqual(len(fix), 1, err)
            self.assertTrue(
                fix[0].endswith("  agentik harness exec --host agy --lane subscription -- 'hi there'"),
                fix[0],
            )
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read_run_records(), [])

        with mock.patch.dict(os.environ, {"FAKE_MODE": "api_ok"}):
            for host in ("claude", "auto"):
                rc_ok, _, err_ok = self.run_cli(
                    "exec", "--host", host, "--lane", "api", "--cwd", self.repo, "--json", "--", "audit",
                )
                self.assertEqual(rc_ok, 0, err_ok)
                self.assertNotIn("subscription lane only", err_ok)
        self.assertEqual([c["bin"] for c in self.calls()], ["agentik-agents", "agentik-agents"])
        self.assertEqual([r["host"] for r in self.read_run_records()], ["api", "api"])

    def test_script_from_cmd_extracts_scripts_and_ignores_login_shells(self):
        self.assertEqual(_script_from_cmd("/bin/bash scripts/nightly.sh"), "nightly.sh")
        self.assertEqual(_script_from_cmd("make -C repo check"), "make check")
        self.assertIsNone(_script_from_cmd("-zsh"))

    def test_api_lane_delegation_cost_capture_and_refusal(self):
        self.make_stub("agentik-agents")
        with mock.patch.dict(
            os.environ,
            {"FAKE_MODE": "api_ok", "CLAUDE_CODE_SESSION_ID": "sid-api-1", "AGENTIK_SCRIPT": "review.sh"},
        ):
            rc, out, err = self.run_cli(
                "exec", "--lane", "api", "--cwd", self.repo,
                "--profile", "analyze", "--budget-usd", "3.5", "--json", "--", "audit module",
            )
        self.assertEqual(rc, 0, err)
        env_json = json.loads(out)
        self.assertTrue(env_json["ok"])
        self.assertEqual(env_json["cost_usd"], 0.25)
        self.assertEqual(env_json["model"], "claude-sonnet-4-6")

        calls = self.calls()
        self.assertEqual(len(calls), 1)
        argv = calls[0]["argv"]
        self.assertEqual(argv[0], "fanout")
        self.assertIn("--profile", argv)
        self.assertEqual(argv[argv.index("--profile") + 1], "analyze")
        self.assertIn("--budget-usd", argv)
        self.assertEqual(argv[argv.index("--budget-usd") + 1], "3.5")
        self.assertIn("--add-dir", argv)
        self.assertEqual(argv[argv.index("--add-dir") + 1], self.repo)
        self.assertIn("--yes", argv)
        self.assertIn("--json", argv)
        self.assertEqual(argv[-1], "audit module")
        self.assertEqual(calls[0]["env"]["AGENTIK_PARENT_SID"], "sid-api-1")

        # Failure / shard refusal propagation
        with mock.patch.dict(os.environ, {"FAKE_MODE": "api_refusal"}):
            rc_f, out_f, err_f = self.run_cli("exec", "--lane", "api", "--cwd", self.repo, "check")
        self.assertEqual(rc_f, 1)
        self.assertIn("provider.refused", out_f)
        self.assertIn("provider.refused", err_f)
        recs = self.read_run_records()
        self.assertEqual(recs[-1]["state"], "failed")
        self.assertEqual(recs[-1]["exit_code"], 1)
        self.assertEqual(recs[-1]["cost_usd"], 0.12)

    def test_local_lane_sets_router_env_and_never_exports_ollama_host(self):
        self.make_stub("claude")
        with mock.patch.dict(
            os.environ,
            {
                "AGENTROUTE_LISTEN": "127.0.0.1:9999",
                "ANTHROPIC_API_KEY": "sk-dummy",
                "ANTHROPIC_AUTH_TOKEN": "tok-dummy",
            },
        ):
            os.environ.pop("OLLAMA_HOST", None)
            rc, out, err = self.run_cli(
                "exec", "--lane", "local", "--cwd", self.repo, "--model", "local/default", "local task",
            )
        self.assertEqual(rc, 0, err)
        self.assertIn("hello from claude", out)
        call = self.calls()[0]
        self.assertEqual(call["bin"], "claude")
        self.assertEqual(call["argv"], ["-p", "local task", "--model", "local/default"])
        self.assertEqual(call["env"]["ANTHROPIC_BASE_URL"], "http://127.0.0.1:9999")
        self.assertIsNone(call["env"]["ANTHROPIC_API_KEY"])
        self.assertIsNone(call["env"]["ANTHROPIC_AUTH_TOKEN"])
        self.assertIsNone(call["env"]["OLLAMA_HOST"])
        self.assertEqual(call["env"]["CLAUDE_CODE_ATTRIBUTION_HEADER"], "0")
        self.assertNotIn("OLLAMA_HOST", os.environ)

        # When agentik-agents is on PATH, local lane delegates via `agentik-agents local`
        self.make_stub("agentik-agents")
        nongit_cwd = os.path.join(self.tmp, "plain-dir")
        os.makedirs(nongit_cwd, exist_ok=True)
        rc2, out2, err2 = self.run_cli("exec", "--lane", "local", "--cwd", nongit_cwd, "hello local")
        self.assertEqual(rc2, 0, err2)
        self.assertIn("hello from agentik-agents", out2)
        self.assertEqual(self.calls()[1]["argv"], ["local", "-p", "hello local"])
        self.assertIsNone(self.read_run_records()[-1]["repo"])

    def test_atomic_run_record_lifecycle_and_permissions(self):
        self.make_stub("claude")
        snap_path = os.path.join(self.tmp, "snapshot.json")
        with mock.patch.dict(
            os.environ,
            {"FAKE_MODE": "inspect_running", "FAKE_SNAPSHOT": snap_path, "AGENTIK_SCRIPT": "deploy.sh"},
        ):
            rc, out, err = self.run_cli(
                "exec", "--host", "claude", "--label", "custom-lbl", "--cwd", self.repo, "run check",
            )
        self.assertEqual(rc, 0, err)
        self.assertIn("ran ok", out)
        with open(snap_path, encoding="utf-8") as fh:
            snap = json.load(fh)
        running_rec = snap["rec"]
        self.assertEqual(running_rec["schema"], RUN_SCHEMA)
        self.assertEqual(running_rec["pid"], snap["pid"])
        self.assertEqual(running_rec["ppid"], os.getpid())
        self.assertEqual(running_rec["script"], "deploy.sh")
        self.assertEqual(running_rec["label"], "custom-lbl")
        self.assertEqual(os.path.realpath(running_rec["repo"]), os.path.realpath(self.repo))
        self.assertEqual(running_rec["state"], "running")
        self.assertIsNone(running_rec["ended_at"])
        self.assertIsNone(running_rec["exit_code"])
        self.assertEqual(stat.S_IMODE(snap["dir_mode"]), 0o700)
        self.assertEqual(stat.S_IMODE(snap["file_mode"]), 0o600)

        done_rec = self.read_run_records()[0]
        self.assertEqual(done_rec["state"], "done")
        self.assertEqual(done_rec["exit_code"], 0)
        self.assertIsNotNone(done_rec["ended_at"])
        self.assertTrue(os.path.isfile(done_rec["log_path"]))
        self.assertEqual(stat.S_IMODE(os.stat(done_rec["log_path"]).st_mode), 0o600)

        with mock.patch.dict(os.environ, {"FAKE_MODE": "fail"}):
            rc_fail, _, _ = self.run_cli("exec", "--host", "claude", "--cwd", self.repo, "fail check")
        self.assertEqual(rc_fail, 4)
        fail_rec = self.read_run_records()[-1]
        self.assertEqual(fail_rec["state"], "failed")
        self.assertEqual(fail_rec["exit_code"], 4)
        self.assertIsNotNone(fail_rec["ended_at"])

    def test_signal_forwarding_finalizes_run_record(self):
        self.make_stub("claude")
        ready_file = os.path.join(self.tmp, "ready.pid")
        sig_log = os.path.join(self.tmp, "sig.log")
        sub_env = dict(os.environ)
        sub_env.update({
            "PYTHONPATH": str(REPO_ROOT / "plugin" / "lib"),
            "FAKE_MODE": "wait_sigterm",
            "FAKE_READY": ready_file,
            "FAKE_SIG_LOG": sig_log,
        })
        proc = subprocess.Popen(
            [
                sys.executable, "-m", "agentik_harness.cli_entry",
                "exec", "--host", "claude", "--cwd", self.repo, "--", "long task",
            ],
            env=sub_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        deadline = time.time() + scaled(scaled(5.0))
        while not os.path.exists(ready_file) and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(ready_file), "child did not start in time")
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=scaled(scaled(5.0)))
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
        self.assertEqual(proc.returncode, 128 + signal.SIGTERM)
        with open(sig_log, encoding="utf-8") as fh:
            self.assertEqual(fh.read().strip(), str(int(signal.SIGTERM)))
        recs = self.read_run_records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["state"], "failed")
        self.assertEqual(recs[0]["exit_code"], 128 + signal.SIGTERM)
        self.assertIsNotNone(recs[0]["ended_at"])

    def test_refusals_exit_2_and_missing_binary_exits_127(self):
        for bad_argv in (
            ["exec"],
            ["exec", "--"],
            ["exec", "--", "   "],
            ["exec", "--bogus-flag", "hi"],
            ["exec", "--lane", "nope", "hi"],
            ["exec", "--cwd", os.path.join(self.tmp, "missing-dir"), "hi"],
            ["exec", "--lane", "api", "--budget-usd", "0", "hi"],
            ["exec", "--lane", "api", "--budget-usd", "-1", "hi"],
        ):
            rc, _, _ = self.run_cli(*bad_argv)
            self.assertEqual(rc, 2, bad_argv)

        with mock.patch.dict(os.environ, {"AGENTIK_LANE": "badlane"}):
            rc, _, err = self.run_cli("exec", "hi")
            self.assertEqual(rc, 2)
            self.assertIn("AGENTIK_LANE", err)


        # Missing binary exits 127 and records failed run
        rc_miss, _, err_miss = self.run_cli("exec", "--host", "claude", "--cwd", self.repo, "hi")
        self.assertEqual(rc_miss, 127)
        self.assertIn("command not found", err_miss)
        recs = self.read_run_records()
        self.assertEqual(recs[-1]["state"], "failed")
        self.assertEqual(recs[-1]["exit_code"], 127)
