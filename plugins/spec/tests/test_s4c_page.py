"""The surface of the closes: docs/spec-proposals.md's section `How a proposal closes`, whose
example runs as it is written after the page's first worked example; the closes in the format's
page and `owed` by a closed proposal in the allocation's; the help of `intake` and `lint`.
Every run is a child process in a temp git checkout with a temp home.
"""

import json
import os
import shlex

from tests.test_s2_intake import ROOT, Checkout, unanswered
from tests.test_s4b_page import QUEUE, example, page

DOCS = os.path.join(ROOT, "docs")
OLD_ANSWER = "- P3: taken as R12.3\n"
NEW_ANSWERS = ("- P1: answered: The count includes the worktree in progress.\n"
               "- P2: declined: The report keeps to the worktrees it removed.\n")


def doc(name):
    with open(os.path.join(DOCS, name), encoding="utf-8") as fh:
        return fh.read()


def closes_section():
    return page().split("\n## How a proposal closes\n", 1)[1].split("\n## ", 1)[0]


def blocks():
    """The section's two blocks: its runs, a list of (argv, the lines printed), and the log's
    last lines."""
    found = closes_section().split("```\n")[1::2]
    assert len(found) == 2
    runs = []
    for row in found[0].splitlines():
        if row.startswith("$ "):
            runs.append((shlex.split(row[2:]), []))
        else:
            runs[-1][1].append(row)
    return runs, found[1]


class TheClosesExample(Checkout):
    def test_the_sections_example_runs_as_written_after_the_first(self):
        self.live = os.path.join(self.req, "queue.md")
        self.lives = [self.live]
        with open(QUEUE, "rb") as fh:
            first = fh.read().decode("utf-8")
        # the first revision's answer names P3, which no log holds yet (row sp1 R3)
        self.write(self.live, unanswered(first))
        p = self.run_tool("intake", "requirements/queue.md")
        self.assertEqual(p.returncode, 0, p.stderr)
        for argv, _printed in example():
            self.run_tool(*argv[2:])
        section = closes_section()
        self.assertIn(OLD_ANSWER.strip(), section)
        for line in NEW_ANSWERS.splitlines():
            self.assertIn(line[2:].split(": ", 1)[1], section)
        self.assertEqual(first.count(OLD_ANSWER), 1)
        second = first.replace("revision: 1\n", "revision: 2\n", 1).replace(OLD_ANSWER,
                                                                         NEW_ANSWERS)
        self.write(self.live, second)
        runs, tail = blocks()
        self.assertEqual(len(runs), 4)
        for argv, printed in runs:
            self.assertEqual(argv[:2], ["agentik", "spec"])
            p = self.run_tool(*argv[2:], AGENTIK_SPEC_DATE="2026-12-08")
            said = p.stdout.decode("utf-8")
            code = 1 if ": owed since revision " in said else 0
            self.assertEqual((p.returncode, p.stderr), (code, b""), (argv[:5], said))
            self.assertEqual(said, "".join(x + "\n" for x in printed), argv)
        log = self.read(os.path.join(self.req, "queue", "proposals.jsonl")).decode("utf-8")
        self.assertTrue(log.endswith(tail), log)
        self.assertEqual([json.loads(x)["closed"] for x in tail.splitlines()],
                         ["answered", "declined"])


class TheSurface(Checkout):
    def test_the_pages_say_how_a_proposal_closes_and_what_it_owes(self):
        proposals = page()
        self.assertNotIn("nothing in this one writes a close", proposals)
        self.assertNotIn("The intake writing a close", proposals)
        fmt = doc("requirements-1.md")
        for words in ("### The closes", "`closed: <id> <word>`", "the proposals log leads out",
                      "loans/proposals.jsonl", "a refused run writes nothing but the closes"):
            self.assertIn(words, fmt)
        allocation = doc("spec-allocation.md")
        self.assertIn("A closed proposal owes its ids too.", allocation)
        self.assertIn("`: P<n> closed <word>`", allocation)
        self.assertNotIn("An id owed again when its proposal closes", allocation)

    def test_the_helps_of_intake_and_lint_name_the_closes_and_the_option(self):
        p = self.run_tool("help", "intake")
        out = p.stdout.decode("utf-8")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("closed: <id> <word>", out)
        self.assertIn("proposals log", out)
        p = self.run_tool("help", "lint")
        self.assertIn("usage: agentik spec lint <file> [--history <log>] [--proposals <log>] "
                      "[--json]", p.stdout.decode("utf-8"))
