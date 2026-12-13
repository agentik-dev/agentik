"""Tests for agentik-observer 0.7.0: API-lane, script runs, Claude subagents, gate sight, and quotas."""
import contextlib
import io
import json
import os
import re
import unittest
from unittest import mock

from observer import cli, guard, report, sources, verdict, watch
from tests import kit
from tests.test_agy import AgyFixtureMixin, _iso_offset

NOW = kit.NOW
NOW_ISO = kit.NOW_ISO
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
SGR_RE = re.compile(r"\x1b\[[0-9;]*m")  # color and bold only


class Terminal(io.StringIO):
    def isatty(self):
        return True


def strip_ansi(text):
    return ANSI_RE.sub("", text)


class TestClaudeDaemonExclusion(unittest.TestCase):
    def test_excludes_non_session_helper_daemons_and_keeps_real_sessions(self):
        ps_text = "\n".join([
            "  PID  PPID     ELAPSED COMMAND",
            " 1001     1    05:00:00 /opt/tools/bin/claude --chrome-native-host",
            " 1002     1    01:00:00 claude mcp serve",
            " 1003     1    00:05:00 claude plugin list",
            " 1004     1    00:02:00 claude auth status",
            " 1005     1    00:01:00 claude update",
            " 1006     1    00:01:00 claude doctor",
            " 1007     1    00:00:05 claude --version",
            " 1008     1    00:00:05 claude -v",
            " 1009     1    00:00:05 claude --help",
            " 1010     1    00:00:05 claude -h",
            " 2001   500    00:10:00 claude",
            " 2002   500    00:08:00 claude -p check doctor mcp",
            " 2003   500    00:06:00 claude --bare -p audit auth",
            " 2004   500    00:04:00 claude --resume 11111111-1111-4111-8111-111111111111",
            " 2005   500    00:02:00 claude --session-id 22222222-2222-4222-8222-222222222222",
        ])
        rows = {r["pid"]: r for r in sources.processes(ps_text)}
        for pid in range(1001, 1011):
            self.assertFalse(rows[pid]["claude"], pid)
        for pid in range(2001, 2006):
            self.assertTrue(rows[pid]["claude"], pid)
        self.assertTrue(rows[2003]["bare"])
        self.assertEqual(rows[2004]["sid"], "11111111-1111-4111-8111-111111111111")
        self.assertEqual(rows[2005]["sid"], "22222222-2222-4222-8222-222222222222")


class TestNestedClaudeAndCrossHostApiChildren(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.alpha = os.path.join(self.repos, "alpha")
        self.cid_agy = "a1000000-0000-4000-8000-000000000001"
        self.write_meter(self.cid_agy, workspace=self.alpha, agent_state="idle", updated_at_epoch=NOW - 120)

    def test_nests_claude_helpers_local_and_api_shards_under_claude_and_agy(self):
        idle_sid = kit.sid("idle")
        # Make `idle` turn-ended quiet (> 30m ago, no wakeup) AND have an active API shard
        noloop_sid = kit.sid("waiting-you-noloop")

        # Write live API shard under `<agents_root>/api/live/<agy_cid>/f-agy.json`
        live_agy_dir = os.path.join(self.agents_root, "api", "live", self.cid_agy)
        os.makedirs(live_agy_dir, exist_ok=True)
        with open(os.path.join(live_agy_dir, "f-agy.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.api.live/1",
                "fanout": "f-agy",
                "pid": 9001,
                "session": self.cid_agy,
                "budget_usd": 1.0,
                "spent_usd": 0.15,
                "queued": 0,
                "running": [{"run": "f-agy-01", "type": "review"}],
                "beat": _iso_offset(-20),
                "ended": None,
                "cwd": self.alpha,
            }, fh)
        run_dir = os.path.join(self.agents_root, "api", "runs", "f-agy-01")
        os.makedirs(run_dir, exist_ok=True)
        with open(os.path.join(run_dir, "run.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.api.run/1",
                "id": "f-agy-01",
                "pid": 9002,
                "type": "review",
                "model": "claude-sonnet-4-6",
                "label": "check auth",
                "session": self.cid_agy,
                "fanout": "f-agy",
                "started": _iso_offset(-40),
                "state": "running",
                "cost_usd": 0.15,
                "cwd": self.alpha,
            }, fh)

        # Fake `agentik-agents status --json` with Claude subagent, local helper, and API shard under Claude
        payload = {
            "generated": NOW_ISO,
            "since_min": 30,
            "agents": [
                {
                    "id": "sub-builder-1", "session_id": idle_sid, "agent_id": "sub-builder-1",
                    "parent": idle_sid, "lane": "helper", "agent_type": "builder",
                    "model": "claude-sonnet-5-5", "started": _iso_offset(-180),
                    "cost_usd": 0.25, "last_tool": "Bash", "last_tool_at": _iso_offset(-20),
                    "state": "busy", "what": "implement parser",
                },
                {
                    "id": "sub-local-1", "session_id": idle_sid, "agent_id": "sub-local-1",
                    "parent": idle_sid, "lane": "local",
                    "model": "qwen-local", "started": _iso_offset(-120),
                    "cost_usd": 0.0, "last_tool": "Read", "last_tool_at": _iso_offset(-10),
                    "state": "busy", "what": "scan logs",
                },
                {
                    "id": "f-claude-01", "session_id": noloop_sid, "agent_id": None,
                    "parent": noloop_sid, "lane": "api",
                    "model": "claude-haiku-4-5", "started": _iso_offset(-90),
                    "cost_usd": 0.08, "last_tool": None, "last_tool_at": None,
                    "state": "running", "what": "api explore: map routes",
                },
            ],
        }
        with open(os.path.join(self.bin, "agentik-agents"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\ncat <<'EOF'\n%s\nEOF\n" % json.dumps(payload))
        os.chmod(os.path.join(self.bin, "agentik-agents"), 0o755)

        with open(self.ps_path, "a", encoding="utf-8") as fh:
            fh.write(" 9001     1       01:00 agentik-agents fanout\n")
            fh.write(" 9002  9001       00:40 claude --bare -p review\n")

        code, out_json, err = self.cli("status", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        facts = json.loads(out_json)
        by_sid = {s["sid"]: s for s in facts["sessions"]}

        # Both idle/waiting-you Claude parents are promoted to `waiting on a helper`!
        self.assertEqual(by_sid[idle_sid]["name"], "waiting on a helper")
        self.assertEqual(by_sid[idle_sid]["why"], "2 working children")
        self.assertEqual({c["sid"] for c in by_sid[idle_sid]["children"]}, {"sub-builder-1", "sub-local-1"})

        self.assertEqual(by_sid[noloop_sid]["name"], "waiting on a helper")
        self.assertEqual(by_sid[noloop_sid]["why"], "1 working child")
        self.assertEqual([c["sid"] for c in by_sid[noloop_sid]["children"]], ["f-claude-01"])
        self.assertEqual(by_sid[noloop_sid]["children"][0]["host"], "api")

        # Antigravity parent nests the live shard from `<agents_root>/api/live/<cid>/f-agy.json`
        self.assertEqual(by_sid[self.cid_agy]["name"], "waiting on a helper")
        self.assertEqual([c["sid"] for c in by_sid[self.cid_agy]["children"]], ["f-agy-01"])

        # Text `status` table renders `├─` / `└─` tree (or ASCII `|-` / `` `- `` under TERM=dumb)
        code, out_txt, err = self.cli("status", *self.hooks())
        self.assertEqual(code, 0, err)
        uok = report.unicode_ok()
        self.assertIn(report.tree_conn(False, unicode_ok=uok), out_txt)
        self.assertIn(report.tree_conn(True, unicode_ok=uok), out_txt)
        self.assertIn("review: check auth (f-agy-01)", out_txt)


class TestParentlessApiScriptsAndUnboundClaudes(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.code_root = os.path.join(self.base, "code")
        self.tree_alpha_hq = os.path.join(self.code_root, "alpha", "alpha-hq")
        self.tree_api = os.path.join(self.code_root, "alpha", "api-service")
        for rdir in (self.tree_alpha_hq, self.tree_api):
            os.makedirs(os.path.join(rdir, ".git"), exist_ok=True)
        with open(os.path.join(self.code_root, "alpha", "CLAUDE.md"), "w", encoding="utf-8") as fh:
            fh.write("# alpha tree\n")

    def test_parentless_api_fanouts_and_harness_runs_in_project_groups(self):
        # 1. Parentless failed API fanout in `alpha/api-service`
        f_fail = os.path.join(self.agents_root, "api", "fanouts", "fan-fail-1")
        os.makedirs(f_fail, exist_ok=True)
        with open(os.path.join(f_fail, "start.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.fanout.start/1", "id": "fan-fail-1", "pid": 8100,
                "session": "none", "tag": "audit-routes", "budget_usd": 1.0,
                "at": _iso_offset(-600), "cwd": self.tree_api,
            }, fh)
        with open(os.path.join(f_fail, "fanout.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "id": "fan-fail-1", "ok": 0, "failed": 1, "rc": 1, "session": "none",
                "spent_usd": 0.42, "budget_usd": 1.0, "tag": "audit-routes",
                "started": _iso_offset(-600), "ended": _iso_offset(-300),
                "cwd": self.tree_api,
                "shards": [{
                    "label": "scan-api", "type": "explore", "state": "failed",
                    "cost_usd": 0.42, "reason": "provider:credit_balance", "model": "claude-haiku-4-5",
                }],
            }, fh)

        # 2. Parentless live API shard in `live/none/`
        live_none = os.path.join(self.agents_root, "api", "live", "none")
        os.makedirs(live_none, exist_ok=True)
        with open(os.path.join(live_none, "fan-live-2.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.api.live/1", "fanout": "fan-live-2", "pid": 8101,
                "session": "none", "budget_usd": 2.0, "spent_usd": 0.18, "queued": 0,
                "running": [{"run": "fan-live-2-01", "type": "review"}],
                "beat": _iso_offset(-15), "ended": None, "cwd": self.tree_api,
            }, fh)
        r_live = os.path.join(self.agents_root, "api", "runs", "fan-live-2-01")
        os.makedirs(r_live, exist_ok=True)
        with open(os.path.join(r_live, "run.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.api.run/1", "id": "fan-live-2-01", "pid": 8102,
                "type": "review", "model": "claude-sonnet-4-6", "label": "diff-check",
                "session": "none", "fanout": "fan-live-2", "started": _iso_offset(-30),
                "state": "running", "cost_usd": 0.18, "dirs": [self.tree_api],
            }, fh)

        # 3. Harness exec runs: one parentless local script, one attached to `busy` Claude session
        hruns = os.path.join(self.harness_root, "runs")
        os.makedirs(hruns, exist_ok=True)
        with open(os.path.join(hruns, "exec-local-1.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.harness.run/1", "run_id": "exec-local-1",
                "pid": 8103, "ppid": 1, "script": "nightly.sh", "label": "nightly-lint",
                "cwd": self.tree_api, "repo": self.tree_api, "host": "claude",
                "lane": "local", "model": "qwen-local", "parent_sid": None,
                "started_at": _iso_offset(-45), "ended_at": None, "exit_code": None, "cost_usd": 0.0,
            }, fh)
        busy_sid = kit.sid("busy")
        with open(os.path.join(hruns, "exec-child-1.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.harness.run/1", "run_id": "exec-child-1",
                "pid": 8104, "ppid": 5121, "script": "subtask.sh", "label": "gen-docs",
                "cwd": self.tree_alpha_hq, "repo": self.tree_alpha_hq, "host": "claude",
                "lane": "api", "model": "claude-haiku-4-5", "parent_sid": busy_sid,
                "started_at": _iso_offset(-25), "ended_at": None, "exit_code": None, "cost_usd": 0.04,
            }, fh)

        ps_file = os.path.join(self.tmp, "runs.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            with open(self.ps_path, encoding="utf-8") as base_ps:
                fh.write(base_ps.read())
            fh.write(" 8101     1       00:20 agentik-agents fanout\n")
            fh.write(" 8102  8101       00:20 claude --bare -p diff\n")
            fh.write(" 8103     1       00:45 claude -p lint\n")
            fh.write(" 8104  5121       00:25 claude --bare -p docs\n")

        hooks = ["--ps", ps_file, "--now", NOW_ISO, "--agents-root", self.agents_root]
        code, out_json, err = self.cli("status", "--json", *hooks)
        self.assertEqual(code, 0, err)
        facts = json.loads(out_json)
        by_sid = {s["sid"]: s for s in facts["sessions"]}

        # Claimed PIDs (8102, 8103, 8104) must NOT duplicate or inflate anonymous_claudes!
        self.assertEqual(facts["anonymous_claudes"], 1)  # only pid 5450 from base ps.txt
        self.assertNotIn("pid-8102", by_sid)
        self.assertNotIn("pid-8103", by_sid)
        self.assertNotIn("pid-8104", by_sid)

        # Parentless failed API run shows reason + cost in `[alpha]` project group
        fail_row = by_sid["fan-fail-1"]
        self.assertEqual(fail_row["host"], "api")
        self.assertEqual(fail_row["project"], "alpha")
        self.assertEqual(fail_row["repo"], "api-service")
        self.assertEqual(fail_row["name"], "stuck")
        self.assertIn("provider:credit_balance", fail_row["why"])
        self.assertEqual(fail_row["cost_usd"], 0.42)

        # Parentless live API run
        live_row = by_sid["fan-live-2"]
        self.assertEqual(live_row["host"], "api")
        self.assertEqual(live_row["project"], "alpha")
        self.assertEqual(live_row["name"], "busy")
        self.assertEqual(live_row["cost_usd"], 0.18)

        # Parentless local script run
        local_row = by_sid["exec-local-1"]
        self.assertEqual(local_row["host"], "local")
        self.assertEqual(local_row["project"], "alpha")
        self.assertEqual(local_row["name"], "busy")
        self.assertEqual(local_row["script"], "nightly.sh")

        # Attached exec run nests under `busy`
        self.assertIn("exec-child-1", [c["sid"] for c in by_sid[busy_sid]["children"]])

        code, out_txt, err = self.cli("status", *hooks)
        self.assertEqual(code, 0, err)
        self.assertIn("[alpha]", out_txt)
        self.assertIn("$0.42", out_txt)
        self.assertIn("provider:credit_balance", out_txt)

    def test_unbound_claude_ancestry_script_parent_and_lsof_cwd(self):
        ps_text = "\n".join([
            "  PID  PPID     ELAPSED COMMAND",
            " 5120   903    01:00:00 /opt/tools/agentik-session/.venv/bin/python -P -m claude_session run --chain alpha-orchestrator -- --model fable",
            " 5121  5120    00:50:00 /opt/tools/bin/claude --session-id %s --model fable" % kit.sid("busy"),
            " 7001   903    00:10:00 bash scripts/nightly-audit.sh",
            " 7002  7001    00:08:00 claude --bare -p audit",
            " 7003  5121    00:05:00 claude -p child-task",
            " 7004   903    00:04:00 claude -p ad-hoc",
            " 7005   903    00:03:00 claude",
        ])

        def fake_run(argv, timeout=guard.TIMEOUT):
            if argv[0] == "lsof":
                # 7004 is in `alpha/api-service`; 7005 is in `/tmp/outside` (ignored!)
                return guard.Result(0, "p7004\nfcwd\nn%s\np7005\nfcwd\nn/tmp/outside\n" % self.tree_api, "")
            return guard.Result(127, "", "absent")

        with mock.patch.object(guard, "run", side_effect=fake_run):
            sessions, meta = sources.gather(
                self.session_root, self.relay_root, ps_text, NOW,
                harness_root=self.harness_root, agy_data_dir=self.agy_data,
                agents_root=self.agents_root, allow_lsof=True,
            )
        by_sid = {s["sid"]: s for s in sessions}
        # 7002 (script), 7003 (parent 5121), 7004 (lsof cwd) bound; 7005 (/tmp/outside ignored) stays anonymous!
        self.assertEqual(meta["anonymous"], 1)
        self.assertEqual(by_sid["pid-7002"]["host"], "api")
        self.assertEqual(by_sid["pid-7002"]["script"], "nightly-audit.sh")
        self.assertTrue(by_sid["pid-7002"]["is_script"])
        self.assertEqual(by_sid["pid-7003"]["host"], "claude")
        self.assertEqual(by_sid["pid-7003"]["parent_cid"], kit.sid("busy"))
        self.assertTrue(by_sid["pid-7003"]["is_helper"])
        self.assertEqual(by_sid["pid-7004"]["project"], "alpha")
        self.assertEqual(by_sid["pid-7004"]["repo_name"], "api-service")
        self.assertNotIn("pid-7005", by_sid)


class TestPassiveGateSight(kit.FixtureCase):
    def test_gate_queue_and_check_json_attach_passively_and_render(self):
        alpha = os.path.join(self.repos, "alpha")
        beacon = os.path.join(self.repos, "beacon")
        alpha_wt = os.path.join(alpha, ".claude", "worktrees", "feature-x")
        gdir = os.path.join(self.session_root, "gate")
        qdir = os.path.join(gdir, "queue")
        os.makedirs(qdir, exist_ok=True)
        with open(os.path.join(gdir, "runner.json"), "w", encoding="utf-8") as fh:
            json.dump({"pid": 1, "since": NOW - 120, "running": [{"id": "20261016-115800-1", "pgid": 8801}]}, fh)
        with open(os.path.join(qdir, "20261016-115800-1.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "id": "20261016-115800-1", "repo": alpha_wt, "top": alpha_wt,
                "command": ["/usr/bin/python3", "agentik-session", "gate", "run", "--check", "--in-job", alpha_wt],
                "label": "check", "caller": kit.sid("busy"), "queued": NOW - 130, "chain": "alpha-orchestrator",
            }, fh)
        cdir = os.path.join(gdir, "20261016-115800-1")
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "check.json"), "w", encoding="utf-8") as fh:
            json.dump({"id": "20261016-115800-1", "started": NOW - 110, "worktree": alpha_wt, "exit": None}, fh)
        with open(os.path.join(qdir, "20261016-115900-2.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "id": "20261016-115900-2", "repo": beacon,
                "command": ["make", "check"], "label": "beacon check",
                "caller": kit.sid("idle"), "queued": NOW - 60, "chain": None,
            }, fh)

        # Must NEVER spawn subprocesses in `sources.gather`
        with mock.patch.object(guard, "run", side_effect=AssertionError("subprocess spawned")):
            sessions, meta = sources.gather(
                self.session_root, self.relay_root, self.ps_text, NOW, agents_root=self.agents_root,
            )
        self.assertEqual(len(meta["gate_jobs"]), 2)
        by_sid = {s["sid"]: s for s in sessions}
        self.assertEqual(by_sid[kit.sid("busy")]["gate_jobs"][0]["state"], "running")
        self.assertEqual(by_sid[kit.sid("busy")]["gate_jobs"][0]["kind"], "make check")
        self.assertEqual(by_sid[kit.sid("idle")]["gate_jobs"][0]["state"], "queued")

        code, out_json, err = self.cli("status", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        facts = json.loads(out_json)
        self.assertEqual(len(facts["gate_jobs"]), 2)
        smap = {s["sid"]: s for s in facts["sessions"]}
        self.assertEqual(smap[kit.sid("busy")]["gate_jobs"][0]["state"], "running")

        code, out_status, err = self.cli("status", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertIn("gate: make check running", out_status)
        self.assertIn("gate: 1 queued", out_status)

        code, out_rep, err = self.cli("report", "--peek", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertIn("gate: make check running", out_rep)

        with mock.patch.object(watch, "sleep"):
            code, out_watch, err = self.cli("watch", "--ticks", "1", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertIn("gate: 1 queued", out_watch)
        verdicts_map = {s["sid"]: verdict.decide(s, NOW) for s in sessions}
        live_sessions = [s for s in sessions if verdicts_map[s["sid"]].name != "gone"]
        screen_lines = watch.screen(
            live_sessions, verdicts_map, cli._moves(live_sessions, verdicts_map, NOW),
            [], None, NOW, {"reads": 1, "every": 60, "tools": [], "all_sessions": sessions}, 120, False,
        )
        self.assertIn("gate: make check running", "\n".join(screen_lines))


class TestApiAndLocalLaneQuotas(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage(rem_5h=0.75, rem_7d=0.80)

    def test_api_lane_and_local_lane_quotas_render_in_report_and_watch(self):
        api_dir = os.path.join(self.agents_root, "api")
        route_dir = os.path.join(self.agents_root, "route")
        os.makedirs(api_dir, exist_ok=True)
        os.makedirs(route_dir, exist_ok=True)

        with open(os.path.join(api_dir, "spend.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.api.spend/1",
                "day": "2026-10-16",
                "day_usd": 1.20,
                "max_day_usd": 25.00,
                "month": "2026-10",
                "month_usd": 14.00,
                "max_month_usd": 200.00,
                "at": NOW_ISO,
            }, fh)

        with open(os.path.join(route_dir, "requests.jsonl"), "w", encoding="utf-8") as fh:
            # 2 recent requests (within 30m) + 1 stale request (> 30m)
            fh.write(json.dumps({"ts": NOW - 300, "route": "local", "status": 200}) + "\n")
            fh.write(json.dumps({"ts": NOW - 600, "route": "local", "status": 200}) + "\n")
            fh.write(json.dumps({"ts": NOW - 3600, "route": "local", "status": 200}) + "\n")

        payload = {
            "generated": NOW_ISO, "since_min": 30,
            "agents": [
                {"id": "loc-1", "session_id": kit.sid("busy"), "agent_id": "loc-1",
                 "parent": kit.sid("busy"), "lane": "local", "state": "busy", "what": "scan"},
            ],
            "api_lane": {
                "running": 0, "by_type": {}, "fanouts": 0,
                "spent_today_usd": 1.20, "day_ceiling_usd": 25.00,
                "spent_month_usd": 14.00, "month_ceiling_usd": 200.00,
                "last_refusal": {"reason": "provider:rate_limit", "at": NOW_ISO, "run": "r-1"},
            },
        }
        with open(os.path.join(self.bin, "agentik-agents"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\ncat <<'EOF'\n%s\nEOF\n" % json.dumps(payload))
        os.chmod(os.path.join(self.bin, "agentik-agents"), 0o755)

        hooks = self.hooks() + ["--agents-root", self.agents_root]
        code, out_rep, err = self.cli("report", "--peek", *hooks)
        self.assertEqual(code, 0, err)
        self.assertIn("USAGE / QUOTA", out_rep)
        self.assertIn("api-lane [steady] day: $1.20/$25.00 (5%)  mo: $14.00/$200.00  running: 0  last refusal: provider:rate_limit", out_rep)
        self.assertIn("local-lane [steady] active: 1  30m: 2 reqs", out_rep)

        # Band thresholds from max(day_pct, month_pct)
        q_paced = sources.quotas(self.harness_root, [], NOW, agents_root=self.agents_root,
                                 agents_data={"api_lane": {"spent_today_usd": 17.0, "day_ceiling_usd": 25.0,
                                                           "spent_month_usd": 17.0, "month_ceiling_usd": 200.0}})
        self.assertEqual(next(q for q in q_paced if q["id"] == "api_lane")["band"], "paced")
        q_conserve = sources.quotas(self.harness_root, [], NOW, agents_root=self.agents_root,
                                    agents_data={"api_lane": {"spent_today_usd": 2.0, "day_ceiling_usd": 25.0,
                                                              "spent_month_usd": 170.0, "month_ceiling_usd": 200.0}})
        self.assertEqual(next(q for q in q_conserve if q["id"] == "api_lane")["band"], "conserve")
        q_reserve = sources.quotas(self.harness_root, [], NOW, agents_root=self.agents_root,
                                   agents_data={"api_lane": {"spent_today_usd": 23.5, "day_ceiling_usd": 25.0,
                                                             "spent_month_usd": 23.5, "month_ceiling_usd": 200.0}})
        self.assertEqual(next(q for q in q_reserve if q["id"] == "api_lane")["band"], "reserve")

        # `watch` renders USAGE / QUOTA with `Visible(Screen) == NO_COLOR` byte-for-byte; a TTY under
        # NO_COLOR still redraws (cursor, sync, clear), so both sides are compared stripped
        tty = Terminal()
        with mock.patch.object(watch, "sleep"), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NO_COLOR", None)
            with contextlib.redirect_stdout(tty):
                self.assertEqual(cli.main(["watch", "--ticks", "1"] + hooks), 0)
        nc = Terminal()
        with mock.patch.object(watch, "sleep"), mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
            with contextlib.redirect_stdout(nc):
                self.assertEqual(cli.main(["watch", "--ticks", "1"] + hooks), 0)
        self.assertEqual(strip_ansi(tty.getvalue()), strip_ansi(nc.getvalue()))
        self.assertIsNone(SGR_RE.search(nc.getvalue()))  # no color and no bold under NO_COLOR
        self.assertIn("api-lane", nc.getvalue())
        self.assertIn("local-lane", nc.getvalue())


if __name__ == "__main__":
    unittest.main()
