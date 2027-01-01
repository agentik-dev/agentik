"""c7-audit-format2: rows n273, n272 and n250. R1: the audit-claude-md skill takes its
findings from `agentik consult review --yes`, reads its `agentik.doctor/1` JSON, writes
through `/decisions:instruct` and only a person starts it. R2: `audit` on a format-2
ledger runs P1 to P6 and P8 over the ADRs in force, in format 1's JSON shape, and names
P7 not run. R3: the guide's godog paragraph says the runner changes to the repo root.
The fixture is a temp repo of the made-up spool daemon `spoold`; temp homes only."""

import json
import os
import subprocess

from decisions import format2, render
from decisions.common import read_text
from decisions.ledger import TREE_SESSION
from tests.test_d45_format_guard import snapshot
from tests.test_d46_adr_log import ADR9, PROSE9, in_prose, make, prose
from tests.test_d47_format2_reads import FRONT, P1, S11, S12, Base
from tests.test_plugin import PLUGIN

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(PLUGIN, "skills", "audit-claude-md", "SKILL.md")
COMMAND = os.path.join(PLUGIN, "commands", "audit.md")
SOURCE = os.path.join(ROOT, "design", "readme", "source.md")
SORT = ("rule", "twice", "stale", "one act", "in the repo", "for people", "import", "keeps")
# format 1's `audit --json` keys, and a candidate row's (packet d33 section 3)
KEYS = {"ledger", "in_force", "cap", "at_cap", "every_session", "every_session_cap",
        "every_session_entries", "tree_session", "tree_session_entries", "block_bytes",
        "candidates", "leads", "not_detected", "tree", "not_read"}
ROW = {"number", "title", "area", "every_session", "tree", "bytes", "marks"}

TAIL7 = ("2026-01-02, hq line abc123; moved from hq entry 4; amended 2026-01-05; amended "
         "2026-01-06; amended 2026-01-07, for the dump path")
S70 = "`spoold` MUST log each dump."
S81 = ("`spoold` MUST serve `Diag.Dump` as ADR 7 logs it, per `docs/gone.md`; "
       "`agentik decisions log` shows its history and `decisions nosuch` is no verb.")
S101 = "A helper MUST NOT push."


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def imported(number, sentence, tail, title, area="Transport"):
    """An imported ADR as `migrate --import` writes one: the tail its context."""
    return ("---\nadr: %d\ntitle: %s\nstatus: imported\narea: %s\ndate: 2026-01-02\n"
            "source: hq line abc123\n---\n# ADR %d: %s\n\n## Context\n(%s)\n\n## Decision\n"
            "- %d.0 %s\n\n## Consequences\nWhat follows.\n"
            % (number, title, area, number, title, tail, number, sentence))


def native(number, statements, title, area, context=None):
    text = make(number, statements, area=area, title=title)
    return text.replace("Why %d.\n" % number, context + "\n") if context else text


FIXTURE = [
    (1, native(1, ["- 1.1 " + S11, "- 1.2 " + S12], "Working rules", "Every session")),
    (2, native(2, ["- 2.1 `spoold` MUST keep at most `max_jobs` jobs."], "A bounded queue",
               "Queue")),
    (3, native(3, ["- 3.1 `spoold` MUST keep `max_jobs` jobs. (rewords 2.1)"], "Bound one",
               "Queue")),
    (4, native(4, ["- 4.1 `spoold` MUST hold `max_jobs` jobs. (rewords 3.1)"], "Bound two",
               "Queue")),
    (6, native(6, ["- 6.1 `spoold` MUST hold no more than `max_jobs` jobs. (rewords 4.1)"],
               "Queue bound held", "Queue")),
    (8, native(8, ["- 8.1 " + S81], "Diagnostics over the admin socket", "Transport",
               "Moved here from the queue design. It was long.")),
    (9, ADR9),
    (10, native(10, ["- 10.1 " + S101], "Tree rules", TREE_SESSION)),
]


# c2 R1: the fixture in prose for a prose test: each sentence without its RFC keyword, the
# reword chain 2.1 to 6.1 as ADRs 3, 4 and 6 each superseding the one before, and ADR 7
# imported with its sentence as its decision, with no `7.0`
P70 = "`spoold` logs each dump."
P81 = ("`spoold` serves `Diag.Dump` as ADR 7 logs it, per `docs/gone.md`; "
       "`agentik decisions log` shows its history and `decisions nosuch` is no verb.")
P101 = "A helper never pushes."


def native_prose(number, text, title, area, context=None, **keys):
    made = prose(number, text, area=area, title=title, **keys)
    return made.replace("Why %d.\n" % number, context + "\n") if context else made


def imported_prose(number, sentence, tail, title, area="Transport"):
    """`imported` in prose: the sentence is the decision's paragraph."""
    return imported(number, sentence, tail, title, area).replace(
        "- %d.0 %s" % (number, sentence), sentence)


PROSE_FIXTURE = [
    (1, native_prose(1, P1, "Working rules", "Every session")),
    (2, native_prose(2, "`spoold` keeps at most `max_jobs` jobs.", "A bounded queue", "Queue",
                     status="superseded")),
    (3, native_prose(3, "`spoold` keeps `max_jobs` jobs.", "Bound one", "Queue",
                     status="superseded", supersedes="2")),
    (4, native_prose(4, "`spoold` holds `max_jobs` jobs.", "Bound two", "Queue",
                     status="superseded", supersedes="3")),
    (6, native_prose(6, "`spoold` holds no more than `max_jobs` jobs.", "Queue bound held",
                     "Queue", supersedes="4")),
    (8, native_prose(8, P81, "Diagnostics over the admin socket", "Transport",
                     "Moved here from the queue design. It was long.")),
    (9, PROSE9),
    (10, native_prose(10, P101, "Tree rules", TREE_SESSION)),
]
PROSE_IMPORTS = ((7, imported_prose(7, P70, TAIL7, "Dump logging")),)


class R2Base(Base):

    def build(self, adrs=None, imports=None, cites=True):
        """c2 R1: `adrs` and `imports` default to the fixture, in prose for a prose test."""
        prose_form = in_prose(self)
        if adrs is None:
            adrs = PROSE_FIXTURE if prose_form else FIXTURE
        if imports is None:
            imports = PROSE_IMPORTS if prose_form else (
                (7, imported(7, S70, TAIL7, "Dump logging")),)
        repo = self.repo(adrs=adrs)
        for number, text in imports:
            self.add(number, text, event="import")
        if cites:
            self.write(os.path.join(repo, "README.md"),
                       "# spoold\n\nSee ADR 1, statement 6.1 and ADR\n10.\n")
            os.makedirs(os.path.join(repo, "features"))
            self.write(os.path.join(repo, "features", "diag.feature"),
                       "Feature: diag\n  @adr-9.1\n  Scenario: a dump\n")
        # a citation inside the ADR folder is the ADRs' own text and never counts
        self.write(os.path.join(self.decisions, "notes.md"), "ADR 8 is cited here only.\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        return repo

    def view(self, *argv):
        out = self.ok("audit", "--json", *argv)
        return json.loads(out)

    def row(self, view, number):
        return next(r for r in view["candidates"] + view["every_session_entries"]
                    + view["tree_session_entries"] if r["number"] == number)

    def marks(self, view, number):
        return {m["mark"]: m["evidence"] for m in self.row(view, number)["marks"]}

    def p5(self, view):
        return sorted(r["number"] for r in view["candidates"]
                      if any(m["mark"] == "P5" for m in r["marks"]))

    def rendered(self, keys=""):
        """r1: the fixture with no citing file, `keys` in the ledger's front matter, and a
        CLAUDE.md holding the block `render` writes for it."""
        repo = self.build(cites=False)
        path = os.path.join(repo, "DECISIONS" + ".md")
        self.write(path, FRONT.replace("---\n", "---\n" + keys, 1) + "# Decisions\n")
        state = format2.read_state(format2.folder_of(path), "audit")
        block = render.block(format2.View(read_text(path), state), path,
                             os.path.join(repo, "CLAUDE.md"))
        self.write(os.path.join(repo, "CLAUDE.md"), "# spoold\n\n" + block)
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        return repo


class R1Skill(Base):
    """R1 (n273): the skill's page."""

    def test_r1_the_skill_calls_consult_review(self):
        text = read(SKILL)
        flat = " ".join(text.split())
        self.assertIn("`agentik consult review --yes --json <file>`", flat)
        self.assertIn("agentik.doctor/1", flat)

    def test_r1_b1_the_findings_are_on_the_output_page(self):
        """r1 B1: with `--json`, a good row is `status: ok` with a count; the findings are
        the rows of the `.review.md` page its `output` names, in consult's columns."""
        flat = " ".join(read(SKILL).split())
        self.assertNotIn("`agentik consult review --yes <file>`", flat)
        self.assertNotIn("Each row whose status is not `ok` is a finding", flat)
        self.assertIn("`output`", flat)
        self.assertIn("lines | first words | name | test | detail | action", flat)
        self.assertRegex(flat, r"A row whose status is not `ok` [^.]*\. Say its `detail` "
                         r"and its `remedy`, and stop\.")

    def test_r1_n6_the_draft_starts_from_proposed(self):
        """r1 N6: step 3 starts from the row's `proposed` file, consult's rewrite."""
        text = read(SKILL)
        step = " ".join(text[text.index("3. **Draft**"):text.index("4. **Show**")].split())
        self.assertIn("`proposed`", step)
        self.assertIn("GENERATED markers", step)

    def test_r1_the_skill_applies_no_rubric_of_its_own(self):
        text = read(SKILL)
        for name in SORT:
            self.assertNotIn("**%s**" % name, text, name)
        self.assertNotIn("eight tests", " ".join(text.split()))

    def test_r1_the_skill_writes_through_instruct(self):
        flat = " ".join(read(SKILL).split())
        self.assertIn("`decisions:instruct`", flat)
        self.assertIn("never writes", flat)

    def test_r1_only_a_person_starts_it(self):
        front = read(SKILL).split("\n---\n", 1)[0]
        self.assertIn("\ndisable-model-invocation: true\n", front + "\n")

    def test_r1_no_consult_stops(self):
        flat = " ".join(read(SKILL).split())
        self.assertRegex(flat, r"If `agentik consult` is not found, say so and stop")


class R2Audit(R2Base):
    """R2 (n272): `audit` on a format-2 ledger."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r2_b2_an_areas_block_cites_nothing",
             "test_r2_n1_another_ledgers_entries_cite_nothing",
             "test_r2_n1_this_repos_entries_cite",
             "test_r2_p3_moved",
             "test_r2_p5_not_run_when_no_repo_is_read",
             "test_r2_p5_nothing_cites_it",
             "test_r2_p7_not_run",
             "test_r2_p8_a_lead",
             "test_r2_the_json_is_format_1s_shape",
             "test_r2_the_owner_line_names_format_2_verbs",
             "test_r2_writes_nothing",)

    def test_r2_the_json_is_format_1s_shape(self):
        self.build()
        view = self.view()
        self.assertEqual(set(view), KEYS)
        for row in view["candidates"] + view["every_session_entries"]:
            self.assertEqual(set(row), ROW)
        self.assertEqual(view["in_force"], 6)
        self.assertEqual(view["every_session"], 1)
        self.assertEqual(view["tree_session"], 1)
        # c2 R1: ADR 6 in prose has no statement amended 3 times (P2), so it is no candidate
        self.assertEqual(sorted(c["number"] for c in view["candidates"]), [7, 8])

    def test_r2_p3_moved(self):
        self.build()
        view = self.view()
        self.assertEqual(self.marks(view, 7)["P3"], '"moved from hq entry 4"')
        self.assertEqual(self.marks(view, 8)["P3"], '"Moved here from the queue design."')

    def test_r2_p5_nothing_cites_it(self):
        self.build()
        view = self.view()
        p5 = [r["number"] for r in view["candidates"]
              if any(m["mark"] == "P5" for m in r["marks"])]
        self.assertEqual(p5, [8])
        self.assertEqual(self.marks(view, 8)["P5"], "nothing in the tree cites it")

    def test_r2_b2_an_areas_block_cites_nothing(self):
        """r1 B2: under `block: areas` the block's `- Transport: ADRs 7, 8, 9` cites none."""
        repo = self.rendered("block: areas\n")
        self.assertIn("\n- Transport: ADRs 7, 8, 9\n", read(os.path.join(repo, "CLAUDE.md")))
        self.assertEqual(self.p5(self.view()), [1, 6, 8, 9, 10])

    def tagged(self, keys, tag):
        repo = self.rendered(keys)
        os.makedirs(os.path.join(repo, "features"))
        self.write(os.path.join(repo, "features", "diag.feature"),
                   "Feature: diag\n  %s\n  Scenario: a dump\n" % tag)
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        return repo

    def cited_by(self, line):
        repo = self.rendered()
        self.write(os.path.join(repo, "README.md"), line)
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        return self.p5(self.view())

    def test_r2_n1_another_ledgers_entries_cite_nothing(self):
        """r1 N1: `entries 6 to 9` names another ledger's entries, never this one's ADRs."""
        self.assertEqual(self.cited_by("Authority: the suite's ledger, entries 6 to 9.\n"),
                         [1, 6, 8, 9, 10])

    def test_r2_n1_this_repos_entries_cite(self):
        """r1 N1: `spoold entries 6 to 9` names this repo's ledger, so it cites 6 to 9."""
        self.assertEqual(self.cited_by("Authority: spoold entries 6 to 9.\n"), [1, 10])

    def test_r2_p5_not_run_when_no_repo_is_read(self):
        self.build()
        plain = os.path.join(self.tmp, "plain")
        os.mkdir(plain)
        view = self.view(plain)
        # c2 R1: ADR 7 in prose has no `7.0`, so P4 is not run either
        self.assertEqual(view["not_detected"], ["P4", "P5", "P7"])
        self.assertIn("\nnot run: P5 (an ADR nothing cites): no repo of the tree was read\n",
                      self.ok("audit", plain))

    def test_r2_p7_not_run(self):
        self.build()
        self.assertIn("P7", self.view()["not_detected"])
        self.assertIn("\nnot run: P7 (a subject that is process, not product; hq entry 7): a "
                      "reader confirms it\n", self.ok("audit"))

    def test_r2_p8_a_lead(self):
        self.build()
        leads = self.view()["leads"]
        self.assertEqual([(lead["numbers"], lead["shared"]) for lead in leads],
                         [([8, 9], ["admin", "diagnostics", "socket"])])

    def test_r2_writes_nothing(self):
        repo = self.build()
        before = snapshot(repo, os.environ["HOME"])
        self.ok("audit")
        self.view()
        self.assertEqual(snapshot(repo, os.environ["HOME"]), before)

    def test_r2_the_owner_line_names_format_2_verbs(self):
        self.build()
        out = self.ok("audit")
        self.assertIn("`agentik decisions propose --title T --area A`", out)
        self.assertNotIn("--amends", out)

    def test_r2_n3_the_command_page_names_format_2(self):
        """r1 N3: `/decisions:audit` names the format-2 verbs and the checks not run."""
        flat = " ".join(read(COMMAND).split())
        self.assertIn("On a format-2 ledger, P7 is not run", flat)
        self.assertIn("`propose` drafts the ADR that rewords or supersedes an ADR", flat)
        self.assertIn("`accept N --preview` shows it before the owner's yes", flat)

    def test_r2_the_guide_lists_audit(self):
        line = next(line for line in read(SOURCE).splitlines() if line.startswith("`format: 2`"))
        self.assertIn("`audit` reads them", line)


if __name__ == "__main__":
    import unittest
    unittest.main()
