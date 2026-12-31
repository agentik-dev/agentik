"""Headless Antigravity conversations, `/swarm` hierarchy, PID correlation, project grouping, and multi-bucket quotas."""
import contextlib
import io
import json
import os
import re
import threading
import unittest
from unittest import mock

from observer import cli, guard, report, roots, sources, verdict, watch
from tests import kit
from tests._timing import scaled
from tests.test_agy import AgyFixtureMixin, _iso_offset

NOW = kit.NOW
NOW_ISO = kit.NOW_ISO
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
SGR_RE = re.compile(r"\x1b\[[0-9;]*m")  # color and bold only

CID_COORD = "c1000000-0000-4000-8000-000000000001"
CID_W_ACTIVE = "c2000000-0000-4000-8000-000000000002"
CID_W_WAIT = "c3000000-0000-4000-8000-000000000003"
CID_W_KILLED = "c4000000-0000-4000-8000-000000000004"
CID_SUB_RUN = "c5000000-0000-4000-8000-000000000005"
CID_SUB_DONE = "c6000000-0000-4000-8000-000000000006"
CID_HOP_1 = "d1000000-0000-4000-8000-000000000001"
CID_HOP_2 = "d2000000-0000-4000-8000-000000000002"
CID_HOP_3 = "d3000000-0000-4000-8000-000000000003"
CID_GOAL = "e1000000-0000-4000-8000-000000000001"
CID_ORBIT_HQ = "f1000000-0000-4000-8000-000000000001"
CID_ORBIT_W1 = "f2000000-0000-4000-8000-000000000002"
CID_ORBIT_API = "f3000000-0000-4000-8000-000000000003"
CID_ATLAS_HQ = "f4000000-0000-4000-8000-000000000004"
CID_ATLAS_WEB = "f5000000-0000-4000-8000-000000000005"


class Terminal(io.StringIO):
    def isatty(self):
        return True


def strip_ansi(text):
    return ANSI_RE.sub("", text)


class TestWorkspaceResolutionAndDotdirFilter(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def gather_agy(self, ps_lines=()):
        ps_text = "  PID  PPID     ELAPSED COMMAND\n" + "\n".join(ps_lines)
        sessions, meta = sources.gather(
            os.path.join(self.tmp, "no-session"),
            os.path.join(self.tmp, "no-relay"),
            ps_text,
            NOW,
            harness_root=self.harness_root,
            agy_data_dir=self.agy_data,
        )
        return {s["sid"]: s for s in sessions if s.get("host") == "agy"}, meta

    def test_dotdirs_and_temp_paths_never_misclassify_workspace_as_agentik_agy(self):
        fake_home = os.path.join(self.tmp, "fakehome")
        plugin_dir = os.path.join(fake_home, ".gemini", "config", "plugins", "agentik-agy")
        claude_dir = os.path.join(fake_home, ".claude", "projects", "foo")
        local_dir = os.path.join(fake_home, ".local", "state", "agentik-harness")
        config_dir = os.path.join(fake_home, ".config", "agentik")
        for d in (plugin_dir, claude_dir, local_dir, config_dir):
            os.makedirs(os.path.join(d, ".git"), exist_ok=True)

        for bad in (plugin_dir, claude_dir, local_dir, config_dir,
                    "/tmp", "/tmp/scratch-run", "/private/var/folders/ab/cd/T/scratch"):
            self.assertTrue(sources.is_ignored_workspace(bad), bad)

        # Worktree inside a real repo `<repo>/.claude/worktrees/<branch>` resolves to `<repo>`
        wt = os.path.join(self.alpha, ".claude", "worktrees", "feature-slice")
        os.makedirs(wt, exist_ok=True)
        with open(os.path.join(wt, ".git"), "w", encoding="utf-8") as fh:
            fh.write("gitdir: %s/.git/worktrees/feature-slice\n" % self.alpha)
        self.write_meter(CID_GOAL, workspace=wt, cwd=wt, repo=None)
        sessions, _ = self.gather_agy()
        self.assertEqual(os.path.realpath(sessions[CID_GOAL]["repo"]), os.path.realpath(self.alpha))
        self.assertEqual(sessions[CID_GOAL]["repo_name"], "alpha")

    def test_workspace_priority_a_meter_handover_b_predecessor_c_parent_d_transcript(self):
        plugin_dir = os.path.join(self.tmp, "h", ".gemini", "config", "plugins", "agentik-agy")
        os.makedirs(plugin_dir, exist_ok=True)

        # (a) Meter workspace is bogus `~/.gemini/...`, but charter `handover_path` sits inside `alpha`
        charter = os.path.join(self.alpha, "history", "sittings", "2026-10-16-1-orient.md")
        self.write_meter(CID_HOP_1, workspace=plugin_dir, cwd=plugin_dir, repo="agentik-agy",
                         handover_path=charter, successor_cid=CID_HOP_2, handed_over_at=NOW - 1200)

        # (b) Hop 2 and Hop 3 have `~/.gemini/...` workspace + ephemeral handover in `~/.local/state`,
        #     so they inherit `alpha` from `CID_HOP_1` via reverse `successor_cid` / `predecessor_cid`!
        ephemeral = os.path.join(self.harness_root, "sessions", CID_HOP_2, "handover.md")
        self.write_meter(CID_HOP_2, workspace=plugin_dir, cwd=plugin_dir, repo="agentik-agy",
                         handover_path=ephemeral, successor_cid=CID_HOP_3,
                         session_mode="unattended", updated_at_epoch=NOW - 600)
        self.write_meter(CID_HOP_3, workspace="/tmp/scratch", cwd="/tmp/scratch", repo="agentik-agy",
                         predecessor_cid=CID_HOP_2, session_mode="unattended", updated_at_epoch=NOW - 60)

        # (c) Swarm worker has `~/.gemini/...` in meter, inherits `beacon` from Coordinator `CID_COORD`
        self.write_meter(CID_COORD, workspace=self.beacon, agent_state="idle", updated_at_epoch=NOW - 60)
        self.write_meter(CID_W_ACTIVE, workspace=plugin_dir, cwd=plugin_dir, repo="agentik-agy",
                         parent_cid=CID_COORD, worker_name="builder", agent_state="working",
                         updated_at_epoch=NOW - 30)

        # (d) Headless brain-only conversation (no meter.json) resolves `beacon` from transcript hints
        #     while ignoring `~/.gemini/...` skill reads in the same transcript!
        self.write_transcript(CID_GOAL, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE",
             "created_at": _iso_offset(-300), "content": "/goal Ship beacon metrics"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-120), "model": "gemini-4-carbon-high",
             "tool_calls": [
                 {"name": "read_file", "args": {"Path": os.path.join(plugin_dir, "SKILL.md")}},
                 {"name": "read_file", "args": {"Path": os.path.join(self.beacon, "OPEN-QUESTIONS.md")}},
             ]},
        ])

        sessions, _ = self.gather_agy()
        for cid in (CID_HOP_1, CID_HOP_2, CID_HOP_3):
            self.assertEqual(os.path.realpath(sessions[cid]["repo"]), os.path.realpath(self.alpha), cid)
            self.assertEqual(sessions[cid]["repo_name"], "alpha")
        self.assertEqual(os.path.realpath(sessions[CID_W_ACTIVE]["repo"]), os.path.realpath(self.beacon))
        self.assertEqual(sessions[CID_W_ACTIVE]["repo_name"], "beacon")
        self.assertEqual(os.path.realpath(sessions[CID_GOAL]["repo"]), os.path.realpath(self.beacon))
        self.assertEqual(sessions[CID_GOAL]["repo_name"], "beacon")


class TestHeadlessSwarmAndSubagentHierarchy(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")

        # Coordinator with `.system_generated/swarm/{plan.json,members.json}` + subagents in transcript
        self.write_meter(CID_COORD, workspace=self.alpha, model="Gemini 4 Carbon (High)",
                         agent_state="idle", swarm_active=True,
                         swarm_worker_names=["builder", "verifier"],
                         updated_at_epoch=NOW - 60)
        swarm_dir = os.path.join(self.agy_data, "brain", CID_COORD, ".system_generated", "swarm")
        os.makedirs(swarm_dir, exist_ok=True)
        with open(os.path.join(swarm_dir, "plan.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "goal": {"title": "Build alpha feature", "line": "Implement and verify."},
                "tasks": {
                    "builder": "Implement alpha parser",
                    "verifier": "Verify alpha parser",
                    "scout": "Audit prior runs",
                },
            }, fh)
        with open(os.path.join(swarm_dir, "members.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "title": "Alpha swarm",
                "members": {
                    "coordinator": {"conversation_id": CID_COORD, "role": "coordinator",
                                    "phase": "RUNNING", "killed": False},
                    "builder": {"conversation_id": CID_W_ACTIVE, "role": "worker",
                                "phase": "RUNNING", "killed": False, "model": "gemini-4-carbon-high"},
                    "verifier": {"conversation_id": CID_W_WAIT, "role": "worker",
                                 "phase": "RUNNING", "killed": False, "model": "gemini-4-neon-high"},
                    "scout": {"conversation_id": CID_W_KILLED, "role": "worker",
                              "phase": "KILLED", "desired_state": "KILLED", "killed": True,
                              "model": "gemini-4-neon-high"},
                },
            }, fh)

        self.write_transcript(CID_COORD, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE",
             "created_at": _iso_offset(-600), "content": "/swarm Build alpha"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-300), "model": "gemini-4-carbon-high",
             "tool_calls": [
                 {"name": "invoke_subagent", "args": {"Role": '"Log Auditor"', "TypeName": '"research"'}},
                 {"name": "invoke_subagent", "args": {"Role": '"Quick Probe"', "TypeName": '"research"'}},
             ]},
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": _iso_offset(-299),
             "content": 'Created the following subagent:\n{"conversationId": "%s", "workspaceUris": ["file://%s"]}'
                        % (CID_SUB_RUN, self.alpha)},
            {"step_index": 3, "type": "GENERIC", "status": "DONE", "created_at": _iso_offset(-298),
             "content": 'Created the following subagent:\n{"conversationId": "%s", "workspaceUris": ["file://%s"]}'
                        % (CID_SUB_DONE, self.alpha)},
            {"step_index": 4, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-60),
             "tool_calls": [{"name": "swarm_wait", "args": {"since": "2"}}]},
        ])

        # Active worker (running command)
        self.write_transcript(CID_W_ACTIVE, [
            {"step_index": 0, "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-500), "content": "[board] the latest message is #1 (you have read up to #0)"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-45), "model": "gemini-4-carbon-high",
             "tool_calls": [{"name": "run_command", "args": {"CommandLine": "make test"}}]},
            {"step_index": 2, "type": "GENERIC", "status": "RUNNING", "created_at": _iso_offset(-44)},
        ])
        # Waiting worker (asleep on board for 45 min, past 30m quiet, must stay idle not gone!)
        self.write_transcript(CID_W_WAIT, [
            {"step_index": 0, "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-2700), "content": "[board] the latest message is #1 (you have read up to #0)"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2600), "model": "gemini-4-neon-high",
             "tool_calls": [{"name": "swarm_wait", "args": {"since": "1"}}]},
        ])
        # Killed worker (stamped 5 min ago, must read gone because killed=True!)
        self.write_transcript(CID_W_KILLED, [
            {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-300), "content": "Audit posted."},
        ])
        # Running subagent (brain-only, no meter.json)
        self.write_transcript(CID_SUB_RUN, [
            {"step_index": 0, "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-290), "content": "[Message] timestamp=2026-10-16T11:55:10Z sender=%s" % CID_COORD},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-30), "model": "gemini-4-neon-high",
             "tool_calls": [{"name": "run_command", "args": {"CommandLine": "git log -n 5"}}]},
            {"step_index": 2, "type": "GENERIC", "status": "RUNNING", "created_at": _iso_offset(-29)},
        ])
        # Completed subagent (turn ended cleanly -> hidden unless --all)
        self.write_transcript(CID_SUB_DONE, [
            {"step_index": 0, "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-290), "content": "[Message] timestamp=2026-10-16T11:55:10Z sender=%s" % CID_COORD},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-200), "model": "gemini-4-neon-high", "content": "Probe finished."},
        ])

    def agy_only_hooks(self):
        ps_file = os.path.join(self.tmp, "empty.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID     ELAPSED COMMAND\n")
            fh.write(" 9200     1       15:00 agy -r %s\n" % CID_COORD)
        return ["--ps", ps_file, "--now", NOW_ISO]

    def test_parallel_subagent_results_match_call_ids_in_reverse_order(self):
        path = self.write_transcript(CID_COORD, [
            {"type": "PLANNER_RESPONSE", "tool_calls": [
                {"name": "invoke_subagent", "id": "one", "args": {"Role": "first", "Model": "a"}},
                {"name": "invoke_subagent", "id": "two", "args": {"Role": "second", "Model": "b"}},
            ]},
            {"type": "GENERIC", "tool_call_id": "two", "content": json.dumps({"conversationId": CID_SUB_DONE})},
            {"type": "GENERIC", "content": json.dumps({"conversationId": CID_W_WAIT, "toolCallId": "other"})},
            {"type": "GENERIC", "content": json.dumps({"conversationId": CID_SUB_RUN, "toolCallId": "one"})},
        ])
        children = sources.agy_transcript(path)["spawned_children"]
        self.assertEqual({c["cid"]: (c["name"], c["model"]) for c in children},
                         {CID_SUB_DONE: ("second", "b"), CID_SUB_RUN: ("first", "a"),
                          CID_W_WAIT: ("subagent", None)})

    def test_keyed_results_span_planners_without_taking_legacy_roles(self):
        path = self.write_transcript(CID_COORD, [
            {"type": "PLANNER_RESPONSE", "tool_calls": [
                {"name": "invoke_subagent", "callId": "one", "args": {"Role": "first"}},
            ]},
            {"type": "PLANNER_RESPONSE", "tool_calls": [
                {"name": "invoke_subagent", "args": {"Role": "legacy"}},
            ]},
            {"type": "GENERIC", "call_id": "other", "content": json.dumps({"conversationId": CID_W_WAIT})},
            {"type": "GENERIC", "call_id": "one", "content": json.dumps({"conversationId": CID_SUB_DONE})},
            {"type": "GENERIC", "content": json.dumps({"conversationId": CID_SUB_RUN})},
        ])
        children = sources.agy_transcript(path)["spawned_children"]
        self.assertEqual({c["cid"]: c["name"] for c in children},
                         {CID_SUB_DONE: "first", CID_SUB_RUN: "legacy", CID_W_WAIT: "subagent"})

    def test_nested_workers_hide_killed_by_default_and_show_under_all(self):
        hooks = self.agy_only_hooks()
        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}):
            code, out, err = self.cli("status", *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn(CID_COORD[:8], out)
            self.assertIn("@builder (%s)" % CID_W_ACTIVE[:8], out)
            self.assertIn("@verifier (%s)" % CID_W_WAIT[:8], out)
            self.assertIn("Log Auditor (%s)" % CID_SUB_RUN[:8], out)
            self.assertNotIn(CID_W_KILLED[:8], out)
            self.assertNotIn(CID_SUB_DONE[:8], out)
            self.assertIn("2 working, 1 waiting, 2 completed", out)
            uok = report.unicode_ok()
            self.assertIn(report.tree_conn(False, unicode_ok=uok), out)
            self.assertIn(report.tree_conn(True, unicode_ok=uok), out)

            # `--json` nests active/waiting children under Coordinator and omits them at top level
            code, out_json, err = self.cli("status", "--json", *hooks)
            self.assertEqual(code, 0, err)
            facts = json.loads(out_json)
            self.assertEqual([s["sid"] for s in facts["sessions"]], [CID_COORD])
            coord = facts["sessions"][0]
            self.assertEqual(coord["child_counts"], {"working": 2, "waiting": 1, "attention": 0, "done": 2})
            self.assertEqual({c["sid"] for c in coord["children"]}, {CID_W_ACTIVE, CID_W_WAIT, CID_SUB_RUN})

            # `--all` surfaces killed/completed children too
            code, out_all, err = self.cli("status", "--all", *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn(CID_W_KILLED[:8], out_all)
            self.assertIn(CID_SUB_DONE[:8], out_all)
            code, out_all_json, err = self.cli("status", "--json", "--all", *hooks)
            self.assertEqual(code, 0, err)
            kids_all = json.loads(out_all_json)["sessions"][0]["children"]
            self.assertEqual(len(kids_all), 5)

            # `watch` renders nested tree with `Visible(Screen) == NO_COLOR` byte-for-byte; a TTY under
            # NO_COLOR still redraws (cursor, sync, clear), so both sides are compared stripped
            tty = Terminal()
            with mock.patch.object(watch, "sleep"), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("NO_COLOR", None)
                with contextlib.redirect_stdout(tty):
                    rc_tty = cli.main(["watch", "--ticks", "1"] + hooks)
            self.assertEqual(rc_tty, 0)
            plain_tty = Terminal()
            with mock.patch.object(watch, "sleep"), mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
                with contextlib.redirect_stdout(plain_tty):
                    rc_nc = cli.main(["watch", "--ticks", "1"] + hooks)
            self.assertEqual(rc_nc, 0)
            self.assertEqual(strip_ansi(tty.getvalue()), strip_ansi(plain_tty.getvalue()))
            self.assertIsNone(SGR_RE.search(plain_tty.getvalue()))  # no color and no bold under NO_COLOR
            self.assertIn("@builder (%s)" % CID_W_ACTIVE[:8], plain_tty.getvalue())
            self.assertNotIn(CID_W_KILLED[:8], plain_tty.getvalue())


class TestBareAgyPidCorrelation(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def test_correlates_via_agy_pid_launch_file_and_live_lsof_with_graceful_fallback(self):
        self.write_meter(CID_HOP_1, workspace=self.alpha, agy_pid=7101, agent_state="idle",
                         updated_at_epoch=NOW - 60)
        self.write_meter(CID_HOP_2, workspace=self.beacon, agent_state="working",
                         updated_at_epoch=NOW - 30)
        self.write_meter(CID_HOP_3, workspace=self.alpha, agent_state="idle",
                         updated_at_epoch=NOW - 20)
        ldir = os.path.join(self.harness_root, "launches")
        os.makedirs(ldir, exist_ok=True)
        with open(os.path.join(ldir, "launch-1.json"), "w", encoding="utf-8") as fh:
            json.dump({"conversation_id": CID_HOP_3, "workspace": self.alpha,
                       "agy_pid": 7103, "bound_at": NOW - 20}, fh)

        ps_text = "\n".join([
            "  PID  PPID     ELAPSED COMMAND",
            " 7101     1       10:00 agy",
            " 7102     1       08:00 agy",
            " 7103     1       05:00 agy",
        ])

        # When `--ps` fixture mode (`allow_lsof=False`), `7101` (meter agy_pid) and `7103` (launch file)
        # bind without running `lsof`; `7102` stays anonymous.
        with mock.patch.object(sources, "lsof_cwds", side_effect=AssertionError("lsof called in --ps mode")):
            sessions_ps, meta_ps = sources.gather(
                os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
                ps_text, NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
                allow_lsof=False,
            )
        self.assertEqual(meta_ps["anonymous_agys"], 1)
        by_sid = {s["sid"]: s for s in sessions_ps}
        self.assertEqual(by_sid[CID_HOP_1]["process"]["pid"], 7101)
        self.assertEqual(by_sid[CID_HOP_3]["process"]["pid"], 7103)
        self.assertIsNone(by_sid[CID_HOP_2]["process"])

        # In live mode (`allow_lsof=True`, i.e. `ps_file is None`), `lsof` resolves `7102` -> `beacon`,
        # dropping `anonymous_agys` to 0 with timeout <= 0.5s!
        seen_timeouts = []

        def fake_guard_run(argv, timeout=guard.TIMEOUT):
            if argv[0] == "lsof":
                seen_timeouts.append(timeout)
                return guard.Result(0, "p7102\nfcwd\nn%s\n" % self.beacon, "")
            return guard.Result(127, "", "absent")

        with mock.patch.object(guard, "run", side_effect=fake_guard_run):
            sessions_live, meta_live = sources.gather(
                os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
                ps_text, NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
                allow_lsof=True,
            )
        self.assertEqual(meta_live["anonymous_agys"], 0)
        self.assertEqual(len(seen_timeouts), 1)
        self.assertLessEqual(seen_timeouts[0], 0.5)
        by_live = {s["sid"]: s for s in sessions_live}
        self.assertEqual(by_live[CID_HOP_2]["process"]["pid"], 7102)

        # Graceful fallback when `lsof` times out (code 124)
        with mock.patch.object(guard, "run", return_value=guard.Result(124, "", "timeout")):
            _s_to, meta_to = sources.gather(
                os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
                ps_text, NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
                allow_lsof=True,
            )
        self.assertEqual(meta_to["anonymous_agys"], 1)


class TestRespawnLineageAndHeadlessYouAttach(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def test_respawn_lineage_and_headless_coordinator_you_attach_commands(self):
        charter = os.path.join(self.alpha, "history", "sittings", "2026-10-16-1-orient.md")
        # Predecessor handed over 90 min ago to unattended successor `CID_HOP_2`, which finished 45 min ago
        self.write_meter(CID_HOP_1, workspace=self.alpha, agent_state="idle", mark="RESPAWN",
                         ratio=0.92, handover_state="completed", successor_cid=CID_HOP_2,
                         handover_path=charter, handed_over_at=NOW - 5400, updated_at_epoch=NOW - 5400)
        self.write_meter(CID_HOP_2, workspace=self.alpha, agent_state="idle", mark="OK",
                         ratio=0.22, predecessor_cid=CID_HOP_1, session_mode="unattended",
                         tags=["agentik", "respawn"], updated_at_epoch=NOW - 2700)
        self.write_transcript(CID_HOP_2, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-5390)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2700), "content": "Completed Next act."},
        ])

        # Headless `/goal` session finished 5 min ago (no process in ps!) -> immediately surfaces in YOU
        self.write_transcript(CID_GOAL, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE",
             "created_at": _iso_offset(-900), "content": "/goal Audit beacon module"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-300), "model": "gemini-4-carbon-high",
             "tool_calls": [{"name": "read_file", "args": {"Path": os.path.join(self.beacon, "OPEN-QUESTIONS.md")}}]},
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": _iso_offset(-299)},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-280), "model": "gemini-4-carbon-high", "content": "Goal achieved."},
        ])

        ps_file = os.path.join(self.tmp, "empty.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID     ELAPSED COMMAND\n")
        hooks = ["--ps", ps_file, "--now", NOW_ISO]

        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}):
            code, out_status, err = self.cli("status", *hooks)
            self.assertEqual(code, 0, err)
            self.assertNotIn(CID_HOP_1[:8] + "  ", out_status)  # superseded predecessor is gone
            self.assertNotIn(CID_HOP_2[:8], out_status)  # finished unattended respawn is gone
            self.assertNotIn(CID_GOAL[:8], out_status)  # finished /goal run is gone

            code, out_all, err = self.cli("status", "--all", *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn(CID_HOP_2[:8], out_all)
            self.assertIn("lineage: %s -> %s (2026-10-16-1-orient.md)" % (CID_HOP_1[:8], CID_HOP_2[:8]), out_all)

            code, out_rep, err = self.cli("report", "--peek", "--json", *hooks)
            self.assertEqual(code, 0, err)
            rep = json.loads(out_rep)
            self.assertEqual([m for m in rep["you"] if m.get("sid") in (CID_HOP_2, CID_GOAL)], [])

            code, all_json, err = self.cli("status", "--all", "--json", *hooks)
            self.assertEqual(code, 0, err)
            by_sid = {s["sid"]: s for s in json.loads(all_json)["sessions"]}
            self.assertEqual(by_sid[CID_HOP_2]["name"], "gone")
            self.assertTrue(by_sid[CID_HOP_2]["why"].startswith("finished at "))
            self.assertEqual(by_sid[CID_GOAL]["name"], "gone")
            self.assertTrue(by_sid[CID_GOAL]["why"].startswith("finished at "))
            self.assertEqual(by_sid[CID_HOP_2]["lineage"]["label"],
                             "%s -> %s" % (CID_HOP_1[:8], CID_HOP_2[:8]))
            self.assertEqual(by_sid[CID_HOP_2]["lineage"]["handover_name"], "2026-10-16-1-orient.md")

            with mock.patch.object(watch, "sleep"):
                code, out_watch, err = self.cli("watch", "--ticks", "1", *hooks)
            self.assertEqual(code, 0, err)
            # Finished background runs move out of YOU into DONE, with zero agy -r paste in YOU
            you_lines = [ln.strip() for ln in out_watch.splitlines()]
            self.assertNotIn("cd %s && agy -r %s" % (self.alpha, CID_HOP_2), you_lines)
            self.assertNotIn("cd %s && agy -r %s" % (self.beacon, CID_GOAL), you_lines)
            self.assertIn("DONE", you_lines)
            done_section = out_watch.split("\nDONE\n", 1)[1]
            self.assertIn("alpha", done_section)
            self.assertIn("beacon", done_section)
            self.assertIn("finished at ", done_section)

    def test_headless_stalled_or_asking_past_quiet_not_dropped_by_gone(self):
        # Headless ask_question open for 45 min (> 30m quiet, < 6h horizon, no ps process)
        self.write_meter(CID_HOP_1, workspace=self.alpha, agent_state="idle", updated_at_epoch=NOW - 2700)
        self.write_transcript(CID_HOP_1, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-2800)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2700),
             "tool_calls": [{"name": "ask_question", "args": {"questions": []}}]},
        ])
        # Headless swarm add + kill in transcript alone (no members.json)
        self.write_meter(CID_COORD, workspace=self.beacon, agent_state="idle", updated_at_epoch=NOW - 2500)
        self.write_transcript(CID_COORD, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE",
             "created_at": _iso_offset(-3000), "content": "/swarm Quick audit"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2900),
             "tool_calls": [{"name": "swarm", "args": {"action": '"add"', "name": '"auditor"'}}]},
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": _iso_offset(-2899),
             "content": '{"status":"added","name":"auditor","model":"gemini-4-neon-high","conversation_id":"%s"}'
                        % CID_W_KILLED},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2600),
             "tool_calls": [{"name": "swarm", "args": {"action": '"kill"', "name": '"auditor"'}}]},
            {"step_index": 4, "type": "GENERIC", "status": "DONE", "created_at": _iso_offset(-2599),
             "content": '{"status":"killed","name":"auditor"}'},
            {"step_index": 5, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2500), "content": "Swarm synthesis finished."},
        ])
        self.write_transcript(CID_W_KILLED, [
            {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2650), "content": "Audit done."},
        ])

        sessions, _ = sources.gather(
            os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
            "", NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
        )
        by_sid = {s["sid"]: s for s in sessions}
        v_ask = verdict.decide(by_sid[CID_HOP_1], NOW)
        self.assertEqual(v_ask.name, "waiting on you")
        self.assertEqual(verdict.moves(by_sid[CID_HOP_1], v_ask, now=NOW)[0]["paste"],
                         "cd %s && agy -r %s" % (self.alpha, CID_HOP_1))

        v_worker = verdict.decide(by_sid[CID_W_KILLED], NOW)
        self.assertEqual(v_worker.name, "gone")
        self.assertEqual(by_sid[CID_W_KILLED]["parent_cid"], CID_COORD)

        v_coord = verdict.decide(by_sid[CID_COORD], NOW)
        self.assertEqual(v_coord.name, "gone")


class TestProjectTreeGrouping(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()

        # Build two multi-repo project trees: `orbit` (has CLAUDE.md + orbit-hq) and `atlas` (has atlas-hq)
        self.code_root = os.path.join(self.base, "code")
        self.orbit_hq = os.path.join(self.code_root, "orbit", "orbit-hq")
        self.orbit_api = os.path.join(self.code_root, "orbit", "orbit-api")
        self.atlas_hq = os.path.join(self.code_root, "atlas", "atlas-hq")
        self.atlas_web = os.path.join(self.code_root, "atlas", "atlas-web")
        for rdir in (self.orbit_hq, self.orbit_api, self.atlas_hq, self.atlas_web):
            os.makedirs(os.path.join(rdir, ".git"), exist_ok=True)
        with open(os.path.join(self.code_root, "orbit", "CLAUDE.md"), "w", encoding="utf-8") as fh:
            fh.write("# orbit tree\n")

    def test_derives_project_key_and_groups_designers_first_with_nested_workers(self):
        self.assertEqual(sources.derive_project(self.orbit_api, self.orbit_api), ("orbit", True))
        self.assertEqual(sources.derive_project(self.atlas_web, self.atlas_web), ("atlas", True))
        self.assertEqual(sources.derive_project(None, None), ("unassigned", False))

        # Populate sessions: `orbit-api` (busy), `orbit-hq` Designer (idle, with 1 swarm worker),
        # and `atlas-web` (busy) + `atlas-hq` Designer (stuck -> `atlas` group ranks above `orbit` in watch!)
        self.write_meter(CID_ORBIT_API, workspace=self.orbit_api, agent_state="working",
                         updated_at_epoch=NOW - 30)
        self.write_meter(CID_ORBIT_HQ, workspace=self.orbit_hq, agent_state="idle",
                         is_swarm=True, swarm_active=True, updated_at_epoch=NOW - 40)
        self.write_meter(CID_ORBIT_W1, workspace=self.orbit_hq, parent_cid=CID_ORBIT_HQ,
                         worker_name="api-builder", worker_role="swarm_worker",
                         agent_state="working", updated_at_epoch=NOW - 20)
        self.write_meter(CID_ATLAS_WEB, workspace=self.atlas_web, agent_state="working",
                         updated_at_epoch=NOW - 25)
        self.write_meter(CID_ATLAS_HQ, workspace=self.atlas_hq, agent_state="idle",
                         mark="RESPAWN", estimated_tokens=340000, ratio=0.97,
                         updated_at_epoch=NOW - 2400)

        ps_file = os.path.join(self.tmp, "proj.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID     ELAPSED COMMAND\n")
            fh.write(" 9301     1       30:00 agy -r %s\n" % CID_ORBIT_HQ)
            fh.write(" 9302     1       50:00 agy -r %s\n" % CID_ATLAS_HQ)
        hooks = ["--ps", ps_file, "--now", NOW_ISO]

        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}):
            code, out_json, err = self.cli("status", "--json", *hooks)
            self.assertEqual(code, 0, err)
            facts = json.loads(out_json)
            proj_map = {p["project"]: p["sessions"] for p in facts["projects"]}
            # Designer (`*-hq`) comes BEFORE member repo inside each project group!
            self.assertEqual(proj_map["atlas"], [CID_ATLAS_HQ, CID_ATLAS_WEB])
            self.assertEqual(proj_map["orbit"], [CID_ORBIT_HQ, CID_ORBIT_API])
            by_sid = {s["sid"]: s for s in facts["sessions"]}
            self.assertEqual(by_sid[CID_ORBIT_HQ]["project"], "orbit")
            self.assertEqual([c["sid"] for c in by_sid[CID_ORBIT_HQ]["children"]], [CID_ORBIT_W1])

            code, out_status, err = self.cli("status", *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn("[atlas]", out_status)
            self.assertIn("[orbit]", out_status)
            self.assertLess(out_status.index(CID_ORBIT_HQ[:8]), out_status.index(CID_ORBIT_API[:8]))
            self.assertLess(out_status.index(CID_ORBIT_HQ[:8]), out_status.index("@api-builder"))
            self.assertLess(out_status.index("@api-builder"), out_status.index(CID_ORBIT_API[:8]))

            with mock.patch.object(watch, "sleep"):
                code, out_watch, err = self.cli("watch", "--ticks", "1", *hooks)
            self.assertEqual(code, 0, err)
            # `atlas` has a stuck Designer, so `[atlas]` renders above `[orbit]` in `watch`!
            self.assertLess(out_watch.index("[atlas]"), out_watch.index("[orbit]"))
            self.assertLess(out_watch.index("orbit-hq"), out_watch.index("@api-builder"))
            self.assertLess(out_watch.index("@api-builder"), out_watch.index("orbit-api"))


class TestMultiBucketQuotasAndAsyncRefresh(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()

    def test_quota_thresholds_preserve_distinct_weekly_and_short_bands(self):
        for short, week, band in ((0.92, 0, "reserve"), (0.82, 0, "conserve"), (0.65, 0, "paced"),
                                  (0, 0.65, "steady"), (0, 0.85, "conserve"), (0, 0.95, "reserve")):
            with self.subTest(short=short, week=week):
                bucket = sources.classify_quota_bucket("k", "K", short, None, week, None, NOW)
                self.assertEqual(bucket["band"], band)

    def test_merges_gemini_3p_and_claude_code_across_session_roots_and_bands(self):
        # Set up `agentik-session` + legacy sibling folder (`roots.SESSION_OLD`) with fresher measure.json
        parent_state = os.path.join(self.tmp, "dual-state")
        s_primary = os.path.join(parent_state, roots.SESSION_NAME)
        s_legacy = os.path.join(parent_state, roots.SESSION_OLD)
        os.makedirs(os.path.join(s_primary, "sessions", "s1"), exist_ok=True)
        os.makedirs(os.path.join(s_legacy, "sessions", "s2"), exist_ok=True)

        with open(os.path.join(s_primary, "sessions", "s1", "measure.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "at": _iso_offset(-600),
                "rateLimits": [
                    {"kind": "five_hour", "percentUsed": 20, "resetsAt": _iso_offset(3600)},
                    {"kind": "seven_day", "percentUsed": 30, "resetsAt": _iso_offset(4 * 86400)},
                ],
            }, fh)
        # Legacy root has a fresher standalone Claude Code reading (84% 5h -> conserve!)
        with open(os.path.join(s_legacy, "sessions", "s2", "measure.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "at": _iso_offset(-30),
                "rateLimits": [
                    {"kind": "five_hour", "percentUsed": 84, "resetsAt": _iso_offset(5400)},
                    {"kind": "seven_day", "percentUsed": 52, "resetsAt": _iso_offset(3 * 86400)},
                ],
            }, fh)

        # Antigravity usage: gemini = 68% 5h (paced), 3p = 95% 5h (reserve)
        self.write_usage(rem_5h=0.32, rem_7d=0.60, reset_5h_offset=2700, reset_7d_offset=4 * 86400,
                         rem_3p_5h=0.05, rem_3p_7d=0.40, reset_3p_5h_offset=1800, reset_3p_7d_offset=5 * 86400)
        self.write_meter(CID_COORD, workspace=os.path.join(self.repos, "alpha"),
                         agent_state="working", updated_at_epoch=NOW - 30)

        ps_file = os.path.join(self.tmp, "q.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID     ELAPSED COMMAND\n")
            fh.write(" 9401     1       10:00 agy -r %s\n" % CID_COORD)
        hooks = ["--ps", ps_file, "--now", NOW_ISO]

        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": s_primary,
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}):
            code, out_rep, err = self.cli("report", "--peek", *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn("USAGE / QUOTA", out_rep)
            self.assertIn("gemini [paced] 5h: 68% (resets 45m)", out_rep)
            self.assertIn("claude (agy) [reserve] 5h: 95% (resets 30m)", out_rep)
            self.assertIn("claude (code) [conserve] 5h: 84% (resets 1h30m)", out_rep)
            self.assertIn("pace)", out_rep)

            code, out_json, err = self.cli("report", "--peek", "--json", *hooks)
            self.assertEqual(code, 0, err)
            qmap = {q["id"]: q for q in json.loads(out_json)["quotas"]}
            self.assertEqual(qmap["gemini"]["band"], "paced")
            self.assertEqual(qmap["claude_agy"]["band"], "reserve")
            self.assertEqual(qmap["claude_code"]["band"], "conserve")

            # Watch renders USAGE / QUOTA with `Visible(Screen) == NO_COLOR`; a TTY under NO_COLOR
            # still redraws (cursor, sync, clear), so both sides are compared stripped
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
            self.assertIn("USAGE / QUOTA", nc.getvalue())

    def test_null_five_hour_window_renders_na_never_zero(self):
        s_none = os.path.join(self.tmp, "none-session")
        os.makedirs(os.path.join(s_none, "admission"), exist_ok=True)
        with open(os.path.join(s_none, "admission", "band.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "P": None,
                "P7": 96.0,
                "window": "none",
                "bound": "seven_day",
                "resetsAt": _iso_offset(2 * 86400),
                "at": _iso_offset(-60),
            }, fh)
        got = sources.quotas(self.harness_root, [s_none], NOW)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["id"], "claude_code")
        self.assertEqual(got[0]["band"], "reserve")
        self.assertIsNone(got[0]["used_5h"])
        self.assertIn("5h: n/a", cli.report.fmt_quota_metrics(got[0]))

    def test_background_refresh_guard_failure_is_visible(self):
        path = self.write_usage()
        os.utime(path, (NOW - 600, NOW - 600))
        args = cli.build_parser().parse_args(["watch"])
        state = {}
        with mock.patch.object(sources, "refresh_agy_usage", side_effect=guard.GuardError("refused")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertTrue(watch.maybe_refresh_usage(args, self.harness_root, NOW, state))
            state["refresh_thread"].join(timeout=scaled(2.0))
        self.assertIn("usage refresh failed: refused", err.getvalue())

    def test_saved_ps_excludes_refresh_even_with_usage_opt_in(self):
        args = cli.build_parser().parse_args(["watch", "--ps", self.ps_path])
        with mock.patch.dict(os.environ, AGENTIK_OBSERVER_REFRESH_USAGE="1"), \
                mock.patch.object(sources, "agy_usage") as read:
            self.assertFalse(watch.maybe_refresh_usage(args, self.harness_root, NOW, {}))
        read.assert_not_called()

    def test_watch_background_refresh_is_non_blocking_and_throttled(self):
        upath = self.write_usage(rem_5h=0.80, rem_7d=0.90)
        os.utime(upath, (NOW - 600, NOW - 600))  # stale (> 180s)
        args_hermetic = cli.build_parser().parse_args(["watch", "--ticks", "1", "--ps", self.ps_path])
        run_state = {}
        # Hermetic `--ticks`/`--ps` does NOT spawn refresh unless configured
        self.assertFalse(watch.maybe_refresh_usage(args_hermetic, self.harness_root, NOW, run_state))

        # Live mode spawns non-blocking daemon thread and throttles within 180s
        ended = []
        release = threading.Event()

        def slow_refresh(_hroot):
            release.wait(scaled(10))
            ended.append(1)
            return True

        args_live = cli.build_parser().parse_args(["watch"])
        with mock.patch.object(sources, "refresh_agy_usage", side_effect=slow_refresh):
            self.assertTrue(watch.maybe_refresh_usage(args_live, self.harness_root, NOW, run_state))
            self.assertEqual(ended, [])  # returned without waiting for slow_refresh
            # Second call 30s later is throttled
            self.assertFalse(watch.maybe_refresh_usage(args_live, self.harness_root, NOW + 30, run_state))
            release.set()
            run_state["refresh_thread"].join(timeout=scaled(2.0))
        self.assertEqual(ended, [1])

        # Fallback to `agy usage --json` writes inside `observer_root` via guard
        payload = json.dumps({
            "command": {"data": {"groups": [{"buckets": [
                {"id": "gemini-5h", "remaining_fraction": 0.55, "reset_time": _iso_offset(3600)},
            ]}]}}
        })

        def fake_run(argv, timeout=guard.TIMEOUT):
            if argv[0] == "agentik-harness":
                return guard.Result(127, "", "not found")
            if argv == ["agy", "usage", "--json"]:
                return guard.Result(0, payload, "")
            return guard.Result(127, "", "not found")

        with mock.patch.object(guard, "run", side_effect=fake_run):
            self.assertTrue(sources.refresh_agy_usage(self.harness_root))
        cached = os.path.join(self.observer_state, "agy-usage.json")
        self.assertTrue(os.path.isfile(cached))
        parsed = sources.agy_usage(os.path.join(self.tmp, "empty-harness"), observer_root=self.observer_state)
        self.assertAlmostEqual(parsed["buckets"]["gemini"]["used_5h"], 0.45)

    def test_deduplicates_claude_code_when_identical_and_older_than_3p(self):
        s_dir = os.path.join(self.tmp, "dup-session")
        os.makedirs(os.path.join(s_dir, "sessions", "s1"), exist_ok=True)
        with open(os.path.join(s_dir, "sessions", "s1", "measure.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "at": _iso_offset(-300),
                "rateLimits": {
                    "five_hour": {"percentUsed": 25, "resetsAt": _iso_offset(3600)},
                    "seven_day": {"percentUsed": 40, "resetsAt": _iso_offset(86400)},
                },
            }, fh)
        upath = self.write_usage(rem_5h=0.80, rem_7d=0.90, rem_3p_5h=0.75, rem_3p_7d=0.60)
        os.utime(upath, (NOW - 10, NOW - 10))
        got_same = sources.quotas(self.harness_root, [s_dir], NOW)
        self.assertEqual([q["id"] for q in got_same], ["gemini", "claude_agy"])

        # When `measure.json` is fresher than `agy-usage.json`, `claude (code)` is included!
        os.utime(upath, (NOW - 900, NOW - 900))
        got_fresher = sources.quotas(self.harness_root, [s_dir], NOW)
        self.assertEqual([q["id"] for q in got_fresher], ["gemini", "claude_agy", "claude_code"])


if __name__ == "__main__":
    unittest.main()
