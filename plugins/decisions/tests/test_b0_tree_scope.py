"""b0-block-numbers, hq line b0bac5440550 item 1: `render --scope tree` writes each ADR in prose
of `Every session of the tree` into the tree's folder file after its number and title, in
number order, and `render --check --scope tree` then exits 0. The project is the made-up print
daemon `spoold`; every folder is made under a temp dir, with a temp home."""

import os
import unittest

from tests.test_d46_adr_log import prose
from tests.test_d47_format2_reads import Base

TREE = "Every session of the tree"
P26 = "Each session of the tree names its spool files by number."
P21 = "Each session of the tree reads `spool.conf` before it starts a job."


class TreeScope(Base):
    """The tree's file, written by the verb, as a session of the tree loads it."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_tree_scope_check_after_render",
             "test_tree_scope_numbers_each_decision_in_number_order",)

    def target(self):
        folder = os.path.join(self.tmp, "suite")
        os.makedirs(folder)
        self.repo("suite-hq", folder=folder,
                  adrs=self.fixture() + [(26, prose(26, P26, area=TREE, title="Numbered files")),
                                  (21, prose(21, P21, area=TREE, title="Config first"))])
        self.ok("render")
        self.ok("render", "--scope", "tree")
        return os.path.join(folder, "CLAUDE.md")

    def test_tree_scope_numbers_each_decision_in_number_order(self):
        text = self.read(self.target())
        first = "21. **Config first.** %s\n" % P21
        second = "26. **Numbered files.** %s\n" % P26
        self.assertIn(first, text)
        self.assertIn(second, text)
        self.assertLess(text.index(first), text.index(second))
        self.assertIn("## Rules for every session in this tree\n", text)

    def test_tree_scope_check_after_render(self):
        self.target()
        code, out, err = self.run_cli("render", "--check", "--scope", "tree")
        self.assertEqual(code, 0, out + err)


if __name__ == "__main__":
    unittest.main()
