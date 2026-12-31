"""Antigravity (`agy`) session tracking across sources, verdicts, status, report, watch and doctor."""
import json
import os
import unittest
from unittest import mock

from observer import guard, sources, verdict, watch
from tests import kit

NOW = kit.NOW
NOW_ISO = kit.NOW_ISO

CID_BUSY = "a1111111-1111-4111-8111-111111111111"
CID_IDLE = "a2222222-2222-4222-8222-222222222222"
CID_ASK = "a3333333-3333-4333-8333-333333333333"
CID_APPROVE = "a4444444-4444-4444-8444-444444444444"
CID_HELPER = "a5555555-5555-4555-8555-555555555555"
CID_STUCK_CMD = "a6666666-6666-4666-8666-666666666666"
CID_RESPAWN = "a7777777-7777-4777-8777-777777777777"
CID_LIMITED = "a8888888-8888-4888-8888-888888888888"
CID_GONE = "a9999999-9999-4999-8999-999999999999"
CID_CHECKPOINT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def _iso_offset(seconds):
    return sources.iso(NOW + seconds)


class AgyFixtureMixin:
    """Helpers to populate a hermetic harness state root and Antigravity transcript tree."""

    def setup_agy_roots(self):
        self.harness_root = os.path.join(self.tmp, "harness")
        self.agy_data = os.path.join(self.tmp, "agy-data")
        os.makedirs(os.path.join(self.harness_root, "sessions"), exist_ok=True)
        os.makedirs(os.path.join(self.agy_data, "brain"), exist_ok=True)
        os.environ["AGENTIK_HARNESS_STATE"] = self.harness_root
        os.environ["AGY_DATA_DIR"] = self.agy_data

    def write_meter(self, cid, **fields):
        sdir = os.path.join(self.harness_root, "sessions", cid)
        os.makedirs(sdir, exist_ok=True)
        doc = {
            "conversation_id": cid,
            "workspace": os.path.join(self.repos, "alpha"),
            "model": "Gemini 4 Carbon (High)",
            "agent_state": "working",
            "tool_confirmation_pending": False,
            "running_subagents": 0,
            "estimated_tokens": 120000,
            "ceiling_tokens": 350000,
            "ratio": 0.3429,
            "mark": "OK",
            "band": "steady",
            "used_5h": 0.25,
            "used_7d": 0.10,
            "reset_5h": _iso_offset(3600),
            "updated_at_epoch": NOW - 60,
        }
        doc.update(fields)
        path = os.path.join(sdir, "meter.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        return path

    def write_usage(self, rem_5h=0.75, rem_7d=0.90, reset_5h_offset=3600, reset_7d_offset=86400,
                    rem_3p_5h=None, rem_3p_7d=None, reset_3p_5h_offset=2700, reset_3p_7d_offset=86400):
        buckets = [
            {"id": "gemini-5h", "remaining_fraction": rem_5h,
             "reset_time": _iso_offset(reset_5h_offset)},
            {"id": "gemini-weekly", "remaining_fraction": rem_7d,
             "reset_time": _iso_offset(reset_7d_offset)},
        ]
        if rem_3p_5h is not None or rem_3p_7d is not None:
            buckets.append({"id": "3p-5h", "remaining_fraction": 1.0 if rem_3p_5h is None else rem_3p_5h,
                            "reset_time": _iso_offset(reset_3p_5h_offset)})
            buckets.append({"id": "3p-weekly", "remaining_fraction": 1.0 if rem_3p_7d is None else rem_3p_7d,
                            "reset_time": _iso_offset(reset_3p_7d_offset)})
        doc = {
            "command": {
                "data": {
                    "groups": [{
                        "name": "Antigravity",
                        "buckets": buckets,
                    }]
                }
            }
        }
        path = os.path.join(self.harness_root, "agy-usage.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        return path

    def write_transcript(self, cid, rows):
        tpath = sources.agy_transcript_path(self.agy_data, cid)
        os.makedirs(os.path.dirname(tpath), exist_ok=True)
        with open(tpath, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")
        return tpath


class TestAgyProcesses(unittest.TestCase):
    def test_parses_agy_cli_forms_and_ignores_shells(self):
        ps_text = "\n".join([
            "  PID  PPID     ELAPSED COMMAND",
            " 7001     1       15:00 agy -r %s --model gemini-4-carbon-high" % CID_BUSY,
            " 7002     1       30:00 /opt/bin/agy --resume %s" % CID_ASK,
            " 7003     1       45:00 agy --conversation-id %s -m pro" % CID_RESPAWN,
            " 7004     1       05:00 agy --model gemini-4-neon-high --add-dir /opt/work/alpha",
            " 7005     1       02:00 zsh -c agy -r %s" % CID_IDLE,
        ])
        rows = {r["pid"]: r for r in sources.processes(ps_text)}
        self.assertTrue(rows[7001]["agy"])
        self.assertFalse(rows[7001]["claude"])
        self.assertEqual(rows[7001]["sid"], CID_BUSY)
        self.assertEqual(rows[7001]["model"], "gemini-4-carbon-high")
        self.assertTrue(rows[7001]["resumed"])

        self.assertTrue(rows[7002]["agy"])
        self.assertEqual(rows[7002]["sid"], CID_ASK)
        self.assertTrue(rows[7002]["resumed"])

        self.assertTrue(rows[7003]["agy"])
        self.assertEqual(rows[7003]["sid"], CID_RESPAWN)
        self.assertEqual(rows[7003]["model"], "pro")

        self.assertTrue(rows[7004]["agy"])
        self.assertIsNone(rows[7004]["sid"])
        self.assertEqual(rows[7004]["model"], "gemini-4-neon-high")

        self.assertFalse(rows[7005]["agy"])
        self.assertFalse(rows[7005]["claude"])


class TestAgySourcesAndVerdicts(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()

    def gather_agy(self, ps_lines=()):
        ps_text = self.ps_text + "\n" + "\n".join(ps_lines)
        sessions, meta = sources.gather(
            self.session_root, self.relay_root, ps_text, NOW,
            harness_root=self.harness_root, agy_data_dir=self.agy_data,
        )
        return {s["sid"]: s for s in sessions if s.get("host") == "agy"}, meta

    def decide_agy(self, cid, ps_lines=()):
        sessions, _meta = self.gather_agy(ps_lines)
        return sessions[cid], verdict.decide(sessions[cid], NOW)

    def test_busy_active_and_checkpoint_past_80_attribute(self):
        self.write_meter(CID_BUSY, agent_state="working", mark="OK", ratio=0.40, updated_at_epoch=NOW - 120)
        self.write_meter(CID_CHECKPOINT, agent_state="tool_use", mark="CHECKPOINT",
                         estimated_tokens=297500, ratio=0.85, updated_at_epoch=NOW - 120)
        sessions, _ = self.gather_agy()
        v_busy = verdict.decide(sessions[CID_BUSY], NOW)
        self.assertEqual(v_busy.name, "busy")
        self.assertEqual(sessions[CID_BUSY]["meter"]["zone"], "OK")
        self.assertEqual(v_busy.attributes, [])

        v_cp = verdict.decide(sessions[CID_CHECKPOINT], NOW)
        self.assertEqual(v_cp.name, "busy")
        self.assertEqual(sessions[CID_CHECKPOINT]["meter"]["zone"], "CHECKPOINT")
        self.assertIn("past 80%", v_cp.attributes)

    def test_idle_ready_and_swarm_wait_and_quiet_waiting_on_you(self):
        self.write_meter(CID_IDLE, agent_state="idle", updated_at_epoch=NOW - 300)
        self.write_transcript(CID_IDLE, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-400)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-300), "content": "Done."},
        ])
        # Within quiet window with live agy -r process -> idle; detached finished -> gone
        _s_det, v_det = self.decide_agy(CID_IDLE)
        self.assertEqual(v_det.name, "gone")
        self.assertEqual(v_det.why, "finished at 11:55")

        _s, v = self.decide_agy(CID_IDLE, [" 8001 1 50:00 agy -r %s" % CID_IDLE])
        self.assertEqual(v.name, "idle")

        # Past quiet window with live agy -r process -> waiting on you
        self.write_meter(CID_IDLE, agent_state="idle", updated_at_epoch=NOW - 2400)
        self.write_transcript(CID_IDLE, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-2500)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2400), "content": "Done."},
        ])
        s, v = self.decide_agy(CID_IDLE, [" 8001 1 50:00 agy -r %s" % CID_IDLE])
        self.assertEqual(v.name, "waiting on you")
        moves = verdict.moves(s, v, now=NOW)
        self.assertIsNone(moves[0]["paste"])
        self.assertIn("resume in its open terminal tab (pid 8001)", moves[0]["text"])

        # swarm_wait -> idle
        self.write_transcript(CID_IDLE, [
            {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2400),
             "tool_calls": [{"name": "swarm_wait", "args": {"since": "3"}}]},
        ])
        _s, v = self.decide_agy(CID_IDLE, [" 8001 1 50:00 agy -r %s" % CID_IDLE])
        self.assertEqual(v.name, "idle")
        self.assertIn("asleep on board", v.why)

    def test_open_ask_question_wins_over_respawn_and_quiet(self):
        self.write_meter(CID_ASK, agent_state="idle", mark="RESPAWN",
                         estimated_tokens=332500, ratio=0.95, updated_at_epoch=NOW - 2400)
        self.write_transcript(CID_ASK, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-2500)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2400), "model": "gemini-4-carbon-high",
             "tool_calls": [{"name": "ask_question", "args": {"questions": []}}]},
        ])
        s, v = self.decide_agy(CID_ASK, [" 8002 1 50:00 agy -r %s" % CID_ASK])
        self.assertEqual(v.name, "waiting on you")
        self.assertTrue(v.why.startswith("a question in the selector ("), v.why)
        moves = verdict.moves(s, v, now=NOW)
        self.assertIsNone(moves[0]["paste"])
        self.assertIn("resume in its open terminal tab (pid 8002)", moves[0]["text"])

        # Once answered, no longer a question in the selector
        self.write_meter(CID_ASK, agent_state="working", mark="OK", ratio=0.40, updated_at_epoch=NOW - 60)
        self.write_transcript(CID_ASK, [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-200),
             "tool_calls": [{"name": "ask_question", "args": {"questions": []}}]},
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": _iso_offset(-100)},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-60), "content": "Continuing."},
        ])
        _s, v2 = self.decide_agy(CID_ASK)
        self.assertNotIn(verdict.SELECTOR, v2.why)

    def test_tool_confirmation_pending_from_meter_and_transcript(self):
        self.write_meter(CID_APPROVE, agent_state="idle", tool_confirmation_pending=True,
                         updated_at_epoch=NOW - 180)
        s, v = self.decide_agy(CID_APPROVE)
        self.assertEqual(v.name, "waiting on you")
        self.assertIn("tool approval pending", v.why)
        moves = verdict.moves(s, v, now=NOW)
        self.assertEqual(moves[0]["paste"], "cd %s && agy -r %s" % (os.path.join(self.repos, "alpha"), CID_APPROVE))

        # Also detected from transcript WAITING_FOR_USER even if meter flag false
        self.write_meter(CID_APPROVE, agent_state="idle", tool_confirmation_pending=False,
                         updated_at_epoch=NOW - 180)
        self.write_transcript(CID_APPROVE, [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-180),
             "tool_calls": [{"name": "run_command", "args": {"CommandLine": "make check"}}]},
            {"step_index": 2, "type": "GENERIC", "status": "WAITING_FOR_USER", "created_at": _iso_offset(-179)},
        ])
        _s, v2 = self.decide_agy(CID_APPROVE)
        self.assertEqual(v2.name, "waiting on you")
        self.assertIn("tool approval pending", v2.why)

    def test_waiting_on_helper_from_meter_and_transcript(self):
        self.write_meter(CID_HELPER, agent_state="idle", running_subagents=3, updated_at_epoch=NOW - 120)
        _s, v = self.decide_agy(CID_HELPER)
        self.assertEqual(v.name, "waiting on a helper")
        self.assertIn("3 running subagents", v.why)

        # Also detected from open invoke_subagent in transcript
        self.write_meter(CID_HELPER, agent_state="working", running_subagents=0, updated_at_epoch=NOW - 120)
        self.write_transcript(CID_HELPER, [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-120),
             "tool_calls": [{"name": "invoke_subagent", "args": {"Prompt": "audit"}}]},
        ])
        _s, v2 = self.decide_agy(CID_HELPER)
        self.assertEqual(v2.name, "waiting on a helper")
        self.assertIn("1 running subagent", v2.why)

    def test_stalled_command_vs_background_task(self):
        # Foreground run_command open past quiet -> stuck (b)
        self.write_meter(CID_STUCK_CMD, agent_state="tool_use", updated_at_epoch=NOW - 60)
        self.write_transcript(CID_STUCK_CMD, [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2400),
             "tool_calls": [{"name": "run_command", "args": {"CommandLine": "sleep 9999"}}]},
            {"step_index": 2, "type": "GENERIC", "status": "RUNNING", "created_at": _iso_offset(-2399)},
        ])
        s, v = self.decide_agy(CID_STUCK_CMD, [" 8003 1 50:00 agy -r %s" % CID_STUCK_CMD])
        self.assertEqual(v.name, "stuck")
        self.assertTrue(v.why.startswith("(b) a run_command call open since"), v.why)
        moves = verdict.moves(s, v, now=NOW)
        self.assertIsNone(moves[0]["paste"])
        self.assertIn("resume in its open terminal tab (pid 8003)", moves[0]["text"])

        # Background task followed by later PLANNER_RESPONSE -> NOT stuck
        self.write_meter(CID_STUCK_CMD, agent_state="working", updated_at_epoch=NOW - 60)
        self.write_transcript(CID_STUCK_CMD, [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2400),
             "tool_calls": [{"name": "run_command", "args": {"CommandLine": "make test"}}]},
            {"step_index": 2, "type": "GENERIC", "status": "RUNNING", "created_at": _iso_offset(-2399),
             "content": "Tool is running as a background task"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-60), "content": "Reading files while test runs."},
        ])
        _s, v2 = self.decide_agy(CID_STUCK_CMD, [" 8003 1 50:00 agy -r %s" % CID_STUCK_CMD])
        self.assertEqual(v2.name, "busy")

    def test_respawn_stall_emits_paste_ready_agy_resume_line(self):
        beacon = os.path.join(self.repos, "beacon")
        self.write_meter(CID_RESPAWN, workspace=beacon, agent_state="idle",
                         mark="RESPAWN", estimated_tokens=340000, ratio=0.9714,
                         updated_at_epoch=NOW - 2400)
        s, v = self.decide_agy(CID_RESPAWN, [" 8004 1 50:00 agy -r %s" % CID_RESPAWN])
        self.assertEqual(v.name, "stuck")
        self.assertTrue(v.why.startswith("(c) RESPAWN at 97.1%"), v.why)
        moves = verdict.moves(s, v, now=NOW)
        self.assertEqual(len(moves), 1)
        self.assertIn("stalled at RESPAWN", moves[0]["text"])
        self.assertIsNone(moves[0]["paste"])
        self.assertIn("resume in its open terminal tab (pid 8004)", moves[0]["text"])
        detached = dict(s, process=None)
        self.assertEqual(verdict.moves(detached, v, now=NOW)[0]["paste"], "cd %s && agy -r %s" % (beacon, CID_RESPAWN))

    def test_limited_from_usage_and_reserve_and_ignores_expired_reset(self):
        # Exhausted 5h quota with future reset -> limited
        self.write_usage(rem_5h=0.0, rem_7d=0.40, reset_5h_offset=1800)
        self.write_meter(CID_LIMITED, agent_state="idle", band="reserve",
                         used_5h=1.0, used_7d=0.60, reset_5h=_iso_offset(1800),
                         updated_at_epoch=NOW - 120)
        s, v = self.decide_agy(CID_LIMITED)
        self.assertEqual(v.name, "limited")
        moves = verdict.moves(s, v, now=NOW)
        self.assertIn("resets 12:30", moves[0]["text"])

        # Expired reset in the past -> NOT limited
        self.write_usage(rem_5h=0.0, rem_7d=0.40, reset_5h_offset=-600)
        self.write_meter(CID_LIMITED, agent_state="idle", band="reserve",
                         used_5h=1.0, used_7d=0.60, reset_5h=_iso_offset(-600),
                         updated_at_epoch=NOW - 120)
        _s, v2 = self.decide_agy(CID_LIMITED)
        self.assertEqual(v2.name, "idle")

        # Rate-limit error in transcript -> limited
        self.write_usage(rem_5h=0.80, rem_7d=0.90, reset_5h_offset=3600)
        self.write_meter(CID_LIMITED, agent_state="error", band="steady",
                         used_5h=0.20, used_7d=0.10, updated_at_epoch=NOW - 60)
        self.write_transcript(CID_LIMITED, [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "ERROR",
             "created_at": _iso_offset(-60), "content": "HTTP 429 Resource Exhausted: rate limit"},
        ])
        _s, v3 = self.decide_agy(CID_LIMITED)
        self.assertEqual(v3.name, "limited")
        self.assertEqual(v3.why, "rate_limit")

    def test_claude_and_gpt_on_agy_use_3p_quota_bucket(self):
        for model in ("Claude Opus 5.5 (Medium)", "claude-sonnet-5-5-high", "haiku", "gpt-5", "o3-mini", "3p"):
            self.assertEqual(sources.agy_bucket_for_model(model), "claude", model)
        for model in ("Gemini 4 Carbon (High)", "gemini-4-neon-high", "auto", None):
            self.assertEqual(sources.agy_bucket_for_model(model), "gemini", model)

        # Gemini exhausted, 3p healthy: Claude-on-agy (from meter model) is NOT limited; Gemini IS limited
        self.write_usage(rem_5h=0.0, rem_7d=0.40, reset_5h_offset=1800,
                         rem_3p_5h=0.96, rem_3p_7d=0.98, reset_3p_5h_offset=2700)
        self.write_meter(CID_BUSY, model="Claude Opus 5.5 (Medium)", agent_state="working",
                         used_5h=None, used_7d=None, reset_5h=None, updated_at_epoch=NOW - 60)
        self.write_meter(CID_LIMITED, model="Gemini 4 Carbon (High)", agent_state="working",
                         used_5h=None, used_7d=None, reset_5h=None, updated_at_epoch=NOW - 60)
        sessions, _ = self.gather_agy()
        self.assertEqual(sessions[CID_BUSY]["band"]["bucket"], "claude")
        self.assertAlmostEqual(sessions[CID_BUSY]["band"]["used_5h"], 0.04)
        self.assertAlmostEqual(sessions[CID_BUSY]["band"]["used_7d"], 0.02)
        self.assertEqual(verdict.decide(sessions[CID_BUSY], NOW).name, "busy")
        self.assertEqual(sessions[CID_LIMITED]["band"]["bucket"], "gemini")
        self.assertEqual(verdict.decide(sessions[CID_LIMITED], NOW).name, "limited")

        # 3p exhausted, Gemini healthy: Claude-on-agy (via ps --model with meter model=auto) IS limited; Gemini is busy
        self.write_usage(rem_5h=0.85, rem_7d=0.90, reset_5h_offset=3600,
                         rem_3p_5h=0.0, rem_3p_7d=0.80, reset_3p_5h_offset=2700)
        self.write_meter(CID_BUSY, model="auto", agent_state="idle",
                         used_5h=None, used_7d=None, reset_5h=None, updated_at_epoch=NOW - 60)
        self.write_meter(CID_LIMITED, model="Gemini 4 Carbon (High)", agent_state="working",
                         used_5h=None, used_7d=None, reset_5h=None, updated_at_epoch=NOW - 60)
        sessions2, _ = self.gather_agy([" 8120 1 10:00 agy -r %s --model claude-sonnet-5-5" % CID_BUSY])
        v_cl = verdict.decide(sessions2[CID_BUSY], NOW)
        self.assertEqual(sessions2[CID_BUSY]["band"]["bucket"], "claude")
        self.assertEqual(v_cl.name, "limited")
        moves = verdict.moves(sessions2[CID_BUSY], v_cl, now=NOW)
        self.assertIn("resets 12:45", moves[0]["text"])
        self.assertEqual(verdict.decide(sessions2[CID_LIMITED], NOW).name, "busy")

    def test_unjoined_stale_agy_session_is_gone(self):
        self.write_meter(CID_GONE, agent_state="idle", updated_at_epoch=NOW - 3600)
        _s, v = self.decide_agy(CID_GONE)
        self.assertEqual(v.name, "gone")

    def test_model_auto_falls_back_to_transcript_and_misshapen_meter_reports_harness(self):
        self.write_meter(CID_BUSY, model="auto", agent_state="working", updated_at_epoch=NOW - 60)
        self.write_transcript(CID_BUSY, [
            {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-60), "model": "gemini-4-neon-high",
             "input_tokens": 50000, "cache_read_tokens": 10000, "output_tokens": 500},
        ])
        s, v = self.decide_agy(CID_BUSY)
        self.assertEqual(s["model"], "gemini-4-neon-high")
        self.assertEqual(v.name, "busy")

        bad_path = os.path.join(self.harness_root, "sessions", CID_GONE, "meter.json")
        os.makedirs(os.path.dirname(bad_path), exist_ok=True)
        with open(bad_path, "w", encoding="utf-8") as fh:
            fh.write("{not-json")
        sessions, _ = self.gather_agy([" 8099 1 10:00 agy -r %s" % CID_GONE])
        verdicts = {sid: verdict.decide(sess, NOW) for sid, sess in sessions.items()}
        from observer import record
        tools = record.sightings(list(sessions.values()), verdicts, NOW)
        harness_tools = [t for t in tools if t["tool"] == record.HARNESS_TOOL]
        self.assertEqual(len(harness_tools), 1)
        self.assertIn("meter.json misshapen", harness_tools[0]["what"])

    def test_transcript_read_is_bounded_by_guard_tail_cap(self):
        rows = [{"step_index": i, "type": "GENERIC", "status": "DONE",
                 "created_at": _iso_offset(-500 + i % 100), "content": "x" * 200}
                for i in range(600)]
        rows.append({"step_index": 601, "type": "PLANNER_RESPONSE", "status": "DONE",
                     "created_at": _iso_offset(-30),
                     "tool_calls": [{"name": "ask_question", "args": {"questions": []}}]})
        tpath = self.write_transcript(CID_ASK, rows)
        self.assertGreater(os.path.getsize(tpath), guard.TAIL_CAP * 2)
        counted = []
        real_open = guard._open

        def counting_open(*args, **kwargs):
            fh = real_open(*args, **kwargs)
            orig_read = fh.read

            def read(n=-1):
                data = orig_read(n)
                counted.append(len(data))
                return data

            fh.read = read
            return fh

        with mock.patch.object(guard, "_open", side_effect=counting_open):
            tx = sources.agy_transcript(tpath)
        self.assertLessEqual(sum(counted), guard.TAIL_CAP + guard.HEAD_CAP)
        self.assertIsNotNone(tx["open_ask_question"])


class TestMixedClaudeAndAgyCLI(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage(rem_5h=0.70, rem_7d=0.90)

        # 4 live Antigravity sessions + 1 gone Antigravity session
        self.write_meter(CID_BUSY, workspace=os.path.join(self.repos, "alpha"),
                         model="Gemini 4 Carbon (High)", agent_state="working",
                         mark="OK", ratio=0.35, updated_at_epoch=NOW - 60)
        self.write_meter(CID_ASK, workspace=os.path.join(self.repos, "alpha"),
                         model="Gemini 4 Neon (High)", agent_state="idle",
                         mark="CHECKPOINT", ratio=0.84, estimated_tokens=294000,
                         updated_at_epoch=NOW - 120)
        self.write_transcript(CID_ASK, [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-120),
             "tool_calls": [{"name": "ask_question", "args": {"questions": []}}]},
        ])
        self.write_meter(CID_RESPAWN, workspace=os.path.join(self.repos, "beacon"),
                         model="Gemini 4 Carbon (High)", agent_state="idle",
                         mark="RESPAWN", ratio=0.94, estimated_tokens=329000,
                         updated_at_epoch=NOW - 2400)
        self.write_meter(CID_HELPER, workspace=os.path.join(self.repos, "beacon"),
                         model="Gemini 4 Carbon (High)", agent_state="idle",
                         running_subagents=2, mark="OK", ratio=0.25,
                         updated_at_epoch=NOW - 90)
        self.write_meter(CID_GONE, workspace=os.path.join(self.repos, "alpha"),
                         agent_state="idle", mark="OK", updated_at_epoch=NOW - 3600)

        # Append live agy processes (including 1 anonymous agy without cid) to ps fixture
        with open(self.ps_path, "a", encoding="utf-8") as fh:
            fh.write(" 9001     1       20:00 agy -r %s --model gemini-4-carbon-high\n" % CID_BUSY)
            fh.write(" 9002     1       45:00 agy -r %s\n" % CID_RESPAWN)
            fh.write(" 9003     1       10:00 agy --model gemini-4-neon-high\n")

    def test_status_text_and_json_mix_claude_and_agy(self):
        code, out, err = self.cli("status", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertIn(CID_BUSY[:8], out)
        self.assertIn(CID_ASK[:8], out)
        self.assertIn(CID_RESPAWN[:8], out)
        self.assertIn(CID_HELPER[:8], out)
        self.assertNotIn(CID_GONE[:8], out)
        self.assertIn("CHECKPOINT", out)
        self.assertIn("RESPAWN", out)
        self.assertIn("17 live of 20 known", out.splitlines()[-1])
        self.assertIn("1 agy process without a cid", out.splitlines()[-1])

        code, out_json, err = self.cli("status", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        facts = json.loads(out_json)
        self.assertEqual(facts["known"], 20)
        self.assertEqual(facts["anonymous_claudes"], 1)
        self.assertEqual(facts["anonymous_agys"], 1)
        by_sid = {r["sid"]: r for r in facts["sessions"]}
        self.assertEqual(len(by_sid), 17)
        self.assertEqual(by_sid[kit.sid("busy")]["host"], "claude")
        self.assertEqual(by_sid[CID_BUSY]["host"], "agy")
        self.assertEqual(by_sid[CID_BUSY]["zone"], "OK")
        self.assertEqual(by_sid[CID_BUSY]["name"], "busy")
        self.assertEqual(by_sid[CID_ASK]["zone"], "CHECKPOINT")
        self.assertEqual(by_sid[CID_ASK]["name"], "waiting on you")
        self.assertEqual(by_sid[CID_RESPAWN]["zone"], "RESPAWN")
        self.assertEqual(by_sid[CID_RESPAWN]["name"], "stuck")
        self.assertEqual(by_sid[CID_HELPER]["name"], "waiting on a helper")
        self.assertTrue(all("paste" not in m for m in facts["moves"]))

    def test_report_peek_and_json_emit_agy_resume_pastes(self):
        code, out, err = self.cli("report", "--peek", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertTrue(out.splitlines()[0].startswith("Observer 12:00 UTC: 17 sessions;"), out.splitlines()[0])
        self.assertNotIn("cd %s && agy -r %s" % (os.path.join(self.repos, "beacon"), CID_RESPAWN), out)
        self.assertIn("resume in its open terminal tab (pid 9002)", out)

        code, out_json, err = self.cli("report", "--peek", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        facts = json.loads(out_json)
        by_sid = {m["sid"]: m for m in facts["you"] if m.get("sid")}
        self.assertIsNone(by_sid[CID_RESPAWN]["paste"])
        self.assertIn("resume in its open terminal tab (pid 9002)", by_sid[CID_RESPAWN]["text"])
        self.assertEqual(by_sid[CID_ASK]["paste"],
                         "cd %s && agy -r %s" % (os.path.join(self.repos, "alpha"), CID_ASK))

    def test_watch_ticks_1_writes_unified_headline_json(self):
        with mock.patch.object(watch, "sleep"):
            code, out, err = self.cli("watch", "--ticks", "1", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertIn("17 sessions", out)
        self.assertNotIn("cd %s && agy -r %s" % (os.path.join(self.repos, "beacon"), CID_RESPAWN), out)
        self.assertIn("cd %s && agy -r %s" % (os.path.join(self.repos, "alpha"), CID_ASK), out)
        hpath = os.path.join(self.observer_state, "headline.json")
        with open(hpath, encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(doc["v"], 1)
        self.assertEqual(doc["writer"], "watch")
        self.assertTrue(doc["waits"])
        self.assertTrue(doc["line"].startswith("17 sessions; 5 stuck, 1 limited, 4 wait on you"), doc["line"])

    def test_doctor_reports_harness_present_and_absent(self):
        code, out, err = self.cli("doctor")
        self.assertEqual(code, 0, err)
        self.assertIn("harness", out)
        self.assertIn("readable, 5 sessions", out)

        code, out_json, err = self.cli("doctor", "--json")
        self.assertEqual(code, 0, err)
        facts = json.loads(out_json)
        self.assertTrue(facts["ok"])
        self.assertTrue(facts["harness"]["readable"])
        self.assertEqual(facts["harness"]["sessions"], 5)

        # Absent harness root still exits 0 when session root is readable
        with mock.patch.dict(os.environ, {"AGENTIK_HARNESS_STATE": os.path.join(self.tmp, "missing-harness")}):
            code, out_absent, err = self.cli("doctor", "--json")
            self.assertEqual(code, 0, err)
            facts_absent = json.loads(out_absent)
            self.assertTrue(facts_absent["ok"])
            self.assertFalse(facts_absent["harness"]["exists"])
            self.assertEqual(facts_absent["harness"]["sessions"], 0)

    def test_read_only_purity_status_and_report_peek(self):
        def snapshot(root):
            state = []
            for folder, dirs, files in os.walk(root):
                dirs.sort()
                for name in sorted(files):
                    p = os.path.join(folder, name)
                    st = os.stat(p)
                    state.append((p, st.st_size, st.st_mtime_ns))
            return state

        before_harness = snapshot(self.harness_root)
        before_agy = snapshot(self.agy_data)
        code1, _o1, e1 = self.cli("status", *self.hooks())
        code2, _o2, e2 = self.cli("status", "--json", *self.hooks())
        code3, _o3, e3 = self.cli("report", "--peek", *self.hooks())
        self.assertEqual((code1, code2, code3), (0, 0, 0), (e1, e2, e3))
        self.assertEqual(snapshot(self.harness_root), before_harness)
        self.assertEqual(snapshot(self.agy_data), before_agy)

    def test_harness_only_works_when_session_root_absent(self):
        agy_ps = os.path.join(self.tmp, "agy-only.ps")
        with open(agy_ps, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID     ELAPSED COMMAND\n")
            fh.write(" 9001     1       20:00 agy -r %s --model gemini-4-carbon-high\n" % CID_BUSY)
            fh.write(" 9002     1       45:00 agy -r %s\n" % CID_RESPAWN)
            fh.write(" 9003     1       10:00 agy --model gemini-4-neon-high\n")
        hooks = ["--ps", agy_ps, "--now", NOW_ISO]
        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}):
            code, out, err = self.cli("doctor")
            self.assertEqual(code, 0, err)
            self.assertIn("doctor: ok, the harness state root is readable", out)
            code, out_json, err = self.cli("status", "--json", *hooks)
            self.assertEqual(code, 0, err)
            facts = json.loads(out_json)
            self.assertEqual(len(facts["sessions"]), 4)
            self.assertTrue(all(s["host"] == "agy" for s in facts["sessions"]))
            code, out_rep, err = self.cli("report", "--peek", *hooks)
            self.assertEqual(code, 0, err)
            self.assertTrue(out_rep.splitlines()[0].startswith("Observer 12:00 UTC: 4 sessions;"))


CID_PRED = "b1111111-1111-4111-8111-111111111111"
CID_SUCC = "b2222222-2222-4222-8222-222222222222"


class TestAgySuccessorPaste(AgyFixtureMixin, kit.FixtureCase):
    """design/46 section 4.2 row 4: a handed-over predecessor points the owner at its successor."""

    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.beacon = os.path.join(self.repos, "beacon")

    def pred(self, **fields):
        base = dict(workspace=self.beacon, agent_state="idle", mark="RESPAWN", estimated_tokens=318500,
                    ratio=0.91, handover_state="completed", successor_cid=CID_SUCC,
                    handed_over_at=NOW - 2400, updated_at_epoch=NOW - 2400)
        base.update(fields)
        return self.write_meter(CID_PRED, **base)

    def succ(self, **fields):
        base = dict(workspace=self.beacon, agent_state="idle", mark="OK", estimated_tokens=18000,
                    ratio=0.05, predecessor_cid=CID_PRED, updated_at_epoch=NOW - 2380)
        base.update(fields)
        return self.write_meter(CID_SUCC, **base)

    def gather_agy(self, ps_lines=()):
        ps_text = self.ps_text + "\n" + "\n".join(ps_lines)
        sessions, meta = sources.gather(self.session_root, self.relay_root, ps_text, NOW,
                                        harness_root=self.harness_root, agy_data_dir=self.agy_data)
        return {s["sid"]: s for s in sessions if s.get("host") == "agy"}, meta

    def look(self, ps_lines=()):
        sessions, _meta = self.gather_agy(ps_lines)
        return sessions, {sid: verdict.decide(s, NOW) for sid, s in sessions.items()}

    def test_meter_fields_are_read_and_misshapen_ones_dropped(self):
        self.pred(handover_path="/state/p/handover.md", handover_requested_at=NOW - 2410)
        sessions, _ = self.gather_agy()
        meter = sessions[CID_PRED]["meter"]
        self.assertEqual(meter["handover_state"], "completed")
        self.assertEqual(meter["successor_cid"], CID_SUCC)
        self.assertEqual(meter["handover_path"], "/state/p/handover.md")
        self.assertEqual(meter["handed_over_at"], NOW - 2400)
        self.assertEqual(meter["handover_requested_at"], NOW - 2410)
        self.assertEqual(sessions[CID_PRED]["successor"]["cid"], CID_SUCC)
        self.assertFalse(sessions[CID_PRED]["successor"]["exists"])

        self.pred(successor_cid="not-a-cid", predecessor_cid=CID_PRED, handover_path="relative.md",
                  handed_over_at="yesterday", handover_state=7)
        sessions, _ = self.gather_agy()
        meter = sessions[CID_PRED]["meter"]
        self.assertIsNone(meter["successor_cid"])
        self.assertIsNone(meter["predecessor_cid"])
        self.assertIsNone(meter["handover_path"])
        self.assertIsNone(meter["handed_over_at"])
        self.assertIsNone(meter["handover_state"])
        self.assertIsNone(sessions[CID_PRED]["successor"])

        self.pred(successor_cid=CID_PRED)  # a session is never its own successor
        sessions, _ = self.gather_agy()
        self.assertIsNone(sessions[CID_PRED]["successor"])

    def test_respawn_stalled_without_successor_stays_stuck_and_names_the_requested_latch(self):
        self.pred(handover_state="none", successor_cid=None)
        s, vs = self.look([" 8301 1 50:00 agy -r %s" % CID_PRED])
        self.assertEqual(vs[CID_PRED].name, "stuck")
        moves = verdict.moves(s[CID_PRED], vs[CID_PRED], now=NOW)
        self.assertIn("hand over via charter", moves[0]["text"])
        self.assertIsNone(moves[0]["paste"])

        self.pred(handover_state="requested", successor_cid=None, handover_requested_at=NOW - 2410)
        s, v = self.look([" 8301 1 50:00 agy -r %s" % CID_PRED])
        self.assertEqual(v[CID_PRED].name, "stuck")
        moves = verdict.moves(s[CID_PRED], v[CID_PRED], now=NOW)
        self.assertIn("handover requested, no successor", moves[0]["text"])
        self.assertIsNone(moves[0]["paste"])

    def test_successor_parking_uses_the_configured_horizon(self):
        self.pred()
        self.succ()
        for horizon, parked in ((2399, False), (2400, True)):
            with self.subTest(horizon=horizon):
                sessions, _ = sources.gather(
                    self.session_root, self.relay_root, self.ps_text, NOW, horizon=horizon,
                    harness_root=self.harness_root, agy_data_dir=self.agy_data)
                successor = next(s for s in sessions if s["sid"] == CID_SUCC)
                self.assertEqual(successor["parked_for_predecessor"], parked)

    def test_completed_handover_with_unattached_successor_points_you_at_the_successor(self):
        self.pred()
        self.succ()
        s, v = self.look([" 8302 1 50:00 agy -r %s" % CID_PRED])
        self.assertEqual(v[CID_PRED].name, "waiting on you")
        self.assertEqual(v[CID_PRED].why, "handed over at RESPAWN (91%%) to %s" % CID_SUCC[:8])
        self.assertFalse(s[CID_PRED]["successor"]["active"])
        self.assertTrue(s[CID_PRED]["successor"]["exists"])
        moves = verdict.moves(s[CID_PRED], v[CID_PRED], now=NOW)
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0]["text"], "beacon  reached context limit (91%) - open successor session")
        self.assertEqual(moves[0]["paste"], "cd %s && agy -r %s" % (self.beacon, CID_SUCC))
        self.assertEqual(moves[0]["rank"], verdict.RANK["waiting on you"])
        self.assertNotIn(CID_PRED, moves[0]["paste"])

    def test_unattached_successor_surfaces_after_the_predecessor_tab_closed(self):
        self.pred()  # no process carries the predecessor and its stamps are past the quiet window
        s, v = self.look()
        self.assertEqual(v[CID_PRED].name, "waiting on you")
        moves = verdict.moves(s[CID_PRED], v[CID_PRED], now=NOW)
        self.assertEqual(moves[0]["paste"], "cd %s && agy -r %s" % (self.beacon, CID_SUCC))
        self.assertEqual(moves[0]["paste"].count("agy -r"), 1)

    def test_handover_past_the_horizon_is_gone(self):
        self.pred(handed_over_at=NOW - 8 * 3600, updated_at_epoch=NOW - 8 * 3600)
        _s, v = self.look()
        self.assertEqual(v[CID_PRED].name, "gone")

    def test_attached_successor_supersedes_the_predecessor(self):
        self.pred()
        self.succ()
        s, v = self.look([" 8303 1 50:00 agy -r %s" % CID_PRED, " 8304 1 05:00 agy -r %s" % CID_SUCC])
        self.assertTrue(s[CID_PRED]["successor"]["attached"])
        self.assertTrue(s[CID_PRED]["successor"]["active"])
        self.assertEqual(v[CID_PRED].name, "gone")
        self.assertEqual(v[CID_PRED].why, "superseded by %s" % CID_SUCC[:8])
        self.assertIn("a live agy process carries it", v[CID_PRED].evidence[0]["line"])
        self.assertNotEqual(v[CID_SUCC].name, "gone")
        self.assertEqual(verdict.moves(s[CID_PRED], v[CID_PRED], now=NOW), [])  # a gone session asks nothing

    def test_unattended_successor_with_later_stamp_supersedes_and_one_inside_the_settle_does_not(self):
        self.pred()
        self.succ(session_mode="unattended", updated_at_epoch=NOW - 2400 + sources.SUCCESSOR_SETTLE)
        s, v = self.look()
        self.assertFalse(s[CID_PRED]["successor"]["active"])
        self.assertEqual(s[CID_PRED]["successor"]["mode"], "unattended")
        self.assertEqual(v[CID_PRED].name, "waiting on you")

        self.succ(session_mode="unattended", updated_at_epoch=NOW - 600)  # it has worked on its own since
        s, v = self.look()
        self.assertTrue(s[CID_PRED]["successor"]["active"])
        self.assertFalse(s[CID_PRED]["successor"]["attached"])
        self.assertEqual(v[CID_PRED].name, "gone")
        self.assertIn("its own stamp at", v[CID_PRED].evidence[0]["line"])

    def test_unattended_mode_falls_back_to_the_predecessors_handover_mode(self):
        self.pred(handover_mode="unattended")
        self.succ(updated_at_epoch=NOW - 600)
        s, v = self.look()
        self.assertEqual(s[CID_PRED]["successor"]["mode"], "unattended")
        self.assertEqual(v[CID_PRED].name, "gone")

    def user_rows(self, cid, n, start=-2300):
        self.write_transcript(cid, [
            {"step_index": 2 * i, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(start + 100 * i)}
            if i % 2 == 0 else
            {"step_index": 2 * i, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(start + 100 * i), "content": "Ready."}
            for i in range(2 * n)])

    def test_interactive_successor_stays_unattached_on_stamps_alone(self):
        self.pred()
        for mode in ("interactive", None):  # an unknown mode reads as interactive
            # Inside settle window: still unvisited
            self.succ(session_mode=mode, updated_at_epoch=NOW - 2400 + sources.SUCCESSOR_SETTLE)
            s, v = self.look()
            self.assertFalse(s[CID_PRED]["successor"]["active"], mode)
            self.assertFalse(s[CID_SUCC]["successor_visited"], mode)
            self.assertEqual(s[CID_PRED]["successor"]["mode"], "interactive")
            self.assertEqual(v[CID_PRED].name, "waiting on you")
            moves = verdict.moves(s[CID_PRED], v[CID_PRED], now=NOW)
            self.assertEqual(moves[0]["paste"], "cd %s && agy -r %s" % (self.beacon, CID_SUCC))

    def test_interactive_successor_is_active_when_visited_by_pid_or_late_stamp(self):
        # 1. Distinct agy_pid on 1-turn interactive successor -> visited & predecessor superseded
        self.pred(agy_pid=7001)
        self.succ(session_mode="interactive", agy_pid=7002, updated_at_epoch=NOW - 2190)
        self.user_rows(CID_SUCC, 1)  # 1 turn ended at NOW - 2200
        s, v = self.look()
        self.assertTrue(s[CID_PRED]["successor"]["active"])
        self.assertTrue(s[CID_SUCC]["successor_visited"])
        self.assertEqual(v[CID_PRED].name, "gone")
        self.assertEqual(v[CID_PRED].why, "superseded by %s" % CID_SUCC[:8])
        self.assertEqual(v[CID_SUCC].name, "gone")
        self.assertTrue(v[CID_SUCC].why.startswith("finished at "))

        # 2. Meter updated past turn_ended_at + SUCCESSOR_SETTLE without 2nd prompt -> visited
        self.pred(agy_pid=None)
        self.succ(session_mode="interactive", agy_pid=None, updated_at_epoch=NOW - 90)
        s2, v2 = self.look()
        self.assertTrue(s2[CID_PRED]["successor"]["active"])
        self.assertTrue(s2[CID_SUCC]["successor_visited"])
        self.assertEqual(v2[CID_PRED].name, "gone")
        self.assertEqual(v2[CID_SUCC].name, "gone")

    def test_interactive_successor_is_active_after_a_second_user_turn(self):
        self.pred()
        self.succ(session_mode="interactive", updated_at_epoch=NOW - 2190)
        self.user_rows(CID_SUCC, 1)  # the orient-and-park prompt alone (turn ended at NOW - 2200)
        s, v = self.look()
        self.assertEqual(s[CID_PRED]["successor"]["turns"], 1)
        self.assertFalse(s[CID_PRED]["successor"]["active"])
        self.assertEqual(v[CID_PRED].name, "waiting on you")

        self.user_rows(CID_SUCC, 2)  # and the owner's own prompt
        s, v = self.look()
        self.assertEqual(s[CID_PRED]["successor"]["turns"], 2)
        self.assertTrue(s[CID_PRED]["successor"]["active"])
        self.assertTrue(s[CID_SUCC]["successor_visited"])
        self.assertEqual(v[CID_PRED].name, "gone")
        self.assertIn("2 user turns of its own", v[CID_PRED].evidence[0]["line"])

    def test_successor_stamp_without_a_handed_over_time_is_not_use(self):
        self.pred(handed_over_at=None)
        self.succ(session_mode="unattended", updated_at_epoch=NOW - 60)
        s, v = self.look()
        self.assertFalse(s[CID_PRED]["successor"]["active"])
        self.assertEqual(v[CID_PRED].name, "waiting on you")

    def ask_rows(self, at, user=True):
        rows = [{"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(at - 5)}] if user else []
        self.write_transcript(CID_PRED, rows + [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": _iso_offset(at),
             "tool_calls": [{"name": "ask_question", "args": {"questions": []}}]}])

    def test_predecessor_the_owner_kept_using_reads_by_its_other_rules(self):
        self.pred(updated_at_epoch=NOW - 60)
        self.succ()
        ps = [" 8306 1 50:00 agy -r %s" % CID_PRED]
        # The handover turn's own tail, inside the settle: still the handover.
        self.ask_rows(-2400 + sources.SUCCESSOR_SETTLE + 5)
        _s, v = self.look(ps)
        self.assertEqual(v[CID_PRED].why[:11], verdict.HANDED)
        # An open tab's statusline keeps rewriting the meter: not a sign of use.
        self.write_transcript(CID_PRED, [
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": _iso_offset(-2400),
             "content": "Handed over."}])
        s, v = self.look(ps)
        self.assertEqual(v[CID_PRED].why[:11], verdict.HANDED)
        # A question the owner's later prompt raised in the predecessor is not hidden behind the handover.
        self.ask_rows(-300)
        s, v = self.look(ps)
        self.assertEqual(v[CID_PRED].name, "waiting on you")
        self.assertTrue(v[CID_PRED].why.startswith(verdict.SELECTOR), v[CID_PRED].why)
        moves = verdict.moves(s[CID_PRED], v[CID_PRED], now=NOW)
        self.assertIsNone(moves[0]["paste"])
        self.assertIn("resume in its open terminal tab (pid 8306)", moves[0]["text"])

    def test_system_wakeups_on_the_predecessor_are_not_use_but_a_user_prompt_is(self):
        self.pred(updated_at_epoch=NOW - 60)
        self.succ()
        ps = [" 8308 1 50:00 agy -r %s" % CID_PRED]
        handover = {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
                    "created_at": _iso_offset(-2400), "content": "Handed over."}
        # A stale schedule timer, a task notification and a board message land 10 minutes later.
        self.write_transcript(CID_PRED, [handover] + [
            {"step_index": 1 + i, "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-1800 + 30 * i), "content": text}
            for i, text in enumerate(("[scheduled] wake", "task finished", "[swarm] new board message #9"))])
        s, v = self.look(ps)
        self.assertIsNone(s[CID_PRED]["agy_transcript"]["last_user_at"])
        self.assertEqual(v[CID_PRED].why[:11], verdict.HANDED)
        moves = verdict.moves(s[CID_PRED], v[CID_PRED], now=NOW)
        self.assertEqual(moves[0]["paste"], "cd %s && agy -r %s" % (self.beacon, CID_SUCC))

        # The owner's own prompt 10 minutes after the handover yields to the other rules.
        self.write_transcript(CID_PRED, [handover,
            {"step_index": 1, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-1800)},
            {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": _iso_offset(-60),
             "content": "Working on it."}])
        s, v = self.look(ps)
        self.assertEqual(s[CID_PRED]["agy_transcript"]["last_user_at"], NOW - 1800)
        self.assertNotEqual(v[CID_PRED].why[:11], verdict.HANDED)

    def test_predecessor_with_a_pending_approval_or_busy_reads_by_its_other_rules(self):
        self.pred(tool_confirmation_pending=True, updated_at_epoch=NOW - 60)
        _s, v = self.look([" 8307 1 50:00 agy -r %s" % CID_PRED])
        self.assertIn("tool approval pending", v[CID_PRED].why)

        self.pred(agent_state="working", updated_at_epoch=NOW - 60)
        self.write_transcript(CID_PRED, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-90)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": _iso_offset(-60),
             "content": "Working on a new prompt."}])
        _s, v = self.look([" 8307 1 50:00 agy -r %s" % CID_PRED])
        self.assertEqual(v[CID_PRED].name, "busy")

    def test_written_unspawned_handover_names_the_launch_line(self):
        path = "/state/agentik-harness/sessions/%s/handover.md" % CID_PRED
        self.pred(handover_state="written_unspawned", successor_cid=None, handover_path=path)
        s, v = self.look([" 8305 1 50:00 agy -r %s" % CID_PRED])
        self.assertEqual(v[CID_PRED].name, "waiting on you")
        self.assertEqual(v[CID_PRED].why, verdict.UNSPAWNED)
        moves = verdict.moves(s[CID_PRED], v[CID_PRED], now=NOW)
        self.assertEqual(moves[0]["paste"], "cd %s && agy -i 'Read %s and continue'" % (self.beacon, path))

        self.pred(handover_state="written_unspawned", successor_cid=None, handover_path=None)  # nothing written
        _s, v = self.look([" 8305 1 50:00 agy -r %s" % CID_PRED])
        self.assertNotEqual(v[CID_PRED].why, verdict.UNSPAWNED)

    def test_awkward_repo_path_is_quoted_in_the_paste_line(self):
        odd = os.path.join(self.repos, "my repo")
        os.makedirs(odd, exist_ok=True)
        self.pred(workspace=odd)
        s, v = self.look()
        moves = verdict.moves(s[CID_PRED], v[CID_PRED], now=NOW)
        self.assertEqual(moves[0]["paste"], "cd '%s' && agy -r %s" % (odd, CID_SUCC))

    def test_cli_status_and_report_surface_the_successor_read_only(self):
        self.pred()
        self.succ()
        with open(self.ps_path, "a", encoding="utf-8") as fh:
            fh.write(" 9101     1       50:00 agy -r %s\n" % CID_PRED)
        before = sorted((p, os.stat(p).st_mtime_ns) for d, _n, fs in os.walk(self.harness_root)
                        for p in (os.path.join(d, f) for f in fs))
        code, out, err = self.cli("report", "--peek", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertNotIn("cd %s && agy -r %s" % (self.beacon, CID_PRED), out)  # the text report is capped

        code, out_json, err = self.cli("report", "--peek", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        mine = [m for m in json.loads(out_json)["you"] if m.get("sid") == CID_PRED]
        self.assertEqual([m["paste"] for m in mine], ["cd %s && agy -r %s" % (self.beacon, CID_SUCC)])
        self.assertEqual(mine[0]["text"], "beacon/%s  reached context limit (91%%) - open successor session"
                         % CID_PRED[:8])

        code, out_json, err = self.cli("status", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        facts = json.loads(out_json)
        by_sid = {r["sid"]: r for r in facts["sessions"]}
        self.assertEqual(by_sid[CID_PRED]["name"], "waiting on you")
        self.assertTrue(all("paste" not in m for m in facts["moves"]))

        # Once the owner attaches the successor, the predecessor drops out of the live view.
        with open(self.ps_path, "a", encoding="utf-8") as fh:
            fh.write(" 9102     1       01:00 agy -r %s\n" % CID_SUCC)
        code, out_json, err = self.cli("status", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        by_sid = {r["sid"]: r for r in json.loads(out_json)["sessions"]}
        self.assertNotIn(CID_PRED, by_sid)
        self.assertIn(CID_SUCC, by_sid)
        after = sorted((p, os.stat(p).st_mtime_ns) for d, _n, fs in os.walk(self.harness_root)
                       for p in (os.path.join(d, f) for f in fs))
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
