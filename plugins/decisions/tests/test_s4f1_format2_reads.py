"""s4f1 (design/packets/s4f1-format2-reads.md in the records): the S4 rows of the format-2
read verbs, the help and the README source's examples. One class per ruling, R1 to R5. The
fixtures are d47's, d48's and d66's, each a temp repo; the project is the made-up spool
daemon `spoold`."""

import json
import os
import re
import subprocess

from decisions import adr, adrlog
from tests.test_d45_format_guard import snapshot
from tests.test_d46_adr_log import make, prose
from tests.test_d47_format2_reads import Base as D47Base
from tests.test_d48_format2_writes import Base as D48Base
from tests.test_d66_archive_readers import OLD_RULE, Base as D66Base

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S121 = "`spoold` MAY serve `Diag.Dump` on TCP port `7070`."
S211 = "`spoold` MUST rotate `dumps.log` each day."
BEGIN = "<!-- BEGIN GENERATED: decisions -->"
END = "<!-- END GENERATED: decisions -->"


def flat(text):
    return " ".join(text.split())


def dated(number, date, decision, title=None):
    """make()'s ADR `number` with `date` in its front matter."""
    text = make(number, decision, title=title)
    return re.sub(r"(?m)^date: .*$", "date: " + date, text, count=1)


class R1(D47Base):
    """n224: `log` in the help lists and `describe --json`; the block's first line on
    format 2; a format-2 ledger with no `decisions/`."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_the_block_names_the_adr_folder",)

    def test_r1_log_in_the_help_lists(self):
        code, out, err = self.run_cli("help")
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out + err, r"\bshow, find, log, ")
        code, out, err = self.run_cli("describe", "--json")
        self.assertEqual(code, 0, out + err)
        names = [verb["name"] for verb in json.loads(out)["verbs"]]
        self.assertIn("log", names)

    def test_r1_the_block_names_the_adr_folder(self):
        repo = self.repo()
        self.ok("render")
        text = self.read(os.path.join(repo, "CLAUDE.md"))
        first = text.split(BEGIN + "\n", 1)[1].split("\n", 1)[0]
        # d68 R1's line, which met s4f1 R1 at the chain's merge: the ADR folder is the source
        self.assertEqual(first, "Generated from `decisions/` by `agentik decisions render`; "
                                "change a rule with `agentik decisions propose`, never by "
                                "editing this block or `DECISIONS.md`.")
        self.assertNotIn("edit the ledger", text)

    def test_r1_no_adr_folder(self):
        repo = os.path.join(self.tmp, "bare")
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
        self.write(os.path.join(repo, "DECISIONS.md"), "---\nformat: 2\n---\n# Decisions\n")
        os.chdir(repo)
        before = snapshot(repo)
        for argv in (["show", "1"], ["log"], ["render", "--check"]):
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 2, out + err)
            said = flat(out + err)
            self.assertIn("DECISIONS.md: format 2 reads its ADRs from decisions/, and there is "
                          "no such folder", said)
            self.assertNotIn("is not read by", said)
        self.assertEqual(snapshot(repo), before)


class R2(D47Base):
    """n227: `show N` of a rejected or unlogged ADR; `log` by date; `log N` of a number whose
    file is gone; the paths in refusals."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r2_log_a_date_no_calendar_reads",
             "test_r2_refusal_paths_relative_to_the_ledger_folder",)

    def test_r2_log_a_date_no_calendar_reads(self):
        """review r1 N2: by the calendar date; a line whose date is no calendar date prints
        after the dated lines, in file order."""
        self.repo()
        for number, date in ((24, "2027-1-1"), (25, " 2000-01-01"), (26, "2026-12-10T00:00"),
                             (27, "2026-02-30"), (28, "2099-01-02")):
            text = prose(number, "`spoold` may log `x%d`." % number)  # c2 R1: in prose
            with open(os.path.join(self.decisions, "%04d-decision.md" % number), "wb") as h:
                h.write(text.encode("utf-8"))
            adrlog.append(os.path.join(self.decisions, adrlog.LOG),
                          adrlog.record("accept", adr.parse(text), text, date))
        said = [line.split()[3] for line in self.ok("log").splitlines()]
        self.assertEqual(said[-5:], ["28", "24", "25", "26", "27"])
        dated_lines = [line.split()[0] for line in self.ok("log").splitlines()][:-4]
        self.assertEqual(dated_lines, sorted(dated_lines))
        self.assertEqual([line.split()[3] for line in self.ok("log", "24").splitlines()],
                         ["24"])

    def test_r2_refusal_paths_relative_to_the_ledger_folder(self):
        repo = self.repo()
        with open(os.path.join(self.decisions, "0011-decision.md"), "wb") as handle:
            handle.write(b"\xe9\n")
        code, out, err = self.run_cli("show", "9")
        self.assertEqual(code, 2, out + err)
        self.assertIn("show: decisions/0011-decision.md: not UTF-8", flat(err))
        self.assertNotIn(self.tmp, flat(err))
        self.write(os.path.join(self.decisions, "0011-decision.md"), "no front matter\n")
        code, out, err = self.run_cli("find", "spoold")
        self.assertEqual(code, 2, out + err)
        self.assertIn("find: decisions/0011-decision.md:1: ", flat(err))
        os.remove(os.path.join(self.decisions, "0011-decision.md"))
        sub = os.path.join(repo, "sub")
        os.makedirs(sub)
        os.chdir(sub)
        ledger = os.path.join(repo, "DECISIONS.md")
        for argv, said in ((["show", "99"], "show: no ADR 99 is in decisions, its proposed/ or "
                                            "its archive/"),
                           (["log", "99"], "log: no ADR 99 is in decisions, its proposed/ or "
                                           "its archive/"),
                           (["log", "--area", "Printing"], "log: no ADR in decisions has the "
                                                           "area")):
            code, out, err = self.run_cli(*argv, "--ledger", ledger)
            self.assertEqual(code, 2, out + err)
            self.assertIn(said, flat(err))


class R3(D47Base):
    """n228: `find --log` reads no link out of `decisions/`; `render --into` an ADR file."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_find_log_reads_no_link_out",)

    def test_r3_find_log_reads_no_link_out(self):
        self.repo()
        outside = os.path.join(self.tmp, "outside.md")
        self.write(outside, "a zebra line\n")
        os.symlink(outside, os.path.join(self.decisions, "0030-link.md"))
        os.symlink(outside, os.path.join(self.decisions, "proposed", "0031-link.md"))
        os.symlink(outside, os.path.join(self.decisions, "archive", "notes.md"))
        os.symlink(os.path.join(self.decisions, "0009-decision.md"),
                   os.path.join(self.decisions, "proposed", "0032-inside.md"))
        self.assertEqual(self.ok("find", "--log", "zebra"), "")
        found = self.ok("find", "--log", "admin_uids").splitlines()
        self.assertTrue(any(line.startswith("decisions/proposed/0032-inside.md:")
                            for line in found), found)

class R4(D48Base):
    """n230: the union line matched after spaces and a leading `/`; `--title ---`; the README
    source's preview example as the tool prints it."""

    def test_r4_union_line_matched_loosely(self):
        for name, line in (("two", "decisions/log.jsonl  merge=union"),
                           ("slash", "/decisions/log.jsonl merge=union"),
                           ("tab", "decisions/log.jsonl\tmerge=union")):
            repo = os.path.join(self.tmp, name)
            os.makedirs(repo)
            subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
            os.chdir(repo)
            self.write(os.path.join(repo, ".gitattributes"), "*.md text\n" + line + "\n")
            out = self.ok("init", "--format", "2")
            self.assertEqual(self.read(os.path.join(repo, ".gitattributes")),
                             "*.md text\n" + line + "\n")
            self.assertNotIn(".gitattributes", out)

    def test_r4_title_of_dashes(self):
        self.repo(drafts={})
        self.ok("propose", "--title", "---", "--area", "Transport")
        drafts = os.listdir(os.path.join(self.decisions, "proposed"))
        self.assertEqual(len(drafts), 1, drafts)
        text = self.read(os.path.join(self.decisions, "proposed", drafts[0]))
        self.assertIn("\ntitle: ---\n", text)

    def test_r4_no_title_after_the_double_dash(self):
        """review r1 B3: a word after `--` is never read as `--title`'s value."""
        self.repo(drafts={})
        for argv in (("find", "--", "--title", "---"), ("log", "--", "--title", "---"),
                     ("propose", "--area", "Transport", "--", "--title", "---")):
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertNotIn("--title=", out + err, argv)
        self.assertEqual(os.listdir(os.path.join(self.decisions, "proposed")), [])

    def test_r4_the_rewrite_only_for_a_verb_with_title(self):
        """review r1 N1: a verb that takes no `--title` names the words as given."""
        self.repo(drafts={})
        for verb in ("show", "log", "find"):
            argv = (verb, "--title", "---") if verb != "find" else (verb, "x", "--title", "---")
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("unrecognized arguments: --title ---", flat(err), argv)

class R5(D66Base):
    """n257: the archive's readers and fences, the area in force first, `07.`, the printed
    form of a legacy heading, one quote style."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r5_a_fenced_heading_is_not_read",
             "test_r5_the_printed_form",
             "test_r5_zero_seven_and_a_fenced_seven",)

    def test_r5_a_fenced_heading_is_not_read(self):
        self.fixture("\n```\n### Fenced\n\nA fenced job.\n```\n", name="fenced")
        self.no("show", "--area", "Fenced")
        found = self.ok("find", "fenced").splitlines()
        self.assertTrue(found, found)
        self.assertTrue(all(line.endswith(" legacy 02.1 Old (legacy)") for line in found),
                        found)
        self.fixture("\n```\n### Open\n\nOpen text.\n", name="open")
        self.no("show", "--area", "Open")
        found = self.ok("find", "open").splitlines()
        self.assertFalse([line for line in found if "Open (legacy)" in line], found)

    def test_r5_zero_seven_and_a_fenced_seven(self):
        self.fixture("\n07. a zero seven\n\n```\n7. a fenced seven\n```\n", name="seven")
        err = self.no("show", "7")
        self.assertNotIn("seven", err)
        self.assertIn(OLD_RULE, self.ok("show", "90"))

    def test_r5_the_printed_form(self):
        self.fixture()
        text = "### legacy 02.1 Old\n\nThe daemon once printed at once.\n\n%s\n" % OLD_RULE
        self.assertEqual(self.ok("show", "--area", "legacy 02.1 Old"), text)
        self.assertEqual(self.ok("show", "--area", "02.1 Old"), text)
