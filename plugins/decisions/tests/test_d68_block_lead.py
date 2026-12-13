"""d68 (design/packets/d68-block-lead-and-question-voice.md): a format-2 block's first line
names the ADR folder and the propose verb, its second part's lead drops `other` when no
`Every session` statement stands before it, a tree's file from a format-2 ledger takes the
same sentence, and the skill pages hold one rule for the voice of a question. Fixture N is
d66's: `init --format 2` with one accepted ADR in an area; fixture E adds an accepted ADR
in `Every session`; fixture F is test_tree_scope's format-1 ledger with its block. The
project is the made-up spool daemon `spoold`. Rows r1 to r5 are the packet's."""

import os
import re
import subprocess
import sys
import unittest

from decisions import render, speak, tree
from tests.hermetic import SAMPLE
from tests.test_d47_format2_reads import PROSE3, PROSE9
from tests.test_d47_format2_reads import Base as D47Base
from tests.test_d66_archive_readers import Base as D66Base
from tests.test_tree_scope import SAMPLE_BLOCK, TREE_FILE, Tree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugin")
TARGET = render.TARGET
FIRST = ("Generated from `%s` by `%s`; change a rule with `%s`, never by editing this block "
         "or `%s`.")
EVERY = ("---\nadr: 10\ntitle: Plain words\nstatus: proposed\narea: Every session\n"
         "date: 2026-12-02\n---\n# ADR 10: Plain words\n\n## Context\nWords drift.\n\n"
         "## Decision\n- 10.1 Every session MUST use plain words.\n\n## Consequences\n")
RULE = "the voice of a question"
SHOW = "`agentik decisions show N`"


def inside(text):
    return text.split(render.BEGIN + "\n")[1].split(render.END)[0].splitlines()


def beside():
    return FIRST % ("decisions/", "agentik decisions render", "agentik decisions propose",
                    "DECISIONS.md")


class Block(D66Base):
    """R1, R2, R4 on fixture N and E."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_beside_the_ledger", "test_r1_elsewhere")

    def block(self):
        return inside(self.read(TARGET).decode("utf-8"))

    def fixture_e(self):
        self.fixture_n()
        draft = self.path("decisions", "proposed", "0010-plain-words.md")
        with open(draft, "w", encoding="utf-8") as handle:
            handle.write(EVERY)
        self.ok("accept", "10", "--source", "s")

    def test_r1_beside_the_ledger(self):
        self.fixture_n()
        self.assertEqual(self.block()[0], beside())

    def test_r1_elsewhere(self):
        self.fixture_n()
        other = os.path.join(self.tmp, "other", TARGET)
        os.makedirs(os.path.dirname(other))
        with open(other, "w", encoding="utf-8") as handle:
            handle.write("%s\n%s\n" % (render.BEGIN, render.END))
        ledger = self.path("DECISIONS.md")
        self.ok("render", "--ledger", ledger, "--into", other)
        with open(other, encoding="utf-8") as handle:
            first = inside(handle.read())[0]
        source = tree.tilde(ledger)
        self.assertEqual(first, FIRST % (
            tree.tilde(self.path("decisions")) + "/",
            "agentik decisions render --ledger %s --into %s" % (source, tree.tilde(other)),
            "agentik decisions propose --ledger %s" % source, source))
        # tree.SOURCE reads the ledger from R1's line
        self.assertEqual(tree.named_ledger("%s\n%s\n%s\n" % (render.BEGIN, first, render.END),
                                           other, render.BEGIN, render.END),
                         os.path.realpath(ledger))

class ThisRepo(unittest.TestCase):
    """R4: this repo's own block, rendered by the worktree's tool."""

    def test_r4_this_repo_is_fresh(self):
        found = subprocess.run(
            [sys.executable, "-m", "decisions", "render", "--check"], cwd=ROOT,  # c2 R4
            env=dict(os.environ, PYTHONPATH=os.path.join(PLUGIN, "lib")),
            capture_output=True, text=True)
        self.assertEqual(found.returncode, 0, found.stdout + found.stderr)
        with open(os.path.join(ROOT, TARGET), encoding="utf-8") as handle:
            self.assertEqual(inside(handle.read())[0], beside())


class Areas(D47Base):
    """R2 with `block: areas`."""

class TreeFile(D47Base):
    """R3: a tree's file from a format-2 ledger with the tree's area."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_format_two",)

    def test_r3_format_two(self):
        folder = os.path.join(self.tmp, "suite")
        os.makedirs(folder)
        tree_adr = PROSE9.replace("area: Transport", "area: Every session of the tree")
        self.assertNotEqual(tree_adr, PROSE9)
        self.repo("suite-hq", folder=folder, adrs=[(3, PROSE3), (9, tree_adr)])
        self.ok("render", "--scope", "tree")
        first = inside(self.read(os.path.join(folder, TARGET)))[0]
        self.assertEqual(first, "<!-- %s -->" % FIRST % (
            "suite-hq/decisions/", "agentik decisions render --scope tree",
            # c2 R3: propose names the main checkout's ledger
            "agentik decisions propose --ledger %s" % tree.shell_word(tree.tilde(
                os.path.join(folder, "suite-hq", "DECISIONS.md"))),
            "suite-hq/DECISIONS.md"))


class FormatOne(Tree):
    """Fixture F: a format-1 ledger's block (R1) and tree's file (R3) as at the pin."""

    def test_r1_format_one(self):
        self.write(self.ledger, self.read(SAMPLE))
        code, _, err = self.render()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(os.path.join(self.repo, TARGET)), SAMPLE_BLOCK)

    def test_r3_format_one(self):
        code, out, err = self.render("--scope", "tree")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(self.target), TREE_FILE)


def page(*parts):
    with open(os.path.join(PLUGIN, *parts), encoding="utf-8") as handle:
        return handle.read()


def description(text):
    return text.split("\n---\n")[0]


class Voice(unittest.TestCase):
    """R5, R6, R8: the rule in the `decisions` skill, one pointer in each other page, the
    render's contract and the README source."""

    def test_r5_the_rule(self):
        text = page("skills", "decisions", "SKILL.md")
        self.assertEqual(text.lower().count(RULE), 1)
        rule = re.search(r"\*\*The voice of a question\.\*\*(.*?)(?=\n- |\n#)", text, re.S)
        self.assertIsNotNone(rule)
        body = " ".join(rule.group(1).split())
        for word in ("third person", "`the owner`", "`the session`", "outcome", "possessive",
                     "since "):
            self.assertIn(word, body)

    def test_r5_r6_the_pointers(self):
        for parts in (("commands", "new.md"), ("skills", "instruct", "SKILL.md"),
                      ("skills", "ask", "SKILL.md")):
            text = page(*parts)
            self.assertEqual(text.lower().count(RULE), 1, parts)
            line = " ".join(text.split())
            at = line.lower().index(RULE)
            self.assertIn("`decisions` skill", line[at - 80:at + 120], parts)

    def test_r5_no_description_grows(self):
        # each page's front matter in bytes at the pin, d67c5e5
        for parts, size in ((("commands", "new.md"), 301),
                            (("skills", "instruct", "SKILL.md"), 454),
                            (("skills", "ask", "SKILL.md"), 240),
                            (("skills", "decisions", "SKILL.md"), 231)):
            self.assertLessEqual(len(description(page(*parts)).encode()), size, parts)

    def test_r5_r6_the_render_keeps_the_voice(self):
        for word in ("third person", "`the owner`", "`the session`"):
            self.assertIn(word, speak.CONTRACT)

    def test_r5_r8_the_readme_source(self):
        with open(os.path.join(ROOT, "design", "readme", "source.md"), encoding="utf-8") as h:
            text = " ".join(h.read().split())
        for word in ("third person", "`the owner`", "`the session`", "outcome", "Before:",
                     "After:", "`decisions/`", "`agentik decisions propose`"):
            self.assertIn(word, text)
