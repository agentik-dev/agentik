"""Step 7 of the skill `convert` and of its page: the report names the statements the check lists
as `no row:` where the session gave it `--rows FILE`, and the page says a build row is cut for
each. The skill's body stays at or under 120 lines and the command spans step 7 held stay.
A text is split on `\\n` alone.
"""

import os
import re
import unittest

from tests.test_s2_intake import ROOT

SKILL = os.path.join(ROOT, "plugin", "skills", "convert", "SKILL.md")
PAGE = os.path.join(ROOT, "docs", "spec-convert.md")

SKILL_WORDS = ("Report: the ids converted, deferred and sent back (each `P<n>`), the ids passed "
               "over, each ADR draft, the statements the check lists as `unallocated:`, and as "
               "`no row:` where the session gave it `--rows FILE`.")
PAGE_WORDS = ("the statements that the check lists as `unallocated`, and, where the session gave "
              "the check `--rows FILE`, the statements it lists as `no row:`, which no build row "
              "names: a build row is cut for each.")
# The command spans of step 7 of the skill as they stood before the clause.
SPANS = ("`agentik spec status <key> --write`", "`status: wrote requirements/<key>/STATUS.md`",
         "`... is current`", "`P<n>`", "`unallocated:`")


def flat(text):
    return " ".join(text.split())


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def step_7(text):
    """Step 7 of a procedure: from its line `7. ` to the next heading."""
    lines = text.split("\n")
    start = [n for n, ln in enumerate(lines) if ln.startswith("7. **Report")]
    assert len(start) == 1, start
    end = start[0] + 1
    while end < len(lines) and not lines[end].startswith("#") and (
            lines[end].startswith("   ") or lines[end] == "" and end + 1 < len(lines)
            and lines[end + 1].startswith("   ")):
        end += 1
    return "\n".join(lines[start[0]:end])


def unheld(skill, page):
    return [w for w, text in ((SKILL_WORDS, skill), (PAGE_WORDS, page))
            if w not in flat(step_7(text))]


class StepSeven(unittest.TestCase):
    def test_the_skill_and_the_page_hold_the_clause_in_step_7(self):
        self.assertEqual(unheld(read(SKILL), read(PAGE)), [])

    def test_the_clause_taken_out_fails_the_check(self):
        for path, words, cut in ((SKILL, SKILL_WORDS, ", and as `no row:` where the session gave "
                                                      "it `--rows FILE`"),
                                 (PAGE, PAGE_WORDS, "a build row is cut for each.")):
            with self.subTest(cut=cut):
                seven = flat(step_7(read(path)))
                self.assertEqual(seven.count(cut), 1)
                self.assertIn(words, seven)
                self.assertNotIn(words, seven.replace(cut, ""))

    def test_the_skills_body_stays_inside_120_lines_and_step_7s_spans_stay(self):
        lines = read(SKILL).split("\n")
        body = lines[lines.index("---", 1) + 1:]
        if body and body[-1] == "":
            body = body[:-1]
        self.assertLessEqual(len(body), 120)
        seven = step_7(read(SKILL))
        for span in SPANS:
            with self.subTest(span=span):
                self.assertIn(span, seven)
        self.assertIn("Run `agentik spec status <key> --write`, every list given;", flat(seven))
        self.assertEqual(len(re.findall(r"`no row:`", read(SKILL))), 1)
