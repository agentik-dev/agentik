"""Tests for agentik-observer 0.8.0: host badges, --collapsed / interactive fold, exec runs, and stale subagents."""
import contextlib
import io
import json
import os
import re
import termios
import unittest
from unittest import mock

from observer import cli, report, sources, verdict, watch
from tests import kit
from tests.test_agy import AgyFixtureMixin, _iso_offset

NOW = kit.NOW
NOW_ISO = kit.NOW_ISO
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class Terminal(io.StringIO):
    def isatty(self):
        return True


def strip_ansi(text):
    return ANSI_RE.sub("", text)


class TestHostBadgesAndParity(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def test_host_badge_unicode_and_ascii_fallbacks(self):
        cases = [
            ({"host": "claude"}, ("\u273b", "claude"), ("*", "claude")),
            ({"host": "claude", "is_script": True}, ("\u273b", "exec"), ("*", "exec")),
            ({"host": "claude", "worker_role": "script"}, ("\u273b", "exec"), ("*", "exec")),
            ({"host": "agy"}, ("\u2726", "agy"), ("+", "agy")),
            ({"host": "agy", "is_script": True}, ("\u2726", "exec"), ("+", "exec")),
            ({"host": "api"}, ("\u25c8", "api"), ("$", "api")),
            ({"host": "local"}, ("\u25c9", "local"), ("o", "local")),
        ]
        for sess, uni_want, asc_want in cases:
            self.assertEqual(report.host_badge(sess, unicode_ok=True), uni_want)
            self.assertEqual(watch.host_badge(sess, unicode_ok=True), uni_want)
            self.assertEqual(report.host_badge(sess, unicode_ok=False), asc_want)
            self.assertEqual(watch.host_badge(sess, unicode_ok=False), asc_want)

        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=False):
            os.environ.pop("LC_ALL", None)
            self.assertTrue(report.unicode_ok())
        with mock.patch.dict(os.environ, {"TERM": "dumb"}):
            self.assertFalse(report.unicode_ok())
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color", "LC_ALL": "C"}):
            self.assertFalse(report.unicode_ok())

    def test_badges_visible_screen_equals_no_color_and_ascii_under_term_dumb(self):
        cid_agy = "a8000000-0000-4000-8000-000000000001"
        cid_worker = "a8000000-0000-4000-8000-000000000002"
        self.write_meter(cid_agy, workspace=self.alpha, agent_state="idle",
                         swarm_active=True, updated_at_epoch=NOW - 40)
        self.write_meter(cid_worker, workspace=self.alpha, parent_cid=cid_agy,
                         worker_name="builder", worker_role="swarm_worker",
                         agent_state="working", updated_at_epoch=NOW - 20)

        hruns = os.path.join(self.harness_root, "runs")
        os.makedirs(hruns, exist_ok=True)
        with open(os.path.join(hruns, "exec-local-9.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.harness.run/1", "run_id": "exec-local-9",
                "pid": 9601, "ppid": 1, "script": "lint.sh", "label": "local-lint",
                "cwd": self.beacon, "repo": self.beacon, "host": "claude",
                "lane": "local", "model": "qwen-local", "parent_sid": None,
                "started_at": _iso_offset(-30), "ended_at": None, "exit_code": None,
            }, fh)
        with open(os.path.join(hruns, "exec-api-9.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.harness.run/1", "run_id": "exec-api-9",
                "pid": 9602, "ppid": 1, "script": "scan.sh", "label": "api-scan",
                "cwd": self.alpha, "repo": self.alpha, "host": "claude",
                "lane": "api", "model": "claude-haiku-4-5", "parent_sid": None,
                "started_at": _iso_offset(-20), "ended_at": None, "exit_code": None, "cost_usd": 0.12,
            }, fh)

        ps_file = os.path.join(self.tmp, "badges.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            fh.write(self.ps_text)
            fh.write(" 9601     1       00:30 claude -p lint\n")
            fh.write(" 9602     1       00:20 claude --bare -p scan\n")
            fh.write(" 9603     1       05:00 agy -r %s\n" % cid_agy)
        hooks = ["--ps", ps_file, "--now", NOW_ISO]

        with mock.patch.dict(os.environ, {"TERM": "xterm-256color", "CI": "",
                                          "CLI_ACCESSIBLE": "", "AGENTIK_OBSERVER_ACCESSIBLE": ""}, clear=False):
            os.environ.pop("LC_ALL", None)
            os.environ.pop("NO_COLOR", None)
            tty_out = Terminal()
            with mock.patch.object(watch, "sleep"), contextlib.redirect_stdout(tty_out):
                self.assertEqual(cli.main(["watch", "--ticks", "1"] + hooks), 0)

            nc_out = Terminal()
            with mock.patch.dict(os.environ, {"NO_COLOR": "1"}), \
                    mock.patch.object(watch, "sleep"), contextlib.redirect_stdout(nc_out):
                self.assertEqual(cli.main(["watch", "--ticks", "1"] + hooks), 0)

            plain_tty = Terminal()
            with mock.patch.object(watch, "sleep"), contextlib.redirect_stdout(plain_tty):
                self.assertEqual(cli.main(["watch", "--plain", "--ticks", "1"] + hooks), 0)

            self.assertIn("\x1b[38;5;208m", tty_out.getvalue())
            self.assertIn("\x1b[38;5;75m", tty_out.getvalue())
            self.assertIn("\x1b[38;5;141m", tty_out.getvalue())
            self.assertIn("\x1b[38;5;114m", tty_out.getvalue())
            self.assertIsNone(re.search(r"\x1b\[[0-9;]*m", nc_out.getvalue()))
            self.assertNotIn("\x1b", plain_tty.getvalue())
            self.assertEqual(strip_ansi(tty_out.getvalue()), strip_ansi(nc_out.getvalue()))
            self.assertEqual(strip_ansi(tty_out.getvalue()), plain_tty.getvalue())

            plain = plain_tty.getvalue()
            for expected in ("\u273b claude", "\u2726 agy", "\u25c8 api", "\u25c9 local", "\u25be",
                             "hosts: \u273b claude \u00b7 \u2726 agy \u00b7 \u25c8 api \u00b7 \u25c9 local"):
                self.assertIn(expected, plain)

            # `status` table parity and badges
            sessions, meta = self.gather()
            del sessions, meta
            code, status_txt, err = self.cli("status", *hooks)
            self.assertEqual(code, 0, err)
            for expected in ("\u273b claude", "\u2726 agy", "\u25c8 api", "\u25c9 local",
                             "hosts: \u273b claude \u00b7 \u2726 agy \u00b7 \u25c8 api \u00b7 \u25c9 local"):
                self.assertIn(expected, status_txt)

            sessions_g, verdicts_g, meta_g = cli.look(cli.build_parser().parse_args(["status"] + hooks), NOW)
            live_g = [s for s in sessions_g if verdicts_g[s["sid"]].name != "gone"]
            t_color = report.table(live_g, verdicts_g, NOW, meta_g["agents"], all_sessions=sessions_g, color=True)
            t_plain = report.table(live_g, verdicts_g, NOW, meta_g["agents"], all_sessions=sessions_g, color=False)
            self.assertEqual([strip_ansi(line) for line in t_color], t_plain)

        # TERM=dumb falls back to ASCII badges and fold indicators
        with mock.patch.dict(os.environ, {"TERM": "dumb"}):
            code, dumb_watch, err = self.cli("watch", "--ticks", "1", *hooks)
            self.assertEqual(code, 0, err)
            for ascii_tok in ("* claude", "+ agy", "$ api", "o local",
                              "hosts: * claude | + agy | $ api | o local"):
                self.assertIn(ascii_tok, dumb_watch)
            for uni_tok in ("\u273b", "\u2726", "\u25c8", "\u25c9", "\u25be", "\u25b8"):
                self.assertNotIn(uni_tok, dumb_watch)


class TestCollapseAndInteractiveKeys(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def _hierarchy_fixture(self):
        cid_coord = "c9000000-0000-4000-8000-000000000001"
        cid_w_live = "c9000000-0000-4000-8000-000000000002"
        cid_w_done = "c9000000-0000-4000-8000-000000000003"
        cid_solo = "c9000000-0000-4000-8000-000000000004"
        self.write_meter(cid_coord, workspace=self.alpha, agent_state="idle",
                         swarm_active=True, updated_at_epoch=NOW - 40)
        self.write_meter(cid_w_live, workspace=self.alpha, parent_cid=cid_coord,
                         worker_name="worker-one", worker_role="swarm_worker",
                         agent_state="working", updated_at_epoch=NOW - 20)
        self.write_meter(cid_w_done, workspace=self.alpha, parent_cid=cid_coord,
                         worker_name="worker-done", worker_role="swarm_worker",
                         agent_state="idle", updated_at_epoch=NOW - 200)
        swarm_dir = os.path.join(self.agy_data, "brain", cid_coord, ".system_generated", "swarm")
        os.makedirs(swarm_dir, exist_ok=True)
        with open(os.path.join(swarm_dir, "members.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "members": {
                    "coordinator": {"conversation_id": cid_coord, "role": "coordinator", "phase": "RUNNING", "killed": False},
                    "worker-one": {"conversation_id": cid_w_live, "role": "worker", "phase": "RUNNING", "killed": False},
                    "worker-done": {"conversation_id": cid_w_done, "role": "worker", "phase": "KILLED", "killed": True},
                },
            }, fh)
        self.write_meter(cid_solo, workspace=self.beacon, agent_state="working", updated_at_epoch=NOW - 15)
        ps_file = os.path.join(self.tmp, "fold.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID     ELAPSED COMMAND\n")
            fh.write(" 9701     1       10:00 agy -r %s\n" % cid_coord)
            fh.write(" 9702     1       05:00 agy -r %s\n" % cid_solo)
        hooks = ["--ps", ps_file, "--now", NOW_ISO]
        return cid_coord, cid_w_live, cid_w_done, cid_solo, hooks

    def test_collapsed_flag_in_status_and_watch_and_attention_auto_expand(self):
        cid_coord, cid_w_live, _cid_w_done, _cid_solo, hooks = self._hierarchy_fixture()
        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay"),
                                          "TERM": "xterm-256color"}):
            code, out_st, err = self.cli("status", "--collapsed", *hooks)
            self.assertEqual(code, 0, err)
            self.assertNotIn("@worker-one", out_st)
            self.assertIn("\u25b8 children: 1 working, 1 completed", out_st)

            with mock.patch.object(watch, "sleep"):
                code, out_w, err = self.cli("watch", "--collapsed", "--ticks", "1", *hooks)
            self.assertEqual(code, 0, err)
            self.assertNotIn("@worker-one", out_w)
            self.assertIn("\u25b8 \u2726 agy", out_w)
            self.assertIn("[+1 child]", out_w)

            # If a child needs attention (`stuck`), `--collapsed` auto-expands so blockers are never hidden!
            self.write_transcript(cid_w_live, [
                {"step_index": 0, "type": "PLANNER_RESPONSE", "status": "DONE",
                 "created_at": _iso_offset(-2400),
                 "tool_calls": [{"name": "run_command", "args": {"CommandLine": "make test"}}]},
                {"step_index": 1, "type": "GENERIC", "status": "RUNNING", "created_at": _iso_offset(-2390)},
            ])
            with mock.patch.object(watch, "sleep"):
                code, out_attn, err = self.cli("watch", "--collapsed", "--ticks", "1", *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn("@worker-one", out_attn)
            self.assertIn("\u25be \u2726 agy", out_attn)

            # And if explicitly collapsed via row_overrides, highlights `[! 1 needing attention, +1]`
            args = cli.build_parser().parse_args(["watch", "--collapsed"] + hooks)
            sessions, verdicts, meta = cli.look(args, NOW)
            live = [s for s in sessions if verdicts[s["sid"]].name != "gone"]
            view = watch.ViewState(expanded_all=False, interactive=True, cursor_sid=cid_coord)
            view.row_overrides[cid_coord] = False
            lines = watch.screen(
                live, verdicts, [], [], None, NOW,
                {"reads": 1, "every": 60, "tools": [], "all_sessions": sessions, "view": view, "unicode_ok": True},
                120, False,
            )
            joined = "\n".join(lines)
            self.assertNotIn("@worker-one", joined)
            self.assertIn("[! 1 needing attention, +1]", joined)

    def test_view_state_key_transitions_and_cached_instant_redraw_via_read_key(self):
        cid_coord, cid_w_live, cid_w_done, cid_solo, hooks = self._hierarchy_fixture()
        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay"),
                                          "TERM": "xterm-256color"}):
            # Pure state transitions via ViewState
            view = watch.ViewState(expanded_all=True, interactive=True)
            vis = [cid_coord, cid_solo]
            with_kids = [cid_coord]
            self.assertEqual(view.apply_key(" ", vis, with_kids), "redraw")
            self.assertFalse(view.expanded_all)
            self.assertEqual(view.apply_key("j", vis, with_kids), "redraw")
            self.assertEqual(view.cursor_sid, cid_coord)
            self.assertEqual(view.apply_key("j", vis, with_kids), "redraw")
            self.assertEqual(view.cursor_sid, cid_solo)
            self.assertEqual(view.apply_key("k", vis, with_kids), "redraw")
            self.assertEqual(view.cursor_sid, cid_coord)
            self.assertEqual(view.apply_key("\r", vis, with_kids), "redraw")
            self.assertTrue(view.is_expanded(cid_coord))
            self.assertEqual(view.apply_key("1", vis, with_kids), "redraw")
            self.assertFalse(view.is_expanded(cid_coord))
            self.assertEqual(view.apply_key("d", vis, with_kids), "redraw")
            self.assertTrue(view.show_done_children)
            self.assertEqual(view.apply_key("r", vis, with_kids), "refresh")
            self.assertEqual(view.apply_key("q", vis, with_kids), "quit")

            # End-to-end watch.run with injected read_key: verifies 0 re-gathers on UI-only toggles
            keys = iter([" ", "d", " ", "r", "q"])
            look_calls = []
            real_look = cli.look

            def spy_look(a, n):
                look_calls.append(1)
                return real_look(a, n)

            args = cli.build_parser().parse_args(["watch", "--every", "60"] + hooks)
            out_buf = Terminal()
            with mock.patch.object(cli, "look", side_effect=spy_look), \
                    mock.patch.object(watch, "sleep"), \
                    mock.patch.object(watch, "width", return_value=100), \
                    contextlib.redirect_stdout(out_buf):
                rc = watch.run(args, read_key=lambda _rem: next(keys, "q"))
            self.assertEqual(rc, 0)
            # Only 2 reads: initial tick + forced `r` refresh! (` `, `d`, ` ` used cached snapshot!)
            self.assertEqual(len(look_calls), 2)
            rendered = strip_ansi(out_buf.getvalue())
            self.assertIn("[space] fold all \u00b7 [j/k+enter] fold one \u00b7 [d] done \u00b7 [r] refresh \u00b7 [q] quit",
                          rendered)
            self.assertIn("@worker-done (%s)" % cid_w_done[:8], rendered)
            self.assertIn("@worker-one (%s)" % cid_w_live[:8], rendered)

    def test_termios_cbreak_saved_and_restored_on_quit_and_ctrl_c(self):
        _c, _w1, _w2, _s, hooks = self._hierarchy_fixture()
        args = cli.build_parser().parse_args(["watch", "--every", "60"] + hooks)
        fake_stdin = Terminal()
        fake_stdin.fileno = lambda: 999
        saved = ["saved-termios"]
        restored = []
        setcbreak_calls = []
        real_os_read = os.read

        def fake_read(fd, n):
            if fd == 999:
                return b"q"
            return real_os_read(fd, n)

        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}), \
                mock.patch("sys.stdin", fake_stdin), \
                mock.patch.object(watch.termios, "tcgetattr", return_value=saved), \
                mock.patch.object(watch.termios, "tcsetattr", side_effect=lambda fd, when, attr: restored.append((fd, when, attr))), \
                mock.patch.object(watch.tty, "setcbreak", side_effect=lambda fd: setcbreak_calls.append(fd)), \
                mock.patch.object(watch.select, "select", return_value=([999], [], [])), \
                mock.patch.object(watch.os, "read", side_effect=fake_read), \
                contextlib.redirect_stdout(Terminal()):
            rc = watch.run(args)
        self.assertEqual(rc, 0)
        self.assertEqual(setcbreak_calls, [999])
        self.assertEqual(restored, [(999, termios.TCSADRAIN, saved)])

        restored.clear()
        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}), \
                mock.patch("sys.stdin", fake_stdin), \
                mock.patch.object(watch.termios, "tcgetattr", return_value=saved), \
                mock.patch.object(watch.termios, "tcsetattr", side_effect=lambda fd, when, attr: restored.append((fd, when, attr))), \
                mock.patch.object(watch.tty, "setcbreak"), \
                mock.patch.object(watch.select, "select", side_effect=KeyboardInterrupt), \
                contextlib.redirect_stdout(Terminal()):
            rc2 = watch.run(args)
        self.assertEqual(rc2, 0)
        self.assertEqual(restored, [(999, termios.TCSADRAIN, saved)])


class TestExecRunsAndStaleSubagents(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.harness_repo = os.path.join(self.repos, "agentik-harness")
        os.makedirs(os.path.join(self.harness_repo, ".git"), exist_ok=True)
        self.alpha = os.path.join(self.repos, "alpha")

    def test_completed_exec_runs_are_gone_while_running_and_failed_stay_live_with_label(self):
        hruns = os.path.join(self.harness_root, "runs")
        os.makedirs(hruns, exist_ok=True)
        # 1. Cleanly completed exec run (state="done", exit_code=0, dead pid) -> MUST be gone!
        with open(os.path.join(hruns, "exec-202.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.harness.run/1", "run_id": "exec-202",
                "pid": 99901, "ppid": 1, "script": "smoke.sh", "label": "opus-exec-done",
                "cwd": self.harness_repo, "repo": self.harness_repo, "host": "claude",
                "state": "done", "started_at": _iso_offset(-120), "ended_at": _iso_offset(-30),
                "exit_code": 0, "cost_usd": 0.03,
            }, fh)
        # 2. Cleanly completed exec run with exit_code=None and state="done", dead pid -> ALSO gone!
        with open(os.path.join(hruns, "exec-203.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.harness.run/1", "run_id": "exec-203",
                "pid": 99902, "ppid": 1, "script": "smoke2.sh", "label": "opus-exec-done-null",
                "cwd": self.harness_repo, "repo": self.harness_repo, "host": "claude",
                "state": "done", "started_at": _iso_offset(-100), "ended_at": None,
                "exit_code": None,
            }, fh)
        # 3. Active running exec run -> busy, named with label `agentik-harness/opus-exec-smoke`
        with open(os.path.join(hruns, "exec-204.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.harness.run/1", "run_id": "exec-204",
                "pid": 9801, "ppid": 1, "script": "smoke3.sh", "label": "opus-exec-smoke",
                "cwd": self.harness_repo, "repo": self.harness_repo, "host": "claude",
                "state": "running", "started_at": _iso_offset(-40), "ended_at": None, "exit_code": None,
            }, fh)
        # 4. Failed exec run (exit_code=1) -> stuck, named `agentik-harness/opus-exec-fail`
        with open(os.path.join(hruns, "exec-205.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema": "agentik.harness.run/1", "run_id": "exec-205",
                "pid": 99903, "ppid": 1, "script": "smoke4.sh", "label": "opus-exec-fail",
                "cwd": self.harness_repo, "repo": self.harness_repo, "host": "claude",
                "state": "done", "started_at": _iso_offset(-90), "ended_at": _iso_offset(-20),
                "exit_code": 1,
            }, fh)

        ps_file = os.path.join(self.tmp, "exec.ps")
        with open(ps_file, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID     ELAPSED COMMAND\n")
            fh.write(" 9801     1       00:40 claude -p smoke\n")
        hooks = ["--ps", ps_file, "--now", NOW_ISO]

        with mock.patch.dict(os.environ, {"AGENTIK_SESSION_STATE": os.path.join(self.tmp, "no-session"),
                                          "AGENTIK_RELAY_STATE": os.path.join(self.tmp, "no-relay")}):
            code, out_json, err = self.cli("status", "--json", *hooks)
            self.assertEqual(code, 0, err)
            live_by_sid = {s["sid"]: s for s in json.loads(out_json)["sessions"]}
            self.assertNotIn("exec-202", live_by_sid)
            self.assertNotIn("exec-203", live_by_sid)
            self.assertIn("exec-204", live_by_sid)
            self.assertEqual(live_by_sid["exec-204"]["name"], "busy")
            self.assertIn("exec-205", live_by_sid)
            self.assertEqual(live_by_sid["exec-205"]["name"], "stuck")

            # `--all` and `inspect --all` still include completed exec runs
            code, all_json, err = self.cli("status", "--all", "--json", *hooks)
            self.assertEqual(code, 0, err)
            all_by_sid = {s["sid"]: s for s in json.loads(all_json)["sessions"]}
            self.assertEqual(all_by_sid["exec-202"]["name"], "gone")
            self.assertEqual(all_by_sid["exec-202"]["why"], "exec run completed")
            self.assertEqual(all_by_sid["exec-203"]["name"], "gone")

            code, out_insp, err = self.cli("inspect", "opus-exec-done", "--all", *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn("Session: exec-202", out_insp)

            # `watch` SESSIONS uses `agentik-harness/opus-exec-smoke` (never `exec-204` or `exec-202`)
            with mock.patch.object(watch, "sleep"):
                code, out_watch, err = self.cli("watch", "--ticks", "1", *hooks)
            self.assertEqual(code, 0, err)
            self.assertIn("agentik-harness/opus-exec-smoke", out_watch)
            self.assertIn("agentik-harness/opus-exec-fail", out_watch)
            self.assertNotIn("exec-202", out_watch)
            self.assertNotIn("exec-204", out_watch)

    def test_stale_and_handover_requested_subagents_clear_as_gone(self):
        cid_parent = "e1000000-0000-4000-8000-000000000010"
        cid_req = "23c1f996-0000-4000-8000-000000000011"
        cid_quiet = "34a83bb7-0000-4000-8000-000000000012"
        cid_ask = "45b94cc8-0000-4000-8000-000000000013"

        self.write_meter(cid_parent, workspace=self.alpha, agent_state="idle", updated_at_epoch=NOW - 60)
        # Subagent 1: no turn_ended_at, RESPAWN + handover_state="requested" -> gone (not stuck: context!)
        self.write_meter(cid_req, workspace=self.alpha, parent_cid=cid_parent,
                         worker_role="subagent", worker_name="auditor",
                         agent_state="idle", mark="RESPAWN", zone="RESPAWN",
                         handover_state="requested", ratio=0.92, updated_at_epoch=NOW - 120)
        self.write_transcript(cid_req, [
            {"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-300), "content": "[Message] sender=%s" % cid_parent},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-120), "tool_calls": [{"name": "read_file", "args": {"Path": "a.py"}}]},
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": _iso_offset(-119)},
        ])

        # Subagent 2: no turn_ended_at, RESPAWN, quiet > 30m -> gone (not stuck: context!)
        self.write_meter(cid_quiet, workspace=self.alpha, parent_cid=cid_parent,
                         worker_role="subagent", worker_name="researcher",
                         agent_state="idle", mark="RESPAWN", zone="RESPAWN",
                         ratio=0.95, updated_at_epoch=NOW - 2400)
        self.write_transcript(cid_quiet, [
            {"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-2500), "content": "[Message] sender=%s" % cid_parent},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2400), "tool_calls": [{"name": "read_file", "args": {"Path": "b.py"}}]},
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": _iso_offset(-2399)},
        ])

        # Subagent 3: open ask_question -> still waiting on you (never silently dropped)
        self.write_meter(cid_ask, workspace=self.alpha, parent_cid=cid_parent,
                         worker_role="subagent", worker_name="asker",
                         agent_state="idle", updated_at_epoch=NOW - 2400)
        self.write_transcript(cid_ask, [
            {"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
             "created_at": _iso_offset(-2500), "content": "[Message] sender=%s" % cid_parent},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2400),
             "tool_calls": [{"name": "ask_question", "args": {"questions": []}}]},
        ])

        sessions, _meta = sources.gather(
            os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
            "", NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
        )
        by_sid = {s["sid"]: s for s in sessions}
        for cid in (cid_req, cid_quiet):
            v = verdict.decide(by_sid[cid], NOW)
            self.assertEqual(v.name, "gone", (cid, v))
            self.assertEqual(v.why, "subagent completed")
        v_ask = verdict.decide(by_sid[cid_ask], NOW)
        self.assertEqual(v_ask.name, "waiting on you")


if __name__ == "__main__":
    unittest.main()
