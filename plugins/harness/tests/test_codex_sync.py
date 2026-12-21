"""Codex sync runs against temporary host files only."""
import ast
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from agentik_harness import codex
from agentik_harness.sync import sync_targets, SyncSettingsError


class TestCodex(unittest.TestCase):
    def test_rules(self):
        rules = {}
        for line in codex.rules().splitlines():
            if not line.startswith("prefix_rule("):
                continue
            obj = ast.parse(line).body[0].value
            kw = {k.arg: ast.literal_eval(k.value) for k in obj.keywords}
            pattern = tuple(kw["pattern"])
            rules[pattern] = kw["decision"]
            for key in ("match", "not_match"):
                for example in kw[key]:
                    self.assertEqual(tuple(example.split()[:len(pattern)]) == pattern, key == "match")
            if kw["decision"] == "allow":
                self.assertEqual(pattern[0], "git")
                self.assertEqual(len(pattern), 2)
                self.assertNotEqual(pattern[1], "-c")
        for cmd in ("git push", "git commit -a", "git add -u", "gh issue",
                    "agentik relay gate", "relay run"):
            self.assertEqual(rules[tuple(cmd.split())], "forbidden")

    def test_preview_preserves_foreign_and_holds_real_sync(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env = {"HOME": d, "CODEX_THREAD_ID": "one"}
            path = root / ".codex/hooks.json"
            original = {"hooks": {"PreToolUse": [{"hooks": [
                {"type": "command", "command": "mine"}]}, {"matcher": "Edit", "hooks": []}]},
                        "other": [1, 2]}
            path.parent.mkdir()
            path.write_text(json.dumps(original))
            doc = codex.merge(original, root)
            self.assertEqual(doc["other"], original["other"])
            self.assertEqual(doc["hooks"]["PreToolUse"][:2], original["hooks"]["PreToolUse"])
            self.assertEqual(codex.merge(doc, root), doc)
            for event in ("PreToolUse", "PreCompact"):
                h = doc["hooks"][event][-1]["hooks"][0]
                self.assertEqual((h["onFailure"], h["timeout"]), ("block", 8))
            res = sync_targets("codex", repos=[d], dry_run=True, env=env)
            self.assertIn("PreCompact", str(res["actions"]))
            self.assertEqual(json.loads(path.read_text()), original)
            with self.assertRaises(SyncSettingsError):
                sync_targets("codex", repos=[d], env=env)
            self.assertEqual(json.loads(path.read_text()), original)

    def test_instructions(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / ".claude").mkdir()
            (home / ".claude/CLAUDE.md").write_text("Personal\n")
            (home / "CLAUDE.md").write_text("36. **Commits.** Commit by explicit path.\n")
            workspace = home / "workspace"
            workspace.mkdir()
            text = codex.instructions(home, [workspace])
            self.assertIn("36. **Commits.**", text)
            self.assertIn("Personal", text)
            self.assertLess(len(text.encode()), 32768)
            (workspace / "AGENTS.md").write_text("x" * 32768)
            with self.assertRaises(ValueError):
                codex.instructions(home, [workspace])

    def test_shim(self):
        for event, code in (("UserPromptSubmit", 0), ("Stop", 0), ("PreCompact", 1),
                            ("PreToolUse", 1)):
            cmd = codex.command(Path("/usr/bin/false"), event)
            r = subprocess.run(["/bin/sh", "-c", cmd], capture_output=True)
            self.assertEqual(r.returncode, code)

    def test_scoped_instruction_edits_and_skills(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / ".claude").mkdir()
            (home / ".claude/CLAUDE.md").write_text("Personal\nOther host only\n")
            tree = home / "tree"
            tree.mkdir()
            (tree / "CLAUDE.md").write_text("36. **Commits.** Commit by explicit path.\n")
            folder = home / ".config/agentik"
            folder.mkdir(parents=True)
            (folder / "codex.json").write_text(json.dumps(
                {"trees": ["~/tree"], "drop_lines": ["Other host only"]}))
            text = codex.instructions(home, [tree / "repo"])
            self.assertIn("36. **Commits.**", text)
            self.assertNotIn("Other host only", text)
            (home / ".claude/CLAUDE.md").write_text("Personal\nChanged host line\n")
            with self.assertRaises(ValueError):
                codex.instructions(home, [tree / "repo"])
        top = Path(__file__).resolve().parents[2]
        for name in ("session", "decisions", "spec"):
            source = top / name / "plugin/skills" / name / "SKILL.md"
            if not source.exists():
                self.skipTest("requires the suite checkout")
            result = codex.skill(source.read_text(), name)
            self.assertIn("name: agentik-" + name, result)
            self.assertNotIn("allowed-tools:", result)
            self.assertNotIn("/" + name + ":", result)
