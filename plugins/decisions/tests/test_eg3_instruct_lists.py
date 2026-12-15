"""eg3: the instruct skill's step 7 says the two rules the session plugin's lane holds on an
edit-gates list: what a list's draft may hold (R1), and that a list only grows without the
owner's typed answer at a terminal (R2)."""

import unittest

from tests.test_e4_hq_rows import AUDIT, step
from tests.test_instruct import INSTRUCT

GATED = "- a hand line, a page or a settings file the edit gates list"
FIRST = "- an instruction file (`CLAUDE.md`, `AGENTS.md`) no list names"
TRAILER = "`asks: nothing; the draft only adds to the list`"
LAST = "the preview's last line, whole"


def item(head, before=None):
    """Step 7's item from `head` to `before`, or to the step's end."""
    text = step(INSTRUCT, 7)
    start = text.index(head)
    return text[start:text.index(before, start) if before else len(text)]


class R1WhatADraftHolds(unittest.TestCase):

    def test_the_gated_files_item_names_the_lines_and_each_refused_kind(self):
        text = item(GATED, "- a hand line or a page no list names")
        for words in ("A draft of a checkout's or a folder's `edit-gates` list holds only "
                      "blank lines, `#` comments and positive paths or globs relative to its "
                      "folder",
                      "a line starting `!`, `/` or `~`", "a `..` part", "a control character",
                      "a list file reached through a symbolic link", "each named",
                      "the user's list keeps absolute and `~/` lines"):
            self.assertIn(words, text, words)

    def test_the_instruction_files_list_follows_the_grammar(self):
        text = item(FIRST)
        self.assertIn("a path relative to `<repo>`", text)


class R2AListOnlyGrows(unittest.TestCase):

    def test_a_kept_list_is_written_as_before_and_a_removal_waits_for_the_owner(self):
        text = item(GATED, "- a hand line or a page no list names")
        for words in ("A list only grows without a yes",
                      "a draft that keeps every active pattern of the list, and of `HEAD`'s "
                      "copy where it is tracked, is written on the hash alone",
                      "one that removes or changes a pattern is refused unless the owner types "
                      "the code the write prints at a terminal",
                      "the session cannot type it and no flag or variable stands in",
                      "hand the owner the preview's `on the owner's yes:` line, `--expect "
                      "<hash>`, to run in a terminal of their own, and wait"):
            self.assertIn(words, text, words)


class R5ThePreviewSaysWhetherItAsks(unittest.TestCase):
    """Review 1 F1: the page reads the preview's `asks:` line and never predicts it."""

    def test_both_items_follow_the_asks_line(self):
        for text in (item(GATED, "- a hand line or a page no list names"), item(FIRST)):
            for words in (TRAILER, "any other last line", "a terminal of their own"):
                self.assertIn(words, text, words)

    def test_the_gated_files_item_names_the_first_list(self):
        """Review 3 F1 (R8): the tool asks on a first list only where a folder list at or
        below the top holds an active pattern, not wherever one is in force."""
        text = item(GATED, "- a hand line or a page no list names")
        self.assertIn("a top's first list asks where a folder list at or below it holds an "
                      "active pattern (an empty list or one of comments alone asks nothing)",
                      text)
        self.assertNotIn("is in force", text)
        self.assertIn("never predict it", text)

    def test_each_asks_case_is_tied_to_its_act_in_one_clause(self):
        """Review 3 N1 (R8): a page with the two branches swapped fails, in both items."""
        gated = item(GATED, "- a hand line or a page no list names")
        for words in ("where that last line is " + TRAILER + ", run `--expect` yourself;",
                      "on any other last line, since the session cannot type it and no "
                      "flag or variable stands in, hand the owner the preview's `on the "
                      "owner's yes:` line, `--expect <hash>`, to run in a terminal of their "
                      "own, and wait"):
            self.assertIn(words, gated, words)
        first = item(FIRST)
        for words in ("where it is " + TRAILER + ", run the list's write again with "
                      "`--expect <hash>`;",
                      "on any other last line the owner runs the list's `on the owner's yes:` "
                      "line in a terminal of their own"):
            self.assertIn(words, first, words)
        for text in (gated, first):
            self.assertNotIn("any other last line, run `--expect`", text)
            self.assertNotIn("any other last line run `--expect`", text)

    def test_the_instruction_files_list_is_not_said_to_go_unasked(self):
        text = item(FIRST)
        self.assertNotIn("only adds a line", text)
        self.assertNotIn("written as before", text)


class F6TheVerdictIsTheLastLineWhole(unittest.TestCase):
    """eg5 R3 F6 (session eg5 R2, R7): no `--expect` instruction comes ahead of the verdict;
    both items read the preview's last line, whole, never a substring; a gated file that is no
    list always goes to the owner's terminal."""

    def test_no_expect_instruction_comes_ahead_of_the_verdict(self):
        gated = item(GATED, "- a hand line or a page no list names")
        self.assertNotIn("on yes, run it again with `--expect <hash>`", gated)
        self.assertLess(gated.index(LAST), gated.index("--expect"))
        first = item(FIRST)
        verdict = first.index(LAST)
        self.assertLess(verdict, first.index("--expect"))

    def test_both_items_read_the_last_line_whole_never_a_substring(self):
        for text in (item(GATED, "- a hand line or a page no list names"), item(FIRST)):
            self.assertIn(LAST, text)
            self.assertIn(TRAILER, text)
            self.assertNotIn("on `asks: nothing`", text)
            self.assertNotIn("said `asks: nothing`", text)
            self.assertNotIn("the preview's `asks:` line", text)
        gated = item(GATED, "- a hand line or a page no list names")
        self.assertIn("never a substring of the preview", gated)
        self.assertIn("`+# asks: nothing`", gated)

    def test_a_gated_file_that_is_no_list_always_goes_to_the_owner(self):
        gated = item(GATED, "- a hand line or a page no list names")
        self.assertIn("A gated file that is no list always asks: the hash alone never "
                      "writes it", gated)
        first = item(FIRST)
        tail = first[first.index("Then write the file"):]
        self.assertIn("agentik session gates write <file> --from <draft> --preview", tail)
        self.assertIn("the owner runs its `on the owner's yes:` line, `--expect <hash>`, in a "
                      "terminal of their own", tail)
        self.assertNotIn("then `--expect <hash>`", tail)
        self.assertNotIn("run `--expect`", tail)


class R9AuditStep6(unittest.TestCase):
    """eg5 R9 (a): the audit skill's step 6 writes through the same lane: the list's verdict
    read whole, and the hand file always by the owner's own terminal."""

    def test_the_list_is_written_on_its_verdict_and_the_file_by_the_owner(self):
        text = step(AUDIT, 6)
        self.assertIn(LAST, text)
        self.assertIn("where it is " + TRAILER + ", run it again with `--expect <hash>`", text)
        self.assertIn("on any other last line the owner runs its `on the owner's yes:` line in "
                      "a terminal of their own", text)
        self.assertIn("A gated file that is no list always asks", text)
        self.assertNotIn("its diff shown, then `--expect <hash>`", text)
        self.assertNotIn("and `--expect <hash>` as above", text)
        self.assertLess(text.index(LAST), text.index("run it again with `--expect"))


if __name__ == "__main__":
    unittest.main()
