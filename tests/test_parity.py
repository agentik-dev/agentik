"""Tests of scripts/parity: each component's summary format read from a made-up old and new
log under tests/fixtures/parity/, and each parity rule red when broken (fewer passed, more
skipped, a zero-target line, a log with no summary line, a side with no log)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "parity"
FIXTURES = ROOT / "tests" / "fixtures" / "parity"


def run(*args):
    """Run the script; return (exit code, stdout lines, stderr)."""
    p = subprocess.run([sys.executable, str(SCRIPT)] + [str(a) for a in args],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    return p.returncode, p.stdout.splitlines(), p.stderr


def pair(component):
    return ["--old", FIXTURES / ("%s-old.log" % component),
            "--new", FIXTURES / ("%s-new.log" % component)]


class FormatTest(unittest.TestCase):
    """One test per component's summary format: the figures printed from its fixture pair."""

    def check(self, component, lines):
        code, out, err = run(component, *pair(component))
        self.assertEqual(out, lines + ["parity %s: ok" % component], err)
        self.assertEqual(code, 0, err)

    def test_commons(self):
        self.check("commons", [
            "commons unittest old 10/2 new 13/1",
            "commons unittest-voice old 3/0 new 3/0",
            "commons lint old 10/- new 11/-"])

    def test_runner(self):
        self.check("runner", [
            "runner unittest-floor old 5/0 new 6/0",
            "runner unittest-py3.12 old 5/0 new 6/0"])

    def test_session(self):
        self.check("session", [
            "session pytest old 10/0 new 11/0",
            "session pytest-floor old 8/2 new 9/2",
            "session bun old 7/- new 7/-"])

    def test_relay(self):
        self.check("relay", [
            "relay go-packages old 2/- new 3/-",
            "relay unittest-floor old 4/0 new 4/0",
            "relay unittest-py3.12 old 4/0 new 4/0"])

    def test_decisions(self):
        self.check("decisions", [
            "decisions unittest old 9/0 new 9/0",
            "decisions unittest-floor old 8/0 new 8/0"])

    def test_spec(self):
        self.check("spec", [
            "spec test-suite-py3.12.7 old 18/2 new 19/2",
            "spec test-suite-floor old 18/2 new 19/2"])

    def test_agents(self):
        self.check("agents", [
            "agents shell old 7/- new 7/-",
            "agents unittest old 6/1 new 6/1",
            "agents shell-floor old 3/- new 3/-",
            "agents unittest-floor old 4/1 new 4/1"])

    def test_consult(self):
        self.check("consult", [
            "consult unittest-py3.12.7 old 6/0 new 6/0",
            "consult unittest-floor old 6/0 new 6/0",
            "consult gherkin-py3.12.7 old 2/0 new 2/0",
            "consult gherkin-floor old 2/0 new 2/0"])

    def test_observer(self):
        self.check("observer", [
            "observer unittest old 7/0 new 8/0",
            "observer bun old 3/- new 3/-"])

    def test_harness(self):
        self.check("harness", [
            "harness unittest-python3 old 5/0 new 6/0",
            "harness unittest-floor old 5/0 new 6/0"])

    def test_respeak(self):
        self.check("respeak", [
            "respeak unittest old 8/0 new 9/0",
            "respeak shell old 6/- new 7/-",
            "respeak respeak-check old 3/5 new 3/5"])

    def test_site(self):
        self.check("site", [
            "site check old 5/- new 6/-",
            "site test-makefile old 2/- new 2/-",
            "site test-git-env old 1/- new 1/-",
            "site respeak-check old 2/9 new 2/9"])


class RuleTest(unittest.TestCase):
    """Each rule is red when broken, with the exit the rule names."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp))
        self.old = FIXTURES / "runner-old.log"
        self.base = (FIXTURES / "runner-new.log").read_text()

    def new(self, text):
        path = self.tmp / "new.log"
        path.write_text(text)
        return path

    def test_fewer_passed_is_red(self):
        new = self.new(self.base.replace("Ran 6 tests", "Ran 3 tests", 1))
        code, out, _ = run("runner", "--old", self.old, "--new", new)
        self.assertEqual(code, 1)
        self.assertEqual(out[-1], "parity runner: red: passed 9 < 10")

    def test_more_skipped_is_red(self):
        new = self.new(self.base.replace("Ran 6 tests in 0.100s\n\nOK",
                                         "Ran 7 tests in 0.100s\n\nOK (skipped=1)", 1))
        code, out, _ = run("runner", "--old", self.old, "--new", new)
        self.assertEqual(code, 1)
        self.assertEqual(out[-1], "parity runner: red: skipped 1 > 0")

    def test_zero_target_line_is_red(self):
        new = self.new(self.base + "Ran 0 tests in 0.000s\n\nOK\n")
        code, out, _ = run("runner", "--old", self.old, "--new", new)
        self.assertEqual(code, 1)
        n = len(self.base.splitlines()) + 1
        self.assertEqual(out[-1], "parity runner: red: zero-target L%d: Ran 0 tests in 0.000s" % n)

    def test_zero_target_kinds(self):
        for line in ["collected 0 items", "no tests ran in 0.01s", "NO TESTS RAN",
                     "0 scenarios (0 passed)", "HANDOFF.md: skip: no such file",
                     "lint: pyflakes unrun, not installed", "lint: pyflakes absent, compileall only",
                     "a11y: skipped, node_modules absent (run make npm)"]:
            new = self.new(self.base + line + "\n")
            code, out, _ = run("runner", "--old", self.old, "--new", new)
            self.assertEqual(code, 1, line)
            self.assertIn("zero-target", out[-1], line)

    def test_zero_target_in_the_old_log_or_the_root_block_is_not_red(self):
        old = self.tmp / "old.log"
        old.write_text(self.old.read_text() + "lint: pyflakes absent, compileall only\n")
        new = self.new(self.base.replace("Ran 24 tests", "Ran 0 tests", 1))
        code, out, _ = run("runner", "--old", old, "--new", new)
        self.assertEqual((code, out[-1]), (0, "parity runner: ok"))

    def test_no_summary_line_is_exit_2(self):
        new = self.new(self.base.split("\nrunner\n")[0] + "\nrunner\ntest: /usr/bin/python3\n")
        code, out, _ = run("runner", "--old", self.old, "--new", new)
        self.assertEqual(code, 2)
        self.assertTrue(out[-1].startswith("parity runner: unread: "), out)
        self.assertIn("no summary line", out[-1])

    def test_a_section_that_names_another_component_is_exit_2(self):
        new = self.new(self.base.replace("\nrunner\n", "\nspec\n", 1))
        code, out, _ = run("runner", "--old", self.old, "--new", new)
        self.assertEqual(code, 2)
        self.assertIn("unread", out[-1])

    def test_missing_side_is_unmeasured(self):
        for args in (["--old", "-", "--new", FIXTURES / "runner-new.log"],
                     ["--old", self.old, "--new", "-"]):
            code, out, _ = run("runner", *args)
            self.assertEqual(code, 2)
            self.assertTrue(out[-1].startswith("parity runner: unmeasured: "), out)

    def test_unreadable_log_is_exit_2(self):
        code, out, _ = run("runner", "--old", self.old, "--new", self.tmp / "absent.log")
        self.assertEqual(code, 2)
        self.assertTrue(out[-1].startswith("parity runner: unread: "), out)

    def test_usage_is_exit_2(self):
        for args in ([], ["runner"], ["nosuch", "--old", self.old, "--new", self.old],
                     ["runner", "--old", self.old, "--new", self.old, "--table", self.old]):
            self.assertEqual(run(*args)[0], 2, args)


class TableTest(unittest.TestCase):
    """--table reads component, old log and new log per row and counts rows by result."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp))

    def table(self, rows):
        path = self.tmp / "table.tsv"
        path.write_text("".join("\t".join(str(c) for c in r) + "\n" for r in rows))
        return path

    def test_all_ok_is_exit_0(self):
        rows = [("# component", "old", "new")]
        rows += [(c, FIXTURES / ("%s-old.log" % c), FIXTURES / ("%s-new.log" % c))
                 for c in ("commons", "relay")]
        code, out, err = run("--table", self.table(rows))
        self.assertEqual(code, 0, err)
        self.assertIn("parity commons: ok", out)
        self.assertIn("parity relay: ok", out)
        self.assertEqual(out[-1], "parity table: 2 rows: 2 ok, 0 red, 0 unmeasured, 0 unread")

    def test_counts_by_result(self):
        f = FIXTURES
        rows = [("runner", f / "runner-old.log", f / "runner-new.log"),
                ("spec", f / "spec-new.log", f / "spec-old.log"),
                ("site", "-", f / "site-new.log"),
                ("harness", f / "harness-old.log", self.tmp / "absent.log")]
        code, out, _ = run("--table", self.table(rows))
        self.assertEqual(code, 2)
        self.assertIn("parity spec: red: passed 36 < 38", out)
        self.assertIn("site test-makefile old -/- new 2/-", out)
        self.assertEqual(out[-1], "parity table: 4 rows: 1 ok, 1 red, 1 unmeasured, 1 unread")

    def test_red_alone_is_exit_1(self):
        f = FIXTURES
        code, out, _ = run("--table", self.table([("spec", f / "spec-new.log", f / "spec-old.log")]))
        self.assertEqual((code, out[-1]), (1, "parity table: 1 rows: 0 ok, 1 red, 0 unmeasured, 0 unread"))

    def test_a_malformed_row_is_usage(self):
        code, _, err = run("--table", self.table([("runner", "only-one-log")]))
        self.assertEqual(code, 2)
        self.assertIn("row 1", err)


if __name__ == "__main__":
    unittest.main()
