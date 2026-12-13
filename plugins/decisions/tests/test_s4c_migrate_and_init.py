"""s4c (design/packets/s4c-migrate-and-init.md): the S4 rows of `migrate` and `init`. The
fixtures are d64's and d65's fixture L, a temp git repo holding the made-up spool daemon
`spoold`'s format-1 ledger. Classes r1 to r6 are the packet's rulings."""

import os
from unittest import mock

from tests.test_d64_migrate_plan import E1, LEDGER, QUESTIONS as BROKEN
from tests.test_d65_migrate_import import QUESTIONS, Base

# R1: a second entry 1, and an entry 5 whose paragraph ends in a parenthetical with no date
TWICE = "1. **Queue twice.** Again. (2026-01-09; the owner)"
SMALL = "5. **Small.** The queue stays small (it is small)"
PROBLEMS = LEDGER.replace("### Build\n", "### Build\n\n%s\n\n%s\n" % (TWICE, SMALL))


class R1(Base):
    """R1 (n247): `--plan N` and the plan's problems."""

    def test_r1_plan_n_exits_1_and_counts_the_problems(self):
        self.build(PROBLEMS)
        lines = self.plan("4", code=1)
        self.assertTrue(lines[0].startswith("4 Spool folder (Build): "), lines)
        self.assertEqual(lines[-1], "DECISIONS.md: 3 problems block the import; `agentik "
                         "decisions migrate --plan` lists them")
        self.assertEqual(len(lines), 6, lines)

    def test_r1_one_problem_is_said_once(self):
        self.build(LEDGER.replace("### Build\n", "### Build\n\n%s\n" % TWICE))
        lines = self.plan("4", code=1)
        self.assertEqual(lines[-1], "DECISIONS.md: 1 problem blocks the import; `agentik "
                         "decisions migrate --plan` lists it")

    def test_r1_a_clean_ledger_plan_n_exits_0(self):
        self.build()
        self.assertEqual(len(self.plan("4")), 5)

    def test_r1_a_number_named_twice_prints_its_entry_once(self):
        self.build(PROBLEMS)
        lines = self.plan("1", code=1)
        self.assertEqual([line for line in lines if line.startswith("1 ")],
                         [line for line in lines if line.startswith("1 Queue first ")])
        self.assertEqual(len(set(lines)), len(lines), lines)

    def test_r1_an_entry_with_no_tail_keeps_its_parenthetical(self):
        self.build(PROBLEMS)
        lines = self.plan("5", code=1)
        self.assertEqual(lines[1], "  normative: The queue stays small (it is small)")
        self.assertIn(" %d bytes, " % len(SMALL.encode("utf-8")), lines[0])

    def test_r1_a_tail_with_a_date_stays_the_tail(self):
        self.build()
        lines = self.plan("2")
        self.assertIn("amended 2 times", lines[0])
        self.assertNotIn("2026", "".join(lines[1:]))

    def test_r1_question_file_problems_give_one_line(self):
        self.build(questions=BROKEN)
        lines = self.plan()
        said = [line for line in lines if "OPEN-QUESTIONS.md" in line and "problem" in line]
        self.assertEqual(said, ["OPEN-QUESTIONS.md has 2 lint problems of its own, which "
                                "block the import; `agentik decisions render --lint` lists "
                                "them"])
        self.assertEqual(len(set(lines)), len(lines), lines)

    def test_r1_n1_plan_n_gives_the_question_file_s_line(self):
        self.build(questions=BROKEN)
        said = ("OPEN-QUESTIONS.md has 2 lint problems of its own, which block the import; "
                "`agentik decisions render --lint` lists them")
        lines = self.plan("4")
        self.assertTrue(lines[0].startswith("4 Spool folder (Build): "), lines)
        self.assertEqual(lines[-1], said)
        self.assertEqual(lines.count(said), 1)
        self.build(PROBLEMS, questions=BROKEN, name="both")
        lines = self.plan("4", code=1)
        self.assertEqual(lines[-2:], [said, "DECISIONS.md: 3 problems block the import; "
                                      "`agentik decisions migrate --plan` lists them"])

    def test_r1_a_whole_question_file_gives_no_line(self):
        self.build(questions=QUESTIONS)
        self.assertFalse([line for line in self.plan() if "lint problem" in line])

    def test_r1_the_whole_plan_still_lists_each_problem(self):
        self.build(PROBLEMS)
        lines = self.plan(code=1)
        self.assertEqual(lines[-4], "these lint problems block the import:")
        self.assertTrue(os.path.isfile(self.path("DECISIONS.md")))


# R2: a quotation that holds two sentence ends, in entry 1's place
NOTE = "`spoold` keeps the note \"it landed. Then it was retired.\" as it is."
QUOTED = "1. **Queue first.** %s (2026-01-02; the owner)" % NOTE


class R2(Base):
    """R2 (n248): the classes, a sentence's code spans and quoted text set aside."""

    def test_r2_a_sentence_cut_inside_a_span_is_joined(self):
        from decisions import ledger, migrate
        text = "Read `spoold --once. Then exit` at start. It stays."
        self.assertEqual(ledger.sentences(text), ["Read `spoold --once.", "Then exit` at start.",
                                                  "It stays."])
        self.assertEqual(migrate.sentences(text), ["Read `spoold --once. Then exit` at start.",
                                                   "It stays."])
        self.assertEqual(migrate.sentences('It says "it landed. Then it was retired." now.'),
                         ['It says "it landed. Then it was retired." now.'])
        self.assertEqual(migrate.sentences("Use a flag, e.g. --once, to run once. It stays."),
                         ["Use a flag, e.g. --once, to run once.", "It stays."])
        self.assertEqual(migrate.sentences("An open ` span. Then more."),
                         ["An open ` span.", "Then more."])

    def test_r2_the_plan_judges_a_joined_sentence(self):
        self.build(LEDGER.replace(E1, QUOTED))
        lines = self.plan("1")
        self.assertIn(", 1 sentence, ", lines[0])
        self.assertEqual(lines[1:], ["  normative: " + NOTE])

    def test_r2_a_compound_or_quoted_word_is_no_history(self):
        from decisions import migrate
        for sentence, kind in (("The landed-on date stays.", "normative"),
                               ("A well-measured limit holds.", "normative"),
                               ("The word 'landed' is a word.", "normative"),
                               ("It landed in March.", "history"),
                               ("It was measured once.", "history")):
            with self.subTest(sentence=sentence):
                self.assertEqual(migrate.classify(sentence), kind)

    def test_r2_a_hex_word_is_a_commit_in_a_span_or_after_commit(self):
        from decisions import migrate
        for sentence, kind in (("Keep cafe123 jobs.", "normative"),
                               ("Keep added12 jobs.", "normative"),
                               ("Commit cafe123 holds it.", "evidence"),
                               ("It is in commit added12.", "evidence"),
                               ("Read `3f2a9c1` first.", "evidence"),
                               ("Read `git show 3f2a9c1` first.", "evidence"),
                               ("Read `1234567` first.", "normative"),
                               ("Read `deadbeef` first.", "normative"),
                               ("Read `3f2a9c` first.", "normative"),
                               ("Commit 3f2a9c1 holds the change.", "evidence")):
            with self.subTest(sentence=sentence):
                self.assertEqual(migrate.classify(sentence), kind)

    def test_r2_testflight_and_test_paths(self):
        from decisions import migrate
        for sentence, kind in (("Ship it through TestFlight.", "normative"),
                               ("TestSpoolQueue covers it.", "evidence"),
                               ("test_spool covers it.", "evidence"),
                               ("See test_plan.md for it.", "normative"),
                               ("See test_cli.py for it.", "evidence"),
                               ("See tests/test_cli.py for it.", "evidence"),
                               ("See docs/test_plan.md for it.", "evidence")):
            with self.subTest(sentence=sentence):
                self.assertEqual(migrate.classify(sentence), kind)

    def test_r2_the_two_cases_moved(self):
        from decisions import migrate
        self.assertEqual(migrate.classify("Landed in 0a1b2c3d."), "history")
        self.assertEqual(migrate.classify("Read `0a1b2c3d` and \"retired\" jobs."), "evidence")


class R3(Base):
    """R3 (n249): where the question file is sought, the exits table and the parser."""

    def test_r3_no_records_key_says_the_question_file_was_not_sought(self):
        from decisions import common
        self.build()
        unset = {"state": "unset", "repo": self.repo, "records": None, "holder": None,
                 "prefix": None}
        with mock.patch.object(common, "records_answer", lambda folder: unset):
            lines = self.plan()
        self.assertEqual(lines[-1], "no question file was sought: this repo keeps its records "
                         "out of its tree and the key agentik.records is not set; `git config "
                         "agentik.records <folder>` sets it")
        self.assertEqual(lines[-2], "next free number: 7, 1 past 6, a numbered line of "
                         "DECISIONS.md")

    def test_r3_the_question_file_is_sought_beside_the_real_path(self):
        self.build(questions=None)
        os.mkdir(self.path("real"))
        os.rename(self.path("DECISIONS.md"), self.path("real", "DECISIONS.md"))
        self.write(os.path.join("real", "OPEN-QUESTIONS.md"), QUESTIONS)
        os.symlink(os.path.join("real", "DECISIONS.md"), self.path("DECISIONS.md"))
        lines = self.plan()
        self.assertIn("next free number: 9, 1 past 8, an Answered line of "
                      "real/OPEN-QUESTIONS.md", lines)

    def test_r3_the_exits_table_names_the_three_cases(self):
        from decisions import cli
        said = " ".join(dict(cli.EXITS["migrate"])["2"].split())
        for case in ("no ledger", "an unreadable question file",
                     "a records key that does not resolve"):
            with self.subTest(case=case):
                self.assertIn(case, said)

    def test_r3_an_unreadable_question_file_exits_2(self):
        self.build()
        os.chmod(self.path("OPEN-QUESTIONS.md"), 0)
        self.addCleanup(os.chmod, self.path("OPEN-QUESTIONS.md"), 0o644)
        code, out, err = self.run_cli("migrate", "--plan")
        self.assertEqual((code, out), (2, ""), err)

    def test_r3_no_flag_is_abbreviated(self):
        for i, argv in enumerate((("--pl",), ("--imp",), ("--import", "--prev"),
                                  ("--plan", "--int", "x"))):
            with self.subTest(argv=argv):
                self.build(name="spoold%d" % i)
                code, out, err = self.run_cli("migrate", *argv)
                self.assertEqual((code, out), (2, ""), err)
                self.assertFalse(os.path.exists(self.path("decisions")))


SCAN = "%s: a repo's secret or hygiene scan may flag these written files: %s"


class R4(Base):
    """R4 (n251, n256): the line on the files a repo's scan may flag."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r4_the_import_names_its_files_last",)

    def test_r4_the_import_names_its_files_last(self):
        self.build()
        lines = self.imported().splitlines()
        self.assertEqual(lines[-1], SCAN % ("migrate", "decisions/*.md, decisions/archive/*, "
                                            "decisions/log.jsonl, .gitattributes"))
        self.assertTrue(lines[-2].startswith("migrate: commits nothing; "), lines)
        self.assertNotIn("agentik", lines[-1])

    def test_r4_a_preview_names_no_files(self):
        self.build()
        code, out, err = self.run_cli("migrate", "--import", "--preview")
        self.assertEqual(code, 0, err)
        self.assertNotIn("scan", out)

    def test_r4_init_names_the_files_it_wrote(self):
        self.build(questions=None)
        os.remove(self.path("DECISIONS.md"))
        for argv, files in ((("init",), "DECISIONS.md, CLAUDE.md"),
                            (("init", "--agents-md"), "AGENTS.md"),
                            (("init", "--format", "2"), None)):
            with self.subTest(argv=argv):
                if files is None:
                    for name in ("DECISIONS.md", "CLAUDE.md", "AGENTS.md"):
                        os.remove(self.path(name))
                    files = ("DECISIONS.md, decisions/log.jsonl, CLAUDE.md, .gitattributes")
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, out + err)
                self.assertEqual(out.splitlines()[-1], SCAN % ("init", files))

    def test_r4_init_beside_a_ledger_names_claude_md(self):
        self.build(questions=None)
        code, out, err = self.run_cli("init")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.splitlines()[-1], SCAN % ("init", "CLAUDE.md"))


class R4B3(Base):
    """R4, r1 B3: the line's paths are relative to the ledger's folder, the same from any
    working directory."""

    def test_r4_b3_an_import_from_a_subfolder(self):
        self.build()
        os.mkdir(self.path("sub"))
        os.chdir(self.path("sub"))
        code, out, err = self.run_cli("--ledger", "../DECISIONS.md", "migrate", "--import")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.splitlines()[-1], SCAN % (
            "migrate", "decisions/*.md, decisions/archive/*, decisions/log.jsonl, "
            ".gitattributes"))

    def test_r4_b3_an_init_from_a_subfolder(self):
        self.build(questions=None)
        os.remove(self.path("DECISIONS.md"))
        os.mkdir(self.path("sub"))
        os.chdir(self.path("sub"))
        for argv, files in ((("init",), "DECISIONS.md, CLAUDE.md"),
                            (("init", "--agents-md"), "AGENTS.md"),
                            (("init", "--format", "2"), "DECISIONS.md, decisions/log.jsonl, "
                                                        "CLAUDE.md, .gitattributes")):
            with self.subTest(argv=argv):
                if argv[1:] == ("--format", "2"):
                    for name in ("DECISIONS.md", "CLAUDE.md", "AGENTS.md"):
                        os.remove(self.path(name))
                code, out, err = self.run_cli("--ledger", "../DECISIONS.md", *argv)
                self.assertEqual(code, 0, out + err)
                self.assertEqual(out.splitlines()[-1], SCAN % ("init", files))


class R6Question(Base):
    """r1 N5: a question file's number too long to hold is a plan problem naming its line,
    by R6's bound, never a `ValueError`."""

    def check(self, old, what):
        from decisions import migrate
        text = QUESTIONS.replace(old, old[:-2] + "7" * 5000 + ".", 1)
        self.build(questions=text)
        line = next(n for n, row in enumerate(text.splitlines(), 1) if "7" * 5000 in row)
        said = ("OPEN-QUESTIONS.md:%d: %s number has 5000 digits, more than the %d a number "
                "of the ledger can hold" % (line, what, migrate.MAX_DIGITS))
        self.assertEqual(self.plan(code=1)[-2:], ["these problems block the import:", said])
        self.assertEqual(self.plan("4", code=1)[-1], "DECISIONS.md: 1 problem blocks the "
                         "import; `agentik decisions migrate --plan` lists it")
        for argv in (("--preview",), ()):
            with self.subTest(argv=argv):
                self.assertIn("migrate: %s; `agentik decisions migrate --plan` lists every "
                              "problem; nothing written" % said,
                              self.refused("migrate", "--import", *argv))

    def test_r6_n5_a_long_question_heading(self):
        self.check("## 7.", "a question heading's")

    def test_r6_n5_a_long_answered_number(self):
        self.check("- 8.", "an Answered line's")


class R6Detail(Base):
    """r1 N3: `migrate`'s help counts every problem `--plan N` counts and names every
    refusal of `--import`."""

    def test_r6_n3_the_help_names_the_long_legacy_number(self):
        from decisions import cli
        text = " ".join(cli.DETAIL["migrate"].split())
        self.assertIn("then the question file's line on its own lint problems and the count "
                      "of the problems that block the import: the ledger's lint problems and "
                      "the numbers too long to hold in its legacy text or question file, "
                      "if any;", text)
        self.assertIn("a lint problem of the ledger or its question file, a number too long "
                      "to hold in the legacy text or the question file, a decisions/ folder "
                      "that holds a file or cannot be listed", text)


class R5Readme(Base):
    """r1 N2: the README's source names a `decisions/` folder that holds a file."""

    def test_r5_n2_the_readme_source_names_a_folder_that_holds_a_file(self):
        place = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "design", "readme", "source.md")
        with open(place, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("a `decisions/` folder that holds a file", text)
        self.assertNotIn("a `decisions/` folder already present", text)


def holds_files(folder):
    return sorted(os.path.relpath(os.path.join(top, name), folder)
                  for top, _dirs, names in os.walk(folder) for name in names)


class R5(Base):
    """R5 (n252), r1 B1: an interrupt inside a real `commit_texts` removes nothing; the next
    run passes over its temp files and empty folders, and refuses on a written file."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r5_b1_an_import_interrupted_after_its_first_temp_file_runs_again",)

    def interrupt(self, *argv, at="file_mode", after=1):
        """`argv` run with `common.commit_texts` interrupted: at its `after`th call of
        `file_mode`, which follows a temp file's write, or after its `after`th `os.replace`."""
        from decisions import common
        calls = []
        if at == "file_mode":
            def hook(real):
                calls.append(real)
                if len(calls) == after:
                    raise KeyboardInterrupt
                return 0o644
            patch = mock.patch.object(common, "file_mode", hook)
        else:
            replace = os.replace

            def hook(a, b):
                calls.append(b)
                replace(a, b)
                if len(calls) == after:
                    raise KeyboardInterrupt
            patch = mock.patch.object(common.os, "replace", hook)
        with patch:
            with self.assertRaises(KeyboardInterrupt):
                self.run_cli(*argv)
        self.assertEqual(len(calls), after)

    def test_r5_b1_an_import_interrupted_after_its_first_temp_file_runs_again(self):
        self.build()
        before = self.read("DECISIONS.md")
        self.interrupt("migrate", "--import")
        left = holds_files(self.path("decisions"))
        self.assertEqual(len(left), 1, left)
        self.assertTrue(os.path.basename(left[0]).startswith(".decisions-"), left)
        self.assertEqual(self.read("DECISIONS.md"), before)
        self.imported()
        self.assertTrue(os.path.isfile(self.path("decisions", "log.jsonl")))
        self.assertIn(left[0], holds_files(self.path("decisions")))

    def test_r5_b1_an_import_interrupted_after_its_first_replace_refuses_naming_it(self):
        self.build()
        self.interrupt("migrate", "--import", at="replace")
        left = holds_files(self.path("decisions"))
        written = [name for name in left if not os.path.basename(name).startswith(".decisions-")]
        self.assertEqual(written, ["0001-queue-first.md"], left)
        self.assertGreater(len(left), 1, left)
        said = self.refused("migrate", "--import")
        self.assertIn("migrate: decisions/ exists beside the ledger already and holds "
                      "decisions/0001-queue-first.md; nothing written", said)
        self.assertEqual(holds_files(self.path("decisions")), left)

    def test_r5_b1_an_init_interrupted_after_its_second_temp_file_runs_again(self):
        self.build(questions=None)
        os.remove(self.path("DECISIONS.md"))
        self.interrupt("init", "--format", "2", after=2)
        self.assertTrue([n for n in os.listdir(self.repo) if n.startswith(".decisions-")])
        self.assertFalse(os.path.exists(self.path("DECISIONS.md")))
        code, out, err = self.run_cli("init", "--format", "2")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.isfile(self.path("decisions", "log.jsonl")))

    def test_r5_b1_the_temp_prefix_is_read_from_common(self):
        from decisions import common, migrate
        self.assertEqual(migrate.temp_prefix(), ".decisions-")
        self.assertEqual(migrate.temp_prefix(), common.TEMP_PREFIX)

    def test_r5_a_folder_that_holds_a_file_still_refuses(self):
        self.build()
        os.makedirs(self.path("decisions", "archive"))
        for n in range(7):
            self.write(os.path.join("decisions", "archive", "x%d.md" % n), "x\n")
        said = self.refused("migrate", "--import")
        self.assertIn("migrate: decisions/ exists beside the ledger already and holds "
                      "decisions/archive/x0.md, decisions/archive/x1.md, decisions/archive/x2.md, "
                      "decisions/archive/x3.md, decisions/archive/x4.md and 2 more; nothing "
                      "written", said)
        self.build(questions=None, name="fresh")
        os.remove(self.path("DECISIONS.md"))
        os.makedirs(self.path("decisions"))
        self.write(os.path.join("decisions", "log.jsonl"), "")
        self.assertIn("init: decisions is already there and holds decisions/log.jsonl; nothing "
                      "written", self.refused("init", "--format", "2"))

    def unlistable(self, *parts):
        """The folder `parts` below the repo, mode 0o300: it can be written and entered, not
        listed."""
        os.chmod(self.path(*parts), 0o300)
        self.addCleanup(os.chmod, self.path(*parts), 0o755)

    def test_r5_b2_an_unlistable_folder_refuses_naming_it(self):
        self.build()
        os.mkdir(self.path("decisions"))
        self.write(os.path.join("decisions", "0009-real.md"), "a real ADR\n")
        self.unlistable("decisions")
        self.assertIn("migrate: decisions/ cannot be listed: Permission denied; nothing "
                      "written", self.refused("migrate", "--import"))
        self.build(questions=None, name="fresh")
        os.remove(self.path("DECISIONS.md"))
        os.mkdir(self.path("decisions"))
        self.write(os.path.join("decisions", "log.jsonl"), '{"real": 1}\n')
        self.unlistable("decisions")
        self.assertIn("init: decisions cannot be listed: Permission denied; nothing written",
                      self.refused("init", "--format", "2"))
        os.chmod(self.path("decisions"), 0o755)
        self.assertEqual(self.read("decisions/log.jsonl"), b'{"real": 1}\n')

    def test_r5_b2_an_unlistable_subfolder_refuses_naming_it(self):
        self.build()
        os.makedirs(self.path("decisions", "archive"))
        self.write(os.path.join("decisions", "archive", "x.md"), "x\n")
        self.unlistable("decisions", "archive")
        self.assertIn("migrate: decisions/archive/ cannot be listed: Permission denied; "
                      "nothing written", self.refused("migrate", "--import"))
        self.build(questions=None, name="fresh")
        os.remove(self.path("DECISIONS.md"))
        os.makedirs(self.path("decisions", "proposed"))
        self.write(os.path.join("decisions", "proposed", "0001-x.md"), "x\n")
        self.unlistable("decisions", "proposed")
        self.assertIn("init: decisions/proposed cannot be listed: Permission denied; nothing "
                      "written", self.refused("init", "--format", "2"))

    def test_r5_a_refused_write_removes_the_folders_it_made(self):
        from decisions import migrate
        from decisions.common import Refusal
        self.build()

        def refused(texts, *args, **kwargs):
            raise Refusal("x: unwritable")
        with mock.patch.object(migrate, "commit_texts", refused):
            self.assertEqual(self.run_cli("migrate", "--import")[0], 2)
        self.assertFalse(os.path.exists(self.path("decisions")))


# R6: a legacy line numbered with 5,000 digits, the last line of fixture L
HUGE = "1" * 5000
LONG = LEDGER + "%s. An old rule.\n" % HUGE
LONG_LINE = len(LEDGER.splitlines()) + 1
LONG_SAID = ("DECISIONS.md:%d: a legacy line's number has 5000 digits, more than the 4299 a "
             "number of the ledger can hold" % LONG_LINE)


class R6(Base):
    """R6 (n258, its first half): a legacy number too long to hold is a plan problem."""

    def test_r6_the_plan_names_the_line(self):
        self.build(LONG)
        lines = self.plan(code=1)
        self.assertEqual(lines[-2:], ["these problems block the import:", LONG_SAID])
        self.assertIn("next free number: 9, 1 past 8, an Answered line of OPEN-QUESTIONS.md",
                      lines)

    def test_r6_plan_n_counts_it(self):
        self.build(LONG)
        self.assertEqual(self.plan("4", code=1)[-1], "DECISIONS.md: 1 problem blocks the "
                         "import; `agentik decisions migrate --plan` lists it")

    def test_r6_the_import_refuses_on_it(self):
        self.build(LONG)
        for argv in (("--preview",), ()):
            with self.subTest(argv=argv):
                said = self.refused("migrate", "--import", *argv)
                self.assertIn("migrate: %s; `agentik decisions migrate --plan` lists every "
                              "problem; nothing written" % LONG_SAID, said)

    def test_r6_a_number_that_fits_counts(self):
        self.build(LEDGER + "%s. An old rule.\n" % ("9" * 20))
        self.assertIn("next free number: %d, 1 past %s, a numbered line of the legacy text of "
                      "DECISIONS.md" % (10 ** 20, "9" * 20), self.plan())
