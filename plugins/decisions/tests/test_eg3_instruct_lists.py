"""eg3: the instruct skill's step 7 says the two rules the session plugin's lane holds on an
edit-gates list: what a list's draft may hold (R1), and that a list only grows without the
owner's typed answer at a terminal (R2)."""

import unittest

from tests.test_e4_hq_rows import step
from tests.test_instruct import INSTRUCT

GATED = "- a hand line, a page or a settings file the edit gates list"
FIRST = "- an instruction file (`CLAUDE.md`, `AGENTS.md`) no list names"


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
                      "copy where it is tracked, is written with `--expect` as before",
                      "one that removes or changes a pattern is refused unless the owner types "
                      "the code the write prints at a terminal",
                      "the session cannot type it and no flag or variable stands in",
                      "hand the owner the `--expect <hash>` line to run in a terminal of their "
                      "own, and wait"):
            self.assertIn(words, text, words)


class R5ThePreviewSaysWhetherItAsks(unittest.TestCase):
    """Review 1 F1: the page reads the preview's `asks:` line and never predicts it."""

    def test_both_items_follow_the_asks_line(self):
        for text in (item(GATED, "- a hand line or a page no list names"), item(FIRST)):
            for words in ("`asks: nothing`", "any other `asks:` line",
                          "a terminal of their own"):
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
        for words in ("on `asks: nothing` run `--expect` yourself;",
                      "on any other `asks:` line, since the session cannot type it and no "
                      "flag or variable stands in, hand the owner the `--expect <hash>` line "
                      "to run in a terminal of their own, and wait"):
            self.assertIn(words, gated, words)
        first = item(FIRST)
        for words in ("run the list's write again with `--expect <hash>` where its preview "
                      "said `asks: nothing`;",
                      "on any other `asks:` line the owner runs that line in a terminal of "
                      "their own"):
            self.assertIn(words, first, words)
        for text in (gated, first):
            self.assertNotIn("any other `asks:` line run `--expect`", text)
            self.assertNotIn("said any other `asks:` line", text)

    def test_the_instruction_files_list_is_not_said_to_go_unasked(self):
        text = item(FIRST)
        self.assertNotIn("only adds a line", text)
        self.assertNotIn("written as before", text)


if __name__ == "__main__":
    unittest.main()
