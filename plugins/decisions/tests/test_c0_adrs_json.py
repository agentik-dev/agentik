"""c0-adrs-json (the packet c0-adrs-json): `show --json` tells which ADRs are in force, and
`audit` and `prefs --drawn` read a released ledger. Rows r1 to r4 are the packet's rulings;
`own` is acceptance line 2, a copy of this repo's own ledger at the pin, which is released;
`unchanged` is acceptance line 3, d47's ledger with statements as at the pin. The project is
the made-up print daemon `spoold`; every folder is made under a temp dir."""

import json
import os
import subprocess
import tempfile

from decisions import adrlog, cli
from tests.hermetic import Hermetic
from tests.builders import by_hand
from tests.test_d47_format2_reads import Base
from tests.test_d56_preferences_hierarchy import ADR9_TITLE, Fixture
from tests.test_d66_archive_readers import Base as ArchiveBase

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the commit whose own ledger acceptance line 2 reads: released at log.jsonl:10
PIN = "c308eb7"
SCHEMA = "agentik.decisions.adrs/1"
KEYS = ["adr", "title", "area", "status", "in_force", "date", "supersedes", "superseded_by"]
PAGE = os.path.join(TOP, "design", "adrs-json.md")


def entry(number, title, area, status, date, supersedes=(), by=None):
    return {"adr": number, "title": title, "area": area, "status": status,
            "in_force": status in ("accepted", "imported"), "date": date,
            "supersedes": list(supersedes), "superseded_by": by}


D47 = [entry(1, "Working rules", "Every session", "accepted", "2027-01-01"),
       entry(3, "Dumps over TCP", "Transport", "superseded", "2027-01-03", by=9),
       entry(5, "A bounded queue", "Queue", "superseded", "2027-01-05", by=11),
       entry(9, "Diagnostics go through the admin socket", "Transport", "accepted",
             "2027-02-14", supersedes=[3]),
       entry(11, "Queue bound reworded", "Queue", "accepted", "2027-01-11", supersedes=[5])]


class Json:
    """`show --json` run once: the parsed object, after its exit code and stderr."""

    def shown(self, *argv):
        code, out, err = self.run_cli("show", "--json", *argv)
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out.endswith("}\n"), out)
        return json.loads(out)

    def refused(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual((code, out), (2, ""), err)
        return " ".join(err.split())


class R1Read(Json, Base):
    """R1: one JSON object of the ADRs outside `proposed/`, or a refusal and nothing on
    stdout."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def test_r1_every_adr_in_number_order(self):
        repo = self.repo()
        data = self.shown()
        self.assertEqual(list(data), ["schema", "ok", "ledger", "released", "adrs"])
        self.assertEqual(data, {"schema": SCHEMA, "ok": True,
                                "ledger": os.path.join(repo, "DECISIONS.md"),
                                "released": None, "adrs": D47})
        for each in data["adrs"]:
            self.assertEqual(list(each), KEYS)
        self.assertNotIn("statement", json.dumps(data))

    def test_r1_the_numbers_named(self):
        self.repo()
        self.assertEqual(self.shown("11", "3")["adrs"], [D47[1], D47[4]])
        self.assertEqual(self.shown("9")["adrs"], [D47[3]])

    def test_r1_a_number_with_no_adr_file(self):
        self.repo()
        for number in ("14", "99"):
            with self.subTest(number=number):
                said = self.refused("show", "--json", "9", number)
                self.assertIn("show: no ADR %s is in decisions/; --json reads the ADR files "
                              "there, never proposed/ or archive/" % number, said)

    def test_r1_area_and_full_are_refused(self):
        self.repo()
        for argv in (["--area", "Queue"], ["9", "--full"]):
            with self.subTest(argv=argv):
                said = self.refused("show", "--json", *argv)
                self.assertIn("show: --json goes with ADR numbers or none, not with %s"
                              % argv[-2 if argv[0] == "--area" else -1], said)

    def test_r1_a_ledger_whose_lint_fails(self):
        self.repo()
        path = os.path.join(self.decisions, "0009-decision.md")
        self.write(path, self.read(path).replace("admin socket", "admin port"))
        said = self.refused("show", "--json")
        self.assertIn("show: the ledger's lint reports 1 problem; the first: ADR 9:", said)
        self.assertIn("`agentik decisions render --check` lists them", said)

    def test_r1_format_1_is_refused(self):
        self.repo(front="")
        said = self.refused("show", "--json")
        self.assertIn("show --json reads a format-2 ledger; this one is format 1", said)

    def test_r1_the_parser_and_its_help(self):
        parsed = cli.build_parser().parse_args(["show", "3", "--json"])
        self.assertEqual((parsed.numbers, parsed.json), ([3], True))
        self.assertIn("--json", cli.DETAIL["show"])


class R1Archive(Json, ArchiveBase):
    """R1: a number the archive alone holds is no ADR file: exit 2."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def test_r1_a_number_only_the_archive_holds(self):
        self.fixture()
        self.assertTrue(self.ok("show", "90").startswith("90 is no ADR; the archive holds it:"))
        said = self.refused("show", "--json", "90")
        self.assertIn("show: no ADR 90 is in decisions/", said)


class R2Page(Hermetic):
    """R2: the schema page names the schema, each key and the version rule."""

    def test_r2_the_page(self):
        with open(PAGE, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("`%s`" % SCHEMA, text)
        for key in ["schema", "ok", "ledger", "released", "adrs"] + KEYS:
            with self.subTest(key=key):
                self.assertIn("| `%s` |" % key, text)
        self.assertIn("A new key keeps version 1.", text)
        self.assertIn("tests/test_c0_adrs_json.py", text)


class Own(Json, Hermetic):
    """Acceptance line 2: this repo's ledger at the pin, copied into a temp git repo."""

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="decisions-c0-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.addCleanup(os.chdir, os.getcwd())
        self.repo = os.path.join(self.tmp, "own")
        os.makedirs(self.repo)
        tar = os.path.join(self.tmp, "own.tar")
        # mr2-decisions: PIN is a commit of the repo before the import, its paths at its own
        # root, so the archive runs at the git top, where `git archive` does not narrow them
        top = subprocess.run(["git", "-C", TOP, "rev-parse", "--show-toplevel"], check=True,
                             capture_output=True, text=True).stdout.strip()
        subprocess.run(["git", "-C", top, "archive", "-o", tar, PIN, "decisions",
                        "DECISIONS.md"], check=True)
        subprocess.run(["tar", "-xf", tar, "-C", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "init", "-q"], check=True)
        os.chdir(self.repo)

    def run_cli(self, *argv):
        return Base.run_cli(self, *argv)

    def test_r1_own_show_json(self):
        data = self.shown()
        self.assertEqual(data["released"], "decisions/log.jsonl:10")
        self.assertEqual([each["adr"] for each in data["adrs"]], list(range(1, 10)))
        self.assertEqual([each["adr"] for each in data["adrs"] if not each["in_force"]],
                         [3, 8])
        self.assertEqual({each["status"] for each in data["adrs"]},
                         {"accepted", "superseded"})

    def test_r3_own_audit(self):
        code, out, err = self.run_cli("audit", "--json")
        self.assertEqual((code, err), (0, ""), out)
        data = json.loads(out)
        self.assertEqual(data["in_force"], 7)
        # each but ADR 9, which the decision of an ADR in force cites, is a P5 candidate
        self.assertEqual(sorted(row["number"] for row in data["candidates"]),
                         [1, 2, 4, 5, 6, 7])
        code, out, err = self.run_cli("audit")
        self.assertTrue(out.startswith("audit: DECISIONS.md: 7 of 25 ADRs in force, 0 under "
                                       "Every session;"), out)
        self.assertIn("\nOther ADRs in force:\n1 A format-2 ledger is a generated live view",
                      out)


AUDIT = """\
audit: DECISIONS.md: 3 of 25 ADRs in force, 1 under Every session; the block is 507 B, loaded \
on every turn
Every session, paid every turn:
1 Working rules  112 B  P5 nothing in the tree cites it
Other ADRs in force:
9 Diagnostics go through the admin socket  56 B  P5 nothing in the tree cites it
11 Queue bound reworded  34 B  P5 nothing in the tree cites it
Leads, for a reader to confirm: none
not run: P4 (a tail longer than its paragraph): no imported ADR is in force, and an ADR \
accepted in format 2 has no tail
not run: P7 (a subject that is process, not product; hq entry 7): a reader confirms it
tree: spoold
audit edits nothing. The owner acts in one batch: `agentik decisions propose --title T --area \
A` drafts the ADR that rewords or supersedes an ADR, and `agentik decisions accept N \
--preview` shows it before the owner's yes.
"""
S91 = ("`spoold` MUST serve `Diag.Dump` only on the Unix socket `admin.sock`, to a peer whose "
       "UID is in `admin_uids`, and refuse any other peer with `not_admin`.")
SHOWN = """\
ADR 1: Working rules (Every session; accepted)
1.1 Every change MUST pass `make check` before it lands.
1.2 A commit SHOULD name its paths with `git add`.
ADR 3: Dumps over TCP (Transport; superseded)
3.1 retired by ADR 9
3.2 retired by ADR 9
ADR 5: A bounded queue (Queue; superseded)
5.1 reworded as 11.1: `spoold` MUST hold no more than `max_jobs` queued jobs.
ADR 9: Diagnostics go through the admin socket (Transport; accepted)
9.1 %s
ADR 11: Queue bound reworded (Queue; accepted)
11.1 `spoold` MUST hold no more than `max_jobs` queued jobs.
""" % S91
AREAS = """\
### Every session
- 1.1 Every change MUST pass `make check` before it lands.
- 1.2 A commit SHOULD name its paths with `git add`.

### Queue
- 11.1 `spoold` MUST hold no more than `max_jobs` queued jobs.

### Transport
- 9.1 %s
""" % S91


class Unchanged(Base):
    """Acceptance line 3 and R3: on d47's ledger with statements, `show` without `--json`
    and `audit` print as at the pin, and `prefs --drawn` lists the ADRs it listed."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def test_unchanged_drawn_lists_the_same_adrs(self):
        self.repo()
        self.assertEqual(self.ok("prefs", "--drawn", "P1").splitlines()[0],
                         "ADR 9: %s" % ADR9_TITLE)


class R4Drawn(Fixture):
    """R4: `prefs --drawn` and the view after `prefer reverse` list the ADRs in force, a
    released ledger's among them, with no statement lines."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def release(self, repo):
        folder = os.path.join(repo, "decisions")
        state = adrlog.fold(folder)
        for number in sorted(state.adrs):
            by_hand(folder, number, "`spoold` keeps decision %d as one paragraph." % number,
                    state.status(number))

    def reverse(self, ident, *more):
        return self.ok("prefer", "reverse", ident, "--title", "A service before files",
                       "--text", "A daemon keeps state in a database, even over plain files. "
                       "It yields for a one-host queue.", "--source", "question 5", *more)

    def test_r4_drawn_with_statements(self):
        self.made()
        self.assertEqual(self.ok("prefs", "--drawn", "P1"),
                         "ADR 3: Dumps over TCP\nADR 9: %s\n" % ADR9_TITLE)
        self.assertEqual(self.ok("prefs", "--drawn", "P2"),
                         "prefs: no ADR in force is drawn from P2\n")

    def test_r4_drawn_on_a_released_ledger(self):
        self.release(self.made())
        self.assertEqual(self.ok("prefs", "--drawn", "P1"),
                         "ADR 3: Dumps over TCP\nADR 9: %s\n" % ADR9_TITLE)
        self.assertEqual(self.ok("prefs", "--drawn", "tree:P1"),
                         "prefs: no ADR in force is drawn from tree:P1\nprefs: this lists one "
                         "ledger; run it in each repo that may draw from tree:P1\n")

    def test_r4_reverse_on_a_released_ledger(self):
        self.release(self.made())
        listed = ("ADRs in force drawn from P1, each stays in force:\nADR 3: Dumps over TCP\n"
                  "ADR 9: %s\n" % ADR9_TITLE)
        out = self.reverse("P1", "--preview")
        self.assertTrue(out.endswith(listed), out)
        out = self.reverse("P1")
        self.assertTrue(out.endswith("B\n" + listed), out)
        out = self.reverse("P2")
        self.assertTrue(out.endswith("B\nprefs: no ADR in force is drawn from P2\n"), out)

    def test_r4_the_help_says_adrs(self):
        parser = cli.build_parser()
        prefs = parser._subparsers._group_actions[0].choices["prefs"]
        drawn = next(a for a in prefs._actions if a.dest == "drawn")
        for text in (drawn.help, cli.DETAIL["prefs"], cli.DETAIL["prefer"]):
            with self.subTest(text=text[:40]):
                self.assertIn("ADRs in force drawn from", " ".join(text.split()))
                self.assertNotIn("statements in force drawn", " ".join(text.split()))
        self.assertNotIn("and their statements in force", " ".join(cli.DETAIL["prefs"].split()))
