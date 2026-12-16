"""Tests for UX15 suite and harness CLI surface overhaul (`agentik_term`) and Auggie telemetry fixes."""

import io
import json
import os
import re
import socket
import tempfile
import unittest
from unittest import mock

from agentik_harness import VERSION
from agentik_harness.band import (
    _discover_auggie_bundle_endpoints,
    _key_shape,
    collect_band_snapshot,
    read_auggie_usage,
)
from agentik_harness.cli import main as harness_main
from agentik_harness.doctor import cmd_doctor as harness_cmd_doctor
from agentik_harness.statusline import render_statusline
from agentik_harness.sync import sync_targets
from agentik_suite import apply as suite_apply
from agentik_suite import cli as suite_cli
from agentik_suite import status_screen
from agentik_term import term

SGR_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


class _TTYCollect(io.StringIO):
    """Writable text buffer pretending to be a terminal of fixed columns."""

    def __init__(self, columns=100, tty=True):
        super().__init__()
        self._tty = tty
        self._columns = columns

    def isatty(self):
        return self._tty


def _clean_env(home):
    return {
        "HOME": home,
        "PATH": "/usr/bin:/bin",
        "TERM": "xterm-256color",
        "XDG_CONFIG_HOME": os.path.join(home, ".config"),
        "XDG_STATE_HOME": os.path.join(home, ".local", "state"),
        "XDG_CACHE_HOME": os.path.join(home, ".cache"),
    }


class TestUX15CliSurface(unittest.TestCase):
    def test_global_flags_and_plain_json_refusal_both_front_doors(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _clean_env(tmp)
            # Suite front door: --plain + --json refuses with exit 2
            out, err = io.StringIO(), io.StringIO()
            rc = suite_cli.main(["doctor", "--plain", "--json"], env=env, out=out, err=err)
            self.assertEqual(rc, 2)
            doc = json.loads(out.getvalue())
            self.assertFalse(doc["ok"])
            self.assertEqual(doc["error"]["code"], "two_surfaces")

            # Suite front door accepts --plain, --color, --no-color, --ascii, --accessible, --no-input
            for flag in ("--plain", "--color", "--no-color", "--ascii", "--accessible", "--no-input"):
                out2, err2 = io.StringIO(), io.StringIO()
                rc2 = suite_cli.main(["version", flag], env=env, out=out2, err=err2)
                self.assertEqual(rc2, 0, msg="failed with %s: %s" % (flag, err2.getvalue()))
                self.assertIn(VERSION, out2.getvalue())

            # Harness driver: --plain + --json refuses with exit 2
            out3, err3 = io.StringIO(), io.StringIO()
            rc3 = harness_main(["band", "--plain", "--json"], env=env, out=out3, err=err3)
            self.assertEqual(rc3, 2)
            self.assertIn("--plain", err3.getvalue())

            # Harness driver accepts global surface flags
            for flag in ("--plain", "--ascii", "--accessible", "--no-color", "--no-input"):
                out4, err4 = io.StringIO(), io.StringIO()
                rc4 = harness_main(["help", "sync", flag], env=env, out=out4, err=err4)
                self.assertEqual(rc4, 0, msg="harness help sync failed with %s" % flag)
                self.assertIn("sync", out4.getvalue())

    def test_zero_network_io_on_help_and_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _clean_env(tmp)

            def _boom(*args, **kwargs):
                raise AssertionError("unexpected network/socket call during help/version")

            with mock.patch.object(socket, "create_connection", side_effect=_boom), \
                    mock.patch("urllib.request.urlopen", side_effect=_boom):
                for argv in (
                    ["--help"],
                    ["help"],
                    ["help", "flags"],
                    ["help", "all"],
                    ["help", "doctor"],
                    ["--version"],
                    ["version"],
                ):
                    out, err = io.StringIO(), io.StringIO()
                    rc = suite_cli.main(argv, env=env, out=out, err=err)
                    self.assertEqual(rc, 0, msg="suite %r failed: %s" % (argv, err.getvalue()))

                for argv in (["sync", "--help"], ["band", "--help"], ["help", "exec"]):
                    out, err = io.StringIO(), io.StringIO()
                    rc = harness_main(argv, env=env, out=out, err=err)
                    self.assertEqual(rc, 0, msg="harness %r failed: %s" % (argv, err.getvalue()))

    def test_harness_doctor_exit_grades_json_and_copy_safe_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _clean_env(tmp)
            # 1) Fail case -> exit 1 (never 2!) + copy-safe 4-space fix line (no "(mend:")
            bad_vocab = os.path.join(tmp, ".agentik", "vocabulary.yaml")
            os.makedirs(os.path.dirname(bad_vocab))
            with open(bad_vocab, "w", encoding="utf-8") as fh:
                fh.write(":::invalid\n")
            with mock.patch("agentik_harness.doctor.discover_vocabulary", return_value=bad_vocab), \
                    mock.patch("agentik_harness.doctor.load_vocabulary_spec", side_effect=ValueError("bad yaml")), \
                    mock.patch("agentik_harness.doctor.shutil.which", return_value=None):
                args = type("Args", (), {"json": False, "_env": env, "_global_flags": {"plain": True}})()
                out, err = io.StringIO(), io.StringIO()
                rc = harness_cmd_doctor(args, out, err)
                self.assertEqual(rc, 1)
                rendered = out.getvalue()
                self.assertNotIn("(mend:", rendered)
                self.assertIn("\n    ", rendered)

                # Same under --json preserves exit 1 and emits UTF-8 JSON without ANSI
                args_j = type("Args", (), {"json": True, "_env": env, "_global_flags": {}})()
                out_j, err_j = io.StringIO(), io.StringIO()
                rc_j = harness_cmd_doctor(args_j, out_j, err_j)
                self.assertEqual(rc_j, 1)
                self.assertFalse(SGR_RE.search(out_j.getvalue()))
                parsed = json.loads(out_j.getvalue())
                self.assertTrue(parsed["failed"] >= 1)

            # 2) Unknown probe case (timed out agentik-harness --version, no failures) -> exit 3 and '?'
            fake_bin_dir = os.path.join(tmp, "bin")
            os.makedirs(fake_bin_dir)
            ah_path = os.path.join(fake_bin_dir, "agentik-harness")
            with open(ah_path, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(ah_path, 0o755)
            # Create valid plugin target so agy-plugin passes
            pdir = os.path.join(tmp, ".gemini", "config", "plugins", "agentik-agy")
            os.makedirs(pdir)
            for fname in ("plugin.json", "hooks.json"):
                with open(os.path.join(pdir, fname), "w", encoding="utf-8") as fh:
                    json.dump({"name": "agentik-agy"}, fh)
            import subprocess as sp
            real_run = sp.run

            def fake_run(cmd, *a, **kw):
                if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == ah_path and "--version" in cmd:
                    raise sp.TimeoutExpired(cmd, 5)
                return real_run(cmd, *a, **kw)

            env_u = dict(env, PATH=fake_bin_dir + ":/usr/bin:/bin")
            with mock.patch("agentik_harness.doctor.discover_vocabulary", return_value=None), \
                    mock.patch("agentik_harness.doctor.subprocess.run", side_effect=fake_run):
                args_u = type("Args", (), {"json": False, "_env": env_u, "_global_flags": {"plain": True}})()
                out_u, err_u = io.StringIO(), io.StringIO()
                rc_u = harness_cmd_doctor(args_u, out_u, err_u)
                self.assertEqual(rc_u, 3)
                self.assertIn("?", out_u.getvalue())

                # Verify JSON parity on unknown -> exit 3
                args_uj = type("Args", (), {"json": True, "_env": env_u, "_global_flags": {}})()
                out_uj, err_uj = io.StringIO(), io.StringIO()
                rc_uj = harness_cmd_doctor(args_uj, out_uj, err_uj)
                self.assertEqual(rc_uj, 3)
                self.assertEqual(json.loads(out_uj.getvalue())["unknown"], 1)

    def test_suite_doctor_and_status_grade_exit_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _clean_env(tmp)
            # Suite doctor with an unknown sibling probe -> exit 3 and '?'
            fake_groups = [
                {
                    "name": "harness",
                    "checks": [{"name": "python", "status": "ok", "detail": "3.9.6", "remedy": None}],
                    "one": False,
                    "nocmd": False,
                    "exe": None,
                    "source": None,
                    "suite": True,
                },
                {
                    "name": "foo",
                    "checks": [{"name": "foo", "status": "unknown", "detail": "timed out", "remedy": "agentik foo doctor"}],
                    "one": True,
                    "nocmd": False,
                    "exe": "/usr/local/bin/agentik-foo",
                    "source": None,
                    "suite": False,
                },
            ]
            doc_out = io.StringIO()
            t_plain = term.Term(plain=True, env=env, out=doc_out, err=io.StringIO())
            cmd_obj = mock.MagicMock()
            cmd_obj.t = t_plain
            cmd_obj.opts = {"json": False, "all": False, "host": "agy"}
            cmd_obj.tool = "agentik-harness"
            cmd_obj.env = env
            cmd_obj.lib = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "plugin", "lib"))
            cmd_obj.cwd = tmp

            from agentik_suite import doctor as suite_doctor
            with mock.patch.object(suite_doctor, "read", return_value=(fake_groups, 0, 0, 2, [])), \
                    mock.patch.object(suite_doctor, "home_folder", return_value=tmp):
                rc = suite_doctor.do_doctor(cmd_obj, [])
            self.assertEqual(rc, 3)
            self.assertIn("?", doc_out.getvalue())

            # Suite status --check with unknown watcher -> exit 3
            from agentik_suite import status as suite_status
            st_out = io.StringIO()
            cmd_obj.t = term.Term(plain=True, env=env, out=st_out, err=io.StringIO())
            cmd_obj.opts = {"json": False, "check": True, "ps": None, "now": None, "status_all": False}
            watchers = [{"name": "demo", "match": "demo", "start": "demo", "beat": None, "writer": None}]
            with mock.patch.object(suite_status, "declared", return_value=("cfg", watchers, [])), \
                    mock.patch.object(suite_status, "listing", return_value=None):
                rc_st = suite_status.do_status(cmd_obj, [])
            self.assertEqual(rc_st, 3)
            self.assertIn("?", st_out.getvalue())

    def test_statusline_visible_screen_equals_no_color(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_color = dict(_clean_env(tmp), FORCE_COLOR="1", CLAUDE_PROJECT_DIR=tmp)
            env_nocolor = dict(_clean_env(tmp), NO_COLOR="1", CLAUDE_PROJECT_DIR=tmp)
            payload = {"model": {"display_name": "claude-opus-4-6"}, "workspace": {"current_dir": tmp}}
            screen = render_statusline(payload, host="claude", env=env_color)
            plain = render_statusline(payload, host="claude", env=env_nocolor)
            # Screen carries ANSI, plain has zero SGR, and stripping SGR from Screen == plain
            self.assertTrue(SGR_RE.search(screen))
            self.assertFalse(SGR_RE.search(plain))
            self.assertEqual(SGR_RE.sub("", screen), plain)

    def test_live_region_dec2026_cursor_restore_and_non_tty_suppression(self):
        # TTY Screen: DEC Mode 2026 sync update + cursor hide/restore
        tty_buf = _TTYCollect(columns=100, tty=True)
        mode = term.choose_mode(stdout_tty=True, env={"TERM": "xterm-256color"})
        reg = term.LiveRegion(stream=tty_buf, mode=mode, cursor=True, install_signals=False)
        reg.update("setup", state="active", detail="installing", elapsed="1s")
        reg.clear()
        rendered = tty_buf.getvalue()
        self.assertIn("\033[?2026h", rendered)
        self.assertIn("\033[?2026l", rendered)
        self.assertIn("\033[?25l", rendered)
        self.assertIn("\033[?25h", rendered)

        # Plain / CI / TERM=dumb / accessible: zero cursor hide or DEC 2026
        for env_over in ({"CI": "1"}, {"TERM": "dumb"}, {"AGENTIK_ACCESSIBLE": "1"}):
            buf = _TTYCollect(columns=100, tty=True)
            mode_q = term.choose_mode(
                stdout_tty=True,
                env=env_over,
                accessible=bool(env_over.get("AGENTIK_ACCESSIBLE")),
                accessible_env="AGENTIK_ACCESSIBLE",
            )
            reg_q = term.LiveRegion(stream=buf, mode=mode_q, cursor=True, install_signals=False)
            reg_q.update("setup", state="active", detail="installing")
            reg_q.clear()
            out_q = buf.getvalue()
            self.assertNotIn("\033[?25l", out_q)
            self.assertNotIn("\033[?2026h", out_q)

        # apply.Live wraps term.LiveRegion cleanly
        buf_app = _TTYCollect(columns=100, tty=True)
        fake_cmd = mock.MagicMock()
        fake_cmd.t = term.Term(env={"TERM": "xterm-256color"}, out=io.StringIO(), err=buf_app)
        live = suite_apply.Live(fake_cmd, {"n": 2, "label": "plugin", "command": "echo hi"})
        live.at = None
        live.draw(1.0, [b"done"])
        live.close()
        self.assertIn("\033[?25h", buf_app.getvalue())

    def test_status_screen_no_semicolon_chains_and_empty_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _clean_env(tmp)
            out = io.StringIO()
            t = term.Term(plain=True, env=env, out=out, err=io.StringIO())
            obj = {
                "rows": {
                    "state": "ok",
                    "rows": [{"repo": "demo", "row": "ux1", "level": "S1", "state": "open", "next": {"command": "echo ok"}, "gate": {"id": "g1", "exit": 0}}],
                },
                "antigravity": {"metered_sessions": [], "live_pids": [], "live_conversations": []},
                "sources": [],
                "hand": [],
            }
            status_screen.part(t, obj, "rows", {"status": "agentik status"}, every=True)
            status_screen.antigravity_part(t, obj, every=True)
            txt = out.getvalue()
            self.assertIn("ux1", txt)
            self.assertNotIn("; ", txt)
            self.assertIn("none yet", txt)

    def test_refusal_card_left_rail_on_pty_and_copy_safe_fix(self):
        tty_err = _TTYCollect(columns=80, tty=True)
        tty_out = _TTYCollect(columns=80, tty=True)
        t = term.Term(env={"TERM": "xterm-256color"}, out=tty_out, err=tty_err)
        t.refusal_card(
            label="doctor",
            state="refused",
            why="plugin directory missing",
            fix="agentik harness sync",
            next_command=True,
            err=True,
        )
        raw = tty_err.getvalue()
        plain = SGR_RE.sub("", raw)
        self.assertIn("│", plain)
        self.assertIn("\n    agentik harness sync\n", plain)

    def test_sync_preserves_custom_statusline_and_auggie_never_falls_back_to_gemini(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _clean_env(tmp)
            augment_dir = os.path.join(tmp, ".augment")
            os.makedirs(augment_dir)
            settings_path = os.path.join(augment_dir, "settings.json")
            # Custom non-agentik statusLine is preserved cleanly
            with open(settings_path, "w", encoding="utf-8") as fh:
                json.dump({"statusLine": {"type": "command", "command": "custom-bar"}}, fh)
            sync_targets(host="auggie", repos=[tmp], env=env)
            with open(settings_path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["statusLine"]["command"], "custom-bar")

            # Removing agentik-harness statusLine leaves no statusLine
            saved["statusLine"]["command"] = "/usr/local/bin/agentik-harness statusline --host auggie"
            with open(settings_path, "w", encoding="utf-8") as fh:
                json.dump(saved, fh)
            sync_targets(host="auggie", repos=[tmp], env=env)
            with open(settings_path, encoding="utf-8") as fh:
                cleaned = json.load(fh)
            self.assertNotIn("statusLine", cleaned)

            # band snapshot with host=auggie and unavailable usage keeps bucket='auggie'
            snap = collect_band_snapshot(host="auggie", env=env, cwd=tmp)
            self.assertEqual(snap["band"]["bucket"], "auggie")

    def test_sync_absolute_launcher_legacy_upgrade_and_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _clean_env(tmp)
            cset = os.path.join(tmp, ".claude", "settings.json")
            aset = os.path.join(tmp, ".augment", "settings.json")
            os.makedirs(os.path.dirname(cset), exist_ok=True)
            expected_bin = os.path.join(os.path.abspath(tmp), ".local", "bin", "agentik-harness")
            expected_cmd = "%s statusline --host claude" % expected_bin

            # 1. Default sync writes expanded absolute launcher path (never ~)
            res = sync_targets(host="all", repos=[tmp], env=env)
            self.assertTrue(res["ok"])
            with open(cset, encoding="utf-8") as fh:
                cdoc = json.load(fh)
            self.assertEqual(cdoc["statusLine"]["command"], expected_cmd)
            self.assertNotIn("~/", cdoc["statusLine"]["command"])
            with open(aset, encoding="utf-8") as fh:
                adoc = json.load(fh)
            sess_cmd = adoc["hooks"]["SessionStart"][0]["hooks"][0]["command"]
            self.assertEqual(sess_cmd, "%s hook --host auggie SessionStart" % expected_bin)
            self.assertNotIn("~/", sess_cmd)

            # 2. Pre-rename legacy suite statuslines auto-upgrade instead of preserved_custom
            legacy_cmds = (
                "~/.local/bin/agentik-harness statusline --host claude",
                "/opt/bin/" + "claude-" + "session statusline",
                "/opt/bin/" + "claude-" + "code-session statusline",
                "python3 -m claude_session.statusline",
                "bash ${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh",
            )
            for lcmd in legacy_cmds:
                with open(cset, "w", encoding="utf-8") as fh:
                    json.dump({"statusLine": {"type": "command", "command": lcmd}}, fh)
                r_up = sync_targets(host="claude", repos=[tmp], env=env)
                self.assertEqual(r_up["actions"][0]["status"], "wrote", msg=lcmd)
                with open(cset, encoding="utf-8") as fh:
                    self.assertEqual(json.load(fh)["statusLine"]["command"], expected_cmd)

            # Row qa2-harness-sanitization R7: a command that only holds a word of agentik's is
            # the user's own, kept unless --force (SPEC 5.4, ADR 5)
            for ucmd in ("/usr/local/bin/custom-statusline", "bash ${CLAUDE_PLUGIN_ROOT}/run.sh"):
                with open(cset, "w", encoding="utf-8") as fh:
                    json.dump({"statusLine": {"type": "command", "command": ucmd}}, fh)
                r_keep = sync_targets(host="claude", repos=[tmp], env=env)
                self.assertEqual(r_keep["actions"][0]["status"], "preserved_custom", msg=ucmd)
                with open(cset, encoding="utf-8") as fh:
                    self.assertEqual(json.load(fh)["statusLine"]["command"], ucmd)

            # 3. Truly custom statusLine is preserved unless sync --force is given
            with open(cset, "w", encoding="utf-8") as fh:
                json.dump({"statusLine": {"type": "command", "command": "/opt/other/mybar"}}, fh)
            r_pres = sync_targets(host="claude", repos=[tmp], env=env)
            self.assertEqual(r_pres["actions"][0]["status"], "preserved_custom")

            out_f, err_f = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True):
                rc_f = harness_main(
                    ["sync", "--host", "claude", "--force", "--json", tmp],
                    out=out_f,
                    err=err_f,
                    env=env,
                )
            self.assertEqual(rc_f, 0, err_f.getvalue())
            fdoc = json.loads(out_f.getvalue())
            self.assertEqual(fdoc["actions"][0]["status"], "wrote")
            with open(cset, encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["statusLine"]["command"], expected_cmd)

    def test_auggie_key_scrubbing_user_tier_and_bundle_endpoint_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _clean_env(tmp)
            # 1. _key_shape scrubs /, \, @, and >64 char keys
            long_k = "k" * 70
            email_k = "alice" + "@" + "example.invalid"
            shape = _key_shape({
                "/opt/work/project-alpha": {"lastRun": 1},
                "C:\\win\\project-beta": "ok",
                email_k: {"role": "owner"},
                long_k: 42,
                "normalKey": True,
            })
            self.assertIn("<path>", shape)
            self.assertIn("<redacted_key>", shape)
            self.assertEqual(shape["normalKey"], "bool")
            dumped_shape = json.dumps(shape)
            for leaked in ("/opt/work/project-alpha", "project-beta", email_k, long_k):
                self.assertNotIn(leaked, dumped_shape)

            # 2. legacy-session-import.json workspace path keys never appear in probe_attempts
            aug_home = os.path.join(tmp, ".augment")
            os.makedirs(aug_home, exist_ok=True)
            with open(os.path.join(aug_home, "legacy-session-import.json"), "w", encoding="utf-8") as fh:
                json.dump({"/opt/secret/workspace/repo": {"imported": True}}, fh)
            with open(os.path.join(aug_home, "session.json"), "w", encoding="utf-8") as fh:
                json.dump({"tenantURL": "https://t1.api.augmentcode.invalid", "accessToken": "tok_test_123"}, fh)

            # 3. Fake Node package with symlinked auggie_bin + 2-level .js/.mjs/.cjs files
            pkg_root = os.path.join(tmp, "node_modules", "@augmentcode", "auggie")
            dist_chunks = os.path.join(pkg_root, "dist", "chunks")
            bin_dir = os.path.join(tmp, "bin")
            os.makedirs(dist_chunks, exist_ok=True)
            os.makedirs(bin_dir, exist_ok=True)
            with open(os.path.join(pkg_root, "package.json"), "w", encoding="utf-8") as fh:
                json.dump({"name": "@augmentcode/auggie", "version": "0.0.1"}, fh)
            entry_js = os.path.join(pkg_root, "augment.mjs")
            with open(entry_js, "w", encoding="utf-8") as fh:
                fh.write('#!/usr/bin/env node\nconst p = "/get-models"; const q = "/billing/credits";\n')
            os.chmod(entry_js, 0o755)
            with open(os.path.join(dist_chunks, "usage.cjs"), "w", encoding="utf-8") as fh:
                fh.write('const e1 = "/usage/summary"; const e2 = "get-element"; const e3 = "credit-balance";\n')
            # Level 3 file should not be walked (beyond 2 levels under pkg_root)
            deep_dir = os.path.join(dist_chunks, "too", "deep")
            os.makedirs(deep_dir, exist_ok=True)
            with open(os.path.join(deep_dir, "ignored.js"), "w", encoding="utf-8") as fh:
                fh.write('const deepEp = "/billing/too-deep";\n')

            auggie_link = os.path.join(bin_dir, "auggie")
            os.symlink(entry_js, auggie_link)

            discovered = _discover_auggie_bundle_endpoints(auggie_link)
            self.assertEqual(discovered, ["billing/credits", "credit-balance", "usage/summary"])
            self.assertNotIn("get-models", discovered)
            self.assertNotIn("get-element", discovered)
            self.assertNotIn("billing/too-deep", discovered)

            # 4. Probing: get-models returns user_tier; POST billing/credits gets 405 -> GET 200 JSON
            class FakeHTTPResp:
                def __init__(self, status, body_dict):
                    self.status = status
                    self._raw = json.dumps(body_dict).encode("utf-8")

                def read(self, _n=-1):
                    return self._raw

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            seen_calls = []

            def fake_urlopen(req, timeout=0):
                seen_calls.append((req.full_url, req.get_method(), timeout))
                if req.full_url.endswith("/get-models"):
                    return FakeHTTPResp(200, {"models": [], "user_tier": "pro_tier@ignored!"})
                if req.full_url.endswith("/billing/credits"):
                    if req.get_method() == "POST":
                        return FakeHTTPResp(405, {"error": "method not allowed"})
                    return FakeHTTPResp(200, {"credits_used": 250, "credits_limit": 1000})
                return FakeHTTPResp(404, {})

            env_probe = dict(env, AGENTIK_AUGGIE_BIN=auggie_link, AUGMENT_HOME=aug_home)
            with mock.patch("agentik_harness.band._probe_auggie_cli", return_value=(None, None, [])), \
                    mock.patch("agentik_harness.band.urllib.request.urlopen", side_effect=fake_urlopen):
                res = read_auggie_usage(refresh=True, env=env_probe, now=1796533900.0)

            self.assertTrue(res["parsed"])
            self.assertEqual(res["source"], "live")
            self.assertEqual(res["used_ratio"], 0.25)
            # '@' in user_tier is rejected by sanitizer; test valid tier below too
            self.assertIsNone(res["user_tier"])

            cmds = {a["cmd"]: a for a in res["probe_attempts"]}
            self.assertIn("bundle:endpoints", cmds)
            self.assertEqual(
                cmds["bundle:endpoints"]["key_shape"]["endpoints"],
                ["billing/credits", "credit-balance", "usage/summary"],
            )
            self.assertIn("https:POST /billing/credits", cmds)
            self.assertIn("https:GET /billing/credits", cmds)
            self.assertTrue(cmds["https:GET /billing/credits"]["parsed"])
            self.assertNotIn("/opt/secret/workspace/repo", json.dumps(res))
            self.assertIn("<path>", json.dumps(cmds["local:legacy-session-import.json"]["key_shape"]))
            self.assertTrue(any(
                u.endswith("/billing/credits") and m == "GET" and t == 2.5
                for u, m, t in seen_calls
            ))

            # 5. Valid user_tier from POST /get-models is sanitized to <=24 [A-Za-z0-9_-] chars
            def fake_urlopen_tier(req, timeout=0):
                if req.full_url.endswith("/get-models"):
                    return FakeHTTPResp(200, {"user_tier": "enterprise-plus-2026-tier-extra-long"})
                return FakeHTTPResp(404, {})

            with mock.patch("agentik_harness.band._probe_auggie_cli", return_value=(None, None, [])), \
                    mock.patch("agentik_harness.band.urllib.request.urlopen", side_effect=fake_urlopen_tier):
                res_tier = read_auggie_usage(refresh=True, env=env_probe, now=1796533950.0)
            self.assertEqual(res_tier["user_tier"], "enterprise-plus-2026-tie")
            self.assertEqual(len(res_tier["user_tier"]), 24)
            gm_att = [a for a in res_tier["probe_attempts"] if a["cmd"] == "https:POST /get-models"][0]
            self.assertEqual(gm_att["user_tier"], "enterprise-plus-2026-tie")
            self.assertEqual(gm_att["key_shape"]["user_tier"], "str")


if __name__ == "__main__":
    unittest.main()
