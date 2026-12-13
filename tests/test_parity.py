"""Tests of scripts/parity: each component's summary format read from a made-up old and new
log under tests/fixtures/parity/, and each parity rule red when broken (fewer passed, more
skipped, a zero-target line, a log with no summary line, a side with no log)."""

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
            "site respeak-check old 2/9 new 2/9",
            "site test-makefile old -/- new 2/-",
            "site test-git-env old -/- new 1/-"])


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


def tail(component):
    """The fixture's lines after the line that names the component, its gate line left out."""
    lines = (FIXTURES / ("%s-new.log" % component)).read_text().splitlines()
    return lines[lines.index(component) + 1:-1]


class ReviewOneTest(unittest.TestCase):
    """The blocks of review 1, each with its reproduction (R6 to R10), and its note N3."""

    GATE = "gate demo-2: exit 0 in 9 s"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp))

    def write(self, lines, name="new.log"):
        path = self.tmp / name
        path.write_text("\n".join(lines) + "\n")
        return path

    def fixture(self, name, old_text, new_text, count=1):
        """The fixture `<name>-new.log` with one replacement, written to the temp dir."""
        text = (FIXTURES / ("%s-new.log" % name)).read_text()
        self.assertIn(old_text, text)
        return self.write(text.replace(old_text, new_text, count).splitlines(), name + ".log")

    def two(self, second_runs=True):
        """A log whose check-affected names commons and agents and runs both (R6)."""
        root = (FIXTURES / "commons-new.log").read_text().splitlines()[:11]
        lines = root + ["commons", "agents"] + tail("commons")
        if second_runs:
            lines += tail("agents")
        return self.write(lines + [self.GATE], "two.log")

    # F1, R6: each component's section is its own lines alone.

    def test_f1_each_component_of_two_reads_its_own_lines(self):
        log = self.two()
        for component, lines in (
                ("commons", ["commons unittest old 10/2 new 13/1",
                             "commons unittest-voice old 3/0 new 3/0",
                             "commons lint old 10/- new 11/-"]),
                ("agents", ["agents shell old 7/- new 7/-",
                            "agents unittest old 6/1 new 6/1",
                            "agents shell-floor old 3/- new 3/-",
                            "agents unittest-floor old 4/1 new 4/1"])):
            code, out, err = run(component, "--old", FIXTURES / ("%s-old.log" % component),
                                 "--new", log)
            self.assertEqual(out, lines + ["parity %s: ok" % component], err)
            self.assertEqual(code, 0)

    def test_f1_a_named_component_whose_check_did_not_start_is_exit_2(self):
        log = self.two(second_runs=False)
        code, out, _ = run("agents", "--old", FIXTURES / "agents-old.log", "--new", log)
        self.assertEqual(code, 2)
        self.assertTrue(out[-1].startswith("parity agents: unread: "), out)
        self.assertIn("no section of agents", out[-1])
        self.assertFalse([l for l in out if l.startswith("agents unittest ") and "new -/-" not in l])

    def test_f1_a_section_whose_next_start_is_not_seen_is_exit_2(self):
        lines = self.two().read_text().splitlines()
        lines.remove("scripts/bounded --lock .check.lock --wall 840 -- make check-unlocked")
        log = self.write(lines, "two-unmarked.log")
        code, out, _ = run("commons", "--old", FIXTURES / "commons-old.log", "--new", log)
        self.assertEqual(code, 2, out)
        self.assertIn("agents is named after it", out[-1])

    def test_f1_a_check_that_failed_ends_its_section(self):
        lines = self.two(second_runs=False).read_text().splitlines()
        lines[-1:-1] = ["check-affected: commons's check exited 2"]
        log = self.write(lines, "two-failed.log")
        code, out, _ = run("commons", "--old", FIXTURES / "commons-old.log", "--new", log)
        self.assertEqual((code, out[-1]), (0, "parity commons: ok"))

    # F2, R7: a log that does not end, or lacks an expected block, is unread.

    def test_f2_a_log_cut_before_its_last_block_is_exit_2(self):
        lines = (FIXTURES / "respeak-new.log").read_text().splitlines()
        cut = self.write([l for l in lines if not l.startswith("respeak-check: ")][:-1])
        code, out, _ = run("respeak", "--old", FIXTURES / "respeak-old.log", "--new", cut)
        self.assertEqual(code, 2)
        self.assertTrue(out[-1].startswith("parity respeak: unread: "), out)
        self.assertIn("respeak-check", out[-1])

    def test_f2_growth_in_one_runner_never_covers_one_that_did_not_run(self):
        text = (FIXTURES / "respeak-new.log").read_text().replace("Ran 9 tests", "Ran 90 tests")
        new = self.write([l for l in text.splitlines() if not l.startswith("respeak-check: ")])
        code, out, _ = run("respeak", "--old", FIXTURES / "respeak-old.log", "--new", new)
        self.assertEqual(code, 2)
        self.assertIn("no respeak-check block", out[-1])

    def test_f2_a_lost_python_block_is_exit_2(self):
        lines = (FIXTURES / "runner-new.log").read_text().splitlines()
        at = lines.index("test: /opt/demo/python-3.12/bin/python3.12")
        lines = lines[:at] + [lines[-1]]
        lines[lines.index("Ran 6 tests in 0.100s")] = "Ran 60 tests in 0.100s"
        code, out, _ = run("runner", "--old", FIXTURES / "runner-old.log", "--new", self.write(lines))
        self.assertEqual(code, 2)
        self.assertIn("unittest-", out[-1])

    def test_f2_a_cut_consult_log_without_its_gherkin_blocks_is_exit_2(self):
        lines = (FIXTURES / "consult-new.log").read_text().splitlines()
        cut = self.write(lines[:lines.index("acceptance: /opt/demo/3.12.7/bin/python3")])
        code, out, _ = run("consult", "--old", FIXTURES / "consult-old.log", "--new", cut)
        self.assertEqual(code, 2)
        self.assertIn("unread", out[-1])

    def test_f2_a_log_with_no_end_line_is_exit_2(self):
        lines = (FIXTURES / "runner-new.log").read_text().splitlines()[:-1]
        code, out, _ = run("runner", "--old", FIXTURES / "runner-old.log", "--new", self.write(lines))
        self.assertEqual(code, 2)
        self.assertIn("does not end", out[-1])

    def test_n3_a_unittest_block_with_no_end_is_exit_2(self):
        lines = (FIXTURES / "runner-new.log").read_text().splitlines()
        lines[len(lines) - 2] = "Traceback (most recent call last):"
        code, out, _ = run("runner", "--old", FIXTURES / "runner-old.log", "--new", self.write(lines))
        self.assertEqual(code, 2)
        self.assertIn("no OK or FAILED", out[-1])

    # F3, R8: no check-affected line, no section; the root's block is never a component's.

    def test_f3_a_new_log_stopped_in_the_root_block_is_exit_2(self):
        lines = (FIXTURES / "runner-new.log").read_text().splitlines()[:10] + [self.GATE]
        code, out, _ = run("runner", "--old", FIXTURES / "runner-old.log", "--new", self.write(lines))
        self.assertEqual(code, 2)
        self.assertTrue(out[-1].startswith("parity runner: unread: "), out)
        self.assertIn("check-affected", out[-1])
        self.assertFalse([l for l in out if "new 24/" in l], out)

    # F4, R9: a failure is never a pass.

    def red_on(self, component, new, word):
        code, out, _ = run(component, "--old", FIXTURES / ("%s-old.log" % component), "--new", new)
        self.assertEqual(code, 1, out)
        self.assertTrue(out[-1].startswith("parity %s: red: " % component), out)
        self.assertIn(word, out[-1])
        return out

    def test_f4_commons_lint_error_hits_are_red(self):
        out = self.red_on("commons", self.fixture("commons", "0 error hits", "9 error hits"),
                          "failed new lint 9")
        self.assertIn("commons lint old 10/- new 11/-", out)

    def test_f4_site_failures_are_red(self):
        old = FIXTURES / "site-new.log"
        new = self.fixture("site", "0 failures", "27 failures")
        code, out, _ = run("site", "--old", old, "--new", new)
        self.assertEqual(code, 1, out)
        self.assertIn("failed new check 27", out[-1])

    def test_f4_respeak_check_blocked_and_errors_are_red(self):
        self.red_on("respeak", self.fixture("respeak", "0 blocked, 0 errors", "2 blocked, 1 errors"),
                    "failed new respeak-check 3")

    def test_f4_a_failed_unittest_is_red_and_never_passed(self):
        new = self.fixture("runner", "Ran 6 tests in 0.100s\n\nOK",
                           "Ran 7 tests in 0.100s\n\nFAILED (failures=1)")
        out = self.red_on("runner", new, "failed new unittest-floor 1")
        self.assertIn("runner unittest-floor old 5/0 new 6/0", out)

    def test_f4_a_failed_shell_count_is_red(self):
        self.red_on("agents", self.fixture("agents", "4 passed, 0 failed", "4 passed, 2 failed"),
                    "failed new shell 2")

    # R10: a zero-target line both sides hold is listed and counted, not red.

    def zero_pair(self, old_extra, new_extra):
        old = (FIXTURES / "runner-old.log").read_text().splitlines()
        new = (FIXTURES / "runner-new.log").read_text().splitlines()
        return (self.write(old[:-1] + old_extra + old[-1:], "old.log"),
                self.write(new[:-1] + new_extra + new[-1:], "new.log"))

    def test_r10_zero_target_lines_both_sides_hold_are_listed_not_red(self):
        lines = ["HANDOFF.md: skip: no such file", "lint: pyflakes absent, compileall only"]
        old, new = self.zero_pair(lines, lines)
        code, out, _ = run("runner", "--old", old, "--new", new)
        self.assertEqual(code, 0, out)
        self.assertEqual(out[-1], "parity runner: ok, 2 zero-target lines both sides hold")
        self.assertIn("runner zero-target both sides: new L25 old L13: HANDOFF.md: skip: no such file",
                      out)

    def test_r10_one_line_both_hold_is_singular(self):
        old, new = self.zero_pair(["Ran 0 tests in 0.001s", "", "OK"], ["Ran 0 tests in 0.000s", "", "OK"])
        code, out, _ = run("runner", "--old", old, "--new", new)
        self.assertEqual((code, out[-1]), (0, "parity runner: ok, 1 zero-target line both sides hold"))

    def test_r10_a_zero_target_line_the_new_side_alone_holds_is_red(self):
        old, new = self.zero_pair(["HANDOFF.md: skip: no such file"],
                                  ["HANDOFF.md: skip: no such file", "NICE_TO_HAVE.md: skip: no such file"])
        code, out, _ = run("runner", "--old", old, "--new", new)
        self.assertEqual(code, 1)
        self.assertEqual(out[-1], "parity runner: red: zero-target L26: NICE_TO_HAVE.md: skip: no such file")
        self.assertIn("runner zero-target both sides: new L25 old L13: HANDOFF.md: skip: no such file",
                      out)


class ReviewTwoTest(unittest.TestCase):
    """The block of review 2 and its notes: R11 to R13."""

    GATE = ReviewOneTest.GATE
    setUp = ReviewOneTest.setUp
    write = ReviewOneTest.write
    fixture = ReviewOneTest.fixture
    two = ReviewOneTest.two
    red_on = ReviewOneTest.red_on

    # R11 (F5): a side's expected runner blocks are its own.

    def test_r11_the_old_site_runs_no_test_scripts_and_reads_ok(self):
        self.assertNotIn("bash scripts/test-", (FIXTURES / "site-old.log").read_text())
        code, out, err = run("site", *pair("site"))
        self.assertEqual((code, out[-1]), (0, "parity site: ok"), out)
        self.assertIn("site test-makefile old -/- new 2/-", out)
        self.assertIn("site test-git-env old -/- new 1/-", out)

    def test_r11_the_new_site_still_runs_its_test_scripts(self):
        lines = (FIXTURES / "site-new.log").read_text().splitlines()
        at = lines.index("bash scripts/test-git-env")
        new = self.write(lines[:at] + lines[at + 2:])
        code, out, _ = run("site", "--old", FIXTURES / "site-old.log", "--new", new)
        self.assertEqual(code, 2, out)
        self.assertIn("no test-git-env block of site", out[-1])

    # R12 (N10): a component's check run by itself is its section.

    def test_r12_a_check_run_by_itself_is_its_section_on_either_side(self):
        code, out, err = run("observer", "--old", FIXTURES / "observer-solo-old.log",
                             "--new", FIXTURES / "observer-solo-new.log")
        self.assertEqual(out, ["observer unittest old 7/0 new 9/0", "observer bun old 3/- new 3/-",
                               "parity observer: ok"], err)
        self.assertEqual(code, 0)

    def test_r12_the_prefix_is_read_from_components_tsv(self):
        new = self.fixture("observer-solo", "make -C plugins/observer check", "make -C docs check")
        code, out, _ = run("observer", "--old", FIXTURES / "observer-old.log", "--new", new)
        self.assertEqual(code, 2, out)
        self.assertIn("the check of site alone", out[-1])

    def test_r12_another_component_asked_of_it_is_exit_2(self):
        for side in ("old", "new"):
            log = FIXTURES / ("observer-solo-%s.log" % side)
            args = {"old": FIXTURES / "harness-old.log", "new": FIXTURES / "harness-new.log", side: log}
            code, out, _ = run("harness", "--old", args["old"], "--new", args["new"])
            self.assertEqual(code, 2, (side, out))
            self.assertTrue(out[-1].startswith("parity harness: unread: "), out)
            self.assertIn("the check of observer alone", out[-1])

    def test_r12_a_check_run_by_itself_is_read_under_r7(self):
        lines = (FIXTURES / "observer-solo-new.log").read_text().splitlines()[:-1]
        code, out, _ = run("observer", "--old", FIXTURES / "observer-solo-old.log",
                           "--new", self.write(lines))
        self.assertEqual(code, 2, out)
        self.assertIn("does not end", out[-1])

    # R13 (N7, N11): a check that did not exit 0 is no measure.

    def test_r13_a_nonzero_exit_on_either_side_is_red(self):
        new = self.fixture("runner", "exit 0 in 9 s", "exit 124 in 9 s")
        self.red_on("runner", new, "new check exited 124")
        old = self.write((FIXTURES / "runner-old.log").read_text().replace(
            "exit 0 in", "exit 2 in").splitlines(), "old.log")
        code, out, _ = run("runner", "--old", old, "--new", FIXTURES / "runner-new.log")
        self.assertEqual(code, 1, out)
        self.assertEqual(out[-1], "parity runner: red: old check exited 2")

    def test_r13_a_nonzero_exit_makes_every_component_of_the_log_red(self):
        lines = self.two().read_text().splitlines()
        lines[-1] = "gate demo-2: exit 2 in 9 s"
        log = self.write(lines, "two-red.log")
        for component in ("commons", "agents"):
            code, out, _ = run(component, "--old", FIXTURES / ("%s-old.log" % component), "--new", log)
            self.assertEqual(code, 1, out)
            self.assertEqual(out[-1], "parity %s: red: new check exited 2" % component)

    def test_r13_a_unittest_block_ending_failed_is_a_failure_whatever_its_clause(self):
        new = self.fixture("runner", "Ran 6 tests in 0.100s\n\nOK",
                           "Ran 6 tests in 0.100s\n\nFAILED (unexpected successes=1)")
        self.red_on("runner", new, "failed new unittest-floor 1")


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

    def spec_fewer(self):
        """spec's new log with two tests fewer in each python's line: a red row."""
        path = self.tmp / "spec-fewer.log"
        path.write_text((FIXTURES / "spec-new.log").read_text().replace(
            "Ran 21 of 21", "Ran 19 of 19"))
        return path

    def test_counts_by_result(self):
        f = FIXTURES
        rows = [("runner", f / "runner-old.log", f / "runner-new.log"),
                ("spec", f / "spec-new.log", self.spec_fewer()),
                ("site", "-", f / "site-new.log"),
                ("harness", f / "harness-old.log", self.tmp / "absent.log")]
        code, out, _ = run("--table", self.table(rows))
        self.assertEqual(code, 2)
        self.assertIn("parity spec: red: passed 34 < 38", out)
        self.assertIn("site test-makefile old -/- new 2/-", out)
        self.assertEqual(out[-1], "parity table: 4 rows: 1 ok, 1 red, 1 unmeasured, 1 unread")

    def test_red_alone_is_exit_1(self):
        f = FIXTURES
        code, out, _ = run("--table", self.table([("spec", f / "spec-new.log", self.spec_fewer())]))
        self.assertEqual((code, out[-1]), (1, "parity table: 1 rows: 0 ok, 1 red, 0 unmeasured, 0 unread"))

    def test_a_malformed_row_is_usage(self):
        code, _, err = run("--table", self.table([("runner", "only-one-log")]))
        self.assertEqual(code, 2)
        self.assertIn("row 1", err)

    def test_r14_a_table_with_no_row_is_exit_2(self):
        for rows in ([], [("# component", "old", "new")]):
            code, out, err = run("--table", self.table(rows))
            self.assertEqual(code, 2, (rows, out))
            self.assertIn("no row", err)


if __name__ == "__main__":
    unittest.main()
