"""d66 (design/packets/d66-archive-readers.md): the readers after an import, and the count
of imported ADRs. Fixture L is d65's, with one numbered line added below the legacy marker
before the import; fixture N is a format-2 ledger made by `init --format 2` with one
accepted ADR and no archive. The project is the made-up spool daemon `spoold`. Rows r1 to
r7 are the packet's."""

import builtins
import os
import subprocess
from unittest import mock

from decisions import doctor, migrate
from tests.test_d46_adr_log import in_prose
from tests.test_d64_migrate_plan import E5, LEDGER, QUESTIONS
from tests.test_d65_migrate_import import DRAFT, Base as D65Base

OLD_RULE = "90. **Old rule.** The daemon printed at once."
NOTES = "\n### Notes\n\nA job once waited a day.\n"
ARCHIVED = "decisions/archive/DECISIONS.md"
ANSWERED = "decisions/archive/answered.md"
STATEMENT = "- 9.1 `spoold` MUST read `spoold.conf`."
# c2 R1: ADR 9's decision in prose, for a prose test on fixture N
PROSE_STATEMENT = "`spoold` reads `spoold.conf`."
# what the pin (81ec21c) prints on fixture N; d66 keeps each byte for byte
REFUSED = "\u2717 show        refused\n              %s\n"
N_SHOW_99 = REFUSED % "show: no ADR 99 is in decisions or its proposed/"
# s4f1 R5: refusals quote a name in backticks
N_AREA = REFUSED % "show: no area `nothing` is in force; the areas are Build"
# c2 R1: fixture N's ADR 9 is in prose: its find line names the ADR, and doctor counts no
# statement
N_FIND_PROSE = "9 (Build) Limits as set\n"
N_DOCTOR_PROSE = ("ok", "DECISIONS.md: format 2: 1 ADRs")
N_LINT = ("render: the block for CLAUDE.md is 324 B; it is loaded on every turn\n"
          "render: CLAUDE.md loads 254 B, comments aside and imports included; the ceiling "
          "for a repo's file is 3,072 B\n")


class Base(D65Base):

    def fixture(self, extra="", name="spoold"):
        """Fixture L with the line 90 below the marker and `extra` after it, imported."""
        self.build(LEDGER + "\n" + OLD_RULE + "\n" + extra, name=name, claude=True)
        self.imported()

    def fixture_n(self):
        """Fixture N: `init --format 2`, then ADR 9 accepted; no archive."""
        self.repo = os.path.join(self.tmp, "plain")
        os.makedirs(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q", "-b", "main"], check=True,
                       capture_output=True)
        os.chdir(self.repo)
        self.ok("init", "--format", "2")
        self.accept_draft(PROSE_STATEMENT if in_prose(self) else STATEMENT)

    def accept_draft(self, statement):
        draft = self.path("decisions", "proposed", "0009-limits-as-set.md")
        os.makedirs(os.path.dirname(draft), exist_ok=True)
        with open(draft, "w", encoding="utf-8") as handle:
            handle.write(DRAFT % statement)
        self.ok("accept", "9", "--source", "s")

    def ok(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 0, out + err)
        return out

    def no(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual((code, out), (2, ""), err)
        return err

    def at(self, rel, text):
        """The 1-based line of `rel` that is `text`."""
        return self.read(*rel.split("/")).decode("utf-8").splitlines().index(text) + 1


class Show(Base):
    """R1: `show N` for a number only the archive holds."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_archive_is_read_once_per_command", "test_r1_a_missing_archive_file",
             "test_r1_fixture_n_keeps_its_refusal",
             "test_r1_one_number_in_three_places",
             "test_r1_the_archive_lines",)

    def test_archive_is_read_once_per_command(self):
        self.fixture()
        original = builtins.open
        archive = self.path(*ARCHIVED.split("/"))
        for argv in (("show", "5", "90"), ("find", "printed")):
            with self.subTest(argv=argv):
                with mock.patch("builtins.open", wraps=original) as opened:
                    self.ok(*argv)
                self.assertEqual(sum(call.args[0] == archive for call in opened.call_args_list), 1)

    def test_r1_the_archive_lines(self):
        self.fixture()
        head = "%d is no ADR; the archive holds it:\n"
        five = head % 5 + "%s:%d (Proposed): %s\n" % (ARCHIVED, self.at(ARCHIVED, E5), E5)
        self.assertEqual(self.ok("show", "5"), five)
        self.assertEqual(self.ok("show", "5", "--full"), five)
        eight = "- 8. Queue size: ten (2026-01-07; the owner)"
        self.assertEqual(self.ok("show", "8"), head % 8 + "%s:%d (Answered): %s\n"
                         % (ANSWERED, self.at(ANSWERED, eight), eight))
        self.assertEqual(self.ok("show", "90"), head % 90 + "%s:%d (legacy): %s\n"
                         % (ARCHIVED, self.at(ARCHIVED, OLD_RULE), OLD_RULE))
        self.assertEqual(self.ok("show", "2", "5"), self.ok("show", "2") + five)
        six = self.ok("show", "6")
        self.assertTrue(six.startswith("ADR 6: Old queue"), six)
        self.assertNotIn("archive", six)
        for number in ("7", "99"):
            # r1 N6: the refusal whole
            self.assertEqual(self.no("show", number), REFUSED % (
                "show: no ADR %s is in decisions, its proposed/ or its archive/" % number))

    def test_r1_one_number_in_three_places(self):
        """r1 N6: Proposed, legacy, then Answered; the question file holds no open question,
        which the import's check of that file would refuse."""
        legacy = "5. **Legacy five.** A legacy line numbered as the proposed entry."
        answer = "- 5. Retry count: once (2026-02-03; the owner)"
        self.build(LEDGER + "\n" + OLD_RULE + "\n\n" + legacy + "\n", claude=True,
                   questions=QUESTIONS.split("## 7.")[0] + "## Answered"
                   + QUESTIONS.split("## Answered")[1] + answer + "\n")
        self.imported()
        self.assertEqual(self.ok("show", "5"), "5 is no ADR; the archive holds it:\n" + "".join(
            "%s:%d (%s): %s\n" % (rel, self.at(rel, text), where_, text)
            for rel, where_, text in ((ARCHIVED, "Proposed", E5), (ARCHIVED, "legacy", legacy),
                                      (ANSWERED, "Answered", answer))))

    def test_r1_a_missing_archive_file(self):
        self.fixture()
        os.remove(self.path("decisions", "archive", "DECISIONS.md"))
        self.no("show", "5")

    def test_r1_fixture_n_keeps_its_refusal(self):
        self.fixture_n()
        self.assertEqual(self.no("show", "99"), N_SHOW_99)


class FindLog(Base):
    """R2: `find --log` reads the archive's two files; pinned, green at the pin."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r2_the_archive_is_read",)

    def test_r2_the_archive_is_read(self):
        self.fixture()
        with open(self.path("decisions", "archive", ".DS_Store"), "wb") as handle:
            handle.write(b"\xff\xfe\x00\x80")
        out = self.ok("find", "--log", "printed")
        self.assertIn("%s:%d: %s\n" % (ARCHIVED, self.at(ARCHIVED, OLD_RULE), OLD_RULE), out)
        self.assertIn("%s:%d: The daemon once printed at once.\n"
                      % (ARCHIVED, self.at(ARCHIVED, "The daemon once printed at once.")), out)
        line = "- Printer count: one (2026-01-08; the owner)"
        self.assertEqual(self.ok("find", "--log", "Printer count"),
                         "%s:%d: %s\n" % (ANSWERED, self.at(ANSWERED, line), line))


class Area(Base):
    """R3: `show --area A` and the legacy text."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_a_heading_shaped_like_n_k", "test_r3_fixture_n_keeps_its_refusal")

    def test_r3_a_heading_shaped_like_n_k(self):
        self.fixture()
        text = ("### legacy 02.1 Old\n\nThe daemon once printed at once.\n\n%s\n" % OLD_RULE)
        self.assertEqual(self.ok("show", "--area", "02.1 Old"), text)
        self.assertEqual(self.ok("show", "--area", "02.1"), text)

    def test_r3_fixture_n_keeps_its_refusal(self):
        self.fixture_n()
        self.assertEqual(self.no("show", "--area", "nothing"), N_AREA)


class Find(Base):
    """R4: `find WORD` and the legacy text."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r4_fixture_n_prints_as_at_the_pin", "test_r4_the_legacy_lines")

    def test_r4_the_legacy_lines(self):
        self.fixture(NOTES)
        self.assertEqual(self.ok("find", "PRINTED"), "".join(
            "L%d legacy 02.1 Old (legacy)\n" % self.at(ARCHIVED, line)
            for line in ("The daemon once printed at once.", OLD_RULE)))
        lines = self.ok("find", "job").splitlines()
        self.assertEqual(lines[-1], "L%d Notes (legacy)" % self.at(
            ARCHIVED, "A job once waited a day."))
        self.assertTrue(lines[:-1] and all(" (Build) " in line or " (Every session) " in line
                                           for line in lines[:-1]), lines)

    def test_r4_fixture_n_prints_as_at_the_pin(self):
        self.fixture_n()
        self.assertEqual(self.ok("find", "spoold"), N_FIND_PROSE)
        self.assertEqual(self.ok("find", "printed"), "")


class Count(Base):
    """R5: the count of imported ADRs."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r5_fixture_n_prints_as_at_the_pin",)

    LINE = "render: %s are not converted: %s"

    def test_r5_fixture_n_prints_as_at_the_pin(self):
        self.fixture_n()
        # r1 N6: the pin's output byte for byte
        self.assertEqual(self.ok("render", "--lint"), N_LINT)
        self.assertEqual(doctor.check_ledger(None, self.repo), N_DOCTOR_PROSE)

class Help(Base):
    """R7: the help and the README source."""

    def test_r7_the_help_and_the_readme_source(self):
        # r1 N6: each top help line whole, and each verb's description whole
        tops = {"show": "entries under their heading, one area, or a number only the archive "
                        "holds",
                "find": "the title line of each entry holding a word, and the archive's legacy "
                        "text",
                "render": "the lint, then the block rewritten in a CLAUDE.md"}
        helps = {
            "show": "show <n>... | --area NAME entries verbatim under their heading, or a whole "
                    "`###` subsection (a case-insensitive prefix; a leading \"The \" may be "
                    "left out); on a format-2 ledger, a number only the archive holds prints "
                    "its lines in decisions/archive/, and --area also reads the archive's "
                    "legacy text, its numbered headings marked `legacy`; --json, on a format-2 "
                    "ledger whose lint is clean, prints one JSON object of the ADR files in "
                    "decisions/, or of those named: each one's status and whether it is in "
                    "force (design/adrs-json.md)",
            "find": "find WORD `N Title (area or section)` for each entry whose title or body "
                    "holds WORD, ignoring case: the area for an entry in force, else its "
                    "section; `L<line> <heading> (legacy)` for a block below the legacy "
                    "marker that holds it; on a format-2 ledger, also each block of the "
                    "archive's legacy text, and each line with no number of the archived "
                    "ledger, a superseded line among them, that holds it",
            "render": "render [--scope tree] [--into PATH] [--check | --lint | --fold-tails | "
                      "--repair] [--ceiling] the lint, then the generated block in the CLAUDE.md "
                      "beside the ledger, or in PATH; --scope tree writes the ledger's `Every "
                      "session of the tree` alone, the whole file, into the CLAUDE.md of the "
                      "folder that holds the repo; --check and --lint print the file's loaded "
                      "bytes beside its ceiling, and --ceiling fails a file over it; --fold-tails "
                      "first writes each tail in force in form T2, once HEAD holds the ledger; "
                      "--repair completes a stopped format-2 write from its journal, sweeps stray "
                      "temp files and drops duplicate adr log lines and blank lines, then "
                      "renders; it acts only on the ledger's own files, and asks at the terminal "
                      "before it changes a file"}
        top = self.ok("--help")
        for verb, text in tops.items():
            self.assertIn("  %-18s%s\n" % (verb, text), top, verb)
            said = self.ok(verb, "--help").split("\n\n")[1]
            self.assertEqual(" ".join(said.split()), helps[verb], verb)
        source = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
            migrate.__file__))), os.pardir, os.pardir, "design", "readme", "source.md")
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        part = text.split("### Migration\n", 1)[1].split("\n### ", 1)[0]
        for words in ("is no ADR; the archive holds it", "`legacy`",
                      "a `convert` line"):
            self.assertIn(words, part)
        # r1 N7: plain sentences, none joined by a semicolon outside a code span
        prose = "".join(piece for i, piece in enumerate(part.split("`")) if i % 2 == 0)
        self.assertNotIn(";", prose)


class Lines(Base):
    """r1 B1: an archive line's number and text are the file's, split at LF alone, as
    `find --log` counts them."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_b1_a_bare_cr_and_crlf",
             "test_b1_a_form_feed_inside_the_line",
             "test_b1_a_line_separator_above_the_entry",)

    def file_line(self, rel, start):
        """(line, text) of the first line of `rel`, split at LF, that starts with `start`."""
        lines = self.read(*rel.split("/")).decode("utf-8").split("\n")
        return next((n, line) for n, line in enumerate(lines, 1) if line.startswith(start))

    def test_b1_a_line_separator_above_the_entry(self):
        self.build(LEDGER.replace("The spool daemon's ledger.",
                                  "The spool daemon's ledger.") + "\n" + OLD_RULE + "\n",
                   claude=True)
        self.imported()
        self.ok("render", "--lint")
        at, text = self.file_line(ARCHIVED, "5. ")
        self.assertEqual(self.ok("find", "--log", "Retry count"),
                         "%s:%d: %s\n" % (ARCHIVED, at, text))
        self.assertEqual(self.ok("show", "5"), "5 is no ADR; the archive holds it:\n"
                         "%s:%d (Proposed): %s\n" % (ARCHIVED, at, text))
        at, text = self.file_line(ARCHIVED, "90. ")
        self.assertEqual(self.ok("show", "90"), "90 is no ADR; the archive holds it:\n"
                         "%s:%d (legacy): %s\n" % (ARCHIVED, at, text))
        self.assertIn("%s:%d: %s\n" % (ARCHIVED, at, text), self.ok("find", "--log", "printed"))
        self.assertEqual(self.ok("find", "printed").splitlines()[-1],
                         "L%d legacy 02.1 Old (legacy)" % at)

    def test_b1_a_form_feed_inside_the_line(self):
        self.build(LEDGER + "\n" + OLD_RULE.replace("daemon printed", "daemon\x0cprinted")
                   + "\n", claude=True)
        self.imported()
        self.ok("render", "--lint")
        at, text = self.file_line(ARCHIVED, "90. ")
        self.assertIn("\x0cprinted at once.", text)
        self.assertEqual(self.ok("show", "90"), "90 is no ADR; the archive holds it:\n"
                         "%s:%d (legacy): %s\n" % (ARCHIVED, at, text))
        self.assertEqual(self.ok("find", "--log", "Old rule"), "%s:%d: %s\n"
                         % (ARCHIVED, at, text))

    def test_b1_a_bare_cr_and_crlf(self):
        self.build(LEDGER.replace("The spool daemon's ledger.",
                                  "The spool daemon's\rledger.").replace("\n", "\r\n")
                   + "\r\n" + OLD_RULE + "\r\n", claude=True)
        self.imported()
        at, text = self.file_line(ARCHIVED, "5. ")
        self.assertEqual(self.ok("show", "5"), "5 is no ADR; the archive holds it:\n"
                         "%s:%d (Proposed): %s\n" % (ARCHIVED, at, text.rstrip("\r")))
        self.assertEqual(self.ok("find", "--log", "Retry count"),
                         "%s:%d: %s\n" % (ARCHIVED, at, text.rstrip("\r")))


class DotFiles(Base):
    """r1 N1: `find --log` passes over a name in `archive/` that starts with `.`, as the
    lint does."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_n1_a_dot_file_in_the_archive",)

    def test_n1_a_dot_file_in_the_archive(self):
        self.fixture()
        with open(self.path("decisions", "archive", ".DS_Store"), "wb") as handle:
            handle.write(b"\x00\x00\x00\x01Bud1 printed here\n\x00printed twice \xe2\x80\n")
        out = self.ok("find", "--log", "printed")
        self.assertNotIn(".DS_Store", out)
        self.assertNotIn("\x00", out)
        self.assertIn("%s:%d: %s\n" % (ARCHIVED, self.at(ARCHIVED, OLD_RULE), OLD_RULE), out)
        self.ok("render", "--lint")


class Unreadable(Base):
    """r1 N8: an archive file that cannot be read is one problem of the lint."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_n8_an_archive_file_that_cannot_be_read",)

    def test_n8_an_archive_file_that_cannot_be_read(self):
        self.fixture()
        archived = self.path(*ARCHIVED.split("/"))
        real = builtins.open

        def refuse(file, *args, **kwargs):
            # a mock, since the platform could ignore a mode of 0
            if os.path.realpath(str(file)) == os.path.realpath(archived):
                raise PermissionError(13, "Permission denied", file)
            return real(file, *args, **kwargs)

        problem = "log.jsonl:1: %s cannot be read: Permission denied" % ARCHIVED.split("/", 1)[1]
        with mock.patch("decisions.adrlog.open", refuse, create=True):
            for argv in (["render", "--lint"], ["render", "--check"]):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 1, argv)
                self.assertEqual((out + err).count(problem), 1, out + err)
                self.assertNotIn("Traceback", out + err)
