"""e3-reads-leftovers: c4's leftovers of row n280. R1: `log N` of a number the archive holds,
or of none, names `decisions/archive/` as `show N` does. R2: `log --area` and `log N.K`
quote a value in backticks, never Python's quotes. R3: from a subfolder, `find --log` and
`show N`'s archive lines name paths relative to the repo's top. R4: `describe config` on a
format-2 file with no `decisions/` says what `doctor` says. R5: `migrate --import`'s scan
line names `.gitattributes` only when the run wrote it. One class per ruling. The fixtures
are d47's, d65's and d66's, each a temp repo of the made-up spool daemon `spoold`."""

import json
import os
import shutil

from tests.test_c4_reads_after_s4f1 import FOLDERLESS, Bare, flat
from tests.test_d45_format_guard import snapshot
from tests.test_d47_format2_reads import Base as D47Base
from tests.test_d64_migrate_plan import git
from tests.test_d65_migrate_import import Base as D65Base
from tests.test_d66_archive_readers import Base as D66Base

SCAN = "migrate: a repo's secret or hygiene scan may flag these written files: %s"
FILES = "decisions/*.md, decisions/archive/*, decisions/log.jsonl"


class R1(D66Base):
    """`log N` of a number that is no ADR names the archive, as `show N` does."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_from_a_subfolder_and_a_non_utf8_archive",
             "test_r1_log_n_of_a_number_nothing_holds",
             "test_r1_log_n_of_a_number_the_archive_holds",
             "test_r1_no_archive_keeps_the_line",)

    def refused(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual((code, out), (2, ""), err)
        self.assertNotIn(self.tmp, err)
        return flat(err)

    def test_r1_log_n_of_a_number_the_archive_holds(self):
        self.fixture()
        before = snapshot(self.repo)
        for number in ("5", "8", "90"):
            with self.subTest(number=number):
                self.assertIn("log: no ADR %s is in decisions or its proposed/; "
                              "decisions/archive/ holds it, and `agentik decisions show %s` "
                              "prints its lines" % (number, number),
                              self.refused("log", number))
                self.assertTrue(self.ok("show", number).startswith(
                    "%s is no ADR; the archive holds it:" % number))
        self.assertEqual(snapshot(self.repo), before)

    def test_r1_log_n_of_a_number_nothing_holds(self):
        self.fixture()
        for number in ("7", "99"):
            with self.subTest(number=number):
                said = "no ADR %s is in decisions, its proposed/ or its archive/" % number
                self.assertIn("log: " + said, self.refused("log", number))
                self.assertIn("show: " + said, self.refused("show", number))

    def test_r1_from_a_subfolder_and_a_non_utf8_archive(self):
        self.fixture()
        os.makedirs(self.path("sub"))
        os.chdir(self.path("sub"))
        self.assertIn("decisions/archive/ holds it",
                      self.refused("--ledger", "../DECISIONS.md", "log", "90"))
        os.chdir(self.repo)
        with open(self.path("decisions", "archive", "DECISIONS.md"), "ab") as handle:
            handle.write(b"\n\xff\xfe broken\n")
        self.assertIn("log: decisions/archive/DECISIONS.md: not UTF-8",
                      self.refused("log", "90"))

    def test_r1_no_archive_keeps_the_line(self):
        self.fixture_n()
        self.assertIn("log: no ADR 99 is in decisions or its proposed/",
                      self.refused("log", "99"))
        os.makedirs(self.path("decisions", "archive"))
        self.assertIn("log: no ADR 99 is in decisions, its proposed/ or its archive/",
                      self.refused("log", "99"))


class R2(D47Base):
    """`log --area` and `log N.K` quote a value in backticks."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r2_a_backtick_or_control_character_keeps_python_quotes",
             "test_r2_log_area_quotes_in_backticks",
             "test_r2_log_area_quotes_the_value_stripped",)

    def refused(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual((code, out), (2, ""), err)
        return flat(err)

    def test_r2_log_area_quotes_in_backticks(self):
        self.repo()
        for area in ("Printing", "it's"):
            with self.subTest(area=area):
                said = self.refused("log", "--area", area)
                self.assertIn("log: no ADR in decisions has the area `%s`" % area, said)
                self.assertNotIn("'Printing'", said)
                self.assertNotIn('"it\'s"', said)

    def test_r2_log_area_quotes_the_value_stripped(self):
        """review r1 N3: the refusal quotes the area as matching reads it."""
        self.repo()
        said = self.refused("log", "--area", "  Printing ")
        self.assertIn("log: no ADR in decisions has the area `Printing`", said)
        self.assertNotIn("` Printing", said)

    def test_r2_a_backtick_or_control_character_keeps_python_quotes(self):
        """review r1 N2: such a value is shown as `%r` shows it, on one line."""
        self.repo()
        for value, shown in (("x`y", "'x`y'"), ("a\nb", "'a\\nb'"),
                             ("\x1b[2J", "'\\x1b[2J'")):
            with self.subTest(value=value):
                code, out, err = self.run_cli("log", "--area", value)
                self.assertEqual((code, out), (2, ""), err)
                self.assertIn("has the area %s" % shown, flat(err))
                self.assertNotIn("\x1b", err)
                code, out, err = self.run_cli("log", value)
                self.assertEqual((code, out), (2, ""), err)
                self.assertIn("log: %s is no ADR number N" % shown, flat(err))
                self.assertNotIn("\x1b", err)


class R3(D66Base):
    """From a subfolder, `find --log` and `show N`'s archive lines name paths relative to
    the repo's top."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_a_ledger_below_the_checkouts_top",
             "test_r3_a_ledger_outside_a_checkout",
             "test_r3_find_log_from_a_subfolder",
             "test_r3_show_n_archive_lines_from_a_subfolder",)

    def from_sub(self, *argv):
        os.makedirs(self.path("sub"), exist_ok=True)
        os.chdir(self.path("sub"))
        try:
            return self.ok(*argv), self.ok("--ledger", "../DECISIONS.md", *argv)
        finally:
            os.chdir(self.repo)

    def test_r3_find_log_from_a_subfolder(self):
        self.fixture()
        top = self.ok("find", "--log", "printed")
        self.assertIn("decisions/archive/DECISIONS.md:", top)
        for out in self.from_sub("find", "--log", "printed"):
            self.assertEqual(out, top)
            self.assertNotIn(self.tmp, out)

    def test_r3_show_n_archive_lines_from_a_subfolder(self):
        self.fixture()
        for number in ("5", "8", "90"):
            with self.subTest(number=number):
                top = self.ok("show", number)
                self.assertIn("decisions/archive/", top)
                for out in self.from_sub("show", number):
                    self.assertEqual(out, top)
                    self.assertNotIn(self.tmp, out)

    def test_r3_a_ledger_below_the_checkouts_top(self):
        """review r1 B1: a ledger in `pkg/` of a checkout: the paths start `pkg/`, from the
        top and from `pkg/` alike."""
        self.fixture()
        top = os.path.join(self.tmp, "top")
        os.makedirs(top)
        git(top, "init", "-q")
        shutil.rmtree(self.path(".git"))
        shutil.move(self.repo, os.path.join(top, "pkg"))
        self.repo = os.path.join(top, "pkg")
        for cwd, ledger in ((top, "pkg/DECISIONS.md"), (self.repo, "DECISIONS.md")):
            os.chdir(cwd)
            with self.subTest(cwd=cwd):
                found = self.ok("--ledger", ledger, "find", "--log", "printed")
                self.assertIn("\npkg/decisions/archive/DECISIONS.md:", "\n" + found)
                self.assertNotIn(self.tmp, found)
                shown = self.ok("--ledger", ledger, "show", "90").splitlines()
                self.assertTrue(shown[1].startswith("pkg/decisions/archive/DECISIONS.md:"),
                                shown)

    def test_r3_a_ledger_outside_a_checkout(self):
        """review r1 B1: with no checkout above the ledger, the paths stay relative to the
        ledger's folder, from that folder and from a subfolder alike."""
        self.fixture()
        shutil.rmtree(self.path(".git"))
        os.makedirs(self.path("sub"))
        for cwd, ledger in ((self.repo, "DECISIONS.md"),
                            (self.path("sub"), "../DECISIONS.md")):
            os.chdir(cwd)
            with self.subTest(cwd=cwd):
                found = self.ok("--ledger", ledger, "find", "--log", "printed")
                self.assertIn("\ndecisions/archive/DECISIONS.md:", "\n" + found)
                self.assertNotIn(self.tmp, found)
                shown = self.ok("--ledger", ledger, "show", "90").splitlines()
                self.assertTrue(shown[1].startswith("decisions/archive/DECISIONS.md:"),
                                shown)


class R4(Bare):
    """`describe config` on a format-2 file with no `decisions/` says what `doctor` says."""

    def described(self, *key):
        code, out, err = self.run_cli("describe", "config", "--json", *key)
        return code, json.loads(out)

    def test_r4_describe_config_names_the_missing_folder(self):
        repo = self.bare()
        said = FOLDERLESS % ("DECISIONS.md", "decisions/")
        before = snapshot(repo)
        for cwd in (repo, os.path.join(repo, "sub")):
            os.chdir(cwd)
            for key in ([], ["ledger"], ["format"]):
                with self.subTest(cwd=cwd, key=key):
                    code, got = self.described(*key)
                    self.assertEqual((code, got["ok"], got["error"]["code"]),
                                     (2, False, "refused"))
                    self.assertEqual(got["error"]["message"], said)
                    self.assertNotIn("is not read by", got["error"]["message"])
            code, got = self.described("expire.days")
            self.assertEqual((code, [s["key"] for s in got["settings"]]), (0, ["expire.days"]))
        self.assertEqual(snapshot(repo), before)


class R5(D65Base):
    """`migrate --import`'s scan line names `.gitattributes` only when it wrote it."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r5_union_line_held_names_no_gitattributes",)

    def test_r5_union_line_held_names_no_gitattributes(self):
        self.build()
        self.write(".gitattributes", "*.md text\ndecisions/log.jsonl merge=union\n")
        git(self.repo, "add", ".gitattributes")
        git(self.repo, "commit", "-q", "-m", "attributes")
        lines = self.imported().splitlines()
        self.assertEqual(lines[-1], SCAN % FILES)
        self.assertNotIn(".gitattributes", lines[-2])
        self.build(name="spoold-written")
        lines = self.imported().splitlines()
        self.assertEqual(lines[-1], SCAN % (FILES + ", .gitattributes"))
