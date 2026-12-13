"""Stage A fix round 1 (review r1 of a1 to a3): rows f1 to f5. f1 `convert` refuses a
conversion draft whose decision is prose (B1); f2 `migrate --plan` and `--import` refuse an
entry whose paragraph is in the form of an operation (B2); f3 `accept` refuses a
`supersedes` that names an ADR of the same batch (N2); f4 the lint refuses `supersedes` on
a log line that is not an accept line (N3); f5 `accept` refuses a heading line in a
decision in prose (N1). The project is the made-up print daemon `spoold`; every folder is
made under a temp dir."""

import json
import os
import shutil

from decisions import adrlog
# the module, not its classes: a test class imported by name, or subclassed, runs its
# cases here again
from tests import test_a1_prose_store as a1
from tests.test_d46_adr_log import name, prose
from tests.test_d48_format2_writes import Base as WritesBase, git
from tests.test_d64_migrate_plan import E1, E3, E6
from tests.test_d65_migrate_import import Base as ImportBase
from tests.builders import FRONT, SENTENCE1, SENTENCE2, D67cBase as ConvertBase

PROSE_DRAFT = FRONT + (
    "## Decision\n"
    "The daemon keeps three limits, each a setting.\n\n"
    "## Consequences\n\n"
    "## Coverage\n"
    "- dropped (restated in prose): %s\n"
    "- dropped (restated in prose): %s\n" % (SENTENCE1, SENTENCE2))
HOLDS_OPERATIONS = "a conversion draft's decision holds operations"


class F1Convert(ConvertBase):
    """B1: a conversion draft whose `## Decision` is prose is refused, nothing written."""

BODIES = (
    ("retires", "- retires the old cap. Each limit is a setting.", "`- retires `"),
    ("own", "- 2.5 `spoold` MUST keep three limits.", "`- 2.5 `"),
    ("other", "- 3.1 is the old rule, and the daemon keeps three limits.", "`- 3.1 `"))


def operation_ledger(body):
    """A format-1 ledger whose entry 2, on line 11, has the paragraph `body`."""
    entry = "2. **Three limits.** %s (2026-01-03; the owner)" % body
    return "\n".join(["# Decisions for spoold", "", "## In force", "", "### Every session", "",
                      E1, "", "### Build", "", entry, "", E3, "", "## Superseded", "", E6, ""])


class F2Import(ImportBase):
    """B2: an entry whose paragraph starts in the form of an operation is a problem that
    blocks the import: `--plan` lists it and exits 1, `--import` refuses it up front."""

    def fresh(self, body):
        """The ledger of `body` in a new repo, the last case's removed."""
        os.chdir(self.tmp)
        shutil.rmtree(os.path.join(self.tmp, "spoold"), True)
        self.build(operation_ledger(body), questions=None, claude=True)

    def test_f2_plan_lists_the_entry(self):
        for key, body, start in BODIES:
            with self.subTest(key=key):
                self.fresh(body)
                lines = self.plan(code=1)
                self.assertIn("these problems block the import:", lines)
                self.assertTrue(lines[-1].endswith(
                    ":11: entry 2's paragraph starts %s, the form of an operation, so it "
                    "cannot be the decision of an ADR in prose; reword its start" % start),
                    lines)

    def test_f2_import_refuses_up_front(self):
        for key, body, start in BODIES:
            with self.subTest(key=key):
                self.fresh(body)
                said = self.refused("migrate", "--import")
                self.assertIn(":11: entry 2's paragraph starts %s, the form of an operation"
                              % start, said)
                self.assertIn("nothing written", said)
                self.assertFalse(os.path.exists(self.path("decisions")))


class Prose(WritesBase):
    """`a1.Flow`'s repo and its `proposed`, with none of its cases."""

    proposed = a1.Flow.proposed

    def setUp(self):
        super().setUp()
        self.repo_ = self.repo(drafts={})
        git(self.repo_, "config", "user.name", "t")


class F3Batch(Prose):
    """N2: `accept` refuses a `supersedes` that names an ADR of the same batch, in either
    order, since that ADR is not in force; nothing is written."""

    def test_f3_a_batch_where_one_supersedes_another(self):
        first = self.proposed("Spool files are kept", a1.P13)
        second = self.proposed("Spool files are removed", a1.P20, supersedes=first)
        for order in ((first, second), (second, first)):
            with self.subTest(order=order):
                said = self.refused(self.repo_, "accept", *[str(n) for n in order],
                                    "--source", "s")
                self.assertIn("ADR %d supersedes ADR %d, which is not in force: ADR %d is of "
                              "this batch" % (second, first, first), said)
                self.assertIsNone(self.placed(first))

    def test_f3_a_later_accept_still_supersedes(self):
        first = self.proposed("Spool files are kept", a1.P13)
        second = self.proposed("Spool files are removed", a1.P20, supersedes=first)
        self.ok("accept", str(first), "--source", "s")
        self.ok("accept", str(second), "--source", "s")
        self.assertEqual(adrlog.fold(self.decisions).status(first), "superseded")


class F4Lint(a1.Ledger):
    """N3: the lint refuses a `supersedes` key on a log line that is not an accept line."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_f4_a_reject_line",
             "test_f4_an_accept_line_is_as_before",
             "test_f4_an_import_line",)

    def edited(self, at, numbers):
        """The log with `supersedes: numbers` added to its line `at`."""
        log = os.path.join(self.folder, adrlog.LOG)
        with open(log, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        event = json.loads(lines[at - 1])
        event["supersedes"] = numbers
        lines[at - 1] = adrlog.line(event)
        with open(log, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    def test_f4_a_reject_line(self):
        self.assertEqual(adrlog.lint(self.folder), [])
        self.edited(5, [13])
        self.assertIn("log.jsonl:5: a reject line carries supersedes, which an accept line "
                      "alone carries", adrlog.lint(self.folder))

    def test_f4_an_import_line(self):
        text = prose(18, a1.P20, status="accepted")
        self.put(name(18), text)
        self.log(18, text, "import")
        self.edited(6, [13])
        self.assertIn("log.jsonl:6: an import line carries supersedes, which an accept line "
                      "alone carries", adrlog.lint(self.folder))

    def test_f4_an_accept_line_is_as_before(self):
        self.edited(4, [15])
        self.assertEqual(adrlog.lint(self.folder), [])


HEADED = "Spool files are kept.\n\n%s\n\nA day."


class F5Headings(a1.Ledger):
    """N1: `accept` refuses a decision in prose that holds a line starting `#`, since the
    headings of `DECISIONS.md` are its structure; the refusal names the line."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_f5_a_hash_inside_a_line_is_accepted", "test_f5_each_heading_line_is_refused")

    def test_f5_each_heading_line_is_refused(self):
        for heading in ("# Spool", "### Retention", "#### ADR 99: Fake", "#tag"):
            with self.subTest(heading=heading):
                refusals = self.refusals(prose(20, HEADED % heading))
                self.assertEqual(refusals, [
                    "ADR 20's `## Decision` holds the line `%s`, which starts `#`; the "
                    "headings of DECISIONS.md are its structure, so a decision in prose "
                    "holds no heading line." % heading])

    def test_f5_a_hash_inside_a_line_is_accepted(self):
        for text in ("Spool files are kept. #tag", "Spool files are kept.\n\n- # of jobs: ten"):
            with self.subTest(text=text):
                self.assertEqual(self.refusals(prose(20, text)), [])


class F5Accept(Prose):
    """N1 through the CLI: nothing is written."""

    def test_f5_accept_refuses_a_heading_line(self):
        number = self.proposed("Spool files are kept", HEADED % "### Retention")
        said = self.refused(self.repo_, "accept", str(number), "--source", "s")
        self.assertIn("holds the line `### Retention`", said)
        self.assertIsNone(self.placed(number))
