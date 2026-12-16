"""Packet s4a-allocation, the page: the worked example of three revisions in
docs/spec-allocation.md runs as it is written. Each `$ agentik spec ...` line of its three
blocks runs in a temp git checkout with a temp home, and prints the lines under it; a check
exits 1 where it prints a finding. Before each block the test makes the revision the page's
words describe, takes it in, and writes `runner.json`.
"""

import json
import os
import shlex

from tests.test_s2_intake import ROOT, Checkout
from tests.test_s4b_page import with_log

PAGE = os.path.join(ROOT, "docs", "spec-allocation.md")
QUEUE = os.path.join(ROOT, "docs", "examples", "queue.md")
R12_1 = "- R12.1: While a check runs, the queue shall start the clean-up job beside it.\n"
R12_3 = ("- R12.3: If the clean-up job is stopped, then the queue shall resume from the first "
         "worktree not yet removed at its next run.\n")
QUESTION = "- ?1 (Q1): Is 30 minutes short enough for a build machine with a small disk?\n"
# revision 1 answers P3, which the example's log raised at revision 1, so no intake closes it;
# revision 2 drops the line (row sp1 R11)
ANSWERED = "## Answered\n\n- P3: taken as R12.3\n\n"
FINDINGS = (": owed since revision ", ": not in force: ", ": unread: ")


def example():
    """The worked example's blocks, each a list of (argv, the lines printed)."""
    with open(PAGE, encoding="utf-8") as fh:
        text = fh.read()
    text = text.split("\n## A worked example of three revisions\n", 1)[1].split("\n## ", 1)[0]
    blocks = []
    for block in text.split("```\n")[1::2]:
        runs = []
        for row in block.splitlines():
            if row.startswith("$ "):
                runs.append((shlex.split(row[2:]), []))
            else:
                runs[-1][1].append(row)
        blocks.append(runs)
    return blocks


def revision(text, n, *changes):
    text = text.replace("revision: 1\n", "revision: %d\n" % n, 1)
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def runner(live, removed):
    repo = "queue-runner"
    return json.dumps({
        "schema": "agentik.spec.statements/1", "ok": True, "tool": "spec", "repo": repo,
        "statements": [{"repo": repo, "id": i, "text": "The queue MUST hold.",
                        "record": int(i.split(".")[0]), "area": "Clean-up", "adr": None,
                        "rewords": [], "replaces": []} for i in live],
        "removed": [{"repo": repo, "id": i, "text": "The queue MUST hold.",
                     "record": int(i.split(".")[0]), "area": "Clean-up", "adr": None,
                     "by": by} for i, by in removed]})


class TheWorkedExample(Checkout):
    def test_the_pages_example_of_three_revisions_runs_as_written(self):
        with open(QUEUE, encoding="utf-8") as fh:
            one = fh.read()
        two = revision(one, 2, (R12_1, R12_1.replace("beside it.", "beside it at a lower "
                                                     "priority.")),
                       (R12_3, R12_3 + "- R12.4: When the clean-up job finishes, the queue "
                                       "shall log how many worktrees it removed.\n"),
                       (QUESTION, ""), (ANSWERED, ""))
        three = revision(two, 3, ("revision: 2\n", "revision: 3\n"),
                         ("Given 600 merged worktrees and a limit that covers 500",
                          "Given 800 merged worktrees and a limit that covers 500"),
                         ("reports 100 remaining", "reports 300 remaining"))
        lists = [runner(["4.1", "4.2", "4.3", "5.1"], []), None,
                 runner(["4.1", "4.3", "5.1", "6.1"],
                        [("4.2", {"record": 6, "kind": "rewords", "statement": "6.1"})])]
        self.live = os.path.join(self.req, "queue.md")
        self.lives = [self.live]
        with_log(self)
        blocks = example()
        self.assertEqual(len(blocks), 3)
        ran = 0
        for text, listed, runs in zip((one, two, three), lists, blocks):
            self.write(self.live, text)
            p = self.run_tool("intake", "requirements/queue.md")
            self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
            if listed is not None:
                self.write(os.path.join(self.repo, "runner.json"), listed)
            for argv, printed in runs:
                self.assertEqual(argv[:2], ["agentik", "spec"])
                p = self.run_tool(*argv[2:])
                said = p.stdout.decode("utf-8")
                code = 1 if any(f in said for f in FINDINGS) else 0
                self.assertEqual((p.returncode, p.stderr), (code, b""), (argv, said))
                self.assertEqual(said, "".join(x + "\n" for x in printed), argv)
                ran += 1
        self.assertEqual(ran, 15)


class ThePage(Checkout):
    def test_the_page_holds_the_check_and_the_readme_names_the_page(self):
        with open(PAGE, encoding="utf-8") as fh:
            page = fh.read()
        for words in ("## The due revision", "## The check", "## Not built yet",
                      "agentik spec allocation --check [<key>] [--statements FILE]... [--json]",
                      "agentik.spec.allocation/1", "owed since revision", ": not in force: ",
                      ": unread: ", "unallocated: <repo>/<N>:", "by choices alone",
                      "to a proposal"):
            with self.subTest(words=words):
                self.assertIn(words, page)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            self.assertIn("[docs/spec-allocation.md](docs/spec-allocation.md)", fh.read())
