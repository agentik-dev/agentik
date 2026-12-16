"""Packet s4b-raise, the surface (R8): the verb in the help, `describe --json` and the exit
table; the flag in the allocation's help and page; the page docs/spec-proposals.md, whose worked
example runs as it is written. Each `$ agentik spec ...` line of the example runs in a temp git
checkout with a temp home and prints the lines under it.
"""

import json
import os
import shlex

from tests.test_s2_intake import ROOT, Checkout

PAGE = os.path.join(ROOT, "docs", "spec-proposals.md")
QUEUE = os.path.join(ROOT, "docs", "examples", "queue.md")
# the example's proposals log, beside it as intake reads it: its answer names P3 (row sp1 R11)
QUEUE_LOG = os.path.join(ROOT, "docs", "examples", "queue", "proposals.jsonl")
REFUSED = (" does not name it", ": owed since revision ", ": no proposal: ")


def with_log(case):
    """Puts the example's proposals log in the case's checkout, where intake reads it."""
    with open(QUEUE_LOG, "rb") as fh:
        case.write(os.path.join(case.req, "queue", "proposals.jsonl"), fh.read())


def page():
    with open(PAGE, encoding="utf-8") as fh:
        return fh.read()


def example():
    """The worked example's one block, a list of (argv, the lines printed)."""
    text = page().split("\n## A worked example\n", 1)[1].split("\n## ", 1)[0]
    blocks = text.split("```\n")[1::2]
    assert len(blocks) == 1
    runs = []
    for row in blocks[0].splitlines():
        if row.startswith("$ "):
            runs.append((shlex.split(row[2:]), []))
        else:
            runs[-1][1].append(row)
    return runs


class TheWorkedExample(Checkout):
    def test_the_pages_example_runs_as_written(self):
        self.live = os.path.join(self.req, "queue.md")
        self.lives = [self.live]
        with open(QUEUE, "rb") as fh:
            self.write(self.live, fh.read())
        with_log(self)
        p = self.run_tool("intake", "requirements/queue.md")
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        runs = example()
        for argv, printed in runs:
            self.assertEqual(argv[:2], ["agentik", "spec"])
            p = self.run_tool(*argv[2:])
            said = p.stdout.decode("utf-8")
            code = 1 if any(f in said for f in REFUSED) else 0
            self.assertEqual((p.returncode, p.stderr), (code, b""), (argv[:5], said))
            self.assertEqual(said, "".join(x + "\n" for x in printed), argv)
        self.assertEqual(len(runs), 6)
        # the example's three records and the two the page raises
        self.assertEqual(len(self.read(os.path.join(self.req, "queue", "proposals.jsonl"))
                             .splitlines()), 5)


class TheSurface(Checkout):
    def test_describe_the_help_and_the_exit_table_name_the_verb_and_the_flag(self):
        p = self.run_tool("describe", "--json")
        verbs = [v["name"] for v in json.loads(p.stdout)["verbs"]]
        self.assertEqual(verbs[verbs.index("allocation") + 1], "raise")
        for argv in (("raise", "--help"), ("help", "raise"), ("raise", "desk", "-h")):
            with self.subTest(argv=argv):
                text = self.run_tool(*argv).stdout.decode("utf-8")
                self.assertTrue(text.startswith("usage: agentik spec raise <key> --kind K"), text)
                self.assertIn("agentik.spec.raise/1", text)
                self.assertIn("docs/spec-proposals.md", text)
                self.assertIn("raise: an id or a proposed sentence refused;", text)
        text = self.run_tool("allocation", "--help").stdout.decode("utf-8")
        for words in ("--proposal P<n>", "no proposal (a line to a proposal", "open proposals"):
            self.assertIn(words, text)
        top = self.run_tool("--help").stdout.decode("utf-8")
        self.assertIn("  raise         Record a proposal", top)

    def test_the_pages_hold_the_record_the_kinds_the_close_and_each_refusal(self):
        text = page()
        words = ["agentik.spec-proposal/1", "agentik.spec.raise/1", "taken as R13.1",
                 "`removed`", "is none of question, cannot-meet, diverged, uncovered, remark",
                 "give --kind", "give --from <text>", "give --reason <text>",
                 "--from takes one line, not empty, with no control character",
                 "--reason takes text that collapses to one line",
                 "--proposed takes a sentence of one line", "--against takes an id of one line",
                 "names one or more ids: give --against <id>",
                 "--kind uncovered needs --proposed <sentence>",
                 "--proposed names at most one id", "is a second word",
                 "no revision of this key is taken in", "the last taken in",
                 "not of the form of a sentence or a quality", "the proposed sentence: <rule>",
                 "warning: the proposed sentence", "cannot append to the proposals log",
                 "above the intake log's last revision", "is not in the proposals log",
                 "is closed (<word>)", "does not name it", "no proposal: P<n>",
                 "holds both \\`kind\\` and \\`closed\\`", "which no record of the log raised",
                 "closed at line", "and the next record is"]
        words += ["`%s`" % k for k in ("question", "cannot-meet", "diverged", "uncovered",
                                        "remark")]
        for w in words:
            with self.subTest(words=w):
                self.assertTrue(w in text, w)
        with open(os.path.join(ROOT, "docs", "spec-allocation.md"), encoding="utf-8") as fh:
            alloc = fh.read()
        for w in ("--proposal P<n>", "no proposal: P<n>, not in the proposals log",
                  "`proposals`", "[spec-proposals.md](spec-proposals.md)"):
            self.assertIn(w, alloc)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            self.assertIn("[docs/spec-proposals.md](docs/spec-proposals.md)", fh.read())
