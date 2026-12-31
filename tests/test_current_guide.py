"""Check the onboarding examples against local launchers without starting a host."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GUIDE = (ROOT / "docs/docs/tools/current.md").read_text(encoding="utf-8")


HOSTS = ("claude", "codex", "agy", "auggie")


def launcher_env(home, **extra):
    # The launcher prefers system Python even when another python3 is on PATH.
    return {"HOME": str(home), "PATH": str(home) + ":/usr/bin:/bin",
            "AGENTIK_PYTHON": sys.executable, "PYTHONDONTWRITEBYTECODE": "1", **extra}


class CurrentGuide(unittest.TestCase):
    def test_plugin_table_matches_components(self):
        plugins = {row.split("\t")[0] for row in (ROOT / "components.tsv").read_text().splitlines()
                   if "\tplugins/" in row}
        rows = re.findall(r"^\| (\w+) \| `[^\n]+` \|", GUIDE.split("| Plugin |")[1], re.M)
        self.assertCountEqual([name.lower() for name in rows], plugins)

    def preview(self, command, *extra):
        self.assertIn(command, GUIDE)
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            tools = home / "bin"
            tools.mkdir()
            for name in ("git", "dirname", "readlink", "sh"):
                (tools / name).symlink_to(shutil.which(name))
            (tools / "python3").symlink_to(sys.executable)
            # Invoke only fixed preview commands. Never execute prose from the guide.
            program, *args = command.split()
            if program == "agentik":
                plugin = args.pop(0)
                program = f"plugins/{plugin}/plugin/bin/agentik-{plugin}"
            return subprocess.run([ROOT / program, *args, *extra], cwd=home, timeout=20,
                                  env=launcher_env(home, PATH=str(tools)),
                                  capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def test_recovery_exercise_uses_only_its_temporary_checkout(self):
        command = "python3 plugins/session/scripts/demo-recovery"
        self.assertIn(command, GUIDE)
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            handoff = home / "caller.json"
            handoff.write_bytes(b"caller data")
            for host in HOSTS:
                exe = home / host
                exe.write_text('#!/bin/sh\ntouch "$HOME/started"\nexit 1\n')
                exe.chmod(0o755)
            before = set(home.iterdir())
            env = launcher_env(home, AGENTIK_HANDOFF=str(handoff), AGENTIK_CHAIN="caller",
                               AGENTIK_CHAIN_GEN="7", XDG_STATE_HOME=str(home), TMPDIR=str(home))
            result = subprocess.run([sys.executable, ROOT / command.split()[1]], cwd=home,
                                    env=env, timeout=60, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            for phrase in ("missing handoff", "differs from its committed blob",
                           "do not repeat", "reported it stopped"):
                self.assertIn(phrase, result.stdout)
            self.assertEqual(handoff.read_bytes(), b"caller data")
            self.assertEqual(set(home.iterdir()), before)

    def test_setup_can_plan_with_blocked_host(self):
        command = "./plugins/harness/setup --host claude --dry-run"
        self.assertIn(command, (ROOT / "README.md").read_text())
        result = self.preview(command, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertTrue(plan["ok"] and plan["dry_run"])
        self.assertCountEqual(plan["plugins"], ["session", "decisions", "agents"])
        self.assertIn(("claude", "blocked"), [(s["subject"], s["state"]) for s in plan["steps"]])

    def test_codex_preview_is_not_readiness(self):
        preview = self.preview("agentik session run --harness codex --dry-run")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn("codex", preview.stdout)
        check = self.preview("agentik session run --harness codex --unattended --diagnose")
        self.assertNotEqual(check.returncode, 0)
        self.assertFalse(json.loads(check.stdout)["prelaunch"])

    def test_strict_setup_check_does_not_apply(self):
        for host in ("claude", "agy", "auggie", "all"):
            with self.subTest(host=host):
                result = self.preview("./plugins/harness/setup",
                                      "--host", host, "--check", "--json")
                self.assertEqual(result.returncode, 1, result.stderr)
                doc = json.loads(result.stdout)
                self.assertFalse(doc["ok"])
                self.assertTrue(doc["dry_run"])
                self.assertCountEqual(doc["blocked"], doc["hosts"])

    def test_supervised_preview_distinguishes_driver_and_charter(self):
        for host in HOSTS:
            with self.subTest(host=host):
                result = self.preview(f"agentik session run --harness {host} --preview")
                self.assertEqual(result.returncode, 1, result.stderr)
                doc = json.loads(result.stdout)
                self.assertEqual(doc["readiness"], "blocked")
                self.assertEqual(doc["next"], doc["blockers"][0])
                self.assertIn(f"Check the {host} executable", " ".join(doc["blockers"]))
                self.assertIsNone(doc["executable"])
                self.assertEqual(doc["guards"], "unknown")
                self.assertEqual(doc["protections"]["trust"], "unknown")
                if host == "claude":
                    self.assertEqual(doc["profile"], "starter")
                    self.assertEqual(doc["rotation"], "disabled")
                if host == "codex":
                    self.assertEqual(doc["protections"]["hooks"], "missing")
                    self.assertEqual(doc["protections"]["policy"], "missing")
                if host in ("agy", "auggie"):
                    self.assertIsNone(doc["driver"])
                    self.assertEqual(doc["rotation"], "delegated")
                else:
                    self.assertIsNone(doc["charter"])
                    self.assertIn("No charter", str(doc["blockers"]))

    def test_preview_rejects_forwarding_on_every_host(self):
        for host in HOSTS:
            with self.subTest(host=host):
                result = self.preview("agentik session run --harness " + host,
                                      "--preview", "--", "private-text")
                self.assertEqual(result.returncode, 2)
                self.assertIn("automatic selection", result.stderr)
                self.assertNotIn("private-text", result.stdout + result.stderr)

    def test_preview_reports_nested_launch_without_exposing_session_marks(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for name in ("claude", "codex", "agy", "auggie", "agentik-harness"):
                tool = home / name
                tool.write_text("#!/bin/sh\necho started > marker\nexit 1\n")
                tool.chmod(0o755)
            for host, mark in (("claude", "CLAUDE_SESSION_CHAIN"), ("codex", "AGENTIK_CODEX_CHAIN"),
                               ("agy", "ANTIGRAVITY_CONVERSATION_ID"), ("auggie", "AUGMENT_SESSION_ID")):
                with self.subTest(host=host):
                    result = subprocess.run(
                        [ROOT / "plugins/session/plugin/bin/agentik-session", "run",
                         "--harness", host, "--preview"], cwd=home, timeout=20, text=True,
                        env=launcher_env(home, **{mark: "private-id"}),
                        capture_output=True)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    report = json.loads(result.stdout)
                    self.assertIn("plain terminal", report["next"])
                    self.assertEqual(report["readiness"], "blocked")
                    self.assertNotIn("private-id", result.stdout + result.stderr)
            self.assertFalse((home / "marker").exists())

    def test_checkout_preview_skips_old_launcher_and_untrusted_hooks(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for name in (*HOSTS, "agentik", "agentik-session", "agentik-harness"):
                tool = home / name
                tool.write_text("#!/bin/sh\necho started > marker\nexit 1\n")
                tool.chmod(0o755)
            config = home / "codex-home"
            (config / "rules").mkdir(parents=True)
            (config / "hooks.json").write_text("private untrusted input")
            (config / "rules/agentik.rules").symlink_to(config / "hooks.json")
            manifest = ROOT / "plugins/session/plugin/.claude-plugin/plugin.json"
            version = json.loads(manifest.read_text())["version"]
            command = "./plugins/session/plugin/bin/agentik-session run --harness codex --preview"
            self.assertIn(command, (ROOT / "README.md").read_text())
            self.assertIn(command, GUIDE)
            program, *_ = command.split()
            for host in HOSTS:
                with self.subTest(host=host):
                    result = subprocess.run(
                        [ROOT / program, "run", "--harness", host, "--preview"],
                        cwd=home, timeout=20, text=True, stdin=subprocess.DEVNULL,
                        env=launcher_env(home, CODEX_HOME=str(config)), capture_output=True)
                    delegated = host in ("agy", "auggie")
                    self.assertEqual(result.returncode, 0 if delegated else 1, result.stderr)
                    report = json.loads(result.stdout)
                    self.assertEqual(report["executable"], str(home / host))
                    self.assertEqual(report["session_version"], version)
                    self.assertEqual(report["protections"]["trust"], "unknown")
                    self.assertEqual(report["protections"]["observed"], "unknown")
                    self.assertEqual(report["runtime"], "unknown")
                    self.assertIsNone(report["charter"])
                    self.assertNotIn("private untrusted input", result.stdout + result.stderr)
                    self.assertFalse((home / "marker").exists())
                    if delegated:
                        self.assertEqual(report["source"], "driver")
                        self.assertEqual(report["driver"], str(home / "agentik-harness"))
                        self.assertEqual(report["driver_version"], "unknown")
                        self.assertEqual(report["rotation"], "delegated")
                        self.assertEqual(report["readiness"], "unknown")
                        self.assertEqual(report["blockers"], [])
                        self.assertIn("Harness", report["next"])
                    else:
                        self.assertEqual(report["source"], "charter")
                        self.assertEqual(report["driver"], "session")
                        self.assertEqual(report["driver_version"], version)
                        self.assertEqual(report["readiness"], "blocked")
                        self.assertIn("No charter", " ".join(report["blockers"]))
                        if host == "claude":
                            self.assertEqual(report["profile"], "starter")
                            self.assertEqual(report["rotation"], "disabled")
                            self.assertIn("session setup", report["next"])
                        else:
                            self.assertIn("No charter", report["next"])
                            self.assertEqual(report["protections"]["hooks"], "present")
                            self.assertEqual(report["protections"]["policy"], "unknown")

    def test_preview_distinguishes_missing_driver_from_missing_host(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for host in ("agy", "auggie"):
                with self.subTest(host=host):
                    tool = home / host
                    tool.write_text("#!/bin/sh\necho started > marker\n")
                    tool.chmod(0o755)
                    result = subprocess.run(
                        [ROOT / "plugins/session/plugin/bin/agentik-session", "run",
                         "--harness", host, "--preview"], cwd=home, timeout=20,
                        text=True, env=launcher_env(home), capture_output=True)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    report = json.loads(result.stdout)
                    self.assertEqual(report["executable"], str(tool))
                    self.assertIsNone(report["driver"])
                    self.assertEqual(report["readiness"], "blocked")
                    self.assertEqual(report["blockers"], [report["next"]])
                    self.assertIn("agentik-harness", report["next"])
                    self.assertFalse((home / "marker").exists())

    def test_preview_uses_executables_without_starting_them(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for name in ("agentik-harness", "override"):
                tool = home / name
                tool.write_text("#!/bin/sh\necho started > marker\nexit 1\n")
                tool.chmod(0o755)
            result = subprocess.run(
                [ROOT / "plugins/session/plugin/bin/agentik-session", "run",
                 "--harness", "agy", "--preview"], cwd=home, timeout=20, text=True,
                env=launcher_env(home, AGY_BIN="override"),
                capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["executable"], str(home / "override"))
            self.assertEqual(report["driver"], str(home / "agentik-harness"))
            self.assertEqual(report["driver_version"], "unknown")
            self.assertEqual(report["runtime"], "unknown")
            self.assertEqual(report["readiness"], "unknown")
            self.assertFalse((home / "marker").exists())

    def test_preview_checks_restart_cap_and_codex_working_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            env = launcher_env(home)
            repo = home / "repo"
            subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
            for host in ("claude", "codex"):
                exe = home / host
                exe.write_text("#!/bin/sh\ntouch \"$HOME/started\"\n")
                exe.chmod(0o755)

            def inspect(host, cwd, cap):
                config = cwd / ".claude/agentik/config.local.yaml"
                config.parent.mkdir(parents=True, exist_ok=True)
                config.write_text(f"session:\n  respawn:\n    cap: {cap}\n")
                note = cwd / "history/sittings/2026-12-01-1.md"
                note.parent.mkdir(parents=True, exist_ok=True)
                note.write_text("# Sitting 2026-12-01-1: demo, preview\n"
                                "| goal | check |\n| budget | 1 |\n| pin | here |\n"
                                "| window | 100 |\n| agents | one |\n"
                                "## Done-ness\n## Handover\n## Next act\nRESPAWN: check output\n")
                result = subprocess.run(
                    [ROOT / "plugins/session/plugin/bin/agentik-session", "run", "--preview",
                     "--harness", host, "--profile", "frontier"], cwd=cwd, env=env,
                    timeout=20, capture_output=True, text=True)
                return result.returncode, json.loads(result.stdout)

            for host in ("claude", "codex"):
                with self.subTest(host=host):
                    code, report = inspect(host, repo, 0)
                    self.assertEqual((code, report["rotation"]), (1, "disabled"), report)
                    self.assertIn("respawn.cap", report["next"])
                    code, report = inspect(host, repo, 3)
                    self.assertEqual((code, report["rotation"]), (0, "checkpoint"), report)
                    self.assertEqual(report["readiness"], "unknown")
            self.assertIn("restart ledger", GUIDE)
            ledger = home / ".local/state/agentik-session/ledger.jsonl"
            ledger.parent.mkdir(parents=True, exist_ok=True)
            ledger.write_bytes(b"\xff")
            for host in ("claude", "codex"):
                code, report = inspect(host, repo, 3)
                self.assertEqual((code, report["rotation"]), (1, "disabled"), report)
                self.assertIn("ledger", report["next"])
            self.assertEqual(ledger.read_bytes(), b"\xff")
            ledger.write_bytes(b"")
            code, report = inspect("codex", repo / "sub", 3)
            self.assertEqual(code, 1, report)
            self.assertIn("repository root", report["next"])
            self.assertFalse((home / "started").exists())

    def test_claude_preview_only_selects_a_charter_when_run_sends_the_prompt(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            env = launcher_env(home)
            tool = home / "claude"
            tool.write_text("#!/bin/sh\ntouch started\n")
            tool.chmod(0o755)
            command = [ROOT / "plugins/session/plugin/bin/agentik-session", "run",
                       "--profile", "frontier", "--harness", "claude"]
            config = home / ".claude/agentik/config.local.yaml"
            config.parent.mkdir(parents=True)
            config.write_text("session:\n  run:\n    prompt: fixture-prompt\n")
            note = home / "history/sittings/2026-12-01-1.md"
            note.parent.mkdir(parents=True)
            note.write_text("# Sitting 2026-12-01-1: demo, preview\n"
                            "| goal | check |\n| budget | 1 |\n| pin | here |\n"
                            "| window | 100 |\n| agents | one |\n"
                            "## Done-ness\n## Handover\n## Next act\nRESPAWN: check output\n")
            for repository in (False, True):
                with self.subTest(repository=repository):
                    if repository:
                        subprocess.run(["git", "init", "-q"], cwd=home, env=env, check=True)
                    dry = subprocess.run([*command, "--dry-run"], cwd=home, env=env,
                                         timeout=20, capture_output=True, text=True)
                    self.assertEqual(dry.returncode, 0, dry.stderr)
                    self.assertEqual("fixture-prompt" in dry.stdout, repository)
                    result = subprocess.run([*command, "--preview"], cwd=home, env=env,
                                            timeout=20, capture_output=True, text=True)
                    report = json.loads(result.stdout)
                    self.assertEqual(result.returncode, 0 if repository else 1, report)
                    self.assertEqual(bool(report["charter"]), repository)
                    self.assertNotIn("fixture-prompt", result.stdout + result.stderr)
                    if not repository:
                        self.assertEqual(report["readiness"], "blocked")
                        self.assertIn("Git", report["next"])
                        self.assertIn("prompt", report["next"])
                    self.assertFalse((home / "started").exists())

    def test_preview_reports_refused_automatic_prompts_without_printing_them(self):
        with tempfile.TemporaryDirectory(prefix="private-") as folder:
            home = Path(folder)
            (home / "python3").symlink_to(sys.executable)
            env = launcher_env(home)
            subprocess.run(["git", "init", "-q", str(home)], check=True, env=env)
            note = home / "history/sittings/2026-12-01-1.md"
            note.parent.mkdir(parents=True)
            note.write_text("# Sitting 2026-12-01-1: demo, preview\n"
                            "| goal | check |\n| budget | 1 |\n| pin | here |\n"
                            "| window | 100 |\n| agents | one |\n"
                            "## Done-ness\n## Handover\n## Next act\nRESPAWN: check output\n")
            config = home / ".claude/agentik/config.local.yaml"
            config.parent.mkdir(parents=True)
            # The charter path may itself contain "private", including on macOS.
            marker = "omit-7Qx"
            for host, prompt in (("codex", marker * 2400), ("claude", marker + " /compact")):
                with self.subTest(host=host):
                    tool = home / host
                    tool.write_text("#!/bin/sh\ntouch started\n")
                    tool.chmod(0o755)
                    config.write_text("session:\n  run:\n    prompt: " + prompt + "\n")
                    command = [ROOT / "plugins/session/plugin/bin/agentik-session", "run",
                               "--profile", "frontier", "--harness", host]
                    dry = subprocess.run([*command, "--dry-run"], cwd=home, env=env, timeout=20,
                                         capture_output=True, text=True)
                    self.assertEqual(dry.returncode, 2, dry.stderr)
                    self.assertIn("run.prompt" if host == "codex" else "/compact", dry.stderr)
                    result = subprocess.run([*command, "--preview"], cwd=home, env=env, timeout=20,
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    report = json.loads(result.stdout)
                    self.assertIn("run.prompt", report["next"])
                    self.assertEqual(report["readiness"], "blocked")
                    self.assertNotIn(marker, result.stdout + result.stderr)
                    self.assertFalse((home / "started").exists())

    def test_codex_preview_rejects_linked_charter_directory_before_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / "python3").symlink_to(sys.executable)
            env = launcher_env(home)
            repo = home / "repo"
            subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
            tool = home / "codex"
            tool.write_text("#!/bin/sh\ntouch started\n")
            tool.chmod(0o755)
            external = home / "private-records"
            external.mkdir()
            (external / "2026-12-01-1.md").write_text("private text")
            (repo / "history").mkdir()
            (repo / "history/sittings").symlink_to(external)
            result = subprocess.run(
                [ROOT / "plugins/session/plugin/bin/agentik-session", "run", "--preview",
                 "--profile", "frontier", "--harness", "codex"], cwd=repo, env=env,
                timeout=20, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            report = json.loads(result.stdout)
            self.assertIsNone(report["charter"])
            self.assertEqual(report["rotation"], "disabled")
            self.assertIn("charter directory", report["next"])
            self.assertNotIn("private-records", result.stdout + result.stderr)
            self.assertFalse((repo / "started").exists())

    def test_preview_reports_invalid_charter_inputs_without_printing_them(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            env = launcher_env(home)
            subprocess.run(["git", "init", "-q", str(home)], check=True, env=env)
            config = home / ".claude/agentik/config.local.yaml"
            config.parent.mkdir(parents=True)
            note = home / "history/sittings/2026-12-01-1.md"
            note.parent.mkdir(parents=True)
            valid = (b"# Sitting 2026-12-01-1: demo, preview\n"
                     b"| goal | private-value |\n| budget | 1 |\n| pin | here |\n"
                     b"| window | 100 |\n| agents | one |\n"
                     b"## Done-ness\n## Handover\n## Next act\nRESPAWN: check output\n")
            for host in ("codex", "claude"):
                tool = home / host
                tool.write_text("#!/bin/sh\ntouch started\n")
                tool.chmod(0o755)
                for directory, raw, reason in (("history/sittings", valid + b"\xff", "UTF-8"),
                                               ("[private-value]", valid, "charter.dir"),
                                               ("true", valid, "charter.dir")):
                    with self.subTest(host=host, directory=directory):
                        config.write_text("session:\n  profile: frontier\n  charter:\n    dir: "
                                          + directory + "\n")
                        note.write_bytes(raw)
                        result = subprocess.run(
                            [ROOT / "plugins/session/plugin/bin/agentik-session", "run",
                             "--preview", "--harness", host], cwd=home, env=env,
                            timeout=20, capture_output=True, text=True)
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertNotIn("Traceback", result.stderr)
                        report = json.loads(result.stdout)
                        self.assertEqual(report["readiness"], "blocked")
                        self.assertIsNone(report["charter"])
                        self.assertIn(reason, report["next"])
                        self.assertNotIn("private-value", result.stdout + result.stderr)
                        self.assertFalse((home / "started").exists())

    def test_malformed_charter_setting_never_selects_the_default_task(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            env = launcher_env(home)
            subprocess.run(["git", "init", "-q", str(home)], check=True, env=env)
            config = home / ".claude/agentik/config.local.yaml"
            config.parent.mkdir(parents=True)
            note = home / "history/sittings/2026-12-01-1.md"
            note.parent.mkdir(parents=True)
            note.write_text("# Sitting 2026-12-01-1: demo, preview\n"
                            "| goal | check |\n| budget | 1 |\n| pin | here |\n"
                            "| window | 100 |\n| agents | one |\n"
                            "## Done-ness\n## Handover\n## Next act\nRESPAWN: check output\n")
            for host in ("claude", "codex"):
                tool = home / host
                tool.write_text("#!/bin/sh\ntouch started\n")
                tool.chmod(0o755)
                command = [ROOT / "plugins/session/plugin/bin/agentik-session", "run",
                           "--harness", host]
                for setting in ("[private-value]", "true", "false", "\n    dir: false",
                                "\n    dir: []", "null", "\n    dir: null"):
                    with self.subTest(host=host, setting=setting):
                        config.write_text("session:\n  profile: frontier\n  charter: " + setting + "\n")
                        result = subprocess.run([*command, "--preview"], cwd=home, env=env,
                                                timeout=20, capture_output=True, text=True)
                        self.assertNotIn("private-value", result.stdout + result.stderr)
                        report = json.loads(result.stdout)
                        if setting.endswith("null"):
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual(Path(report["charter"]), note.resolve())
                        else:
                            self.assertEqual(result.returncode, 1, result.stderr)
                            self.assertIsNone(report["charter"])
                            self.assertEqual(report["rotation"], "disabled")
                            self.assertIn("session.charter", report["next"])
                        self.assertFalse((home / "started").exists())
                        dry = subprocess.run([*command, "--dry-run"], cwd=home, env=env,
                                             timeout=20, capture_output=True, text=True)
                        self.assertNotIn("Traceback", dry.stderr)
                        self.assertNotIn("private-value", dry.stdout + dry.stderr)
                        if host == "codex" and setting in ("[private-value]", "true"):
                            self.assertEqual(dry.returncode, 2)
                            self.assertIn("session.charter", dry.stderr)
                        else:
                            self.assertEqual(dry.returncode, 0, dry.stderr)
                        self.assertFalse((home / "started").exists())
