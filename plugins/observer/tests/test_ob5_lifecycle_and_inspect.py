"""Tests for Antigravity session lifecycle fixes, TTY tab vs detached moves, plain stuck labels, and inspect."""
import contextlib
import io
import json
import os
import unittest
from unittest import mock

from observer import cli, guard, sources, verdict, watch
from tests import kit
from tests.test_agy import AgyFixtureMixin, _iso_offset

NOW = kit.NOW
NOW_ISO = kit.NOW_ISO

CID_SWARM_CLOSED = "307c4ec3-0000-4000-8000-000000000001"
CID_SWARM_WORKER = "307c4ec3-0000-4000-8000-000000000002"
CID_RESPAWN_FRESH = "307c4ec3-0000-4000-8000-000000000003"
CID_PARENT = "c29238b3-0f0b-4834-a491-ef684e0dcc43"
CID_SUB_CANCELED = "a7c66170-0000-4000-8000-000000000004"
CID_SUB_RESTART = "a7c66170-0000-4000-8000-000000000005"
CID_OPEN_TAB = "d81377b9-0000-4000-8000-000000000006"
CID_DETACHED_ASK = "e92488ca-0000-4000-8000-000000000007"
CID_CHILD_LIVE = "f03599db-0000-4000-8000-000000000008"


class TestClosedInteractiveSwarmNotStuck(AgyFixtureMixin, kit.FixtureCase):
    """Bug 1: closed interactive /swarm or /goal tabs must read gone, never stuck (c)."""

    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")

    def test_closed_interactive_swarm_at_119pct_is_gone_and_uninteracted_respawn_stays_waiting(self):
        # 1. Interactive /swarm wrapped up, workers killed, final PLANNER_RESPONSE DONE, tab closed (process is None)
        #    even with 119.8% RESPAWN context -> MUST be gone, NEVER stuck (c)!
        self.write_meter(
            CID_SWARM_CLOSED, workspace=self.alpha, agent_state="idle",
            mark="RESPAWN", estimated_tokens=419300, ceiling_tokens=350000, ratio=1.198,
            swarm_active=False, swarm_waves=1, swarm_worker_names=["builder"],
            updated_at_epoch=NOW - 3600,
        )
        swarm_dir = os.path.join(self.agy_data, "brain", CID_SWARM_CLOSED, ".system_generated", "swarm")
        os.makedirs(swarm_dir, exist_ok=True)
        with open(os.path.join(swarm_dir, "members.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "title": "Closed swarm",
                "members": {
                    "coordinator": {"conversation_id": CID_SWARM_CLOSED, "role": "coordinator",
                                    "phase": "DONE", "killed": False},
                    "builder": {"conversation_id": CID_SWARM_WORKER, "role": "worker",
                                "phase": "KILLED", "killed": True},
                },
            }, fh)
        self.write_transcript(CID_SWARM_CLOSED, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE",
             "created_at": _iso_offset(-5400), "content": "/swarm Implement feature"},
            {"step_index": 1, "type": "USER_INPUT", "status": "DONE",
             "created_at": _iso_offset(-4000), "content": "Wrap up and close out."},
            {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-3600), "model": "gemini-4-carbon-high",
             "content": "Swarm wrapped up cleanly."},
        ])
        self.write_transcript(CID_SWARM_WORKER, [
            {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-3700), "content": "Worker finished."},
        ])

        # 2. Fresh unattached respawn successor with 0 user turns, not handed over further -> waiting on you
        self.write_meter(
            CID_RESPAWN_FRESH, workspace=self.alpha, agent_state="idle",
            mark="OK", ratio=0.12, tags=["agentik", "respawn"],
            predecessor_cid=CID_PARENT, updated_at_epoch=NOW - 2700,
        )
        self.write_transcript(CID_RESPAWN_FRESH, [
            {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2700), "content": "Ready to resume."},
        ])

        ps_file = os.path.join(self.tmp, "empty.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID     ELAPSED COMMAND\n")
        hooks = ["--ps", ps_file, "--now", NOW_ISO]

        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}):
            code, out_json, err = self.cli("status", "--json", *hooks)
            self.assertEqual(code, 0, err)
            live_by_sid = {s["sid"]: s for s in json.loads(out_json)["sessions"]}
            self.assertNotIn(CID_SWARM_CLOSED, live_by_sid)
            self.assertNotIn(CID_SWARM_WORKER, live_by_sid)
            self.assertIn(CID_RESPAWN_FRESH, live_by_sid)
            self.assertEqual(live_by_sid[CID_RESPAWN_FRESH]["name"], "waiting on you")

            code, all_json, err = self.cli("status", "--all", "--json", *hooks)
            self.assertEqual(code, 0, err)
            all_by_sid = {s["sid"]: s for s in json.loads(all_json)["sessions"]}
            self.assertEqual(all_by_sid[CID_SWARM_CLOSED]["name"], "gone")


class TestCanceledSubagentsAndPathHints(AgyFixtureMixin, kit.FixtureCase):
    """Bug 2: sender=<uuid> subagents + CANCELED / server restart steps must be gone, never stuck (b)."""

    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def test_canceled_subagent_and_server_restart_clear_open_command_and_link_parent(self):
        # Parent session is absent/deleted, OR present and gone; subagent has step 0 SYSTEM_MESSAGE sender=<uuid>
        # and a prompt mentioning `NEVER touch: file://<beacon>` plus actual target in `alpha` worktree.
        wt = os.path.join(self.alpha, ".claude", "worktrees", "fix-branch")
        os.makedirs(wt, exist_ok=True)
        with open(os.path.join(wt, ".git"), "w", encoding="utf-8") as fh:
            fh.write("gitdir: %s/.git/worktrees/fix-branch\n" % self.alpha)

        self.write_transcript(CID_SUB_CANCELED, [
            {"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-3600),
             "content": "[Message] timestamp=2026-10-16T11:00:00Z sender=%s priority=HIGH "
                        "Work ONLY inside file://%s\nNEVER touch: file://%s" % (CID_PARENT, wt, self.beacon)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-3500), "model": "gemini-4-neon-high",
             "tool_calls": [{"name": "read_file", "args": {"Path": os.path.join(wt, "README.md")}}]},
            {"step_index": 2, "type": "GENERIC", "status": "CANCELED",
             "created_at": _iso_offset(-3490), "content": "Step was canceled"},
        ])

        # Second subagent stopped due to server restart while a command was running
        self.write_transcript(CID_SUB_RESTART, [
            {"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-600),
             "content": "[Message] timestamp=2026-10-16T11:50:00Z sender=%s" % CID_PARENT},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-500), "model": "gemini-4-neon-high",
             "tool_calls": [{"name": "run_command", "args": {"CommandLine": "make test"}}]},
            {"step_index": 2, "type": "GENERIC", "status": "RUNNING",
             "created_at": _iso_offset(-499)},
            {"step_index": 3, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-400),
             "content": "[Notice] All your subagents and background tasks have been stopped due to server restart"},
        ])

        sessions, _ = sources.gather(
            os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
            "", NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
        )
        by_sid = {s["sid"]: s for s in sessions}

        for cid in (CID_SUB_CANCELED, CID_SUB_RESTART):
            s = by_sid[cid]
            self.assertEqual(s["parent_cid"], CID_PARENT, cid)
            self.assertEqual(s["worker_role"], "subagent", cid)
            self.assertIsNone(s["agy_transcript"]["open_command"], cid)
            self.assertTrue(s["agy_transcript"]["canceled"], cid)
            v = verdict.decide(s, NOW)
            self.assertEqual(v.name, "gone", (cid, v))

        # Workspace resolution picked `alpha` (positive/tool path), NOT `beacon` (NEVER touch)
        self.assertEqual(by_sid[CID_SUB_CANCELED]["repo_name"], "alpha")


class TestOpenTabTtyVsDetachedAndInspect(AgyFixtureMixin, kit.FixtureCase):
    """Bug 3 & item 4: TTY enrichment, no `agy -r` for open tabs, plain stuck labels, and `inspect`."""

    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def test_live_tty_open_tab_vs_detached_moves_and_inspect_cli(self):
        # 1. Live agy session open on ttys004, stalled at RESPAWN (88.9% / RESPAWN) with a live child
        self.write_meter(
            CID_OPEN_TAB, workspace=self.alpha, agent_state="idle",
            mark="RESPAWN", estimated_tokens=311150, ceiling_tokens=350000, ratio=0.889,
            updated_at_epoch=NOW - 2400,
        )
        self.write_transcript(CID_OPEN_TAB, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-3000)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2400), "model": "gemini-4-carbon-high", "content": "At respawn."},
        ])
        self.write_meter(
            CID_CHILD_LIVE, workspace=self.alpha, parent_cid=CID_OPEN_TAB,
            worker_name="verifier", worker_role="swarm_worker",
            agent_state="working", updated_at_epoch=NOW - 30,
        )
        # 2. Genuinely detached session with open ask_question -> emits `cd ... && agy -r ...`
        self.write_meter(
            CID_DETACHED_ASK, workspace=self.beacon, agent_state="idle",
            mark="CHECKPOINT", estimated_tokens=311150, ceiling_tokens=350000, ratio=0.889,
            updated_at_epoch=NOW - 300,
        )
        self.write_transcript(CID_DETACHED_ASK, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-400)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-300),
             "tool_calls": [{"name": "ask_question", "args": {"questions": []}}]},
        ])

        # Verify `parse_ps_ttys` ignores `?` / `??`
        tty_map = sources.parse_ps_ttys("  PID TTY\n    1 ??\n  200 ?\n 9501 ttys004\n")
        self.assertEqual(tty_map, {9501: "ttys004"})

        # Test `sources.gather` with `allow_lsof=True` captures live ttys via `guard.run`
        ps_text = "  PID  PPID     ELAPSED COMMAND\n 9501     1       45:00 agy -r %s\n" % CID_OPEN_TAB

        def fake_guard_run(argv, timeout=guard.TIMEOUT):
            if argv == sources.PS_TTY_ARGV:
                return guard.Result(0, "  PID TTY\n 9501 ttys004\n", "")
            return guard.Result(127, "", "absent")

        with mock.patch.object(guard, "run", side_effect=fake_guard_run):
            sessions, _meta = sources.gather(
                os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
                ps_text, NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
                allow_lsof=True,
            )
        by_sid = {s["sid"]: s for s in sessions}
        self.assertEqual(by_sid[CID_OPEN_TAB]["process"]["tty"], "ttys004")

        v_open = verdict.decide(by_sid[CID_OPEN_TAB], NOW)
        m_open = verdict.moves(by_sid[CID_OPEN_TAB], v_open, now=NOW)[0]
        self.assertIsNone(m_open["paste"])
        self.assertIn("switch to open terminal tab (ttys004)", m_open["text"])

        v_det = verdict.decide(by_sid[CID_DETACHED_ASK], NOW)
        m_det = verdict.moves(by_sid[CID_DETACHED_ASK], v_det, now=NOW)[0]
        self.assertEqual(m_det["paste"], "cd %s && agy -r %s" % (self.beacon, CID_DETACHED_ASK))

        # Test `watch.named` plain-English stuck labels for all (a)-(f)
        self.assertEqual(watch.named("stuck", "(a) RESPAWN written 11:20")[0], "stuck: respawn")
        self.assertEqual(watch.named("stuck", "(b) a Bash call open")[0], "stuck: open call")
        self.assertEqual(watch.named("stuck", "(c) RESPAWN at 91%")[0], "stuck: context")
        self.assertEqual(watch.named("stuck", "(d) the wake did not come")[0], "stuck: missed wake")
        self.assertEqual(watch.named("stuck", "(e) night 1 stopped")[0], "stuck: batch")
        self.assertEqual(watch.named("stuck", "(f) night 1 pid gone")[0], "stuck: batch")

        # Test `inspect` CLI via `--ps` + mocked `ps_ttys` (or direct `sources.ps_ttys`)
        ps_file = os.path.join(self.tmp, "tab.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            fh.write(ps_text)
        hooks = ["--ps", ps_file, "--now", NOW_ISO]

        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}):
            # 1. Inspect by sid prefix
            code, out_open, err = self.cli("inspect", CID_OPEN_TAB[:8], *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn("Session: %s" % CID_OPEN_TAB, out_open)
            self.assertIn("Host: agy", out_open)
            self.assertIn("Attachment: open in terminal, pid 9501", out_open)
            self.assertIn("Context / Zone: 88.9% RESPAWN", out_open)
            self.assertIn("Verdict: stuck: context", out_open)
            self.assertIn("verifier (%s)" % CID_CHILD_LIVE[:8], out_open)
            self.assertIn("Evidence:", out_open)
            self.assertIn("resume in its open terminal tab (pid 9501)", out_open)
            self.assertNotIn("agy -r %s" % CID_OPEN_TAB, out_open)

            # 2. Inspect detached session by repo name (`beacon`)
            code, out_det, err = self.cli("inspect", "beacon", *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn("Session: %s" % CID_DETACHED_ASK, out_det)
            self.assertIn("Attachment: detached", out_det)
            self.assertIn("paste: cd %s && agy -r %s" % (self.beacon, CID_DETACHED_ASK), out_det)

            # 3. Inspect worker by worker_name (`verifier`) with --json
            code, out_wjson, err = self.cli("inspect", "verifier", "--json", *hooks)
            self.assertEqual(code, 0, err)
            wdata = json.loads(out_wjson)
            self.assertEqual([s["sid"] for s in wdata["sessions"]], [CID_CHILD_LIVE])

            # 4. Unknown query exits 1 cleanly
            code, _out_none, err_none = self.cli("inspect", "nonexistent-target", *hooks)
            self.assertEqual(code, 1)
            self.assertIn("no session matched", err_none)


class TestLargeSubagentHeadLineAndHandoverState(AgyFixtureMixin, kit.FixtureCase):
    """0.7.1: subagent transcripts > 64 KB still read step 0 sender= and ignore stale handover_state."""

    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")

    def test_large_subagent_transcript_reads_head_line_and_resolves_gone(self):
        cid_sub = "00fa037d-0000-4000-8000-000000000099"
        self.write_meter(
            cid_sub, workspace=self.alpha, agent_state="idle",
            mark="RESPAWN", zone="RESPAWN", handover_state="requested",
            estimated_tokens=320000, ceiling_tokens=350000, ratio=0.914,
            updated_at_epoch=NOW - 3600,
        )
        rows = [
            {"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-4000),
             "content": "[Message] timestamp=2026-12-07T01:00:00Z sender=%s priority=HIGH Do work." % CID_PARENT},
        ]
        step = 1
        filler = "x" * 2048
        for i in range(42):
            rows.append({"step_index": step, "type": "PLANNER_RESPONSE", "status": "DONE",
                         "created_at": _iso_offset(-3900 + i), "model": "gemini-4-neon-high",
                         "tool_calls": [{"name": "read_file", "args": {"Path": os.path.join(self.alpha, "a.py")}}]})
            step += 1
            rows.append({"step_index": step, "type": "GENERIC", "status": "DONE",
                         "created_at": _iso_offset(-3900 + i), "content": filler})
            step += 1
        rows.append({"step_index": step, "type": "PLANNER_RESPONSE", "status": "DONE",
                     "created_at": _iso_offset(-3600), "model": "gemini-4-neon-high",
                     "content": "Completed all work."})

        tpath = self.write_transcript(cid_sub, rows)
        self.assertGreater(os.path.getsize(tpath), 80 * 1024)

        head = guard.read_head_line(tpath)
        self.assertIn(CID_PARENT, head)

        tx = sources.agy_transcript(tpath)
        self.assertIsNotNone(tx)
        self.assertEqual(tx["caller_cid"], CID_PARENT)
        self.assertEqual(tx["turn_ended_at"], NOW - 3600)

        sessions, _ = sources.gather(
            os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
            "", NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
        )
        by_sid = {s["sid"]: s for s in sessions}
        sub = by_sid[cid_sub]
        self.assertEqual(sub["parent_cid"], CID_PARENT)
        self.assertEqual(sub["worker_role"], "subagent")

        v = verdict.decide(sub, NOW)
        self.assertEqual(v.name, "gone")
        self.assertEqual(v.why, "subagent completed")

    def test_root_conversation_id_fallback_when_distinct_from_self(self):
        cid_sub = "23c1f996-0000-4000-8000-000000000088"
        cid_top = "e7375b23-0000-4000-8000-000000000077"
        filler = "y" * 2048
        sub_rows = [{"step_index": 0, "type": "SYSTEM_MESSAGE", "status": "DONE",
                     "created_at": _iso_offset(-3000), "content": "No sender header here."}]
        for i in range(1, 40):
            sub_rows.append({"step_index": i, "type": "GENERIC", "status": "DONE",
                             "created_at": _iso_offset(-2900 + i), "content": filler})
        sub_rows.append({
            "step_index": 40, "type": "SYSTEM_MESSAGE", "status": "DONE",
            "created_at": _iso_offset(-2500),
            "content": 'ANTIGRAVITY_SOURCE_METADATA {"rootConversationId": "%s"}' % CID_PARENT,
        })
        tpath_sub = self.write_transcript(cid_sub, sub_rows)
        self.assertEqual(sources.agy_transcript(tpath_sub)["caller_cid"], CID_PARENT)

        top_rows = list(sub_rows[:-1]) + [{
            "step_index": 40, "type": "SYSTEM_MESSAGE", "status": "DONE",
            "created_at": _iso_offset(-2500),
            "content": 'ANTIGRAVITY_SOURCE_METADATA {"rootConversationId": "%s"}' % cid_top,
        }]
        tpath_top = self.write_transcript(cid_top, top_rows)
        self.assertIsNone(sources.agy_transcript(tpath_top)["caller_cid"])


if __name__ == "__main__":
    unittest.main()
