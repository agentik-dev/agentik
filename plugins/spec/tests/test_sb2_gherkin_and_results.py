"""s4b: the S4 rows of the Gherkin reader, the
results readers and `trace`. Each class is one ruling; each case rebuilds a
note's case from its words in a temp folder. The features are d64's spool daemon
`spoold`, made up."""

import gc
import json
import os
import socket
import subprocess
import sys
import time
import unittest
import weakref

import spec
from spec import cucumber, gherkin, results, trace
from spec import speclog as adrlog
from spec import store
from spec.store import Refusal
from tests._timing import scaled
from tests.test_sb2_trace import Base

LIB = os.path.dirname(os.path.dirname(os.path.abspath(spec.__file__)))

ONE = """Feature: Spool
  Scenario: A job prints
    Given a job
"""
OUTLINE = """Feature: Spool sizes
  Scenario Outline: A job of <size> prints
    Given a job of <size>

    Examples:
      | size |
      | 1    |
      | 2    |
      | 3    |
"""
LATE_STEP = OUTLINE + "    Then the job prints\n"
LATE_BACKGROUND = """Feature: Spool
  Scenario: A job prints
    Given a job

  Background:
    Given a printer
"""
STEP_AFTER = "This line follows an Examples table's rows and is not a row; Gherkin refuses it."
BACKGROUND_AFTER = ("This Background follows a scenario or another Background; Gherkin "
                    "allows one, before the first scenario of its feature or rule.")


def many(index, count=10):
    """A feature of `count` scenarios, at lines 2, 4, and so on."""
    return "Feature: Spool %d\n" % index + "".join(
        "  Scenario: Job %d\n    Given a job\n" % n for n in range(count))


class Folder(Base):
    """A temp repo `spoold` without git: the rulings read files only."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "spoold")
        os.makedirs(self.repo)

    def path(self, *parts):
        return os.path.join(self.repo, *parts)

    def link(self, target, *parts):
        os.symlink(target, self.path(*parts))

    def read(self, *parts):
        """(sorted (path relative to the repo, line) of each test, problems)."""
        tests, problems = gherkin.read_folder(self.path(*parts))
        return sorted((os.path.relpath(t.path, self.repo), t.line) for t in tests), problems


class R1(Folder):
    """(n220): `read_folder` reads each regular file once, passes over what is no
    regular file, and reports illegal Gherkin as a problem."""

    def test_r1_a_file_link_to_a_file_read_is_passed_over(self):
        self.write("features/a.feature", ONE)
        os.makedirs(self.path("features", "sub"))
        self.link(os.path.join("..", "a.feature"), "features", "sub", "dup.feature")
        self.assertEqual(self.read("features"), ([("features/a.feature", 2)], []))
        self.assertEqual(gherkin.feature_paths(self.path("features")),
                         [self.path("features", "a.feature")])

    def test_r1_a_file_link_to_a_file_the_walk_does_not_read_is_read_under_its_name(self):
        self.write("features/one.txt", ONE)
        self.link("one.txt", "features", "b.feature")
        self.assertEqual(self.read("features"), ([("features/b.feature", 2)], []))

    def test_r1_a_hard_link_is_read_once(self):
        self.write("features/a.feature", ONE)
        os.link(self.path("features", "a.feature"), self.path("features", "b.feature"))
        self.assertEqual(self.read("features"), ([("features/a.feature", 2)], []))

    def test_r1_a_fifo_is_passed_over_under_5_s(self):
        self.write("features/a.feature", ONE)
        os.mkfifo(self.path("features", "pipe.feature"))
        code = ("import sys; from spec import gherkin; "
                "tests, problems = gherkin.read_folder(sys.argv[1]); "
                "print(len(tests), problems)")
        try:
            done = subprocess.run([sys.executable, "-c", code, self.path("features")],
                                  env=dict(os.environ, PYTHONPATH=LIB), capture_output=True,
                                  text=True, timeout=scaled(scaled(5)))
        except subprocess.TimeoutExpired:
            self.fail("read_folder waited on the FIFO for %g s" % scaled(scaled(5)))
        self.assertEqual((done.returncode, done.stdout), (0, "1 []\n"), done.stderr)

    def test_r1_a_socket_is_passed_over(self):
        self.write("features/a.feature", ONE)
        os.chdir(self.path("features"))
        held = socket.socket(socket.AF_UNIX)
        self.addCleanup(held.close)
        held.bind("sock.feature")
        self.assertEqual(self.read("features"), ([("features/a.feature", 2)], []))

    def test_r1_a_step_after_an_examples_tables_rows_is_a_problem(self):
        self.write("features/a.feature", ONE)
        self.write("features/late.feature", LATE_STEP)
        self.assertEqual(self.read("features"), (
            [("features/a.feature", 2)],
            ["%s:10: %s" % (self.path("features", "late.feature"), STEP_AFTER)]))

    def test_r1_a_background_after_a_scenario_is_a_problem(self):
        self.write("features/late.feature", LATE_BACKGROUND)
        self.assertEqual(self.read("features"), (
            [], ["%s:5: %s" % (self.path("features", "late.feature"), BACKGROUND_AFTER)]))

    def test_r1_legal_text_reads_as_before(self):
        self.write("features/o.feature", OUTLINE + "\n    # a comment\n    @slow\n"
                   "    Examples: more\n      Big jobs.\n      | size |\n      | 4    |\n")
        self.write("features/b.feature", "Feature: B\n  Background:\n    Given a printer\n"
                   "  Scenario: A\n    Given a job\n      | a |\n    Then it prints\n")
        self.assertEqual(self.read("features"), (
            [("features/b.feature", 4), ("features/o.feature", 5),
             ("features/o.feature", 13)], []))


class R2(Folder):
    """(n218, n238, n239, n240): a `uri` names a file read when both are one file by
    `os.stat`; a `file:` uri is its path; `path:line:col` is uri `path`, line `line`."""

    def test_r2_a_location_with_a_column(self):
        self.assertEqual(results._where("a.feature:3:5"), ("a.feature", 3))
        self.assertEqual(results.read_cucumber_json(json.dumps(
            [{"elements": [{"location": "a.feature:3:5", "steps": []}]}])),
            [results.Result("a.feature", 3, "other")])

    def one(self):
        self.write("features/a.feature", ONE)
        return gherkin.read_folder(self.path("features"))[0][0]

    def test_r2_results_a_file_uri(self):
        test = self.one()
        for uri in ("file://" + self.path("features", "a.feature"),
                    "file:" + self.path("features", "a.feature"), "file:features/a.feature"):
            with self.subTest(uri=uri):
                self.assertEqual(results.status(
                    test, [results.Result(uri, 2, "passed")], self.repo), "passed")

    def test_r2_results_a_case_difference_and_a_parent_form(self):
        test = self.one()
        insensitive = os.path.exists(self.path("Features", "A.feature"))
        for uri, want in (("Features/A.feature", "passed" if insensitive else "not run"),
                          ("../spoold/features/a.feature", "passed")):
            with self.subTest(uri=uri):
                self.assertEqual(results.status(
                    test, [results.Result(uri, 2, "passed")], self.repo), want)

    def outcomes(self, tests, uri, report=None, passed=True):
        report = report or self.path("r.json")
        states, notes = cucumber.outcomes(tests, [(report, [cucumber.Result(uri, 2, passed)])])
        return {(os.path.relpath(p, self.repo), line): s for (p, line), s in states.items()}, \
            notes

    def test_r2_a_uri_through_a_folder_link(self):
        self.write("specs/a.feature", ONE)
        self.link("specs", "features")
        tests = gherkin.read_folder(self.path("features"))[0]
        outside = os.path.join(self.tmp, "runs", "r.json")
        for report in (self.path("r.json"), outside):
            with self.subTest(report=report):
                self.assertEqual(self.outcomes(tests, "features/a.feature", report),
                                 ({("features/a.feature", 2): "passed"}, []))

    def test_r2_a_uri_naming_a_file_link(self):
        self.write("features/a.feature", ONE)
        self.link("a.feature", "features", "alias.feature")
        tests = gherkin.read_folder(self.path("features"))[0]
        self.assertEqual(self.outcomes(tests, "features/alias.feature", passed=False),
                         ({("features/a.feature", 2): "failed"}, []))

    def test_r2_one_file_under_two_paths_gives_each_path_the_result(self):
        self.write("features/a.feature", ONE)
        self.link("a.feature", "features", "alias.feature")
        tests = [gherkin.tests(self.path("features", name), ONE)[0]
                 for name in ("a.feature", "alias.feature")]
        self.assertEqual(self.outcomes(tests, "features/a.feature", passed=False),
                         ({("features/a.feature", 2): "failed",
                           ("features/alias.feature", 2): "failed"}, []))

    def test_r2_cucumber_a_case_difference_a_parent_form_and_a_file_uri(self):
        tests = [self.one()]
        insensitive = os.path.exists(self.path("Features", "A.feature"))
        note = "%s: Features/A.feature names no feature file read" % self.path("r.json")
        for uri, want in (
                ("Features/A.feature", ({("features/a.feature", 2): "passed"}, [])
                 if insensitive else ({}, [note])),
                ("../spoold/features/a.feature", ({("features/a.feature", 2): "passed"}, [])),
                ("file://" + self.path("features", "a.feature"),
                 ({("features/a.feature", 2): "passed"}, []))):
            with self.subTest(uri=uri):
                self.assertEqual(self.outcomes(tests, uri), want)

    def suite(self):
        """300 tests in 30 files, and 3,000 results, ten at each test's line."""
        for index in range(30):
            self.write("features/f%02d.feature" % index, many(index))
        tests = gherkin.read_folder(self.path("features"))[0]
        self.assertEqual(len(tests), 300)
        uris = [(os.path.relpath(t.path, self.repo), t.line) for t in tests] * 10
        return tests, uris

    def test_r2_timing_results_statuses(self):
        tests, uris = self.suite()
        given = [results.Result(uri, line, "passed") for uri, line in uris]
        began = time.process_time()
        found = results.statuses(tests, given, self.repo)
        spent = time.process_time() - began
        self.assertEqual((len(found), set(found)), (300, {"passed"}))
        self.assertLess(spent, 2.0)

    def test_r2_timing_cucumber_outcomes(self):
        tests, uris = self.suite()
        given = [cucumber.Result(uri, line, True) for uri, line in uris]
        began = time.process_time()
        states, notes = cucumber.outcomes(tests, [(self.path("r.json"), given)])
        spent = time.process_time() - began
        self.assertEqual((len(states), set(states.values()), notes), (300, {"passed"}, []))
        self.assertLess(spent, 2.0)


class R3(Folder):
    """(n219): behave's element status, an outline's rows, and hook entries."""

    def read(self, element):
        return results.read_cucumber_json(json.dumps(
            [{"uri": "features/a.feature", "elements": [element]}]))[0].status

    def test_r3_behave_element_failed_over_steps_with_no_status(self):
        self.assertEqual(self.read({"keyword": "Scenario", "location": "features/a.feature:2",
                                    "status": "failed", "steps": [
                                        {"keyword": "Given ", "name": "a job"}]}), "failed")

    def test_r3_a_result_at_the_outline_line_passes_no_row(self):
        self.write("features/o.feature", OUTLINE)
        test = gherkin.read_folder(self.path("features"))[0][0]
        self.assertEqual((test.outline, test.rows), (2, (7, 8, 9)))
        uri = "features/o.feature"
        for lines, want in (((2,), "not run"), ((2, 7, 8), "other"), ((7, 8, 9), "passed")):
            with self.subTest(lines=lines):
                self.assertEqual(results.status(test, [results.Result(uri, line, "passed")
                                                       for line in lines], self.repo), want)

    def test_r3_an_element_of_only_hook_entries_reads_other(self):
        hook = {"keyword": "Before", "hidden": True, "result": {"status": "passed"}}
        after = {"keyword": "After", "result": {"status": "passed"}}
        given = {"keyword": "Given ", "name": "a job", "result": {"status": "passed"}}
        for steps, want in (([hook], "other"), ([after], "other"),
                            ([dict(hook, keyword="Given ")], "other"),
                            ([hook, given, after], "passed")):
            with self.subTest(steps=steps):
                self.assertEqual(self.read({"line": 2, "steps": steps}), want)


class R4(Base):
    """(n237): a test that cites only what the log does not know is not `free`."""

    NAMES = {"adr": "spec", "reverses": "reverses-spec", "milestone": "milestone",
             "pending": "pending", "manual": "manual"}

    def link(self, *tags):
        state = adrlog.fold(os.path.join(self.repo, store.FOLDER))
        test = gherkin.Test(os.path.join(self.repo, "features", "a.feature"), 2, None, 3,
                            "A job prints", tuple(sorted(tags)), ())
        return trace.link(test, self.NAMES, state, trace.accepted(state))

    def test_r4_unknown_citations(self):
        self.fixture()
        for tags, want in ((("@spec-77",), ("stale", ("77",))),
                           (("@spec-9.7",), ("stale", ("9.7",))),
                           (("@spec-77", "@spec-9.7"), ("stale", ("77", "9.7"))),
                           (("@spec-77", "@spec-9.1"), ("anchored", ("77",))),
                           (("@milestone-2",), ("free", ())), ((), ("free", ()))):
            with self.subTest(tags=tags):
                found = self.link(*tags)
                self.assertEqual((found.state, found.unknown), want)
                self.assertEqual(found.stale, ())


class R5(Folder):
    """(n241): the refusal for a uri naming several files escapes each path."""

    def test_r5_each_matched_path_is_escaped(self):
        name = "a\x1bb\nc.feature"
        tests = []
        for top in ("app", "web"):
            self.write(os.path.join(top, "features", name), ONE)
            tests += gherkin.tests(self.path(top, "features", name), ONE)
        report = os.path.join(self.tmp, "runs", "r.json")
        with self.assertRaises(Refusal) as caught:
            cucumber.outcomes(tests, [(report, [cucumber.Result("features/" + name, 2,
                                                                True)])])
        said = str(caught.exception)
        self.assertNotIn("\x1b", said)
        self.assertNotIn("\n", said)
        self.assertEqual(said.count("a\\u001bb\\u000ac.feature"), 3, said)


class Given(list):
    """A results list that a weak reference can name."""


class B1(Folder):
    """Review 1's `results` keeps no cache between calls; `statuses` resolves each uri
    once per call, and `status` reads one test as the pin reads it."""

    def test_b1_a_file_replaced_between_two_calls_with_one_list(self):
        self.write("features/a.feature", ONE)
        target = self.path("features", "a.feature")
        test = gherkin.tests(target, ONE)[0]
        given = [results.Result("features/a.feature", 2, "passed")]
        self.assertEqual(results.status(test, given, self.repo), "passed")
        os.remove(target)
        self.write("features/keep.txt", "x")
        self.write("features/a.feature", ONE)
        self.assertEqual(results.status(test, given, self.repo), "passed")
        self.assertEqual(results.statuses([test], given, self.repo), ["passed"])

    def test_b1_a_relative_root_with_the_working_directory_changed(self):
        tests = {}
        for name in ("x", "y"):
            path = os.path.join(self.tmp, "r", name, "features", "a.feature")
            os.makedirs(os.path.dirname(path))
            with open(path, "w") as handle:
                handle.write(ONE)
            tests[name] = gherkin.tests(path, ONE)[0]
        given = [results.Result("features/a.feature", 2, "passed")]
        for name in ("x", "y"):
            with self.subTest(name=name):
                os.chdir(os.path.join(self.tmp, "r", name))
                self.assertEqual(results.status(tests[name], given, "."), "passed")
                self.assertEqual(results.statuses([tests[name]], given, "."), ["passed"])

    def test_b1_no_call_keeps_the_results_list_alive(self):
        self.write("features/a.feature", ONE)
        test = gherkin.tests(self.path("features", "a.feature"), ONE)[0]
        given = Given([results.Result("features/a.feature", 2, "passed")])
        held = weakref.ref(given)
        self.assertEqual(results.status(test, given, self.repo), "passed")
        self.assertEqual(results.statuses([test], given, self.repo), ["passed"])
        del given
        gc.collect()
        self.assertIsNone(held())

    def test_b1_statuses_reads_each_test_as_status_does(self):
        self.write("features/a.feature", ONE)
        self.write("features/o.feature", OUTLINE)
        tests = gherkin.read_folder(self.path("features"))[0]
        given = [results.Result("features/a.feature", 2, "failed"),
                 results.Result("features/o.feature", 7, "passed"),
                 results.Result("features/o.feature", 8, "passed")]
        self.assertEqual(results.statuses(tests, given, self.repo),
                         [results.status(test, given, self.repo) for test in tests])
        self.assertEqual(sorted(results.statuses(tests, given, self.repo)),
                         ["failed", "other"])
        self.assertEqual(results.statuses([], given, self.repo), [])


class N2(Folder):
    """A result amending an outline's own line passes no row; a failed
    one fails each row that has no result of its own, so a failure is never hidden."""

    def test_n2_a_failed_result_at_the_outline_line(self):
        self.write("features/o.feature", OUTLINE)
        test = gherkin.read_folder(self.path("features"))[0][0]
        uri = "features/o.feature"
        for given, want in (
                ([(2, "failed")], "failed"),
                ([(2, "failed"), (7, "passed"), (8, "passed")], "failed"),
                ([(2, "failed"), (7, "passed"), (8, "passed"), (9, "passed")], "passed"),
                ([(2, "failed"), (7, "passed"), (8, "passed"), (9, "other")], "other"),
                ([(2, "passed")], "not run"),
                ([(2, "other")], "not run"),
                ([(2, "passed"), (7, "passed"), (8, "passed")], "other")):
            with self.subTest(given=given):
                found = [results.Result(uri, line, state) for line, state in given]
                self.assertEqual(results.status(test, found, self.repo), want)
                self.assertEqual(results.statuses([test], found, self.repo), [want])


class N4(Folder):
    """Review 1's the report's path is escaped as the uri is, in the refusal for a uri
    naming several files and in each note."""

    def report(self):
        return os.path.join(self.tmp, "runs\x1b[2J", "r\n.json")

    def assertEscaped(self, said):
        self.assertNotIn("\x1b", said)
        self.assertNotIn("\n", said)
        self.assertIn("runs\\u001b[2J/r\\u000a.json: ", said)

    def test_n4_the_refusal_escapes_the_report(self):
        tests = []
        for top in ("app", "web"):
            self.write(os.path.join(top, "features", "a.feature"), ONE)
            tests += gherkin.tests(self.path(top, "features", "a.feature"), ONE)
        with self.assertRaises(Refusal) as caught:
            cucumber.outcomes(tests, [(self.report(), [
                cucumber.Result("features/a.feature", 2, True)])])
        self.assertEscaped(str(caught.exception))

    def test_n4_each_note_escapes_the_report(self):
        self.write("features/a.feature", ONE)
        tests = gherkin.tests(self.path("features", "a.feature"), ONE)
        for uri, line, tail in (("features/b.feature", 2, "names no feature file read"),
                                (self.path("features", "a.feature"), 9, "names no test")):
            with self.subTest(tail=tail):
                states, notes = cucumber.outcomes(tests, [(self.report(), [
                    cucumber.Result(uri, line, True)])])
                self.assertEqual((states, len(notes)), ({}, 1))
                self.assertEscaped(notes[0])
                self.assertTrue(notes[0].endswith(tail), notes[0])


class N5(unittest.TestCase):
    """Review 1's `_where` reads a location with an empty path as no location."""

    def test_n5_an_empty_path_is_no_location(self):
        for text, want in ((":3:5", (None, None)), (":3", (None, None)),
                           ("a.feature:3:5", ("a.feature", 3)), ("a:b:5", ("a:b", 5)),
                           ("a.feature:3", ("a.feature", 3))):
            with self.subTest(text=text):
                self.assertEqual(results._where(text), want)
        with self.assertRaises(results.Unreadable):
            results.read_cucumber_json(json.dumps(
                [{"elements": [{"location": ":3:5", "steps": []}]}]))


if __name__ == "__main__":
    unittest.main()
