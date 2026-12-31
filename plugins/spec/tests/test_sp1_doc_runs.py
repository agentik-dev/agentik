"""Row sp1 R12: every worked intake or lint run in the spec docs runs as written.

The pages are those under docs/ and the README whose fenced blocks show a run of
`agentik spec intake` or `agentik spec lint` with its printed output: a block holding a
`$ agentik spec intake|lint` line, an intake's closing line or a lint's closing line. Each such
block is run here, in a temp folder set up as the page's prose says, and its output is held to
the page's byte for byte. The cells are those of R12's table, T1 to T7: T1 to T3 the format
page's worked example of three revisions, T4 the allocation page's revisions, T5 the example
files, T6 every other block the grep finds, T7 the closure of the grep and the cells. Each run
is a child process of the launcher in a temp git checkout with a temp home and git's user
configuration switched off.
"""

import glob
import os
import re
import shlex
import shutil
import subprocess
import sys

from tests import merge_fixture
from tests import test_s4a_allocation_page as s4a
from tests import test_s4b_page as s4b
from tests import test_s4c_page as s4c
from tests import test_s5b_author_page as s5b
from tests import test_s5c_merge_page as s5c
from tests.test_s2_intake import FIXTURES, REQLINT, ROOT, Checkout
from tests._timing import scaled

DOCS = os.path.join(ROOT, "docs")
EXAMPLES = os.path.join(DOCS, "examples")
FORMAT = "docs/requirements-1.md"
QUEUE = os.path.join(EXAMPLES, "queue.md")
QUEUE_LOG = os.path.join(EXAMPLES, "queue", "proposals.jsonl")
WORKED = "\n### A worked example of three revisions\n"
RUN = re.compile(r"^(\$ agentik spec (intake|lint)( |$)|intake: \S+ revision \d+ |reqlint: )")

# each block of a run the grep finds, by its page and its first line, and the cell that runs it
CELLS = {
    (FORMAT, "removed: R11.4"): "T1",
    (FORMAT, "added: R12.4"): "T2",
    (FORMAT, "removed: G2"): "T3",
    (FORMAT, "refused/clause-order.md:29: clause-order: the clauses are not in the order "
             "Where, While, When or If"): "T6",
    ("docs/spec-author.md", "reqlint: requirements/tool-loans.md: ok, revision 1, draft, "
                            "7 sentences"): "T6",
    ("docs/spec-author.md", "$ agentik spec intake requirements/tool-loans.md"): "T6",
    ("docs/spec-merge.md", "$ agentik spec " + " ".join(s5c.LINT)): "T6",
    ("docs/spec-merge.md", "$ agentik spec intake requirements/seeds.md"): "T6",
    ("docs/spec-proposals.md", "$ agentik spec intake requirements/queue.md"): "T6",
}
# the pages a cell runs through its prose or as a file, with no block of a run of their own
PROSE = {"docs/spec-allocation.md": "T4", "docs/examples/queue.md": "T5",
         "docs/examples/seeds.md": "T5"}


def pages():
    found = sorted(glob.glob(os.path.join(DOCS, "**", "*.md"), recursive=True))
    return found + [os.path.join(ROOT, "README.md")]


def fenced(path):
    """Each fenced block of a page, a list of its lines."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    found, current = [], None
    for line in lines:
        if line.startswith("```"):
            if current is None:
                current = []
            else:
                found.append(current)
                current = None
        elif current is not None:
            current.append(line)
    return found


def runs():
    """(page, first line) of each fenced block that shows a run of intake or lint."""
    out = set()
    for path in pages():
        for block in fenced(path):
            if any(RUN.match(line) for line in block):
                out.add((os.path.relpath(path, ROOT), block[0]))
    return out


def block(page, first):
    """The page's one block of a run whose first line is `first`."""
    got = [b for b in fenced(os.path.join(ROOT, page)) if b and b[0] == first]
    assert len(got) == 1, (page, first, len(got))
    return got[0]


def printed(lines):
    return "".join(line + "\n" for line in lines)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def worked():
    """The format page's worked example: the prose before each block, and each block."""
    text = read(os.path.join(ROOT, FORMAT)).split(WORKED, 1)[1].split("\n## ", 1)[0]
    parts = text.split("```\n")
    return parts[0::2][:3], [p.split("\n")[:-1] for p in parts[1::2]]


class FormatPage(Checkout):
    """T1 to T3: the format page's three revisions of examples/queue.md, each as its prose says."""

    def setUp(self):
        Checkout.setUp(self)
        self.live = os.path.join(self.req, "queue.md")
        self.lives = [self.live]
        self.prose, self.blocks = worked()
        self.assertEqual(len(self.blocks), 3)
        self.assertEqual([b[0] for b in self.blocks],
                         [k[1] for k, v in sorted(CELLS.items(), key=lambda kv: kv[1])
                          if k[0] == FORMAT and v in ("T1", "T2", "T3")])

    def log_as_the_page_says(self, always=False):
        """The example's proposals log beside the file where revision 1's prose names it."""
        if always or ("examples/queue/proposals.jsonl" in self.prose[0]
                      and "requirements/queue/proposals.jsonl" in self.prose[0]):
            with open(QUEUE_LOG, "rb") as fh:
                self.write(os.path.join(self.req, "queue", "proposals.jsonl"), fh.read())

    def revisions(self):
        one = read(QUEUE)
        changes = [(s4a.R12_1, s4a.R12_1.replace("beside it.", "beside it at a lower priority.")),
                   (s4a.R12_3, s4a.R12_3 + "- R12.4: When the clean-up job finishes, the queue "
                                           "shall log how many worktrees it removed.\n"),
                   (s4a.QUESTION, "")]
        # the page's revision 2 drops P3's answer line only where its prose says so
        if "P3" in self.prose[1] and "answer line" in self.prose[1]:
            changes.append((s4a.ANSWERED, ""))
        two = s4a.revision(one, 2, *changes)
        three = s4a.revision(
            two, 3, ("revision: 2\n", "revision: 3\n"),
            ("- G2: A maintainer removes 0 merged worktrees by hand in a month.\n", ""),
            ("## Removed\n\n", "## Removed\n\n- G2: the queue's own log counts the worktrees "
                               "removed by hand.\n"),
            ("Given 600 merged worktrees and a limit that covers 500",
             "Given 800 merged worktrees and a limit that covers 500"),
            ("reports 100 remaining", "reports 300 remaining"),
            ("## Open questions\n\n", "## Open questions\n\n- ?1 (N1): Is a worktree whose "
                                      "branch was closed unmerged cleaned too?\n"))
        return one, two, three

    def take(self, text):
        self.write(self.live, text)
        p = self.run_tool("intake", "requirements/queue.md")
        return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")

    def page(self, n):
        return (0, printed(self.blocks[n]), "")

    def test_t1_revision_1_with_the_log_as_the_page_says_prints_the_pages_block(self):
        self.log_as_the_page_says()
        one, _, _ = self.revisions()
        self.assertEqual(self.take(one), self.page(0))

    def test_t2_revision_2_as_the_page_says_prints_the_pages_block(self):
        self.log_as_the_page_says(always=True)
        one, two, _ = self.revisions()
        self.assertEqual(self.take(one), self.page(0))
        self.assertEqual(self.take(two), self.page(1))

    def test_t3_revision_3_as_the_page_says_prints_the_pages_block(self):
        self.log_as_the_page_says(always=True)
        for n, text in enumerate(self.revisions()):
            self.assertEqual(self.take(text), self.page(n), n + 1)


class AllocationPage(Checkout):
    """T4: the allocation page's three revisions, each taken in as its prose says, with the
    example's log beside the file, and each of its blocks printed as written."""

    test_t4_each_revision_is_taken_in_and_each_block_runs_as_written = (
        s4a.TheWorkedExample.test_the_pages_example_of_three_revisions_runs_as_written)


class Examples(Checkout):
    """T5: queue.md and seeds.md, each with the log beside it, pass `lint` and `intake`."""

    def test_t5_each_example_with_its_log_passes_the_lint_and_the_intake(self):
        for key in ("queue", "seeds"):
            with self.subTest(key=key):
                text = read(os.path.join(EXAMPLES, key + ".md"))
                with open(os.path.join(EXAMPLES, key, "proposals.jsonl"), "rb") as fh:
                    log = fh.read()
                # the lint, as the README runs it: the file with its log beside it
                here = os.path.join(self.tmp, "examples-" + key)
                self.write(os.path.join(here, key + ".md"), text)
                self.write(os.path.join(here, key, "proposals.jsonl"), log)
                p = self.run_tool("lint", key + ".md", cwd=here)
                self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
                # the intake: a revision above 1 after the revisions its page takes in first
                if key == "seeds":
                    repo = merge_fixture.make(os.path.join(self.tmp, "seed-library"),
                                              env=self.env)
                else:
                    repo = self.repo
                self.write(os.path.join(repo, "requirements", key, "proposals.jsonl"), log)
                self.write(os.path.join(repo, "requirements", key + ".md"), text)
                p = self.run_tool("intake", "requirements/%s.md" % key, cwd=repo)
                self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)


class OtherPages(Checkout):
    """T6: every other block of a run the grep finds, each run as its page's prose says."""

    def ran(self, page, first, *argv, cwd=None, code=0):
        lines = block(page, first)
        if lines[0].startswith("$ agentik spec "):
            argv = tuple(shlex.split(lines[0][len("$ agentik spec "):]))
            lines = lines[1:]
        p = self.run_tool(*argv, cwd=cwd)
        self.assertEqual((p.returncode, p.stdout.decode("utf-8"), p.stderr),
                         (code, printed(lines), b""), (page, first))

    def test_t6_the_format_pages_refused_lint_prints_its_block(self):
        first = [k[1] for k, v in CELLS.items() if k[0] == FORMAT and v == "T6"][0]
        here = os.path.join(self.tmp, "fixtures")
        shutil.copytree(os.path.join(FIXTURES, "refused"), os.path.join(here, "refused"))
        # the section is reqlint.py's own output: the program run on the file alone
        p = subprocess.run([sys.executable, REQLINT, "refused/clause-order.md"], cwd=here,
                           env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(60))
        self.assertEqual((p.returncode, p.stdout.decode("utf-8"), p.stderr),
                         (1, printed(block(FORMAT, first)), b""))

    def test_t6_the_author_pages_lint_and_intake_print_their_blocks(self):
        page = "docs/spec-author.md"
        self.lives = [os.path.join(self.req, "tool-loans.md")]
        self.write(self.lives[0], read(s5b.PLANTED))
        first = [k[1] for k, v in CELLS.items() if k[0] == page and not k[1].startswith("$")][0]
        self.ran(page, first, "lint", "requirements/tool-loans.md")
        self.write(self.lives[0], read(s5b.FINAL).replace("\nstatus: draft\n",
                                                          "\nstatus: ready\n", 1))
        self.ran(page, "$ agentik spec intake requirements/tool-loans.md")

    def test_t6_the_merge_pages_lint_and_intake_print_their_blocks(self):
        page = "docs/spec-merge.md"
        repo = merge_fixture.make(os.path.join(self.tmp, "seed-library"), env=self.env)
        live = os.path.join(repo, s5c.LIVE)
        self.lives = [live]
        self.write(live, s5c.edits(read(live)))
        self.ran(page, "$ agentik spec " + " ".join(s5c.LINT), cwd=repo)
        self.write(live, read(os.path.join(EXAMPLES, "seeds.md")))
        self.ran(page, "$ agentik spec intake requirements/seeds.md", cwd=repo)

    def test_t6_the_proposals_pages_intake_prints_its_block(self):
        # revision 1 taken in with the example's log, the first worked example run, then
        # revision 2 with P3's line replaced by P4's and P5's, taken in on the page's date
        page = "docs/spec-proposals.md"
        first = "$ agentik spec intake requirements/queue.md"
        self.live = os.path.join(self.req, "queue.md")
        self.lives = [self.live]
        one = read(QUEUE)
        self.write(self.live, one)
        s4b.with_log(self)
        p = self.run_tool("intake", "requirements/queue.md")
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        for argv, _ in s4b.example():
            self.run_tool(*argv[2:])
        self.write(self.live, one.replace("revision: 1\n", "revision: 2\n", 1)
                   .replace(s4c.OLD_ANSWER, s4c.NEW_ANSWERS))
        lines = block(page, first)
        said = lines[1:next(k for k in range(1, len(lines)) if lines[k].startswith("$ "))]
        p = self.run_tool("intake", "requirements/queue.md", AGENTIK_SPEC_DATE="2026-12-08")
        self.assertEqual((p.returncode, p.stdout.decode("utf-8"), p.stderr),
                         (0, printed(said), b""))


class Closure(Checkout):
    """T7: the grep's blocks of a run and the cells' blocks are one set."""

    def test_t7_every_block_of_a_run_has_a_cell_and_every_cell_a_block(self):
        found = runs()
        self.assertEqual(sorted(found - set(CELLS)), [], "a block of a run that no cell runs")
        self.assertEqual(sorted(set(CELLS) - found), [], "a cell that names no block of a run")
        for page in PROSE:
            with self.subTest(page=page):
                self.assertTrue(os.path.isfile(os.path.join(ROOT, page)), page)
                self.assertEqual([k for k in found if k[0] == page], [])
        self.assertEqual(sorted(set(CELLS.values()) | set(PROSE.values())),
                         ["T%d" % n for n in range(1, 7)])
