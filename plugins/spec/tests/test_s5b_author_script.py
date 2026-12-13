"""Packet s5b-author, the script of a person: tests/author_script.md, a made-up person's answers
to the interview of the skill `author` in its order, one of them planting the non-goal row's
pair of docs/spec-author.md, and the word `ready` at its end. The example file
docs/examples/tool-loans.md holds each requirement the script states: every sentence of an
answer is quoted by a row of the page's words table, whose lines the page's tests hold to be
the example's, but the ones named here, which state none or are the planted pair and its choice.
A text is split on `\\n` alone.
"""

import os
import re
import unittest

from tests.test_s2_intake import ROOT
from tests.test_s5b_author_page import FINAL, KINDS, PAGE, PLANTED, read, table

SCRIPT = os.path.join(ROOT, "tests", "author_script.md")
TOPICS = ("the area and its key", "who uses it, and what they want from it",
          "what it must not become", "what a user does, and what the product does in answer",
          "the qualities", "what is still unknown")
FEE = "late fee of 1 euro for each day late"
STATES_NONE = ("Members borrow tools, and volunteers run the counter.",
               "You're right, we never take money.", "Drop the fee.")


def flat(text):
    return " ".join(text.split())


def answers():
    """Each answer of the script: (its number, its topic, its text made one line)."""
    found = []
    for line in read(SCRIPT).split("\n"):
        m = re.match(r"^## Answer ([0-9]+): (.*)$", line)
        if m:
            found.append([int(m.group(1)), m.group(2), []])
        elif found:
            found[-1][2].append(line)
    return [(n, topic, flat("\n".join(body))) for n, topic, body in found]


class TheScript(unittest.TestCase):
    def test_the_answers_come_in_the_interviews_order_and_end_on_ready(self):
        found = answers()
        self.assertEqual([n for n, _t, _b in found], list(range(1, 9)))
        self.assertEqual(tuple(t for _n, t, _b in found[:6]), TOPICS)
        self.assertEqual(found[-1][2], "ready")
        self.assertEqual([b for _n, _t, b in found].count("ready"), 1)
        self.assertNotIn("ready", " ".join(b for _n, _t, b in found[:-1]).split())

    def test_answer_4_plants_the_non_goal_rows_pair_and_answer_7_settles_it(self):
        found = dict((n, b) for n, _t, b in answers())
        row = [r for r in table("The pass between sentences") if r[0] == KINDS[2]][0]
        self.assertIn(FEE, found[4])
        self.assertIn(FEE, row[2])
        self.assertIn("we never take payment for a loan", found[3])
        self.assertIn("- " + row[2], read(PLANTED).split("\n"))
        self.assertNotIn(FEE, read(FINAL))
        self.assertIn("Drop the fee.", found[7])

    def test_every_words_cell_of_the_page_is_the_scripts(self):
        text = flat(read(SCRIPT))
        for words, _line in table("How an answer becomes a sentence"):
            with self.subTest(words=words[:40]):
                self.assertIn(flat(words), text)

    def test_the_example_holds_each_requirement_the_script_states(self):
        cells = [flat(w) for w, _l in table("How an answer becomes a sentence")]
        left = []
        for n, _topic, body in answers():
            if n in (1, 8):
                continue
            for sentence in re.split(r"(?<=[.?!]) ", body):
                if FEE in sentence or sentence in STATES_NONE:
                    continue
                if not any(sentence in c or c in sentence for c in cells):
                    left.append((n, sentence))
        self.assertEqual(left, [])

    def test_the_first_answer_gives_the_key_title_and_problem(self):
        first = answers()[0][2]
        example = read(FINAL)
        self.assertIn("Call it tool-loans, and the title is Tool loans.", first)
        self.assertIn("\nkey: tool-loans\ntitle: Tool loans\n", example)
        for words in ("drills, ladders and saws", "paper card", "weeks later"):
            with self.subTest(words=words):
                self.assertIn(words, first)
                self.assertIn(words, example)

    def test_the_page_links_the_script(self):
        self.assertEqual(read(PAGE).count("(../tests/author_script.md)"), 2)
