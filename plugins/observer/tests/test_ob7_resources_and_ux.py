"""Tests for agentik-observer 0.9.0: YOU UX, dimmed CHANGES, compact glyphs, and resource metering."""
import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from observer import cli, guard, report, resources, sources, verdict, watch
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


class TestYouUxAndDimmedChanges(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")
        self.beacon = os.path.join(self.repos, "beacon")

    def test_you_drops_uuid_lineage_uses_plain_english_and_cyan_paste(self):
        cid_pred = "a1111111-0000-4000-8000-000000000001"
        cid_succ = "a2222222-0000-4000-8000-000000000002"
        cid_goal = "a3333333-0000-4000-8000-000000000003"
        cid_stuck = "a4444444-0000-4000-8000-000000000004"

        charter = os.path.join(self.alpha, "history", "sittings", "2026-12-06-2-hq.md")
        self.write_meter(
            cid_pred, workspace=self.alpha, agent_state="idle", mark="RESPAWN",
            ratio=0.91, handover_state="completed", successor_cid=cid_succ,
            handover_path=charter, handed_over_at=NOW - 2400, updated_at_epoch=NOW - 2400,
        )
        self.write_meter(
            cid_succ, workspace=self.alpha, agent_state="idle", mark="OK",
            ratio=0.10, predecessor_cid=cid_pred, updated_at_epoch=NOW - 2380,
        )
        self.write_transcript(cid_goal, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE",
             "created_at": _iso_offset(-900), "content": "/goal Audit beacon"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-280), "model": "gemini-4-carbon-high",
             "tool_calls": [{"name": "read_file", "args": {"Path": os.path.join(self.beacon, "README.md")}}]},
            {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-270), "model": "gemini-4-carbon-high", "content": "Finished."},
        ])
        self.write_meter(
            cid_stuck, workspace=self.beacon, agent_state="idle", mark="RESPAWN",
            ratio=0.95, predecessor_cid=cid_pred, updated_at_epoch=NOW - 2400,
        )
        self.write_transcript(cid_stuck, [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": _iso_offset(-3000)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE",
             "created_at": _iso_offset(-2400), "content": "At respawn."},
        ])

        ps_text = "  PID  PPID     ELAPSED COMMAND\n 9805     1       45:00 agy -r %s\n" % cid_stuck
        sessions, _ = sources.gather(
            os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
            ps_text, NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
        )
        by_sid = {s["sid"]: s for s in sessions}
        verdicts = {s["sid"]: verdict.decide(s, NOW) for s in sessions}
        live = [s for s in sessions if verdicts[s["sid"]].name != "gone"]
        for s in live:
            if s["repo"] == self.beacon:
                s["open_questions"] = ["4. Choose rollout gate"]

        self.assertEqual(verdicts[cid_goal].name, "gone")
        self.assertEqual(verdicts[cid_goal].why, "finished at 11:55")

        moves = cli._moves(live, verdicts, NOW, copy_safe=True)
        texts = "\n".join(m["text"] for m in moves)
        self.assertNotIn(cid_pred[:8], texts)
        self.assertNotIn("2026-12-06-2-hq.md", texts)
        self.assertIn("reached context limit (91%) - open successor session", texts)
        self.assertNotIn("open session to review", texts)
        self.assertIn("open decision #4: Choose rollout gate", texts)
        ask_cmd = "agentik " + "decis" + "ions ask 4"
        qmove = [m for m in moves if "open decision #4" in m["text"]][0]
        self.assertEqual(qmove["paste"], "cd %s && %s" % (self.beacon, ask_cmd))

        # Render watch screen in color and NO_COLOR and assert Visible(Screen) == NO_COLOR
        done_rows = watch.done_sessions(sessions, verdicts, NOW, verdict.config()["horizon"])
        meta = {"reads": 1, "every": 60, "tools": [], "earlier": [], "all_sessions": sessions, "unicode_ok": True}
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}):
            colored = watch.screen(live, verdicts, moves, [], None, NOW, meta, 120, True, done=done_rows)
            plain = watch.screen(live, verdicts, moves, [], None, NOW, meta, 120, False, done=done_rows)
        self.assertEqual([strip_ansi(ln) for ln in colored], plain)
        self.assertIn("DONE", plain)
        self.assertIn("finished at 11:55", "\n".join(plain))

        # Marks: red ✗ for rank==0, yellow ! for rank>=1, standalone 4-space cyan paste line
        colored_str = "\n".join(colored)
        plain_str = "\n".join(plain)
        self.assertIn(watch.RED + "\u2717" + watch.RESET, colored_str)
        self.assertIn(watch.YELLOW + "!" + watch.RESET, colored_str)
        self.assertIn("    " + watch.CYAN_BRIGHT + "cd " + self.beacon + " && " + ask_cmd + watch.RESET, colored_str)
        self.assertIn("\n    cd %s && %s\n" % (self.beacon, ask_cmd), plain_str)

        # Full lineage remains in `inspect`
        inspect_txt = "\n".join(report.inspect_lines([by_sid[cid_stuck]], verdicts, {}, {}, NOW))
        self.assertIn("Lineage: %s -> %s" % (cid_pred[:8], cid_stuck[:8]), inspect_txt)

    def test_dimmed_grey_changes_with_dot_and_host_glyphs(self):
        s_claude = {"sid": "11111111-0000-4000-8000-000000000001", "host": "claude", "repo_name": "alpha"}
        s_agy = {"sid": "22222222-0000-4000-8000-000000000002", "host": "agy", "repo_name": "beacon"}
        s_api = {"sid": "33333333-0000-4000-8000-000000000003", "host": "api", "repo_name": "gamma"}
        s_local = {"sid": "44444444-0000-4000-8000-000000000004", "host": "local", "repo_name": "delta"}
        sessions = [s_claude, s_agy, s_api, s_local]
        v_busy = verdict.Verdict("busy", "working", "", [], [])
        v_wait = verdict.Verdict("waiting on a helper", "1 running subagent", "", [], [])
        verdicts = {s["sid"]: v_busy for s in sessions}
        verdicts[s_agy["sid"]] = v_wait

        before = {s["sid"]: {"verdict": "busy", "why": "working"} for s in sessions}
        appended = [
            {"ts": NOW_ISO, "kind": "session", "session": {"sid": s_agy["sid"], "repo": "beacon"},
             "verdict": "waiting on a helper", "why": "1 running subagent", "level": "", "evidence": []},
            {"ts": NOW_ISO, "kind": "session", "session": {"sid": s_claude["sid"], "repo": "alpha"},
             "verdict": "idle", "why": "ready", "level": "", "evidence": []},
            {"ts": NOW_ISO, "kind": "session", "session": {"sid": s_api["sid"], "repo": "gamma"},
             "verdict": "idle", "why": "ready", "level": "", "evidence": []},
            {"ts": NOW_ISO, "kind": "session", "session": {"sid": s_local["sid"], "repo": "delta"},
             "verdict": "idle", "why": "ready", "level": "", "evidence": []},
        ]
        meta = {"reads": 2, "every": 60, "tools": [], "earlier": [], "unicode_ok": True}
        colored = watch.screen(sessions, verdicts, [], appended, (before, []), NOW, meta, 120, True)
        plain = watch.screen(sessions, verdicts, [], appended, (before, []), NOW, meta, 120, False)
        self.assertEqual([strip_ansi(ln) for ln in colored], plain)

        ch_idx = colored.index(watch.BOLD + "CHANGES" + watch.RESET) + 1
        ch_colored = colored[ch_idx:ch_idx + 4]
        ch_plain = plain[plain.index("CHANGES") + 1:plain.index("CHANGES") + 5]
        for line in ch_colored:
            self.assertTrue(line.startswith(watch.DIM_GREY) and line.endswith(watch.RESET), repr(line))
        joined = "\n".join(ch_plain)
        self.assertIn(" \u00b7 12:00  \u2726 beacon", joined)
        self.assertIn(" \u00b7 12:00  \u273b alpha", joined)
        self.assertIn(" \u00b7 12:00  \u25c8 gamma", joined)
        self.assertIn(" \u00b7 12:00  \u25c9 delta", joined)
        self.assertIn("busy \u2192 waiting on a helper", joined)

        # ASCII fallback under unicode_ok=False
        meta_asc = dict(meta, unicode_ok=False)
        asc = watch.screen(sessions, verdicts, [], appended, (before, []), NOW, meta_asc, 120, False)
        self.assertIn(" . 12:00  + beacon", "\n".join(asc))


class TestCompactGlyphSummary(unittest.TestCase):
    def test_compact_glyph_summary_formats_counts_and_omits_zero_stuck(self):
        sessions = []
        verdicts = {}
        for i in range(8):
            sid = "u%07d-0000-4000-8000-000000000000" % i
            sessions.append({"sid": sid, "repo": "/w/r0", "open_questions": ["1. A", "2. B"] if i == 0 else []})
            verdicts[sid] = verdict.Verdict("waiting on you", "prompt", "", [], [])
        s_h = {"sid": "h0000000-0000-4000-8000-000000000000", "repo": "/w/r1"}
        sessions.append(s_h)
        verdicts[s_h["sid"]] = verdict.Verdict("waiting on a helper", "1 running", "", [], [])
        for j in range(3):
            sid = "b%07d-0000-4000-8000-000000000000" % j
            sessions.append({"sid": sid, "repo": "/w/r2"})
            verdicts[sid] = verdict.Verdict("busy", "working", "", [], [])

        got = report.compact_glyph_summary(sessions, verdicts, [], unicode_ok=True)
        self.assertEqual(got, "\u25c912 \u23f88 \u29d61 \u26962")
        self.assertNotIn("\u2717", got)

        # When stuck > 0, `✗N` appears
        verdicts[sessions[0]["sid"]] = verdict.Verdict("stuck", "error", "", [], [])
        got_stuck = report.compact_glyph_summary(sessions, verdicts, [], unicode_ok=True)
        self.assertEqual(got_stuck, "\u25c912 \u27171 \u23f87 \u29d61 \u26962")

        # Watch header uses compact glyph summary in TTY / compact mode with Visible == NO_COLOR
        meta = {"reads": 1, "every": 60, "tools": [], "earlier": [], "unicode_ok": True, "compact": True}
        with mock.patch.dict(os.environ, {"TZ": "UTC"}):
            colored = watch.screen(sessions, verdicts, [], [], None, NOW, meta, 120, True)
            plain = watch.screen(sessions, verdicts, [], [], None, NOW, meta, 120, False)
        self.assertEqual([strip_ansi(ln) for ln in colored], plain)
        self.assertIn("\u25c912 \u27171 \u23f87 \u29d61 \u26962", plain[0])


class TestResourcesAndCpuTagging(AgyFixtureMixin, kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.setup_agy_roots()
        self.write_usage()
        self.alpha = os.path.join(self.repos, "alpha")

    def test_config_parsing_languages_custom_caches_and_thresholds(self):
        with tempfile.TemporaryDirectory() as tmp:
            global_cfg = os.path.join(tmp, "config.yaml")
            obs_cfg = os.path.join(tmp, "observer.yaml")
            with open(global_cfg, "w", encoding="utf-8") as fh:
                fh.write(
                    "defaults:\n"
                    "  host: agy\n"
                    "resources:\n"
                    "  languages: [go, python]\n"
                    "  disk_warn_free_gb: 120\n"
                    "  disk_crit_free_gb: 40\n"
                    "  cache_warn_gb: 10\n"
                    "  caches:\n"
                    "    - name: bazel\n"
                    "      path: ~/custom-bazel\n"
                    "      clean_cmd: bazel clean --expunge\n"
                    "      warn_gb: 20\n"
                )
            with open(obs_cfg, "w", encoding="utf-8") as fh:
                fh.write(
                    "resources:\n"
                    "  cache_warn_gb: 12\n"
                )
            cfg = resources.load_config([global_cfg, obs_cfg])
            self.assertEqual(cfg["languages"], ["go", "python"])
            self.assertEqual(cfg["disk_warn_free_gb"], 120.0)
            self.assertEqual(cfg["disk_crit_free_gb"], 40.0)
            self.assertEqual(cfg["cache_warn_gb"], 12.0)
            self.assertEqual(len(cfg["caches"]), 1)
            self.assertEqual(cfg["caches"][0]["name"], "bazel")
            self.assertEqual(cfg["caches"][0]["clean_cmd"], "bazel clean --expunge")
            self.assertEqual(cfg["caches"][0]["warn_gb"], 20.0)

    def test_resources_bars_visible_equals_no_color_and_you_cleanup_move(self):
        res_data = {
            "cpu": {"pct": 33.0, "load_1m": 5.3, "cores": 16, "band": "steady"},
            "disk": {"total_gb": 1860.0, "free_gb": 340.0, "used_pct": 82.0, "band": "conserve"},
            "caches": [
                {"name": "go", "label": "go build cache", "gb": 17.4, "bytes": 18683107737,
                 "clean_cmd": "agentik session machine reclaim --dry-run", "warn_gb": 15.0},
            ],
            "config": {"disk_warn_free_gb": 100.0, "disk_crit_free_gb": 50.0, "cache_warn_gb": 15.0},
        }
        moves = resources.resource_moves(res_data)
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0]["rank"], 3)
        self.assertEqual(moves[0]["text"],
                         "disk / go  go build cache is 17.4 GB (340 GB disk free) - preview or run cleanup")
        self.assertEqual(moves[0]["paste"], "agentik session machine reclaim --dry-run")

        # Low free disk without a single huge cache still emits a rank-3 disk move
        low_disk = {
            "cpu": {"pct": 91.0, "load_1m": 14.6, "cores": 16, "band": "reserve"},
            "disk": {"total_gb": 500.0, "free_gb": 42.0, "used_pct": 91.6, "band": "reserve"},
            "caches": [],
            "config": {"disk_warn_free_gb": 100.0, "disk_crit_free_gb": 50.0, "cache_warn_gb": 15.0},
        }
        self.assertEqual(resources.resource_moves(low_disk)[0]["paste"],
                         "agentik session machine reclaim --dry-run")

        meta = {
            "reads": 1, "every": 60, "tools": [], "earlier": [],
            "quotas": [{"label": "claude", "band": "steady", "used_5h_pct": 22.0, "used_7d_pct": 35.0}],
            "resources": res_data, "unicode_ok": True,
        }
        colored = watch.screen([], {}, moves, [], None, NOW, meta, 110, True)
        plain = watch.screen([], {}, moves, [], None, NOW, meta, 110, False)
        self.assertEqual([strip_ansi(ln) for ln in colored], plain)

        plain_str = "\n".join(plain)
        colored_str = "\n".join(colored)
        self.assertLess(plain.index("USAGE / QUOTA"), plain.index("RESOURCES"))
        self.assertLess(plain.index("RESOURCES"), plain.index("YOU"))
        self.assertIn("\u2501" * 3 + "\u2500" * 7, plain_str)
        self.assertIn("\u2501" * 8 + "\u2500" * 2, plain_str)
        self.assertIn("340 GB free / 1.86 TB \u00b7 caches: go 17.4 GB", plain_str)
        self.assertIn(watch.GREEN + "steady" + watch.RESET, colored_str)
        self.assertIn(watch.YELLOW + "conserve" + watch.RESET, colored_str)
        self.assertIn(watch.YELLOW + "!" + watch.RESET, colored_str)
        self.assertIn(watch.CYAN_BRIGHT + "agentik session machine reclaim --dry-run" + watch.RESET, colored_str)

        # Red reserve bar + TERM=dumb ASCII `#`/`-`
        meta_red = dict(meta, resources=low_disk, unicode_ok=False)
        red_colored = watch.screen([], {}, [], [], None, NOW, meta_red, 110, True)
        red_plain = watch.screen([], {}, [], [], None, NOW, meta_red, 110, False)
        self.assertEqual([strip_ansi(ln) for ln in red_colored], red_plain)
        self.assertIn(watch.RED + "reserve" + watch.RESET, "\n".join(red_colored))
        self.assertIn("#" * 9 + "-", "\n".join(red_plain))

    def test_cpu_subtree_tagging_in_gather_watch_and_inspect(self):
        cid = "b7000000-0000-4000-8000-000000000001"
        self.write_meter(cid, workspace=self.alpha, agent_state="working", updated_at_epoch=NOW - 10)
        ps_text = "  PID  PPID     ELAPSED COMMAND\n 9801     1       05:00 agy -r %s\n" % cid
        ps_cpu_text = (
            "  PID  PPID  %CPU COMM\n"
            " 9801     1  12.0 agy\n"
            " 9802  9801  18.0 zsh\n"
            " 9803  9802 210.0 /usr/local/go/bin/go\n"
        )
        rows = sources.parse_ps_cpu(ps_cpu_text)
        sessions, _meta = sources.gather(
            os.path.join(self.tmp, "no-session"), os.path.join(self.tmp, "no-relay"),
            ps_text, NOW, harness_root=self.harness_root, agy_data_dir=self.agy_data,
            allow_lsof=False, ps_cpu_rows=rows,
        )
        by_sid = {s["sid"]: s for s in sessions}
        self.assertEqual(by_sid[cid]["cpu_tag"], "CPU 240% \u00b7 go")
        self.assertEqual(by_sid[cid]["cpu_pct"], 240.0)

        verdicts = {s["sid"]: verdict.decide(s, NOW) for s in sessions}
        live = [s for s in sessions if verdicts[s["sid"]].name != "gone"]

        meta = {"reads": 1, "every": 60, "tools": [], "earlier": [], "unicode_ok": True}
        scr_c = watch.screen(live, verdicts, [], [], None, NOW, meta, 120, True)
        scr_p = watch.screen(live, verdicts, [], [], None, NOW, meta, 120, False)
        self.assertEqual([strip_ansi(ln) for ln in scr_c], scr_p)
        self.assertIn("[CPU 240% \u00b7 go]", "\n".join(scr_p))

        insp = "\n".join(report.inspect_lines([by_sid[cid]], verdicts, {}, {}, NOW))
        self.assertIn("CPU: [CPU 240% \u00b7 go]", insp)

    def test_status_json_includes_resources_in_live_mode_and_cache_uses_guard_write(self):
        fake_res = {
            "cpu": {"pct": 25.0, "load_1m": 4.0, "cores": 16, "band": "steady"},
            "disk": {"total_gb": 1000.0, "free_gb": 200.0, "used_pct": 80.0, "band": "conserve"},
            "caches": [{"name": "go", "label": "go build cache", "gb": 18.0, "bytes": 19327352832,
                        "clean_cmd": "agentik session machine reclaim --dry-run", "warn_gb": 15.0}],
            "config": {"disk_warn_free_gb": 100.0, "disk_crit_free_gb": 50.0, "cache_warn_gb": 15.0},
        }
        with mock.patch.object(sources, "ps_listing", return_value=self.ps_text), \
                mock.patch.object(sources, "ps_ttys", return_value={}), \
                mock.patch.object(sources, "ps_cpu", return_value=[]), \
                mock.patch.object(sources, "lsof_cwds", return_value={}), \
                mock.patch.object(resources, "snapshot", return_value=fake_res):
            code, out_json, err = self.cli("status", "--json", "--now", NOW_ISO)
        self.assertEqual(code, 0, err)
        data = json.loads(out_json)
        self.assertEqual(data["resources"], fake_res)
        self.assertTrue(any(m["repo"] == "disk / go" for m in data["moves"]))
        self.assertTrue(all("paste" not in m for m in data["moves"]))
        # status wrote nothing in observer_state
        self.assertFalse(os.path.exists(self.observer_state))

        # Test guard-protected cache write & fresh read
        cfile = os.path.join(self.observer_state, resources.CACHE_NAME)
        guard.write(cfile, json.dumps({"schema": resources.CACHE_SCHEMA, "at": int(NOW),
                                       "caches": fake_res["caches"]}) + "\n")
        got = resources.read_cache(cfile, NOW + 60)
        self.assertEqual(got, fake_res["caches"])
        self.assertIsNone(resources.read_cache(cfile, NOW + 400))

    def test_apfs_mounted_volume_uses_df_pk_and_invalidates_old_cache_schema(self):
        df_out = (
            "Filesystem     1024-blocks       Used Available Capacity  Mounted on\n"
            "/dev/disk3s7    1948455240   18999784 350890668     6%    /Volumes/GoCache\n"
        )
        # APFS container disk_usage where total - free would falsely report ~1522.9 GB
        fake_container = resources.shutil.disk_usage("/")
        fake_usage = type(fake_container)(1995500000000, 1635200000000, 360300000000)

        def fake_run(argv, timeout=guard.TIMEOUT):
            if argv == ["df", "-Pk", "/Volumes/GoCache"]:
                return guard.Result(0, df_out, "")
            return guard.Result(1, "", "unexpected")

        # Stale cache without schema="agentik.observer.resources/2" must be invalidated immediately
        cfile = os.path.join(self.observer_state, resources.CACHE_NAME)
        guard.write(cfile, json.dumps({
            "at": int(NOW),
            "caches": [{"name": "go", "label": "go build cache", "gb": 1522.9,
                        "bytes": 1635201515520, "clean_cmd": resources.RECLAIM_CMD, "warn_gb": 15.0}],
        }) + "\n")
        self.assertIsNone(resources.read_cache(cfile, NOW + 10))

        with mock.patch.object(resources.os.path, "ismount", side_effect=lambda p: p == "/Volumes/GoCache"), \
                mock.patch.object(resources.shutil, "disk_usage", return_value=fake_usage), \
                mock.patch.object(guard, "run", side_effect=fake_run):
            snap = resources.snapshot(NOW + 10, cfg={"languages": ["go"]}, home=self.tmp,
                                      check_volumes=True, cpath=cfile, allow_bg=False)
        go = [c for c in snap["caches"] if c["name"] == "go"][0]
        self.assertEqual(go["bytes"], 18999784 * 1024)
        self.assertEqual(go["gb"], 18.12)
        self.assertEqual(resources.fmt_gb(go["gb"]), "18.1 GB")

        # When df -Pk fails, fall back to bounded dir walk (never total - free)
        spec = {"name": "go", "paths": [self.alpha], "volume": "/Volumes/GoCache"}
        with mock.patch.object(resources.os.path, "ismount", return_value=True), \
                mock.patch.object(resources.shutil, "disk_usage", side_effect=AssertionError("must not use total-free")), \
                mock.patch.object(guard, "run", return_value=guard.Result(1, "", "df failed")), \
                mock.patch.object(resources, "_dir_size_bounded", return_value=(4096, 2)) as walk:
            self.assertEqual(resources._measure_spec_bytes(spec, quick_only=True), (None, 0))
            self.assertEqual(resources._measure_spec_bytes(spec, quick_only=False), (4096, 2))
            walk.assert_called_once_with([self.alpha])


if __name__ == "__main__":
    unittest.main()
