"""Wish-list rows of rw2-respeak-render: the measure's sentence bounds (n19)
and the plain-English misfires of the ledger_idiom suggestions (n15).

Run: python3 -m unittest tests.test_rw2_respeak_render
"""
import importlib.util
import os
import unittest

HERE = os.path.dirname(__file__)
MEASURE_PATH = os.path.join(HERE, "..", "plugin", "scripts", "respeak-measure.py")
PACK_DIRS = [os.path.join(HERE, "..", "plugin", "corpus", "packs", p) for p in ("core-clarity", "agentik-house")]

_spec = importlib.util.spec_from_file_location("respeak_measure_rw2", MEASURE_PATH)
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)
FULL = rm.load_packs(PACK_DIRS)


def suggest_hits(text):
    hits = rm.scan_doc(rm.strip_exempt(text), FULL, [])
    return [x for h in hits["suggest"] for x in h["hits"]]


class TestDecimalPointIsNoSentenceMark(unittest.TestCase):
    """n19: "rides the 2.3 tag" showed as "rides the 2."."""

    def test_sentence_window_reads_past_a_decimal_point(self):
        text = "The cache fix rides the 2.3 tag. Next sentence."
        i = text.index("rides")
        self.assertEqual(rm.sentence_window(text, i, i + 5), "The cache fix rides the 2.3 tag.")

    def test_a_suggest_hit_shows_its_whole_sentence(self):
        hits = suggest_hits("The cache fix rides the 2.3 tag.\n")
        self.assertEqual([h["sentence"] for h in hits], ["The cache fix rides the 2.3 tag."])

    def test_a_period_after_a_digit_still_ends_a_sentence(self):
        text = "It ships in 2. The fix rides it."
        i = text.index("rides")
        self.assertEqual(rm.sentence_window(text, i, i + 5), " The fix rides it.")


class TestPlainEnglishMisfires(unittest.TestCase):
    """n15: the review's plain-English misses, excepted by the phrase itself."""

    def test_the_named_phrases_pass(self):
        for s in ("We paid a visit to the site.\n", "The town pays tribute to the crew.\n",
                  "The ball lands in the net.\n", "The bird landed on the roof.\n",
                  "The joke landed well.\n", "The cat lands on its feet.\n"):
            with self.subTest(sentence=s.strip()):
                self.assertEqual(suggest_hits(s), [])

    def test_the_idiom_beside_them_is_still_asked(self):
        for s in ("The patch lands after the ball game.\n", "Every request pays for a visit.\n"):
            with self.subTest(sentence=s.strip()):
                self.assertTrue(suggest_hits(s))


if __name__ == "__main__":
    unittest.main()
