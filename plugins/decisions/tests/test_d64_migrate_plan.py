"""d64 (design/packets/d64-migrate-plan.md): `migrate --plan [N]`, what an import of a
format-1 ledger would do, read-only. Fixture L is the packet's: a temp git repo with one
commit, holding a format-1 DECISIONS.md and an OPEN-QUESTIONS.md beside it. The project is
the made-up print daemon `spoold`. Rows r1 to r6 are the packet's."""

import ast
import io
import os
import shutil
import subprocess
import tempfile

import decisions
from tests.hermetic import Hermetic
from tests.test_d45_format_guard import snapshot

PREAMBLE = ("The spool daemon's ledger.", "It holds the rules every session follows.")
E1 = ("1. **Queue first.** `spoold` writes each job to the queue before it prints. A job "
      "that fails stays in the queue. (2026-01-02; the owner)")
E2 = ("2. **Three limits.** The daemon keeps three limits: (1) at most ten jobs queued; (2) "
      "at most one printer per job; (3) no job older than a day. Each limit is a setting. "
      "(2026-01-03; the owner; amended 2026-02-01, the review; amended 2026-03-01, the owner)")
E3 = ("3. **Two principles.** Two principles hold. First, a job keeps its order. Second, a "
      "failed job is retried once, as RULE7 (2) asks. (2026-01-04; the owner)")
S4 = ("The folder moved on 2026-01-05.", "Commit 3f2a9c1 holds the change.",
      "The daemon MUST keep the folder.", "It reads `/var/spool/spoold/jobs` at start.")
E4 = "4. **Spool folder.** %s (2026-01-06; the owner)" % " ".join(S4)
E5 = ("5. **Retry count.** How many times a job is retried. (proposed 2026-02-02; "
      "OPEN-QUESTIONS.md)")
E6 = "6. **Old queue.** replaced by entry 1, 2026-01-02."
BULLET = "- A daily purge: lapsed with entry 2, 2026-01-03."
LEGACY = ("### 02.1 Old", "The daemon once printed at once.")
LEDGER = "\n".join(["# Decisions for spoold", "", PREAMBLE[0], PREAMBLE[1], "", "## In force",
                    "", "### Every session", "", E1, "", "### Build", "", E2, "", E3, "", E4,
                    "", "## Proposed", "", E5, "", "## Superseded", "", E6, BULLET, "",
                    "<!-- decisions: legacy below -->", "", LEGACY[0], "", LEGACY[1], ""])
QUESTIONS = "\n".join([
    "# Decisions for the owner", "", "## 7. Retry count", "",
    "**Where things stand.** A failed job is retried once.", "", "**Your answer:**", "",
    "## Answered", "", "- 8. Queue size: ten (2026-01-07; the owner)",
    "- Printer count: one (2026-01-08; the owner)", ""])


def git(repo, *argv):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email="] + list(argv),
                   check=True, capture_output=True)


class Base(Hermetic):

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="decisions-d64-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(os.chdir, os.getcwd())

    def build(self, text=LEDGER, questions=QUESTIONS, name="spoold"):
        """Fixture L, or a ledger `text` and a question file `questions` (None: none), in a
        temp git repo with one commit."""
        self.repo = os.path.join(self.tmp, name)
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        self.write("DECISIONS.md", text)
        if questions is not None:
            self.write("OPEN-QUESTIONS.md", questions)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "fixture")
        os.chdir(self.repo)
        return self.repo

    def write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(["--no-input"] + list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def plan(self, *argv, code=0):
        found, out, err = self.run_cli("migrate", "--plan", *argv)
        self.assertEqual(found, code, out + err)
        return out.splitlines()

    def refused(self, *argv):
        before = snapshot(self.repo)
        code, out, err = self.run_cli(*argv)
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(snapshot(self.repo), before)
        return " ".join(err.split())


class ReadOnly(Base):
    """R1: a verb of a format-1 ledger that writes nothing and runs in any checkout."""

    def test_r1_the_plan_writes_nothing(self):
        self.build()
        before = snapshot(self.repo)
        code, out, err = self.run_cli("migrate", "--plan")
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out)
        self.assertEqual(snapshot(self.repo), before)

    def test_r1_a_linked_worktree_and_a_copy_outside_git(self):
        self.build()
        want = self.plan()
        linked = os.path.join(self.tmp, "linked")
        git(self.repo, "worktree", "add", "-q", "-b", "other", linked)
        os.chdir(linked)
        before = snapshot(linked)
        self.assertEqual(self.plan(), want)
        self.assertEqual(snapshot(linked), before)
        copy = os.path.join(self.tmp, "outside", "spoold")
        shutil.copytree(self.repo, copy, ignore=shutil.ignore_patterns(".git"))
        os.chdir(copy)
        before = snapshot(copy)
        found, out, err = self.run_cli("--ledger", "DECISIONS.md", "migrate", "--plan")
        self.assertEqual((found, out.splitlines()), (0, want), err)
        self.assertEqual(snapshot(copy), before)

    def test_r1_a_format_2_ledger_is_refused(self):
        self.build(questions=None)
        os.remove(os.path.join(self.repo, "DECISIONS.md"))
        found, out, err = self.run_cli("init", "--format", "2")
        self.assertEqual(found, 0, out + err)
        said = self.refused("migrate", "--plan")
        self.assertIn("already format 2", said)

    def test_r1_migrate_alone_names_plan(self):
        self.build()
        self.assertIn("--plan", self.refused("migrate"))

    def test_r1_migrate_imports_no_subprocess(self):
        from decisions import migrate
        with open(migrate.__file__, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                    for alias in node.names}
        imported |= {node.module for node in ast.walk(tree)
                     if isinstance(node, ast.ImportFrom) and node.module}
        self.assertNotIn("subprocess", imported)


class Entries(Base):
    """R2: one line per entry in force, in the ledger's order."""

    def test_r2_the_four_entry_lines(self):
        self.build()
        lines = self.plan()[1:5]
        want = (("1 Queue first (Every session): ", E1, 2,
                 ("no clause marker", "not amended", "2 normative")),
                ("2 Three limits (Build): ", E2, 2,
                 ("clauses (1) to (3)", "amended 2 times", "2 normative")),
                ("3 Two principles (Build): ", E3, 3,
                 ("ordinals First to Second", "not amended", "3 normative")),
                ("4 Spool folder (Build): ", E4, 4,
                 ("no clause marker", "not amended", "2 normative", "1 history",
                  "1 evidence")))
        for line, (start, text, count, parts) in zip(lines, want):
            with self.subTest(line=line):
                self.assertTrue(line.startswith(start), line)
                self.assertIn(" %d bytes, %d sentences, " % (len(text.encode("utf-8")), count),
                              line)
                for part in parts:
                    self.assertIn(part, line.split(": ", 1)[1].split(", "))
        self.assertNotIn("clauses", lines[2])

    def test_r2_a_marker_after_an_identifier_is_no_clause(self):
        from decisions import migrate
        self.assertEqual(migrate.markers("keep (1) a; (2) b."), "clauses (1) to (2)")
        self.assertEqual(migrate.markers("keep (1) a; as D4 (2) asks."), "no clause marker")
        self.assertEqual(migrate.markers("As RULE7 (2) and x2 (1) ask."), "no clause marker")
        self.assertEqual(migrate.markers("keep (2) a; (1) b."), "no clause marker")
        self.assertEqual(migrate.markers("keep (1) a; (1) b."), "no clause marker")
        self.assertEqual(migrate.markers("Second, a. First, b."), "no clause marker")


class Classes(Base):
    """R3: each sentence's class, the totals, and the plan of one entry."""

    def test_r3_the_first_line_gives_the_totals(self):
        self.build()
        self.assertEqual(self.plan()[0], "DECISIONS.md: 4 entries in force in 2 areas, 11 "
                         "sentences: 9 normative, 1 history, 1 evidence; 1 sentence with an "
                         "RFC 2119 keyword")

    def test_r3_the_plan_of_entry_4(self):
        self.build()
        lines = self.plan("4")
        self.assertEqual(lines[0], self.plan()[4])
        # s4c r1 N1: the question file's line follows, as the whole plan prints it
        self.assertEqual(lines[1:], ["  history: " + S4[0], "  evidence: " + S4[1],
                                     "  normative: " + S4[2], "  normative: " + S4[3],
                                     "OPEN-QUESTIONS.md has 2 lint problems of its own, which "
                                     "block the import; `agentik decisions render --lint` "
                                     "lists them"])

    def test_r3_an_entry_not_in_force_is_refused(self):
        self.build()
        for number in ("5", "9"):
            with self.subTest(number=number):
                self.assertIn("no entry %s is in force" % number,
                              self.refused("migrate", "--plan", number))

    def test_r3_each_class(self):
        from decisions import migrate
        for sentence, kind in (("Landed in 0a1b2c3d.", "history"),
                               ("TestSpoolQueue covers it.", "evidence"),
                               ("test_spool covers it.", "evidence"),
                               ("It was verified by hand.", "evidence"),
                               ("It was measured once.", "history"),
                               ("The daemon formerly printed.", "history"),
                               ("Retired on 2026-01-01.", "history"),
                               ("It was kept until `2026-01-01`.", "normative"),
                               ("Read `0a1b2c3d` and \"retired\" jobs.", "evidence"),
                               ("It reads design/d44.md.", "normative"),
                               ("Keep 1234567 and deadbeef jobs.", "normative")):
            with self.subTest(sentence=sentence):
                self.assertEqual(migrate.classify(sentence), kind)


class LeftOut(Base):
    """R4: what the import would not make an ADR with a statement."""

    def test_r4_fixture_l(self):
        self.build()
        lines = LEDGER.splitlines()
        marker = lines.index("<!-- decisions: legacy below -->") + 1
        nbytes = sum(len(line.encode("utf-8")) for line in PREAMBLE)
        lbytes = sum(len(line.encode("utf-8")) for line in LEGACY)
        self.assertEqual(self.plan()[6:13], [
            "superseded, each an ADR with no statement: 6",
            "not imported as an ADR:",
            "  proposed, dropped since each question stays in the question file: 5",
            "  superseded with no number, kept in the archive: line %d"
            % (lines.index(BULLET) + 1),
            "  preamble, its title and blank lines aside: 2 lines, %d bytes" % nbytes,
            "  legacy text below the marker at line %d: 2 lines, %d bytes; 1 heading shaped "
            "like N.K: 02.1" % (marker, lbytes),
            "  front matter: none"])

    def test_r4_a_front_matter_names_its_keys(self):
        self.build("---\nbranch: trunk\n---\n" + LEDGER)
        self.assertIn("  front matter: key branch", self.plan())

    def test_r4_empty_parts_are_left_out(self):
        text = "\n".join(["# Decisions for spoold", "", "## In force", "", "### Every session",
                          "", E1, "", "## Superseded", "", E6, ""])
        self.build(text, questions=None)
        said = "\n".join(self.plan())
        for word in ("proposed", "preamble", "legacy", "no number"):
            self.assertNotIn(word, said)
        self.assertIn("superseded, each an ADR with no statement: 6", said)


class Numbers(Base):
    """R5: the next free number, the Answered lines with no number, and the problems."""

    def test_r5_the_next_free_number(self):
        self.build()
        lines = self.plan()
        self.assertEqual(lines[13:], [
            "next free number: 9, 1 past 8, an Answered line of OPEN-QUESTIONS.md",
            "Answered lines with no number in OPEN-QUESTIONS.md: 1",
            "OPEN-QUESTIONS.md has 2 lint problems of its own, which block the import; "
            "`agentik decisions render --lint` lists them"])

    def test_r5_with_no_question_file(self):
        self.build(questions=None)
        self.assertEqual(self.plan()[13:],
                         ["next free number: 7, 1 past 6, a numbered line of DECISIONS.md"])

    def test_r5_a_lint_problem_is_printed_last_and_exits_1(self):
        self.build(LEDGER.replace(E3, "2." + E3[2:]))
        lines = LEDGER.splitlines()
        first, second = lines.index(E2) + 1, lines.index(E3) + 1
        said = self.plan(code=1)
        self.assertEqual(said[-2:], ["these lint problems block the import:",
                                     "DECISIONS.md:%d: entry 2 repeats the number of line %d"
                                     % (second, first)])
        self.assertTrue(said[-4].startswith("Answered lines with no number"), said)


class Named(Base):
    """R6: the help, the exits table and the README source name `migrate --plan`."""

    def test_r6_the_help_names_plan(self):
        from decisions import cli
        self.assertIn("migrate --plan [N]", cli.DETAIL["migrate"])
        self.assertIn("--plan", " ".join(text for _code, text in cli.EXITS["migrate"]))
        for argv in (("--help",), ("migrate", "--help")):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, err)
                self.assertIn("--plan", out + err)

    def test_r6_the_readme_source_has_a_migration_part(self):
        source = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "design", "readme", "source.md")
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        here = text.index("\n### Migration\n")
        self.assertLess(text.index("\n### Milestones\n"), here)
        self.assertLess(here, text.index("\n### Examples\n"))
        part = text[here:].split("\n", 2)[2].split("\n#", 1)[0].strip()
        # d66 r1 N7: packets d65 to d67 each add sentences by their own rulings
        self.assertLessEqual(part.count(". ") + 1, 12)
        # c3 docs: the convert sentence, which held "not built yet", left with the verb
        for name in ("`migrate --plan`", "writes nothing", "`normative`", "`history`",
                     "`evidence`"):
            self.assertIn(name, part)


FORCE = "# Decisions for spoold\n\n## In force\n\n### Build\n\n"
TAIL = " (2026-01-02; the owner)"


class ReviewOne(Base):
    """Review 1's fix round: each test is red at 8aff835."""

    def test_b1_clause_markers_after_a_clause_end(self):
        entries = [
            "1. **Four limits.** The daemon keeps four limits. (1) A job waits in the queue. "
            "It is at most 4 KB. (2) One printer takes a job. (3) The log is DECISIONS.md. "
            "(4) No job is older than a day." + TAIL,
            "2. **Two reads.** A session reads (1) the README; (2) the log." + TAIL,
            "3. **Three limits.** The daemon keeps: (1) at most 10; (2) one printer; (3) a "
            "day." + TAIL,
            "4. **Two limits.** The daemon keeps (1) the queue; (2) the log, as `d44` (3) "
            "asks." + TAIL,
            "5. **Verbs.** Never (1) push, (2) amend, (3) rebase." + TAIL]
        self.build(FORCE + "\n\n".join(entries) + "\n", questions=None)
        want = ("clauses (1) to (4)", "clauses (1) to (2)", "clauses (1) to (3)",
                "clauses (1) to (2)", "clauses (1) to (3)")
        for line, part in zip(self.plan()[1:6], want):
            with self.subTest(line=line):
                self.assertIn(part, line.split(": ", 1)[1].split(", "))

    def test_b1_one_marker_and_a_mention(self):
        from decisions import migrate
        self.assertEqual(migrate.markers("keep (1) a queue."), "no clause marker")
        self.assertEqual(migrate.markers("(1) a; (2) b."), "clauses (1) to (2)")
        self.assertEqual(migrate.markers("keep (1) a, as ADR (2) and 9 (3) ask."),
                         "no clause marker")
        self.assertEqual(migrate.markers(migrate.paragraph(
            decisions.ledger.load(os.path.join(self.build(), "DECISIONS.md"), self.tmp)
            .entries[2])[0]),
            "ordinals First to Second")

    def test_b2_a_byte_order_mark_hides_no_title(self):
        self.build(questions=None)
        want = self.plan()
        self.build("﻿" + LEDGER, questions=None, name="marked")
        nbytes = sum(len(line.encode("utf-8")) for line in PREAMBLE)
        said = self.plan()
        self.assertIn("  preamble, its title and blank lines aside: 2 lines, %d bytes" % nbytes,
                      said)
        self.assertEqual(said, want)

    def test_n5_a_numbered_line_of_the_legacy_text_counts(self):
        self.build(LEDGER + "90. **Old rule.** It stays. (2025-01-01; the owner)\n")
        self.assertEqual(self.plan()[13],
                         "next free number: 91, 1 past 90, a numbered line of the legacy text "
                         "of DECISIONS.md")

    def test_n6_legacy_headings_shaped_like_n_k(self):
        below = ["### 2.1", "### 02.1.3 Old", "## 12.3 Title", "### v2.1", "### 2.1. Dotted",
                 "### 3.4: Colon", "#### 5.6 Deep", "```", "### 7.8 Fenced", "```",
                 "naive text"]
        marker = "<!-- decisions: legacy below -->"
        self.build(FORCE + E1 + "\n\n" + marker + "\n" + "\n".join(below) + "\n",
                   questions=None)
        said = [line for line in self.plan() if line.startswith("  legacy text")]
        self.assertEqual(len(said), 1, said)
        self.assertTrue(said[0].endswith("; 5 headings shaped like N.K: 2.1, 12.3, 2.1, and "
                                         "more"), said)
        from decisions import migrate
        self.assertEqual([migrate.shaped(["### 3.4: Colon", "### 2.1. Dotted", "### 02.1.3",
                                          "~~~", "### 7.8", "~~~"])],
                         [["3.4", "2.1"]])

    def test_n8_the_refusal_names_a_command_that_runs(self):
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        with open(os.path.join(bare, "DECISIONS.md"), "w", encoding="utf-8") as handle:
            handle.write(FORCE + E1 + "\n")
        os.chdir(bare)
        code, out, err = self.run_cli("migrate", "--plan")
        self.assertEqual((code, out), (2, ""), err)
        fix = [line.split("agentik decisions ", 1)[1] for line in err.splitlines()
               if line.split()[:1] == ["fix"]]
        self.assertEqual(fix, ["--ledger DECISIONS.md migrate --plan"], err)
        code, out, err = self.run_cli(*fix[0].split())
        self.assertEqual(code, 0, err)

    def test_n9_no_area_and_the_areas_that_hold_an_entry(self):
        text = "\n".join(["# Decisions for spoold", "", "## In force", "", E1, "",
                          "### Build", "", E2, "", "### Print", "", "## Proposed", "", E5, ""])
        self.build(text, questions=None)
        # entry 1 outside a `###` subsection is a lint problem, so the plan exits 1
        lines = self.plan(code=1)
        self.assertTrue(lines[0].startswith("DECISIONS.md: 2 entries in force in 1 area, "),
                        lines)
        self.assertTrue(lines[1].startswith("1 Queue first (no area): "), lines)
        self.assertTrue(lines[2].startswith("2 Three limits (Build): "), lines)
