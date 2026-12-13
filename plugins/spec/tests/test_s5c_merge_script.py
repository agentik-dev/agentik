"""Packet s5c-merge, the script of a person: tests/merge_script.md, a made-up person's answers to
the batch of the skill `merge` over the checkout of tests/merge_fixture.py, one answer for each
of its two open proposals in their order, then the word `ready`. The page docs/spec-merge.md
quotes the two answers as the scripted person gives them, and links the script and the fixture.
A text is split on `\\n` alone.
"""

import os
import re
import unittest

from tests import merge_fixture
from tests.test_s2_intake import ROOT
from tests.test_s5b_author_page import section
from tests.test_s5c_merge_page import PAGE, read

SCRIPT = os.path.join(ROOT, "tests", "merge_script.md")


def answers():
    """Each answer of the script: (its number, its heading, its text made one line)."""
    found = []
    for line in read(SCRIPT).split("\n"):
        m = re.match(r"^## Answer ([0-9]+): (.*)$", line)
        if m:
            found.append([int(m.group(1)), m.group(2), []])
        elif found:
            found[-1][2].append(line)
    return [(n, heading, " ".join(" ".join(body).split())) for n, heading, body in found]


class TheScript(unittest.TestCase):
    def test_one_answer_a_proposal_in_the_fixtures_order_then_ready(self):
        found = answers()
        self.assertEqual([n for n, _h, _b in found], [1, 2, 3])
        ids = ["P%d" % n for n in range(1, len(merge_fixture.PROPOSALS) + 1)]
        self.assertEqual([h.split(",", 1)[0] for _n, h, _b in found[:2]], ids)
        self.assertEqual(found[-1][2], "ready")
        self.assertNotIn("ready", " ".join(b for _n, _h, b in found[:-1]).split())

    def test_the_page_quotes_the_two_answers_as_the_script_gives_them(self):
        quoted = [ln[2:] for ln in section("A worked example", PAGE) if ln.startswith("> ")]
        self.assertEqual(quoted, ["%d. %s" % (n, b) for n, _h, b in answers()[:2]])

    def test_the_answers_name_the_choices_the_example_writes(self):
        found = dict((n, b) for n, _h, b in answers())
        self.assertTrue(found[1].startswith("Take it."))
        self.assertTrue(found[2].startswith("Take it as well."))
        self.assertIn("with the stock for the volunteers, and a should is right", found[2])
        self.assertIn("### R2: Volunteers know the stock\nPriority: should\n",
                      merge_fixture.REVISION_1)

    def test_the_page_links_the_script_and_the_fixture(self):
        text = read(PAGE)
        self.assertEqual(text.count("](../tests/merge_script.md)"), 1)
        self.assertEqual(text.count("](../tests/merge_fixture.py)"), 1)
        self.assertIn("`/usr/bin/python3 tests/merge_fixture.py <folder>`", " ".join(text.split()))
