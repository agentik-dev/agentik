"""Packet c5-ledger-prose, the acceptance rows 1 to 3: each test names its row by the word its
`-k` selects (c5_shape, c5_argv, c5_rubric).

The fixtures are c4's: temp repos and a temp home with made-up names, the harness and the ledger
tool as stubs on the temp PATH. No test starts a model or runs an installed tool.
"""

import json
import unittest

from tests.test_c3_review import answer, fenced
from tests.test_c4_ledger import FORMAT2, LED, LedgerBase
from consult import ledger, review  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)

FIVE = ("title", "stands", "choice", "options", "recommend")
GONE = ("--statement", "--retires", "--area")
ASKED = {"title": "One colour log", "stands": "ADR 1 and ADR 3 both log each colour.",
         "choice": "Should one ADR hold the colour log?",
         "options": [{"label": "Merge", "effect": "ADR 3 holds the log, ADR 1 drops it"},
                     {"label": "Keep both", "effect": "nothing changes"}],
         "recommend": "Merge: one place to change it."}
# a reply written to c4's rubric still holds the three fields that left
OLD = dict(ASKED, area="Painting", statements=["The painter MUST log each colour. (rewords 3.1)"],
           retires=["1.2"])


class C5Shape(unittest.TestCase):
    def test_c5_shape_a_proposal_is_the_five_fields_alone(self):
        self.assertEqual(tuple(ledger.PROPOSAL_FIELDS), FIVE)
        self.assertEqual(sorted(ledger.proposal(1, ASKED)), sorted(FIVE))

    def test_c5_shape_the_three_fields_that_left_parse_and_are_not_read(self):
        for extra in (OLD, dict(ASKED, retires="1.2, three", area=["x"], statements="one\ntwo")):
            p = ledger.proposal(1, extra)
            self.assertEqual(sorted(p), sorted(FIVE))
            self.assertEqual(p, ledger.proposal(1, ASKED))
            self.assertIsNone(ledger.line_break(p))
            self.assertEqual([f for f, _ in ledger.new_pairs(p)],
                             ["--title", "--stands", "--choice", "--option", "--option",
                              "--recommend"])
            self.assertFalse([w for w in ledger.new_words(p) if w.startswith(GONE)])
            shown = ledger.shown_new(p)
            for flag in GONE:
                self.assertNotIn(flag, shown)


class C5Argv(LedgerBase):
    def test_c5_argv_new_gets_the_five_flags_in_order_each_flag_equals_value(self):
        top = self.repo(files=FORMAT2)
        self.harness(stdout=answer(fenced({"findings": [], "proposals": [OLD], "rewrite": None})))
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        self.assertEqual(got["checks"][0]["refused"], 0, got)
        [c] = self.tool_calls("new")
        raw = c["raw"]
        words = raw[raw.index("--ledger") + 2:]
        self.assertEqual(words, ["--title=One colour log",
                                 "--stands=ADR 1 and ADR 3 both log each colour.",
                                 "--choice=Should one ADR hold the colour log?",
                                 "--option=Merge: ADR 3 holds the log, ADR 1 drops it",
                                 "--option=Keep both: nothing changes",
                                 "--recommend=Merge: one place to change it."])
        self.assertFalse([w for w in raw if w.startswith(GONE)], raw)
        with open(self.where(top, LED + ".proposals.txt")) as fh:
            [line] = fh.read().splitlines()
        for flag in GONE:
            self.assertNotIn(flag, line)


class C5Rubric(unittest.TestCase):
    def test_c5_rubric_reviews_adrs_and_names_no_statement_field(self):
        _, text = review.rubric(review.LEDGER)
        self.assertEqual(review.names(text), ["process", "merge", "shorter", "retire", "unclear"])
        self.assertIn("ADR", text)
        for gone in ("statements", "retires", "(rewords", "RFC 2119", "1.3"):
            self.assertNotIn(gone, text)

    def test_c5_rubric_its_example_parses_as_the_five_field_proposal(self):
        _, text = review.rubric(review.LEDGER)
        block = text.split("```json\n", 1)[1].split("\n```", 1)[0]
        findings, proposals = ledger.parse_reply(fenced(json.loads(block)),
                                                 set(review.names(text)))
        self.assertTrue(findings and proposals)
        raw = json.loads(block)["proposals"]
        for p in raw:
            self.assertEqual(sorted(p), sorted(FIVE))
        for f in findings:
            self.assertRegex(f["lines"], r"\A\d+(, \d+)*\Z")


if __name__ == "__main__":
    unittest.main()
