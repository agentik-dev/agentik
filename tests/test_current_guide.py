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
                                  env={"HOME": folder, "PATH": str(tools), "PYTHONDONTWRITEBYTECODE": "1"},
                                  capture_output=True, text=True, stdin=subprocess.DEVNULL)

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
