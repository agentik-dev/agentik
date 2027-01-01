"""Packet s5c-merge, the page: docs/spec-merge.md, its worked example run as it is written over
the checkout of tests/merge_fixture.py, and the example file docs/examples/seeds.md.

The test makes the edits the page shows and holds each output of the page byte for byte: the
raises, the batch's words against the records, the file's difference, the lint with both
inputs, the intake and `status`. Every run is a child process of the launcher in a temp git
checkout with a temp home and the user's git configuration switched off. A text is split on
`\\n` alone.
"""

import difflib
import json
import os
import shlex
import subprocess
import unittest

from tests import merge_fixture
from tests.test_s2_intake import LAUNCHER, ROOT, Temp
from tests.test_s5b_author_page import blocks, section
from tests._timing import scaled

PAGE = os.path.join(ROOT, "docs", "spec-merge.md")
EXAMPLE = os.path.join(ROOT, "docs", "examples", "seeds.md")
LIVE = "requirements/seeds.md"
LINT = ("lint", LIVE, "--history", "requirements/seeds/intake.jsonl", "--proposals",
        "requirements/seeds/proposals.jsonl")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def example_blocks():
    return blocks("A worked example", PAGE)


def difference(before, after):
    """The page's form of a file's difference: each line taken out as `-`, each line put in as
    `+`, in the order of a unified diff with no context; blank lines left out."""
    out = []
    for line in difflib.unified_diff(before.split("\n"), after.split("\n"), n=0, lineterm=""):
        if line.startswith(("---", "+++", "@@")) or line in ("-", "+"):
            continue
        out.append(line)
    return out


def edits(text):
    """The edits the page's example makes to revision 1, as the person's answers ask."""
    proposed = dict((p[1][0] if p[1] else None, p[3]) for p in merge_fixture.PROPOSALS)
    old = [ln for ln in text.split("\n") if ln.startswith("- R1.2: ")][0]
    text = text.replace(old + "\n", "- R1.2: %s\n" % proposed["R1.2"], 1)
    last = [ln for ln in text.split("\n") if ln.startswith("- R2.1: ")][0]
    text = text.replace(last + "\n", last + "\n- R2.2: %s\n" % proposed[None], 1)
    text = text.replace("\nrevision: 1\nstatus: ready\n", "\nrevision: 2\nstatus: draft\n", 1)
    return text + "\n## Answered\n\n- P1: taken\n- P2: taken as R2.2\n"


class Example(Temp):
    """The fixture's checkout, made by the script's own function."""

    def setUp(self):
        Temp.setUp(self)
        self.repo = merge_fixture.make(os.path.join(self.tmp, "seed-library"), env=self.env)

    def tool(self, *argv):
        return subprocess.run([LAUNCHER] + list(argv), cwd=self.repo, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=scaled(60))

    def live(self):
        return read(os.path.join(self.repo, LIVE))

    def place(self, text):
        self.write(os.path.join(self.repo, LIVE), text)

    def ran(self, block, n=0):
        """Run the `$ ` line at `n` of a block; hold its stdout to the lines after it."""
        line = block[n]
        self.assertTrue(line.startswith("$ agentik spec "), line)
        p = self.tool(*shlex.split(line[len("$ agentik spec "):]))
        self.assertEqual(p.stderr, b"")
        end = next((k for k in range(n + 1, len(block)) if block[k].startswith("$ ")),
                   len(block))
        self.assertEqual(p.stdout.decode("utf-8").split("\n")[:-1], block[n + 1:end])
        return p


class TheFixture(Example):
    def test_the_pages_raises_make_the_fixtures_proposals_log(self):
        log = os.path.join(self.repo, "requirements", "seeds", "proposals.jsonl")
        made = read(log)
        os.remove(log)
        block = example_blocks()[0]
        self.assertEqual(len(block), 4)
        for n in (0, 2):
            self.assertEqual(self.ran(block, n).returncode, 0)
        self.assertEqual(read(log), made)

    def test_the_script_makes_the_checkout_and_refuses_a_folder_not_empty(self):
        target = os.path.join(self.tmp, "by-script")
        script = os.path.join(ROOT, "tests", "merge_fixture.py")
        run = dict(env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                   stderr=subprocess.PIPE, timeout=scaled(60))
        p = subprocess.run(["/usr/bin/python3", script, target], **run)
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(p.stdout, ("merge_fixture: made %s\n" % target).encode())
        for name in ("seeds.md", "seeds/1.md", "seeds/intake.jsonl", "seeds/proposals.jsonl"):
            self.assertTrue(os.path.isfile(os.path.join(target, "requirements", name)), name)
        p = subprocess.run(["/usr/bin/python3", script, target], **run)
        self.assertEqual(p.returncode, 2)
        self.assertIn(b"is not empty", p.stderr)


class TheBatch(Example):
    def test_the_batch_holds_each_open_proposals_reason_and_sentences(self):
        p = self.tool("status", "seeds", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        key = json.loads(p.stdout)["keys"][0]
        self.assertEqual(key["revision"], 1)
        found = key["proposals"]
        self.assertEqual([(x["id"], x["kind"], x["against"], x["stale"]) for x in found],
                         [("P1", "question", ["R1.2"], False), ("P2", "uncovered", [], False)])
        batch = example_blocks()[1]
        items = [ln for ln in batch if ln[:1].isdigit()]
        self.assertEqual(len(items), 2)
        lines = [ln.strip() for ln in batch]
        sentence = [ln for ln in self.live().split("\n") if ln.startswith("- R1.2: ")][0][8:]
        self.assertIn("R1.2 now:      " + sentence, lines)
        self.assertIn("R1.2 proposed: " + found[0]["proposed"], lines)
        self.assertIn("Proposed new sentence: " + found[1]["proposed"], lines)
        for x in found:
            self.assertIn("Why: " + x["reason"], lines)
            self.assertIn("%s: " % x["id"], " ".join(items))
        firsts = [ln for ln in lines if ln.startswith("a. ")]
        self.assertEqual([ln.split(":", 1)[0] for ln in firsts],
                         ["a. Take it (recommended)",
                          "a. Take it as a new sentence (recommended)"])


class TheEdits(Example):
    def test_the_edits_give_the_example_and_the_pages_difference(self):
        before = self.live()
        after = edits(before)
        self.assertEqual(after, read(EXAMPLE).replace("\nstatus: ready\n", "\nstatus: draft\n",
                                                      1))
        self.assertEqual(difference(before, after), example_blocks()[2])

    def test_the_lint_passes_the_intake_closes_both_and_status_reads_both_owed(self):
        self.place(edits(self.live()))
        lint = example_blocks()[3]
        self.assertEqual(lint[0], "$ agentik spec " + " ".join(LINT))
        self.assertEqual(self.ran(lint).returncode, 0)
        self.place(read(EXAMPLE))
        self.assertEqual(self.ran(example_blocks()[4]).returncode, 0)
        closes = [json.loads(x) for x in read(os.path.join(
            self.repo, "requirements", "seeds", "proposals.jsonl")).split("\n") if '"closed"' in x]
        self.assertEqual([(c["id"], c["closed"], c.get("as")) for c in closes],
                         [("P1", "taken", "R1.2"), ("P2", "taken", "R2.2")])
        self.assertEqual(read(os.path.join(self.repo, "requirements", "seeds", "2.md")),
                         read(EXAMPLE))
        self.assertEqual(self.ran(example_blocks()[5]).returncode, 0)
        p = self.tool("status", "seeds", "--json")
        states = dict((x["id"], x["state"]) for x in json.loads(p.stdout)["keys"][0]["ids"])
        self.assertEqual((states["R1.2"], states["R2.2"]), ("owed", "owed"))
        self.assertEqual(json.loads(p.stdout)["keys"][0]["proposals"], [])

    def test_the_two_lines_in_a_draft_leave_both_proposals_open(self):
        self.assertIn("until the intake of a revision whose `## Answered` holds its line takes "
                      "that revision in; a line in a draft closes nothing.",
                      " ".join(read(PAGE).split()))
        self.place(edits(self.live()))
        self.assertIn("\nstatus: draft\n", self.live())
        self.assertEqual(self.tool(*LINT).returncode, 0)
        p = self.tool("status", "seeds", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        key = json.loads(p.stdout)["keys"][0]
        self.assertEqual([x["id"] for x in key["proposals"]], ["P1", "P2"])
        self.assertEqual(key["closed"], [])

    def test_a_dropped_answer_line_is_refused_by_nothing_and_leaves_its_proposal_open(self):
        text = edits(self.live()).replace("- P2: taken as R2.2\n", "")
        self.place(text)
        self.assertEqual(self.tool(*LINT).returncode, 0)
        self.place(text.replace("\nstatus: draft\n", "\nstatus: ready\n", 1))
        p = self.tool("intake", LIVE)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn(b"closed: P1 taken\n", p.stdout)
        self.assertNotIn(b"P2", p.stdout)
        p = self.tool("status", "seeds", "--json")
        self.assertEqual([x["id"] for x in json.loads(p.stdout)["keys"][0]["proposals"]], ["P2"])


class TheText(unittest.TestCase):
    def test_the_page_links_the_example_and_the_proposals_page(self):
        text = read(PAGE)
        self.assertEqual(text.count("](examples/seeds.md)"), 1)
        self.assertIn("](spec-proposals.md)", text)
        self.assertIn("never one at a time and never with a proposal left out",
                      " ".join(" ".join(section("The batch", PAGE)).split()))
