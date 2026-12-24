"""Tests for 0.9.2: visited respawn stubs, finished runs -> DONE, and Auggie host/quota parity."""
import contextlib
import io
import json
import os
import re
import unittest
from unittest import mock

from observer import cli, guard, report, sources, verdict, watch
from tests import kit
from tests._timing import scaled
from tests.test_agy import AgyFixtureMixin, _iso_offset

NOW = kit.NOW
NOW_ISO = kit.NOW_ISO
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def strip_ansi(text):
    return ANSI_RE.sub("", text)


class Terminal(io.StringIO):
    def isatty(self):
        return True


class TestFinishedRunsAndDoneSection(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def test_handover_kind_done_and_closed_interactive_tab_are_gone_even_when_limited(self):
        # 1. handover_kind == "done" -> gone: completed
        cid_done = "c1000000-0000-4000-8000-000000000001"
        self.write_meter(cid_done, workspace=self.alpha, agent_state="idle",
                         handover_kind="done", updated_at_epoch=NOW - 120)

        # 2. Closed interactive tab after finishing a turn, even with exhausted quota -> gone, NOT limited
        cid_closed = "c1000000-0000-4000-8000-000000000002"
        self.write_meter(cid_closed, workspace=self.beacon, agent_state="idle",
                         band="reserve", used_5h=1.0, used_7d=0.98,
                         reset_5h=_iso_offset(1800), updated_at_epoch=NOW - 120)
        self.write_transcript(cid_closed, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-600)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-120), "content": "All done."},
        ])

        # 3. Unvisited interactive 0-turn respawn stub stays alive (keep_headless -> waiting on you)
        cid_stub = "c1000000-0000-4000-8000-000000000003"
        self.write_meter(cid_stub, workspace=self.alpha, agent_state="idle",
                         session_mode="interactive", tags=["agentik", "respawn"],
                         updated_at_epoch=NOW - 2700)
        self.write_transcript(cid_stub, [
            {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2700), "content": "Parked."},
        ])

        sessions, _ = sources.gather(
            os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
            "", NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
        )
        by_sid = {s["sid"]: s for s in sessions}
        v_done = verdict.decide(by_sid[cid_done], NOW)
        self.assertEqual(v_done.name, "gone")
        self.assertEqual(v_done.why, "completed")

        v_closed = verdict.decide(by_sid[cid_closed], NOW)
        self.assertEqual(v_closed.name, "gone")
        self.assertEqual(v_closed.why, "finished at 11:58")

        v_stub = verdict.decide(by_sid[cid_stub], NOW)
        self.assertEqual(v_stub.name, "waiting on you")

    def test_done_section_filters_sorts_caps_at_6_and_preserves_no_color_parity(self):
        sessions = []
        verdicts = {}
        # 8 completed runs + 1 superseded + 1 no-process + 1 child + 1 outside horizon
        for i in range(8):
            sid = "d%07d-0000-4000-8000-000000000000" % (i + 1)
            end_at = NOW - (8 - i) * 60
            sessions.append({
                "sid": sid, "host": "agy" if i % 2 == 0 else "claude",
                "repo_name": "repo%d" % i, "parent_cid": None,
                "ended": end_at, "helpers": [],
            })
            verdicts[sid] = verdict.Verdict("gone", "finished at %s" % verdict.hhmm(end_at), "", [], [])

        for sid, why, extra in (
            ("sup-0001", "superseded by e9a1b3ca", {"ended": NOW - 10}),
            ("nop-0001", "no process carries the sid and no stamp within 30 min", {"ended": NOW - 10}),
            ("kid-0001", "subagent completed", {"parent_cid": "parent-1", "ended": NOW - 10}),
            ("old-0001", "finished at 01:00", {"ended": NOW - 7 * 3600}),
        ):
            base = {"sid": sid, "host": "agy", "repo_name": sid, "parent_cid": None, "helpers": []}
            base.update(extra)
            sessions.append(base)
            verdicts[sid] = verdict.Verdict("gone", why, "", [], [])

        done_rows = watch.done_sessions(sessions, verdicts, NOW, 6 * 3600)
        self.assertEqual(len(done_rows), 6)
        self.assertEqual([s["repo_name"] for s in done_rows], ["repo7", "repo6", "repo5", "repo4", "repo3", "repo2"])

        meta = {"reads": 1, "every": 60, "tools": [], "earlier": [], "all_sessions": sessions, "unicode_ok": True}
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            colored = watch.screen([], verdicts, [], [], None, NOW, meta, 100, True, done=done_rows)
            plain = watch.screen([], verdicts, [], [], None, NOW, meta, 100, False, done=done_rows)
        self.assertEqual([strip_ansi(ln) for ln in colored], plain)
        self.assertIn("DONE", plain)
        done_lines = plain[plain.index("DONE") + 1:]
        self.assertEqual(len(done_lines), 6)
        self.assertIn("repo7", done_lines[0])
        self.assertIn("finished at", done_lines[0])
        for line in colored[colored.index(watch.BOLD + "DONE" + watch.RESET) + 1:]:
            self.assertTrue(line.startswith(watch.DIM_GREY) and line.endswith(watch.RESET), line)


class TestAuggieParityAndQuota(kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.harness_root = os.path.join(self.tmp, "harness")
        os.makedirs(os.path.join(self.harness_root, "statusline"), exist_ok=True)
        os.environ["AGENTIK_HARNESS_STATE"] = self.harness_root
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def write_auggie_meter(self, sid, **fields):
        doc = {
            "session_id": sid,
            "host": "auggie",
            "workspace": self.alpha,
            "model": "Claude Opus 5.5",
            "estimated_tokens": 50000,
            "ceiling_tokens": 140000,
            "mark": "OK",
            "band": "steady",
            "updated_at_epoch": NOW - 60,
        }
        doc.update(fields)
        path = os.path.join(self.harness_root, "statusline", "auggie-%s.json" % sid)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        return path

    def write_auggie_usage(self, **fields):
        doc = {
            "available": True,
            "parsed": True,
            "source": "cli",
            "credits_used": 1700.0,
            "credits_ceiling": 2000.0,
            "credits_remaining": 300.0,
            "used_ratio": 0.85,
            "reset_at": _iso_offset(7200),
            "updated_at_epoch": NOW - 30,
        }
        doc.update(fields)
        path = os.path.join(self.harness_root, "auggie-usage.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        return path

    def test_auggie_process_classification_and_badges(self):
        ps_text = "\n".join([
            "  PID  PPID     ELAPSED COMMAND",
            " 6101     1       05:00 auggie --session-id aug-1 --workspace %s --model claude-opus-5-5" % self.alpha,
            " 6102     1       10:00 /usr/local/bin/auggie",
            " 6103     1       00:05 auggie --help",
            " 6104     1       00:05 auggie --version",
            " 6105     1       00:10 auggie login",
            " 6106     1       00:10 auggie logout",
            " 6107     1       00:10 auggie mcp",
        ])
        rows = {r["pid"]: r for r in sources.processes(ps_text)}
        self.assertTrue(rows[6101]["auggie"])
        self.assertEqual(rows[6101]["sid"], "aug-1")
        self.assertEqual(rows[6101]["cwd"], self.alpha)
        self.assertEqual(rows[6101]["model"], "claude-opus-5-5")
        self.assertTrue(rows[6102]["auggie"])
        self.assertIsNone(rows[6102]["sid"])
        for pid in (6103, 6104, 6105, 6106, 6107):
            self.assertFalse(rows[pid]["auggie"], pid)

        self.assertEqual(report.HOST_STYLE["auggie"], ("\u25b2", "^", "\x1b[38;5;43m"))
        self.assertEqual(report.host_badge({"host": "auggie"}, unicode_ok=True), ("\u25b2", "auggie"))
        self.assertEqual(report.host_badge({"host": "auggie"}, unicode_ok=False), ("^", "auggie"))
        self.assertEqual(report.host_badge({"host": "auggie", "is_script": True}, unicode_ok=True), ("\u25b2", "exec"))

    def test_auggie_meter_lsof_verdicts_moves_and_inspect(self):
        self.write_auggie_meter("aug-busy", workspace=self.alpha, updated_at_epoch=NOW - 30)
        self.write_auggie_meter("aug-idle", workspace=self.beacon, agent_state="idle", updated_at_epoch=NOW - 60)
        self.write_auggie_meter("aug-stuck", workspace=self.beacon, mark="RESPAWN",
                                estimated_tokens=133000, ceiling_tokens=140000, updated_at_epoch=NOW - 2400)
        self.write_auggie_meter("aug-gone", workspace=self.alpha, updated_at_epoch=NOW - 2400)

        ps_text = "\n".join([
            "  PID  PPID     ELAPSED COMMAND",
            " 6201     1       05:00 auggie --session-id aug-busy",
            " 6202     1       10:00 auggie",
            " 6203     1       45:00 auggie --session-id aug-stuck",
        ])

        def fake_guard_run(argv, timeout=guard.TIMEOUT):
            if argv == sources.PS_TTY_ARGV:
                return guard.Result(0, "  PID TTY\n 6201 ttys001\n 6202 ttys002\n 6203 ttys009\n", "")
            if argv[0] == "lsof":
                return guard.Result(0, "p6202\nfcwd\nn%s\n" % self.beacon, "")
            return guard.Result(127, "", "absent")

        with mock.patch.object(guard, "run", side_effect=fake_guard_run):
            sessions, _ = sources.gather(
                os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
                ps_text, NOW, harness_root=self.harness_root, allow_lsof=True,
            )
        by_sid = {s["sid"]: s for s in sessions}

        v_busy = verdict.decide(by_sid["aug-busy"], NOW)
        self.assertEqual(v_busy.name, "busy")

        v_idle = verdict.decide(by_sid["aug-idle"], NOW)
        self.assertEqual(v_idle.name, "idle")
        self.assertEqual(by_sid["aug-idle"]["process"]["pid"], 6202)
        self.assertEqual(by_sid["aug-idle"]["process"]["tty"], "ttys002")

        v_stuck = verdict.decide(by_sid["aug-stuck"], NOW)
        self.assertEqual(v_stuck.name, "stuck")
        self.assertTrue(v_stuck.why.startswith("(c) RESPAWN"))
        m_stuck = verdict.moves(by_sid["aug-stuck"], v_stuck, now=NOW)
        self.assertIn("switch to terminal tab ttys009", m_stuck[0]["text"])

        v_gone = verdict.decide(by_sid["aug-gone"], NOW)
        self.assertEqual(v_gone.name, "gone")

        # `inspect` shows `switch to terminal tab` for idle/busy auggie session with tty
        verdicts = {s["sid"]: verdict.decide(s, NOW) for s in sessions}
        inspect_txt = "\n".join(report.inspect_lines([by_sid["aug-idle"]], verdicts, {}, {}, NOW))
        self.assertIn("Host: auggie", inspect_txt)
        self.assertIn("Next action: switch to terminal tab ttys002", inspect_txt)

        # `watch.screen` shows ▲ auggie and updates legend with ▲ auggie and preserves Visible == NO_COLOR
        live = [s for s in sessions if verdicts[s["sid"]].name != "gone"]
        meta = {"reads": 1, "every": 60, "tools": [], "earlier": [], "all_sessions": sessions, "unicode_ok": True}
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            colored = watch.screen(live, verdicts, m_stuck, [], None, NOW, meta, 120, True)
            plain = watch.screen(live, verdicts, m_stuck, [], None, NOW, meta, 120, False)
        self.assertEqual([strip_ansi(ln) for ln in colored], plain)
        plain_str = "\n".join(plain)
        self.assertIn("\u25b2 auggie", plain_str)
        self.assertIn("hosts: \u273b claude \u00b7 \u2726 agy \u00b7 \u25b2 auggie \u00b7 \u25c8 api \u00b7 \u25c9 local", plain_str)
        self.assertIn("\x1b[38;5;43m", "\n".join(colored))

    def test_auggie_usage_quota_row_parsed_unparsed_and_refresh(self):
        # 1. Parsed auggie-usage.json -> credits + band + reset
        self.write_auggie_usage()
        qs = sources.quotas(self.harness_root, [], NOW)
        aug_q = [q for q in qs if q["id"] == "auggie"][0]
        self.assertEqual(aug_q["band"], "conserve")
        self.assertEqual(report.fmt_quota_metrics(aug_q), "1700/2000 credits (85%) (resets 2h00m)")
        meta = {"reads": 1, "every": 60, "tools": [], "earlier": [], "quotas": qs, "unicode_ok": True}
        screen_lines = watch.screen([], {}, [], [], None, NOW, meta, 100, False)
        screen_txt = "\n".join(screen_lines)
        self.assertIn("USAGE / QUOTA", screen_txt)
        self.assertIn("auggie  conserve  1700/2000 credits (85%) (resets 2h00m)", screen_txt)

        # 2. Unparsed auggie-usage.json -> `? unparsed (run: agentik harness band --refresh --json)`
        self.write_auggie_usage(parsed=False, credits_used=None, credits_ceiling=None,
                                credits_remaining=None, used_ratio=None, reset_at=None)
        qs2 = sources.quotas(self.harness_root, [], NOW)
        aug_q2 = [q for q in qs2 if q["id"] == "auggie"][0]
        self.assertEqual(aug_q2["band"], "?")
        meta2 = {"reads": 1, "every": 60, "tools": [], "earlier": [], "quotas": qs2, "unicode_ok": True}
        screen_txt2 = "\n".join(watch.screen([], {}, [], [], None, NOW, meta2, 100, False))
        self.assertIn("auggie  ?  unparsed (run: agentik harness band --refresh --json)", screen_txt2)

        # 3. Stale auggie-usage.json triggers background refresh via agentik-harness band --refresh --json
        upath = os.path.join(self.harness_root, "auggie-usage.json")
        os.utime(upath, (NOW - 600, NOW - 600))
        args_live = cli.build_parser().parse_args(["watch"])
        run_state = {}
        seen = []

        def fake_refresh(_hroot):
            seen.append(1)
            return True

        with mock.patch.object(sources, "refresh_agy_usage", side_effect=fake_refresh):
            self.assertTrue(watch.maybe_refresh_usage(args_live, self.harness_root, NOW, run_state))
            run_state["refresh_thread"].join(timeout=scaled(scaled(2.0)))
        self.assertEqual(seen, [1])


if __name__ == "__main__":
    unittest.main()
