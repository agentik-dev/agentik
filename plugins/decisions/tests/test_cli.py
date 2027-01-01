"""The CLI (A1, d18, d23): exactly show, find, new, ask, answer, render, doctor and backlog; each dropped verb
exits 2 as unknown; the ledger found at the git top, or named by --ledger."""

import io
import os
import shutil
import subprocess
import sys
import re
import tempfile
from unittest import mock

import decisions
from tests.hermetic import REPO, SAMPLE, Hermetic

VERBS = ("show", "find", "new", "ask", "answer", "render", "init", "doctor", "backlog", "questions",
         "reply", "expire", "analyze", "audit", "migrate", "log", "rows", "describe",
         "install-cli", "challenge")
DROPPED = ("scope", "rule", "against", "supersede", "stats", "check", "index")


class Verbs(Hermetic):

    def test_package_preserves_legacy_exports(self):
        expected = {}
        for module in (decisions.common, decisions.ledger, decisions.lookup, decisions.ask,
                       decisions.render, decisions.answer, decisions.speak, decisions.selector,
                       decisions.doctor, decisions.backlog, decisions.analyze, decisions.cli):
            expected.update((name, getattr(module, name)) for name in module.__all__)
        self.assertCountEqual(decisions.__all__, expected.keys())
        for name, value in expected.items():
            with self.subTest(name=name):
                self.assertIs(getattr(decisions, name), value)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        return decisions.main(list(argv), out=out, err=err), out.getvalue(), err.getvalue()

    def test_help_lists_the_eight_verbs(self):
        # ux13 R1: the top help is one line a verb
        code, out, _ = self.run_cli("--help")
        self.assertEqual(code, 0)
        listed = [line.split()[0] for line in out.split("verbs:\n", 1)[1].split("\n\n")[0]
                  .splitlines()]
        # e6 R1 (n285): the list is every verb the parser adds, format 1's among them
        from decisions import cli, plug
        self.assertEqual(listed, list(plug._subparsers(cli.build_parser()).choices))
        self.assertLess(set(VERBS), set(listed))
        self.assertEqual(list(decisions.VERBS), list(VERBS))

    def test_each_dropped_verb_exits_2_as_unknown(self):
        for verb in DROPPED:
            with self.subTest(verb=verb):
                code, out, err = self.run_cli(verb)
                self.assertEqual((code, out), (2, ""))
                # ux13 R3: the tool's own line, never argparse's `invalid choice`
                self.assertIn("agentik decisions: no verb '%s'" % verb, err)

    def test_no_verb_exits_2(self):
        code, _, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("name a verb: %s" % ", ".join(VERBS), err)

        for name in ("propose", "accept", "reject", "prefer", "prefs"):
            self.assertIn(name, err)

    def test_dispatch_names_cover_the_parser(self):
        parser = decisions.build_parser()
        self.assertCountEqual(decisions.cli.ALL_VERBS, parser.verbs.choices.keys())

    def test_format_two_typos_suggest_the_verb(self):
        for word, verb in (("propos", "propose"), ("acept", "accept"),
                           ("rejct", "reject"), ("prefre", "prefer")):
            with self.subTest(word=word):
                code, out, err = self.run_cli(word)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("agentik decisions %s --help" % verb, err)

    def test_doc_lines_within_100_characters(self):
        # d18 1a obs: the docstring `--help` prints keeps every line within 100 characters
        long = [line for line in decisions.cli.__doc__.splitlines() if len(line) > 100]
        self.assertEqual(long, [])

    def test_find_help_says_area_or_section(self):
        # d-n3 item 5 (F14): `find` prints the area for an entry in force, else the section.
        code, out, _ = self.run_cli("find", "--help")
        self.assertEqual(code, 0)
        self.assertIn("N Title (area or section)", " ".join(out.split()))
        # ux13 R2: the detail moved from the module's docstring to the verb's help
        self.assertNotIn("N Title (section)", " ".join(out.split()))

    def test_answer_needs_area_amends_or_no_entry(self):
        # d-n3 item 6 (1b F5): the lands group is required, so argparse refuses with exit 2.
        code, out, err = self.run_cli("answer", "9", "--pick", "Pin", "--source", "s",
                                      "--text", "T.", "--ledger", SAMPLE)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("one of the arguments --area --amends --no-entry is required", err)
        usage = " ".join(self.run_cli("answer", "--help")[1].split())
        self.assertIn("(--area A | --amends M | --no-entry)", usage)
        self.assertNotIn("[--area A | --amends M | --no-entry]", usage)

    def test_the_runner_prints_help(self):
        run = subprocess.run([sys.executable, os.path.join(REPO, "src", "decisions.py"), "--help"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("\n  install-cli  ", run.stdout)


class Locate(Hermetic):

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        return decisions.main(list(argv), out=out, err=err), out.getvalue(), err.getvalue()

    def test_the_ledger_at_the_git_top(self):
        subprocess.run(["git", "init", "-q", self.tmp], check=True, timeout=30)
        shutil.copy(SAMPLE, os.path.join(self.tmp, "DECISIONS.md"))
        os.makedirs(os.path.join(self.tmp, "a", "b"))
        os.chdir(os.path.join(self.tmp, "a", "b"))
        code, out, err = self.run_cli("find", "plain")
        self.assertEqual((code, out), (0, "1 Plain words (Every session)\n"), err)

    def test_a_git_top_without_a_ledger_exits_2(self):
        subprocess.run(["git", "init", "-q", self.tmp], check=True, timeout=30)
        os.chdir(self.tmp)
        code, _, err = self.run_cli("show", "1")
        self.assertEqual(code, 2)
        self.assertIn("no ledger at", err)

    def test_outside_a_work_tree_names_the_flag(self):
        os.chdir(self.tmp)
        code, _, err = self.run_cli("show", "1")
        self.assertEqual(code, 2)
        self.assertIn("name one with --ledger", err)

    def test_the_flag_before_or_after_the_verb(self):
        ledger = os.path.join(self.tmp, "any-name.md")
        shutil.copy(SAMPLE, ledger)
        os.chdir(self.tmp)
        self.assertEqual(self.run_cli("--ledger", ledger, "find", "plain")[0], 0)
        self.assertEqual(self.run_cli("find", "plain", "--ledger", "any-name.md")[1],
                         "1 Plain words (Every session)\n")
        self.assertEqual(self.run_cli("render", "--lint", "--ledger", ledger)[0], 0)


class PartWrittenCard(Hermetic):
    """Row 283 fix 1 R4: the refusal card of a write whose rollback failed part-way adds no
    claim that nothing was written, in its fix line neither."""

    run_cli = Locate.run_cli

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.addCleanup(os.chdir, os.getcwd())

    SAID = ("%s: unwritable: [Errno 28] full; the rollback failed part-way: %s holds the new "
            "text, it did not exist before")

    def test_the_card_and_its_fix_line(self):
        from decisions import ask, cli, common
        subprocess.run(["git", "init", "-q", self.tmp], check=True, timeout=30)
        ledger = os.path.join(self.tmp, os.path.basename(SAMPLE))
        shutil.copy(SAMPLE, ledger)
        os.chdir(self.tmp)
        questions = os.path.join(self.tmp, "OPEN-QUESTIONS.md")
        said = self.SAID % (ledger, questions)
        for verb in sorted(cli.VERBS) + ["help"]:
            with self.subTest(verb=verb):
                self.assertEqual(cli._refusal_fix(said, verb), "")
        with mock.patch.object(ask, "commit_texts",
                               side_effect=common.PartWritten(said)):
            code, out, err = self.run_cli(
                "new", "--title", "A part-way write", "--stands", "It failed part-way.",
                "--choice", "Say so?", "--option", "Yes: True words.",
                "--option", "No: False words.", "--recommend", "Yes.", "--ledger", ledger)
        self.assertEqual(code, 2, out + err)
        flat = " ".join(err.split())
        self.assertIn("the rollback failed part-way", flat)
        self.assertNotIn("nothing written", flat.lower())
        self.assertNotIn("not written", flat.lower())

class Terminal(io.StringIO):
    def isatty(self):
        return True


class Names(Hermetic):
    """agentik-r1 4.1 and 4.3: the dist `agentik-decisions`, its old name `decisions` a
    second entry point; under the old name, at a terminal, one renamed line first."""

    def run_as(self, argv0, *argv, err=None):
        out, err = io.StringIO(), Terminal() if err is None else err
        with mock.patch.object(sys, "argv", [argv0] + list(argv)):
            code = decisions.main(out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def test_both_entry_points_name_one_main(self):
        # read as text, since tomllib is 3.11 and the suite runs at the 3.9 floor too (d25)
        with open(os.path.join(REPO, "pyproject.toml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(re.search(r'(?m)^name = "([^"]+)"$', text).group(1), "agentik-decisions")
        table = text.split("[project.scripts]\n", 1)[1].split("\n[", 1)[0]
        self.assertEqual(dict(re.findall(r'(?m)^([a-z-]+) = "([^"]+)"$', table)),
                         {"agentik-decisions": "decisions.cli:main",
                          "decisions": "decisions.cli:main"})

    def test_version_under_either_name(self):
        for argv0 in ("/x/bin/agentik-decisions", "/x/bin/decisions", "decisions"):
            with self.subTest(argv0=argv0):
                code, out, _ = self.run_as(argv0, "--version")
                self.assertEqual((code, out), (0, "agentik-decisions %s\n" % decisions.cli.VERSION))

    def test_the_old_name_at_a_terminal_says_renamed_once(self):
        code, _, err = self.run_as("/x/bin/decisions", "nosuch")
        self.assertEqual(code, 2)
        self.assertEqual(err.splitlines()[0],
                         "decisions: renamed; use 'agentik decisions \u2026' (ends 2026-12-31)")
        self.assertEqual(err.count("renamed"), 1)
        # ux13 R3: an unknown verb is the tool's line, not argparse's usage
        self.assertIn("agentik decisions: no verb 'nosuch'", err)

    def test_no_note_in_a_pipe_or_under_the_new_name(self):
        for argv0, err in (("/x/bin/decisions", io.StringIO()),
                           ("/x/bin/agentik-decisions", Terminal()),
                           ("/x/decisions/__main__.py", Terminal())):
            with self.subTest(argv0=argv0, tty=err.isatty()):
                code, out, said = self.run_as(argv0, "show", "--help", err=err)
                self.assertEqual((code, said), (0, ""))
                self.assertIn("usage: agentik decisions show", out)
