"""a1-prose-store (design/packets/a1-prose-store.md): an ADR in prose is parsed, accepted and
superseded. Rows r1 to r5 are the packet's rulings: r1 the parse, r2 the `supersedes` key,
r3 the acceptance, r4 the status in force and its lint, r5 the shared builder, used by each
case here. The flow case runs `propose`, `accept` and `log` in a temp git repo. The project
is the made-up print daemon `spoold`; every folder is made under a temp dir."""

import json
import os

from decisions import adr, adrlog, format2
from tests.test_d46_adr_log import ADR3, PROSE3, Folder, in_prose, make, name, prose
from tests.test_d48_format2_writes import Base, git

P13 = "`spoold` keeps each job's spool file until the job ends.\n\nA reader acts on it."
P20 = "`spoold` removes a job's spool file when the job ends."
P21 = "`spoold` keeps a job's spool file for one hour after the job ends."
MIXED = "an ADR's decision is all operations or all prose"


class R1Parse(Folder):
    """R1: an ADR is of one form, whole."""

    def malformed(self, text, line):
        with self.assertRaises(adr.Malformed) as caught:
            adr.parse(text)
        self.assertEqual(caught.exception.line, line, str(caught.exception))
        return caught.exception.message

    def test_r1_prose_parses(self):
        parsed = adr.parse(prose(13, P13))
        self.assertEqual(parsed.prose, P13)

    def test_r1_an_empty_decision_is_prose(self):
        self.assertEqual(adr.parse(make(13, [])).prose, "")

class R2Supersedes(Folder):
    """R2: the front-matter key `supersedes`."""

    def test_r2_read(self):
        for value, want in (("12", (12,)), ("12, 7", (12, 7)), (None, ())):
            with self.subTest(value=value):
                self.assertEqual(adr.parse(prose(20, P20, supersedes=value)).supersedes, want)

    def test_r2_any_other_value_is_malformed(self):
        for value in ("", "12,7", "12 7", "12, 12", "20", "012", "0", "x", "12, ", "ADR 12"):
            with self.subTest(value=value):
                with self.assertRaises(adr.Malformed) as caught:
                    adr.parse(prose(20, P20, supersedes=value))
                self.assertEqual(caught.exception.line, 7, str(caught.exception))
                self.assertIn("supersedes", caught.exception.message)

class Ledger(Folder):
    """A folder of ADR 3 (operations), prose ADRs 13 and 15, 15 superseded by prose 16, and a
    rejected prose 17; c2 R1: for a prose test, ADR 3 in prose."""

    def setUp(self):
        super().setUp()
        three = PROSE3 if in_prose(self) else ADR3
        for number, text, event in (
                (3, three.replace("superseded", "accepted"), "accept"),
                (13, prose(13, P13), "accept"),
                (15, prose(15, P20, status="superseded"), "accept"),
                (16, prose(16, P21, supersedes="15"), "accept"),
                (17, prose(17, P21, status="rejected"), "reject")):
            self.put(name(number), text)
            self.log(number, text, event)

    def refusals(self, text):
        return adrlog.check_accept(adrlog.fold(self.folder), adr.parse(text))


class R3Accept(Ledger):
    """R3: what `check_accept` refuses of a prose ADR."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_a_placeholder_of_another_number", "test_r3_a_prose_adr_is_accepted")

    def test_r3_a_prose_adr_is_accepted(self):
        for text in (prose(20, P20), prose(20, P20, supersedes="13")):
            with self.subTest(text=text):
                self.assertEqual(self.refusals(text), [])

    def test_r3_a_placeholder_of_another_number(self):
        refusals = self.refusals(prose(20, format2.PLACEHOLDER % 7))
        self.assertEqual(len(refusals), 1, refusals)

class R4InForce(Ledger):
    """R4: a prose ADR is superseded when an accepted ADR's accept line names it."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r4_a_rejected_adr_supersedes_nothing",
             "test_r4_a_supersedes_that_is_no_list_is_unreadable",
             "test_r4_an_imported_adr_with_no_statement_stays_superseded",
             "test_r4_lint_compares_the_file_and_its_accept_line",
             "test_r4_status",)

    def test_r4_status(self):
        state = adrlog.fold(self.folder)
        self.assertEqual([state.status(n) for n in (3, 13, 15, 16, 17)],
                         ["accepted", "accepted", "superseded", "accepted", "rejected"])
        self.assertEqual(adrlog.lint(self.folder), [])

    def test_r4_an_imported_adr_with_no_statement_stays_superseded(self):
        # the file `migrate` writes for a superseded entry: an empty decision, an import line
        text = make(18, [], status="superseded")
        self.put(name(18), text)
        self.log(18, text, "import")
        self.assertEqual(adrlog.fold(self.folder).status(18), "superseded")

    def test_r4_a_rejected_adr_supersedes_nothing(self):
        text = prose(20, P20, supersedes="13", status="rejected")
        self.put(name(20), text)
        self.log(20, text, "reject")
        self.assertEqual(adrlog.fold(self.folder).status(13), "accepted")

    def test_r4_lint_compares_the_file_and_its_accept_line(self):
        for key, logged, words in (
                ("13", None, "lists supersedes none, where its file supersedes ADR 13"),
                (None, [13], "lists supersedes ADR 13, where its file supersedes none"),
                ("13", [15], "lists supersedes ADR 15, where its file supersedes ADR 13")):
            with self.subTest(key=key, logged=logged):
                text = prose(20, P20, supersedes=key)
                event = adrlog.record("accept", adr.parse(text), text, "2027-03-01")
                event.pop("supersedes", None)
                if logged is not None:
                    event["supersedes"] = logged
                self.put(name(20), text)
                log = os.path.join(self.folder, adrlog.LOG)
                with open(log, encoding="utf-8") as handle:
                    kept = handle.read()
                adrlog.append(log, event)
                self.assertIn("ADR 20: log.jsonl:6 " + words, adrlog.lint(self.folder))
                with open(log, "w", encoding="utf-8") as handle:
                    handle.write(kept)

    def test_r4_a_supersedes_that_is_no_list_is_unreadable(self):
        event = adrlog.record("accept", adr.parse(prose(20, P20)), prose(20, P20), "2027-03-01")
        event["supersedes"] = ["13"]
        self.put(name(20), prose(20, P20))
        adrlog.append(os.path.join(self.folder, adrlog.LOG), event)
        with self.assertRaises(adrlog.Unreadable) as caught:
            adrlog.fold(self.folder)
        self.assertIn("supersedes", caught.exception.message)


class Flow(Base):
    """Rows r3 and r4 through the CLI: `propose`, `accept` with `--source`, a second ADR
    that supersedes the first, `log`, and a batch cut by `--except`."""

    def setUp(self):
        super().setUp()
        self.repo_ = self.repo(drafts={})
        git(self.repo_, "config", "user.name", "t")

    def proposed(self, title, text, supersedes=None):
        self.ok("propose", "--title", title, "--area", "Spool")
        folder = os.path.join(self.decisions, "proposed")
        path = os.path.join(folder, sorted(os.listdir(folder))[-1])
        draft = self.read(path)
        number = adr._front_matter(draft.splitlines())[0]["adr"]
        draft = draft.replace(format2.PROSE_PLACEHOLDER, text)
        if supersedes is not None:
            draft = draft.replace("\n---\n# ADR", "\nsupersedes: %s\n---\n# ADR" % supersedes)
        self.write(path, draft)
        return int(number)

    def test_r4_proposed_accepted_superseded(self):
        first = self.proposed("Spool files are kept", P13)
        self.ok("accept", str(first), "--source", "the owner")
        second = self.proposed("Spool files are removed", P20, supersedes=first)
        out = self.ok("accept", str(second), "--source", "the owner")
        self.assertIn("Recorded: ADR %d." % second, out)
        lines = [json.loads(raw) for raw in
                 self.read(os.path.join(self.decisions, adrlog.LOG)).splitlines()]
        self.assertEqual([(e["event"], e["adr"], e.get("supersedes")) for e in lines],
                         [("accept", first, None), ("accept", second, [first])])
        self.assertNotIn("supersedes", lines[0])
        self.assertEqual(adr.parse(self.read(self.placed(first))).status, "superseded")
        self.assertEqual(adr.parse(self.read(self.placed(second))).status, "accepted")
        self.ok("render", "--check")
        self.assertIn("ADR %d" % second, self.ok("log"))

    def test_r3_two_of_a_batch_supersede_one_adr(self):
        first = self.proposed("Spool files are kept", P13)
        self.ok("accept", str(first), "--source", "the owner")
        second = self.proposed("Spool files are removed", P20, supersedes=first)
        third = self.proposed("Spool files are kept an hour", P21, supersedes=first)
        said = self.refused(self.repo_, "accept", str(second), str(third), "--source", "s")
        self.assertIn("ADR %d supersedes ADR %d, which ADR %d supersedes already"
                      % (third, first, second), said)
