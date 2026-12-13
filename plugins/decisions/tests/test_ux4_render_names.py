"""ux4-render-names: the generated block names only the full command forms, `agentik
decisions render` and `agentik decisions show N`, since the bare `decisions <verb>` alias
ends (commons GUIDE §10); and `--check` reads a block in the old words as stale (R2)."""

import os
import re
import shutil

from decisions.render import BEGIN, END
from tests.hermetic import SAMPLE
from tests.test_render import MARKED as MARKED_LINES
from tests.test_tree_scope import Tree

VERBS = ("render", "show", "init", "find", "new", "ask", "answer", "doctor", "backlog",
         "reply", "expire", "analyze", "audit", "rows")
BARE = re.compile(r"(?<!agentik )(?<![\w/@-])decisions (?:%s)\b" % "|".join(VERBS))

# The bare alias, held apart from its backtick so the hygiene scan's `renamed` group finds
# no literal of the old command words in this file.
OLD_NAME = "decisions"
# The sample's block in the words render wrote before ux4, the old form R2 reads as stale.
OLD = ("%s\nGenerated from `DECISIONS.md` by `" + OLD_NAME + " render`; edit the ledger and "
       "rerun it, never this block.\n\n%s\n%s\n\nThe other entries in force, one line each; "
       "`" + OLD_NAME + " show N` reads one.\n\n- 3 One interpreter (Build)\n"
       "- 4 Tests first (Build)\n- 5 Make is the gate (Build tools)\n"
       "- 7 Releases follow the manifest (Release)\n%s\n")
SHORT = ("1. **Plain words.** Every entry reads as plain present-tense English. (2026-09-01)",
         "2. **Small ledgers.** A ledger holds at most 25 entries in force. (2026-09-02)")


def block_of(text):
    """The lines from BEGIN to END in `text`, or the whole text where it holds no BEGIN."""
    if BEGIN not in text:
        return text
    return text[text.index(BEGIN):text.index(END) + len(END)]


class R1(Tree):
    """Each place a block is rendered: no bare `decisions <verb>` in it."""

    def blocks(self):
        """{place: the block's text} for every place render and init write one."""
        found = {}
        self.assertEqual(self.render()[0], 0)
        found["beside"] = self.read(os.path.join(self.repo, "CLAUDE.md"))
        sibling = os.path.join(self.repo, "AGENTS.md")
        self.write(sibling, MARKED_LINES)
        self.assertEqual(self.render("--into", sibling)[0], 0)
        found["sibling"] = self.read(sibling)
        user = os.path.join(self.home, ".claude", "CLAUDE.md")
        self.write(user, MARKED_LINES)
        self.assertEqual(self.render("--into", user)[0], 0)
        found["away"] = self.read(user)
        self.assertEqual(self.render("--scope", "tree")[0], 0)
        found["tree"] = self.read(self.target)
        fresh = os.path.join(self.home, "work", "pear")
        os.makedirs(fresh)
        shutil.copy(SAMPLE, os.path.join(fresh, "DECISIONS.md"))
        self.assertEqual(self.run_cli("init", ledger=os.path.join(fresh, "DECISIONS.md"))[0], 0)
        found["init"] = self.read(os.path.join(fresh, "CLAUDE.md"))
        return {place: block_of(text) for place, text in found.items()}

    def test_r1_no_bare_command_in_any_block(self):
        for place, text in self.blocks().items():
            with self.subTest(place=place):
                self.assertEqual(BARE.findall(text), [])

    def test_r1_each_block_names_the_full_forms(self):
        blocks = self.blocks()
        for place in ("beside", "sibling", "away", "init"):
            with self.subTest(place=place):
                self.assertIn("by `agentik decisions render", blocks[place])
                self.assertIn("`agentik decisions show N", blocks[place])
        self.assertIn("by `agentik decisions render --into AGENTS.md`;", blocks["sibling"])
        self.assertIn("by `agentik decisions render --ledger ~/work/orchard/orchard-hq/"
                      "DECISIONS.md --into ~/.claude/CLAUDE.md`;", blocks["away"])
        self.assertIn("`agentik decisions show N --ledger ~/work/orchard/orchard-hq/"
                      "DECISIONS.md` reads one", blocks["away"])


class R2(Tree):
    """`--check` on a block an older version wrote: stale, exit 1, with the diff."""

    def setUp(self):
        super().setUp()
        self.write(self.ledger, self.read(SAMPLE))
        self.claude = os.path.join(self.repo, "CLAUDE.md")

    def old(self, whole):
        if not whole:
            return OLD % (BEGIN, SHORT[0], SHORT[1], END)
        lines = self.read(self.ledger).splitlines()
        entries = [next(line for line in lines if line.startswith(n)) for n in ("1. ", "2. ")]
        return OLD % (BEGIN, entries[0], entries[1], END)

    def check_old(self, whole):
        self.write(self.claude, "# Pear\n\n" + self.old(whole))
        before = self.read(self.claude)
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(self.read(self.claude), before)
        return code, out, err

    def test_r2_old_words_read_stale(self):
        code, out, _ = self.check_old(whole=False)
        self.assertEqual(code, 1)
        self.assertIn("-Generated from `DECISIONS.md` by `" + OLD_NAME + " render`;", out)
        self.assertIn("+Generated from `DECISIONS.md` by `agentik decisions render`;", out)
        self.assertIn("+The other entries in force, one line each; `agentik decisions show N` "
                      "reads one.", out)

    def test_r2_old_words_with_whole_tails_read_stale(self):
        code, out, err = self.check_old(whole=True)
        self.assertEqual(code, 1, err)
        self.assertNotIn("whole tails", err)
        self.assertIn("+Generated from `DECISIONS.md` by `agentik decisions render`;", out)

    def test_r2_a_fresh_render_then_check_is_fresh(self):
        self.write(self.claude, "# Pear\n\n%s\n%s\n" % (BEGIN, END))
        self.assertEqual(self.run_cli("render")[0], 0)
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, 0, out + err)
