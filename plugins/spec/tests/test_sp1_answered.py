"""Row sp1 R3 and R6: an `## Answered` line names a logged proposal.

`intake` always passes the proposals log to the lint, an absent `proposals.jsonl` read as an
empty log; `agentik spec lint <file>` reads the same log, `<key>/proposals.jsonl` in the folder
that holds the file, and prints what `reqlint.py --proposals <log> <file>` prints. Revision 2 of
the desk fixture answers P1 and P2. Each case runs in a temp git checkout whose own top holds
the records, with a temp home and git's user configuration switched off.
"""

import os
import subprocess
import sys

from tests.test_s2_intake import DESK, REQLINT, ROOT, Checkout, desk
from tests._timing import scaled

EXAMPLES = os.path.join(ROOT, "docs", "examples")

FAULT = b"answered: P1 is not in the proposals log"
FILE = "requirements/loans.md"
LOG = "requirements/loans/proposals.jsonl"


def desk_log(*ids):
    """The desk's proposals log, its lines of the ids given alone."""
    with open(os.path.join(DESK, "proposals.jsonl"), encoding="utf-8") as fh:
        lines = [ln for ln in fh.read().split("\n") if ln]
    return "".join(ln + "\n" for ln in lines if any('"id":"%s"' % i in ln for i in ids))


class Answered(Checkout):
    def reqlint(self, *words):
        p = subprocess.run([sys.executable, REQLINT] + list(words), cwd=self.repo, env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(60))
        return p.returncode, p.stdout, p.stderr

    def verb(self, *words):
        p = self.run_tool("lint", *words)
        return p.returncode, p.stdout, p.stderr

    def empty_log(self):
        return self.write(os.path.join(self.tmp, "empty", "proposals.jsonl"), b"")


class ThroughIntake(Answered):
    def test_an_answer_with_no_log_or_a_log_without_its_number_is_refused(self):
        self.taken(desk(1))
        p = self.refused(desk(2), 1)
        self.assertIn(FAULT, p.stdout + p.stderr)
        self.assertFalse(os.path.lexists(os.path.join(self.repo, LOG)))
        # the store's reader takes a log whose records are numbered from P1 alone
        self.write(os.path.join(self.repo, LOG), desk_log("P1"))
        p = self.refused(desk(2), 1)
        self.assertIn(b"answered: P2 is not in the proposals log", p.stdout + p.stderr)
        self.write(os.path.join(self.repo, LOG), desk_log("P1", "P2"))
        self.taken(desk(2))


class ThroughLint(Answered):
    def test_the_verb_reads_the_keys_log_and_an_absent_one_as_empty(self):
        self.write(self.live, desk(2))
        for more in ((), ("--json",)):
            with self.subTest(json=bool(more)):
                got = self.verb(FILE, *more)
                self.assertEqual(got, self.reqlint(FILE, "--proposals", self.empty_log(), *more))
                self.assertEqual(got[0], 1)
                self.assertIn(b"P1 is not in the proposals log", got[1])
        self.write(os.path.join(self.repo, LOG), desk_log("P2"))
        for more in ((), ("--json",), ("--history", "requirements/loans/intake.jsonl")):
            with self.subTest(more=more):
                if more[:1] == ("--history",):
                    self.write(os.path.join(self.repo, more[1]), b"")
                got = self.verb(FILE, *more)
                self.assertEqual(got, self.reqlint(FILE, "--proposals", LOG, *more))
                self.assertEqual(got[0], 1)
                self.assertIn(b"P1 is not in the proposals log", got[1])
                self.assertNotIn(b"P2 is not", got[1])
        # a logged answer passes, and a log given is the one read
        self.write(os.path.join(self.repo, LOG), desk_log("P1", "P2"))
        self.assertEqual(self.verb(FILE), self.reqlint(FILE, "--proposals", LOG))
        self.assertEqual(self.verb(FILE)[0], 0)
        other = self.write(os.path.join(self.tmp, "other.jsonl"), desk_log("P2"))
        got = self.verb(FILE, "--proposals", other)
        self.assertEqual(got, self.reqlint(FILE, "--proposals", other))
        self.assertEqual(got[0], 1)
        # a file of no answer line reads as before
        self.write(self.live, desk(1))
        os.unlink(os.path.join(self.repo, LOG))
        self.assertEqual(self.verb(FILE), self.reqlint(FILE))


class TheExamples(Answered):
    """R11: every file under `docs/examples/` passes the lint, as the format page says, each
    answer line's proposal in the log beside the file as intake reads it."""

    def test_every_example_passes_the_verb_with_the_log_beside_it(self):
        names = sorted(n for n in os.listdir(EXAMPLES) if n.endswith(".md"))
        self.assertIn("queue.md", names)
        answering = []
        for name in names:
            path = os.path.join(EXAMPLES, name)
            log = os.path.join(EXAMPLES, name[:-3], "proposals.jsonl")
            with open(path, encoding="utf-8") as fh:
                if "\n## Answered\n" in fh.read():
                    answering.append(name)
                    self.assertTrue(os.path.isfile(log), name)
            with self.subTest(name=name):
                got = self.verb(path)
                self.assertEqual(got, self.reqlint(path, "--proposals", log)
                                 if os.path.isfile(log) else self.reqlint(path))
                self.assertEqual((got[0], got[2]), (0, b""), got[1])
        self.assertEqual(answering, ["queue.md", "seeds.md"])
