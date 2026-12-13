"""Tests for mh1 terminology rules across plugin skills and commands."""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugin")
ASK = os.path.join(PLUGIN, "skills", "ask", "SKILL.md")
INSTRUCT = os.path.join(PLUGIN, "skills", "instruct", "SKILL.md")
DECISIONS = os.path.join(PLUGIN, "skills", "decisions", "SKILL.md")
ANALYZE = os.path.join(PLUGIN, "commands", "analyze.md")


def read_collapsed(path):
    """Read `path` and collapse whitespace to single spaces."""
    with open(path, encoding="utf-8") as handle:
        return " ".join(handle.read().split())


def strip_code_spans(text):
    """Strip inline backticked code spans from `text`."""
    return re.sub(r"`[^`]*`", "", text)


class TerminologyTest(unittest.TestCase):
    """Verify standard engineering terminology and zero coined metaphors."""

    def test_zero_em_dashes_across_skills_and_commands(self):
        for dirpath, _dirnames, filenames in os.walk(PLUGIN):
            for name in sorted(filenames):
                if not name.endswith(".md"):
                    continue
                path = os.path.join(dirpath, name)
                with open(path, encoding="utf-8") as handle:
                    text = handle.read()
                self.assertNotIn("\u2014", text, path)

    def test_ask_skill_enforces_terminology_and_metaphor_budget(self):
        text = read_collapsed(ASK)
        for required in (
            "metaphor_budget: 0",
            "`session`",
            "`handoff`",
            "`task`",
            "`spec`",
            "`status bar`",
            "`test queue`",
            "zero bare internal row IDs without plain meaning first",
            "zero `U+2014` em-dashes",
        ):
            self.assertIn(required, text, required)
        prose = strip_code_spans(text)
        self.assertIsNone(re.search(r"\b(sitting|charter|window)\b", prose, re.I), prose)

    def test_instruct_skill_forbids_word_restrictions_and_renders_dual(self):
        text = read_collapsed(INSTRUCT)
        self.assertIn("Anglo-Saxon word restrictions or coined metaphors", text)
        self.assertIn("`agentik decisions render`", text)
        self.assertIn("`AGENTS.md`", text)
        self.assertIn("`--into AGENTS.md`", text)
        self.assertIn("tight byte budgets", text)
        prose = strip_code_spans(text)
        self.assertIsNone(re.search(r"\b(sitting|charter|window)\b", prose, re.I), prose)

    def test_decisions_skill_and_analyze_command_terminology(self):
        decisions_text = read_collapsed(DECISIONS)
        self.assertIn("standard software-engineering terminology", decisions_text)
        self.assertIn("zero coined metaphors", decisions_text)
        for path in (DECISIONS, ANALYZE):
            prose = strip_code_spans(read_collapsed(path))
            self.assertIsNone(re.search(r"\b(sitting|charter|window)\b", prose, re.I), path)


if __name__ == "__main__":
    unittest.main()
