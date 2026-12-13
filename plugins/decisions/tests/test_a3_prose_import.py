"""a3-prose-import (design/packets/a3-prose-import.md): `migrate --import` makes each entry
in force an ADR in prose and writes no statement `N.0`. Rows r1 to r3 are the packet's
rulings: r1 the import, r2 the status of an imported ADR, r3 `--plan` and the help. The flow
case imports a ledger of three entries and one Superseded line, then reads it with `render`,
`show` and the lint. The project is the made-up spool daemon `spoold`; every folder is made
under a temp dir."""

from unittest import mock

from decisions import adr, adrlog, cli, migrate
from tests.test_d46_adr_log import Folder, make, prose
from tests.test_d64_migrate_plan import E1, E2, E3, E6
from tests.test_d65_migrate_import import Base

LEDGER = "\n".join(["# Decisions for spoold", "", "## In force", "", "### Every session", "",
                    E1, "", "### Build", "", E2, "", E3, "", "## Superseded", "", E6, ""])


def text_of(entry):
    """The paragraph of entry `entry`: between its bold title and its tail."""
    return entry.split("** ", 1)[1].rsplit(" (", 1)[0]


P1, P2, P3 = text_of(E1), text_of(E2), text_of(E3)
PLAN_LINE = "each entry in force becomes an ADR in prose: its paragraph, verbatim, is its decision"



class Imported(Base):
    """Fixture: `LEDGER` in a temp git repo with a CLAUDE.md block, imported."""

    def setUp(self):
        super().setUp()
        self.build(LEDGER, questions=None, claude=True)

    def run_import(self):
        out = self.imported_prose()
        self.folder = self.path("decisions")
        return out


class R1Import(Imported):
    """R1: each entry in force an ADR in prose; a Superseded line an ADR with no decision."""

    def test_r1_each_entry_in_force_is_an_adr_in_prose(self):
        self.run_import()
        for number, text in ((1, P1), (2, P2), (3, P3)):
            built = self.adr_file(number)
            self.assertIn("\nstatus: accepted\n", built)
            self.assertIn("\n## Decision\n%s\n\n## Consequences\n" % text, built)
            self.assertNotIn("%d.0" % number, built)
            parsed = adr.parse(built)
            self.assertEqual(parsed.prose, text)

    def test_r1_a_superseded_line_has_no_decision_text(self):
        self.run_import()
        parsed = adr.parse(self.adr_file(6))
        self.assertEqual((parsed.status, parsed.prose.strip()), ("superseded", ""))

    def test_r1_the_import_lines_carry_no_adds(self):
        self.run_import()
        lines = [e for e in self.log() if e["event"] == "import"]
        self.assertEqual([(e["adr"], e["adds"], e["retires"]) for e in lines],
                         [(1, [], []), (2, [], []), (3, [], []), (6, [], [])])

    def test_r1_the_check_holds_one_adr_in_prose_per_entry(self):
        with mock.patch.object(migrate.adrlog, "in_prose", return_value=[]):
            said = self.refused("migrate", "--import")
        self.assertIn("migrate: the check fails: the ADRs in prose in force are not one per "
                      "entry in force (1, 2, 3); nothing written", said)


class R2Status(Imported):
    """R2: an ADR imported in prose reads accepted; one imported with `N.0` as before."""

    def test_r2_an_adr_imported_in_prose_reads_accepted(self):
        self.run_import()
        state = adrlog.fold(self.folder)
        self.assertEqual([state.status(n) for n in (1, 2, 3, 6)],
                         ["accepted", "accepted", "accepted", "superseded"])
        self.assertEqual(adrlog.lint(self.folder), [])

class R2Folder(Folder):
    """R2 on a hand-built folder: an import with `N.0`, one in prose, one superseded."""

    N0 = make(4, ["- 4.0 `spoold` keeps each job's spool file."], status="imported",
              title="Spool files")
    PROSE = prose(5, "`spoold` names each spool file by its job.", title="Names")
    EMPTY = make(6, [""], status="superseded", area="Superseded", title="Old queue")
    LATER = prose(7, "`spoold` names each spool file by its owner.", title="Owners",
                  supersedes="5")

class R2Earlier(Imported):
    """R2: an ADR imported with `N.0` before a3 reads as before, and `convert` takes it."""

class R3Plan(Imported):
    """R3: `--plan` says each entry becomes an ADR in prose, and so does the help."""

    def test_r3_the_plan_says_prose(self):
        lines = self.plan()
        self.assertEqual(lines[4], PLAN_LINE)
        self.assertTrue(lines[0].startswith("DECISIONS.md: 3 entries in force in 2 areas"))
        self.assertTrue(lines[-1].startswith("next free number: 7,"), lines)
        self.assertFalse([line for line in lines if ".0 " in line or "N.0" in line], lines)

    def test_r3_the_help_says_prose(self):
        detail = " ".join(cli.DETAIL["migrate"].split())
        self.assertIn("each entry in force becomes ADR N in prose, its paragraph verbatim as "
                      "its ## Decision;", detail)
        self.assertNotIn("N.0", detail)
        self.assertIn("each entry an ADR in prose", cli.SUMMARY["migrate"])


class Flow(Imported):
    """Row 2: three entries and one Superseded line imported, then read."""

    def test_flow(self):
        out = self.run_import()
        self.assertEqual(out.splitlines()[0], "Imported 3 entries as ADRs 1, 2, 3; 1 "
                         "superseded; archive DECISIONS.md; next free number 7")
        self.assertEqual([n for n, _p in adrlog.in_prose(adrlog.fold(self.folder))],
                         [1, 2, 3])
        view = self.read("DECISIONS.md").decode("utf-8")
        for number, title, text in ((1, "Queue first", P1), (2, "Three limits", P2),
                                    (3, "Two principles", P3)):
            self.assertIn("#### ADR %d: %s\n\n%s\n" % (number, title, text), view)
        self.assertNotIn("Old queue", view)
        block = self.read("CLAUDE.md").decode("utf-8")
        self.assertIn(P1, block)
        self.assertNotIn(P2, block)
        code, said, err = self.run_cli("render", "--lint")
        self.assertEqual((code, err), (0, ""), said)
        self.check()
        for number, text in ((1, P1), (2, P2), (3, P3)):
            code, said, err = self.run_cli("show", str(number))
            self.assertEqual((code, err), (0, ""), said)
            self.assertIn(text, said)


class F2Areas(Base):
    """a3 F2: `show --area` on a prose import whose archive holds legacy text: an area in
    force wins over a legacy heading, and the refusal lists the areas in force."""

    def setUp(self):
        super().setUp()
        self.build(LEDGER + "\n<!-- decisions: legacy below -->\n\n### Build\n\nOld build "
                   "text.\n\n### Notes\n\nA job once waited a day.\n", questions=None,
                   claude=True)
        self.imported_prose()

    def test_f2_an_area_in_force_wins_over_a_legacy_heading(self):
        for asked in ("Build", "The Build"):
            code, said, err = self.run_cli("show", "--area", asked)
            self.assertEqual((code, err), (0, ""), said)
            self.assertTrue(said.startswith("### Build\n\n#### ADR 2: Three limits\n\n%s\n"
                                            % P2), (asked, said))

    def test_f2_the_refusal_lists_the_areas_in_force(self):
        said = self.refused("show", "--area", "nothing")
        self.assertIn("the areas are Every session, Build; the legacy headings are Build, "
                      "Notes", said)
