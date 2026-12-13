"""Unit tests for Step 1.1 anti-metaphor terminology and dual-host guardrails."""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugin")
AGENT = os.path.join(PLUGIN, "agents", "respeak.md")
RESPEAK_SKILL = os.path.join(PLUGIN, "skills", "respeak", "SKILL.md")
INCLUDE_SKILL = os.path.join(PLUGIN, "skills", "include", "SKILL.md")
DESC_SCRIPT = os.path.join(ROOT, "scripts", "plugin-description-bytes")


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class TerminologyGuardsTests(unittest.TestCase):
    PROMPT_FILES = (AGENT, RESPEAK_SKILL, INCLUDE_SKILL)

    def test_enforces_metaphor_budget_zero_and_standard_terms(self):
        required_terms = (
            "metaphor_budget: 0",
            "session",
            "handoff",
            "task",
            "spec",
            "test queue",
            "status bar",
            "CLI entrypoint",
            "Claude",
            "Gemini",
            "eli5",
            "technical",
        )
        for path in self.PROMPT_FILES:
            text = read_text(path)
            for term in required_terms:
                with self.subTest(path=os.path.relpath(path, ROOT), term=term):
                    self.assertIn(term, text)

    def test_drops_thirty_thousand_foot_view(self):
        for path in self.PROMPT_FILES:
            text = read_text(path)
            with self.subTest(path=os.path.relpath(path, ROOT)):
                self.assertNotRegex(text, re.compile(r"30,000-foot", re.I))
        self.assertIn("high-level architecture summary", read_text(AGENT))

    def test_zero_em_dashes_in_agent_and_skills(self):
        for path in self.PROMPT_FILES:
            text = read_text(path)
            with self.subTest(path=os.path.relpath(path, ROOT)):
                self.assertNotIn("\u2014", text)

    def test_plugin_descriptions_within_1024_bytes(self):
        proc = subprocess.run(
            [sys.executable, "-B", DESC_SCRIPT, PLUGIN],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        match = re.search(r"total\s+(\d+)\s+of\s+1024\s+B", proc.stdout)
        self.assertIsNotNone(match, proc.stdout)
        self.assertLessEqual(int(match.group(1)), 1024)


if __name__ == "__main__":
    unittest.main()
