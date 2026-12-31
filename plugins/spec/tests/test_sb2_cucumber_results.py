"""d61: `trace --results`, the Cucumber JSON report
read into `proven` and `contradicted`. The fixture is d60's (a temp git repo made by
`init --format 2`, ADRs 3, 4 and 9, `features/diag.feature` and `features/dumps.feature`),
with `features/notes.feature`, which holds a Background, and `features/tags.feature`, an
outline of two Examples tables. The three report shapes are written by hand as each
runner's documentation and source give them; no runner is installed or run. Rows r1 to r4
are the packet's."""

import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

import spec
from spec import cucumber, gherkin, trace
from spec.store import Refusal
from spec.cucumber import Result
from tests._timing import scaled
from tests.sb2_fixture import snapshot
from tests.test_sb2_trace import DIAG, Base, opened

NOTES = """@spec-4.1
Feature: Release notes

  Background:
    Given a release of spoold

  Scenario: The notes name the tag
    When the owner pushes a tag
    Then the notes name it
"""
TAGS = """@spec-4.1
Feature: Release tags

  Scenario Outline: A tag pushed by <who>
    When <who> pushes a tag
    Then the push is <result>

    Examples: owners
      | who   | result   |
      | owner | accepted |
      | admin | accepted |

    Examples: others
      | who   | result  |
      | guest | refused |
"""
# the three forms' bytes, captured from trace.py at the pin (ebbe3fb) for the fixture
PIN = {
    ("trace",): (0, "4.1   cited   features/notes.feature:7, features/tags.feature:8, :13\n"
                    "9.1   cited   features/diag.feature:7, :15\n"
                    "3.1   retired by spec record 9; reversed by features/diag.feature:15\n"
                    "stale: features/dumps.feature:4 cites 3.1\n", ""),
    ("trace", "--milestone", "2"): (
        0, "features/diag.feature:7 A UID outside the list is refused\n"
           "features/diag.feature:15 A configuration that names the old listener\n"
           "9.1   cited   features/diag.feature:7, :15\n", ""),
    ("trace", "--lint"): (
        0, "", "features/dumps.feature:4: warning: the test is stale: it cites 3.1, which "
               "resolves to no statement in force\n"),
}
PASSED = {"status": "passed", "duration": 1250000}


def status(statuses, line):
    """The `result` of the last step of the test at `line`: passed unless `statuses`
    names another status, or None for no `result`."""
    value = statuses.get(line, "passed")
    return {"status": value, "duration": 0} if value else None


def step(keyword, name, line, result):
    found = {"keyword": keyword, "name": name, "line": line,
             "match": {"location": "steps_test.go:%d" % line}}
    if result is not None:
        found["result"] = result
    return found


def godog(statuses=None, uri="features/"):
    """`godog --godog.format=cucumber`: each outline row an element at the row's line,
    the background's steps inside each scenario's `steps`."""
    statuses = statuses or {}

    def scenario(line, name, steps, keyword="Scenario"):
        return {"id": name.lower().replace(" ", "-"), "keyword": keyword, "name": name,
                "description": "", "line": line, "type": "scenario", "steps": steps}

    return [
        {"uri": uri + "diag.feature", "id": "diagnostics-for-operators",
         "keyword": "Feature", "name": "Diagnostics for operators", "description": "",
         "line": 2, "tags": [{"name": "@milestone-2", "line": 1}],
         "elements": [
             scenario(7, "A UID outside the list is refused", [
                 step("Given ", "spoold runs with admin_uids holding 501", 8, PASSED),
                 step("When ", "UID 502 requests Diag.Dump on admin.sock", 9, PASSED),
                 step("Then ", 'the reply is the error "not_admin"', 10,
                      status(statuses, 7))]),
             scenario(15, "A configuration that names the old listener", [
                 step("When ", "spoold loads a configuration holding debug_listen", 16,
                      PASSED),
                 step("Then ", "it exits 2 and names the key", 17, status(statuses, 15))])]},
        {"uri": uri + "notes.feature", "id": "release-notes", "keyword": "Feature",
         "name": "Release notes", "description": "", "line": 2,
         "elements": [scenario(7, "The notes name the tag", [
             step("Given ", "a release of spoold", 5, status(statuses, 5)),
             step("When ", "the owner pushes a tag", 8, PASSED),
             step("Then ", "the notes name it", 9, status(statuses, 7))])]},
        {"uri": uri + "tags.feature", "id": "release-tags", "keyword": "Feature",
         "name": "Release tags", "description": "", "line": 2,
         "elements": [scenario(row, "A tag pushed by " + who, [
             step("When ", who + " pushes a tag", 5, PASSED),
             step("Then ", "the push is " + result, 6,
                  status(statuses, ("tags", row)))],
             keyword="Scenario Outline")
             for row, who, result in ((10, "owner", "accepted"), (11, "admin", "accepted"),
                                      (15, "guest", "refused"))]},
    ]


def cucumber_js(statuses=None, before="passed"):
    """Cucumber.js `--format json`: each outline row at the row's line, each hook a step
    with `hidden: true`, the background's steps inside each scenario's `steps`."""
    statuses = statuses or {}

    def hook(keyword, value):
        return {"keyword": keyword, "hidden": True,
                "match": {"location": "features/support/hooks.ts:4"},
                "result": {"status": value, "duration": 0}}

    def scenario(line, name, steps):
        return {"description": "", "id": "release-tags;" + name.lower().replace(" ", "-"),
                "keyword": "Scenario Outline" if line != 7 else "Scenario", "line": line,
                "name": name, "tags": [{"name": "@spec-4.1", "line": 1}], "type": "scenario",
                "steps": [hook("Before", before)] + steps + [hook("After", "passed")]}

    return [
        {"description": "", "elements": [scenario(7, "The notes name the tag", [
            dict(step("Given ", "a release of spoold", 5, status(statuses, 5)),
                 arguments=[]),
            dict(step("Then ", "the notes name it", 9, status(statuses, 7)),
                 arguments=[])])],
         "id": "release-notes", "line": 2, "keyword": "Feature", "name": "Release notes",
         "tags": [], "uri": "features/notes.feature"},
        {"description": "", "elements": [scenario(row, "A tag pushed by " + who, [
            dict(step("When ", who + " pushes a tag", 5, status(statuses, row)),
                 arguments=[])]) for row, who in ((10, "owner"), (11, "admin"),
                                                  (15, "guest"))],
         "id": "release-tags", "line": 2, "keyword": "Feature", "name": "Release tags",
         "tags": [], "uri": "features/tags.feature"},
    ]


def pytest_bdd(statuses=None):
    """`pytest-bdd --cucumberjson`: each outline row an element at the outline's line,
    the feature's `uri` relative to the rootdir."""
    statuses = statuses or {}

    def scenario(line, name, steps):
        return {"keyword": "Scenario", "id": "test_" + name.lower().replace(" ", "_"),
                "name": name, "line": line, "description": "", "tags": [],
                "type": "scenario", "steps": steps}

    def row(index):
        value = statuses.get((4, index), "passed")
        result = {"status": value, "duration": 812}
        if value == "failed":
            result["error_message"] = "AssertionError"
        return scenario(4, "A tag pushed by <who>", [
            {"keyword": "When", "name": "<who> pushes a tag", "line": 5,
             "match": {"location": ""}, "result": PASSED},
            {"keyword": "Then", "name": "the push is <result>", "line": 6,
             "match": {"location": ""}, "result": result}])

    return [
        {"keyword": "Feature", "uri": "features/notes.feature", "name": "Release notes",
         "id": "features/notes.feature", "line": 2, "description": "", "tags": [],
         "elements": [scenario(7, "The notes name the tag", [
             {"keyword": "Given", "name": "a release of spoold", "line": 5,
              "match": {"location": ""}, "result": PASSED},
             {"keyword": "Then", "name": "the notes name it", "line": 9,
              "match": {"location": ""}, "result": {"status": statuses.get(7, "passed"),
                                                    "duration": 512}}])]},
        {"keyword": "Feature", "uri": "features/tags.feature", "name": "Release tags",
         "id": "features/tags.feature", "line": 2, "description": "", "tags": [],
         "elements": [row(index) for index in range(3)]},
    ]


class Fixture(Base):
    """d60's fixture with the notes and tags features, and a folder for result files
    outside the repo."""

    def setUp(self):
        super().setUp()
        self.runs = os.path.join(self.tmp, "runs")
        os.makedirs(self.runs)

    def fixture(self, *args, **kwargs):
        Base.fixture(self, *args, **kwargs)
        if kwargs.get("features", True):
            self.write("features/notes.feature", NOTES)
            self.write("features/tags.feature", TAGS)

    def report(self, name, value):
        """The path, relative to the repo, of the result file `name` holding `value`, a
        JSON value, or bytes written as they are."""
        path = os.path.join(self.runs, name)
        with open(path, "wb") as handle:
            handle.write(value if isinstance(value, bytes) else json.dumps(value).encode())
        return os.path.join("..", "runs", name)


class Reader(Fixture):
    """Row 1: `cucumber.read`."""

    def read(self, value):
        return cucumber.read(os.path.join(self.tmp, self.report("r.json", value)[3:]))

    def element(self, **extra):
        found = {"line": 7, "type": "scenario",
                 "steps": [step("Then ", "it holds", 8, PASSED)]}
        found.update(extra)
        return found

    def test_r1_each_shape_reads_to_its_results(self):
        self.fixture()
        rows = [Result("features/tags.feature", line, True) for line in (10, 11, 15)]
        self.assertEqual(self.read(godog()), [
            Result("features/diag.feature", 7, True), Result("features/diag.feature", 15, True),
            Result("features/notes.feature", 7, True)] + rows)
        self.assertEqual(self.read(cucumber_js()),
                         [Result("features/notes.feature", 7, True)] + rows)
        self.assertEqual(self.read(pytest_bdd()), [Result("features/notes.feature", 7, True)]
                         + [Result("features/tags.feature", 4, True)] * 3)
        failed = self.read(godog({15: "failed", 5: "skipped"}))
        self.assertEqual([found.passed for found in failed], [True, False, False, True, True,
                                                              True])
        self.assertEqual(self.read(cucumber_js(before="failed"))[0].passed, False)
        self.assertEqual([found.passed for found in self.read(pytest_bdd({(4, 1): "failed"}))],
                         [True, True, False, True])

    def test_r1_every_status_but_passed_fails(self):
        self.fixture()
        for value in ("failed", "skipped", "undefined", "pending", "ambiguous", None):
            with self.subTest(status=value):
                found = self.read([{"uri": "features/notes.feature", "elements": [
                    self.element(steps=[step("Then ", "it holds", 8, PASSED),
                                        step("Then ", "it holds", 9, status({7: value}, 7))])]}])
                self.assertEqual(found, [Result("features/notes.feature", 7, False)])

    def test_step_hooks_and_element_status_contribute_to_the_verdict(self):
        self.fixture()
        ok = {"result": PASSED}
        bad = {"result": {"status": "ambiguous"}}
        for name, element, passed in (
                ("before", self.element(steps=[dict(ok, before=[bad])]), False),
                ("after", self.element(steps=[dict(ok, after=[bad])]), False),
                ("unknown", self.element(steps=[dict(ok, after=[{}])]), False),
                ("explicit failure", self.element(status="failed"), False),
                ("hidden only", self.element(steps=[dict(ok, hidden=True)]), False),
                ("hooks only", self.element(steps=[dict(ok, keyword="Before "),
                                                   dict(ok, keyword="After ")]), False),
                ("complete", self.element(status="passed", steps=[
                    dict(ok, before=[ok], after=[ok])]), True)):
            with self.subTest(name):
                self.assertEqual(self.read([{"uri": "x.feature", "elements": [element]}]),
                                 [Result("x.feature", 7, passed)])
        background = self.element(type="background", line=4, steps=[dict(ok, after=[bad])])
        self.assertEqual(self.read([{"uri": "x.feature", "elements": [
            background, self.element(), self.element(line=12)]}]),
            [Result("x.feature", 7, False), Result("x.feature", 12, True)])

    def test_r1_hooks_backgrounds_and_empty_tests(self):
        self.fixture()
        failed = {"result": {"status": "failed"}}
        background = {"line": 4, "type": "background", "keyword": "Background",
                      "steps": [step("Given ", "a release", 5, {"status": "failed"})]}
        cases = (("a failed before entry", [self.element(before=[failed])], False),
                 ("a failed after entry", [self.element(after=[failed])], False),
                 ("passed hooks", [self.element(before=[{"result": PASSED}],
                                                after=[{"result": PASSED}])], True),
                 ("a failed step of a background", [background, self.element()], False),
                 ("a passed background", [dict(background, steps=[
                     step("Given ", "a release", 5, PASSED)]), self.element()], True),
                 ("no step", [self.element(steps=[])], False),
                 ("no steps key", [{"line": 7}], False),
                 ("background steps alone", [dict(background, steps=[
                     step("Given ", "a release", 5, PASSED)]), self.element(steps=[])], True))
        for name, elements, passed in cases:
            with self.subTest(name):
                self.assertEqual(self.read([{"uri": "x.feature", "elements": elements}]),
                                 [Result("x.feature", 7, passed)])
        # a background counts with the next element alone, and only within its feature
        self.assertEqual(self.read([
            {"uri": "x.feature", "elements": [background, self.element(),
                                              self.element(line=12), background]},
            {"uri": "y.feature", "elements": [self.element()]}]),
            [Result("x.feature", 7, False), Result("x.feature", 12, True),
             Result("y.feature", 7, True)])

    CASES = (("invalid JSON", b"[{]", "not JSON"),
                 ("NaN", b'[{"uri":"x","duration":NaN}]', "not JSON"),
                 ("positive infinity", b'[{"uri":"x","extra":[Infinity]}]', "not JSON"),
                 ("negative infinity", b'[{"uri":"x","extra":-Infinity}]', "not JSON"),
                 ("duplicate uri", b'[{"uri":"x","uri":"y"}]', "duplicate"),
                 ("escaped duplicate line",
                  br'[{"uri":"x","elements":[{"line":1,"l\u0069ne":2}]}]', "duplicate"),
                 ("duplicate steps", b'[{"uri":"x","elements":[{"line":1,'
                  b'"steps":[{"result":{"status":"failed"}}],"steps":[]}]}]', "duplicate"),
                 ("100,000 nested [", b"[" * 100000, "nested too deep"),
                 ("a non-UTF-8 byte", b'[{"uri": "\xff", "elements": []}]', "not UTF-8"),
                 ("a top-level object", {"uri": "x"}, "the top level is no array"),
                 ("a feature that is no object", [[]], "feature 1 is no object"),
                 ("a feature without uri", [{"elements": []}], "holds no string uri"),
                 ("a feature with null elements", [{"uri": "x", "elements": None}],
                  "holds no list elements"),
                 ("an element that is no object", [{"uri": "x", "elements": [7]}],
                  "element 1 is no object"),
                 ("a line of true", [{"uri": "x", "elements": [{"line": True}]}], "no integer"),
                 ("a line of 1.5", [{"uri": "x", "elements": [{"line": 1.5}]}], "no integer"),
                 ("a line of 0", [{"uri": "x", "elements": [{"line": 0}]}], "no integer"),
                 ("no line", [{"uri": "x", "elements": [{}]}], "no integer"),
                 ("a line of 5,000 digits",
                  b'[{"uri": "x", "elements": [{"line": ' + b"9" * 5000 + b"}]}]",
                  "no integer"),
                 ("steps that is a string",
                  [{"uri": "x", "elements": [{"line": 3, "steps": "passed"}]}],
                  "holds steps that is no list"),
                 ("invalid step hook list", [{"uri": "x", "elements": [
                     {"line": 3, "steps": [{"after": {}}]}]}], "step 1 holds after that is no list"),
                 ("invalid step hook", [{"uri": "x", "elements": [
                     {"line": 3, "steps": [{"before": [None]}]}]}], "non-object in before"),
                 ("before that is an object",
                  [{"uri": "x", "elements": [{"line": 3, "before": {}}]}],
                  "holds before that is no list"))

    def test_r1_each_refused_input_names_the_file(self):
        self.fixture()
        for name, value, why in self.CASES:
            with self.subTest(name):
                given = self.report("bad.json", value)
                with self.assertRaises(Refusal) as caught:
                    cucumber.read(given)
                self.assertIn(given, str(caught.exception))
                self.assertIn(why, str(caught.exception))

    def test_r1_a_file_over_the_cap_and_an_absent_file(self):
        self.fixture()
        given = self.report("big.json", godog())
        self.assertEqual(len(cucumber.read(given)), 6)
        with mock.patch.object(cucumber, "MAX_BYTES", 64):
            with self.assertRaises(Refusal) as caught:
                cucumber.read(given)
        self.assertIn("%s: larger than 64 bytes" % given, str(caught.exception))
        with self.assertRaises(Refusal) as caught:
            cucumber.read(os.path.join("..", "runs", "absent.json"))
        self.assertIn("../runs/absent.json: unreadable", str(caught.exception))

    def test_r1_a_long_number_in_another_key_is_ignored(self):
        self.fixture()
        raw = (b'[{"uri": "x", "line": ' + b"1" * 5000 + b', "elements": [{"line": 7, '
               b'"steps": [{"result": {"status": "passed", "duration": ' + b"2" * 5000
               + b"}}]}]}]")
        self.assertEqual(self.read(raw), [Result("x", 7, True)])


class Outcomes(Fixture):
    """Row 2: `cucumber.outcomes`."""

    def feature_tests(self):
        return gherkin.read_folder(os.path.join(self.repo, "features"))[0]

    def outcomes(self, *reports):
        """The states, keyed by (path relative to the repo, line), and the notes."""
        states, notes = cucumber.outcomes(self.feature_tests(), list(reports))
        return {(os.path.relpath(path, self.repo), line): state
                for (path, line), state in states.items()}, notes

    def test_r2_a_uri_names_the_file_three_ways(self):
        self.fixture()
        here = os.path.join(self.runs, "r.json")
        for uri in ("features/diag.feature", "spoold/features/diag.feature",
                    "features\\diag.feature", "./features/diag.feature",
                    os.path.join(self.repo, "features", "diag.feature")):
            with self.subTest(uri=uri):
                self.assertEqual(self.outcomes((here, [Result(uri, 7, True)])),
                                 ({("features/diag.feature", 7): "passed"}, []))

    def test_r2_two_files_one_uri_names(self):
        self.fixture(features=False)
        self.front("features: app/features, web/features")
        self.write("app/features/diag.feature", DIAG)
        self.write("web/features/diag.feature", DIAG)
        tests = gherkin.read_folder(os.path.join(self.repo, "app"))[0] + \
            gherkin.read_folder(os.path.join(self.repo, "web"))[0]
        result = [Result("features/diag.feature", 7, True)]
        states, notes = cucumber.outcomes(tests, [(os.path.join(self.repo, "web", "r.json"),
                                                   result)])
        self.assertEqual((states, notes), ({(os.path.join(self.repo, "web", "features",
                                                           "diag.feature"), 7): "passed"}, []))
        with self.assertRaises(Refusal) as caught:
            cucumber.outcomes(tests, [(os.path.join(self.runs, "r.json"), result)])
        said = str(caught.exception)
        for name in ("features/diag.feature names 2 feature files", "app/features/diag.feature",
                     "web/features/diag.feature", "runs/r.json"):
            self.assertIn(name, said)

    def test_r2_notes(self):
        self.fixture()
        here = os.path.join(self.runs, "r.json")
        states, notes = self.outcomes((here, [
            Result("features/absent.feature", 7, True), Result("features/absent.feature", 9,
                                                                True),
            Result("features/diag.feature", 8, True), Result("features/diag.feature", 8, True),
            Result("features/tags.feature", 8, True), Result("features/diag.feature", 7,
                                                             True)]))
        self.assertEqual(states, {("features/diag.feature", 7): "passed"})
        self.assertEqual(notes, [here + ": features/absent.feature names no feature file read",
                                 here + ": features/diag.feature:8 names no test",
                                 here + ": features/tags.feature:8 names no test"])

    def test_r2_tables(self):
        self.fixture()
        here = os.path.join(self.runs, "r.json")
        owners, others = ("features/tags.feature", 8), ("features/tags.feature", 13)

        def rows(*found):
            return self.outcomes((here, [Result("features/tags.feature", line, passed)
                                         for line, passed in found]))[0]

        self.assertEqual(rows((10, True), (11, True), (15, True)),
                         {owners: "passed", others: "passed"})
        self.assertEqual(rows((10, True), (11, False)), {owners: "failed"})
        self.assertEqual(rows((10, True), (15, False)), {others: "failed"})
        self.assertEqual(rows((10, True)), {})
        # pytest-bdd: each row at the outline's line gives both tables that result
        self.assertEqual(rows((4, True), (4, True), (4, True)),
                         {owners: "passed", others: "passed"})
        self.assertEqual(rows((4, True), (4, False)), {owners: "failed", others: "failed"})
        self.assertEqual(rows((4, True), (15, False)), {owners: "passed", others: "failed"})

    def test_r2_the_shapes(self):
        self.fixture()
        here = os.path.join(self.runs, "r.json")
        passed = {("features/diag.feature", 7): "passed", ("features/diag.feature", 15):
                  "passed", ("features/notes.feature", 7): "passed",
                  ("features/tags.feature", 8): "passed", ("features/tags.feature", 13):
                  "passed"}
        for shape in (godog, cucumber_js, pytest_bdd):
            with self.subTest(shape=shape.__name__):
                expected = dict(passed) if shape is godog else {
                    key: value for key, value in passed.items() if "diag" not in key[0]}
                self.assertEqual(self.outcomes((here, cucumber.read(self.report(
                    "r.json", shape())))), (expected, []))
        self.assertEqual(self.outcomes((here, cucumber.read(self.report("r.json", pytest_bdd(
            {(4, 2): "failed"})))))[0], {
                ("features/notes.feature", 7): "passed", ("features/tags.feature", 8): "failed",
                ("features/tags.feature", 13): "failed"})

    def test_r2_several_files_are_one_set(self):
        self.fixture()
        one, two = os.path.join(self.runs, "one.json"), os.path.join(self.runs, "two.json")
        diag = "features/diag.feature"
        self.assertEqual(self.outcomes((one, [Result(diag, 7, True)]),
                                       (two, [Result(diag, 7, False)]))[0],
                         {(diag, 7): "failed"})
        self.assertEqual(self.outcomes((one, [Result("features/tags.feature", 10, True)]),
                                       (two, [Result("features/tags.feature", 11, True)]))[0],
                         {("features/tags.feature", 8): "passed"})


class Trace(Fixture):
    """Row 3: `trace --results` through the verb."""

    LATER = "Feature: Later\n\n  @pending %s\n  Scenario: Not built yet\n    Then nothing\n"

    def trace(self, value, *form):
        code, out, err = self.run_cli("trace", *form, "--results",
                                      self.report("r.json", value))
        self.assertEqual(code, 0, out + err)
        return out, err

    def test_r3_proven_contradicted_and_cited(self):
        self.fixture()
        self.assertEqual(self.trace(godog()), (
            "4.1   proven   features/notes.feature:7, features/tags.feature:8, :13\n"
            "9.1   proven   features/diag.feature:7, :15\n"
            "3.1   retired by spec record 9; reversed by features/diag.feature:15\n"
            "stale: features/dumps.feature:4 cites 3.1\n", ""))
        out, _ = self.trace(godog({15: "failed", ("tags", 11): "undefined"}))
        self.assertIn("9.1   contradicted   features/diag.feature:7, :15 failed\n", out)
        self.assertIn("4.1   contradicted   features/notes.feature:7, features/tags.feature:8 "
                      "failed, :13\n", out)
        out, _ = self.trace([{"uri": "features/dumps.feature", "elements": [
            {"line": 4, "steps": [step("Then ", "it reads the dump", 6, PASSED)]}]}])
        self.assertIn("9.1   cited   features/diag.feature:7, :15\n", out)
        self.assertIn("4.1   cited   features/notes.feature:7, features/tags.feature:8, :13\n",
                      out)
        out, _ = self.trace(godog({("tags", 10): "failed"}, uri="spoold/features/"))
        self.assertIn("4.1   contradicted   features/notes.feature:7, features/tags.feature:8 "
                      "failed, :13\n", out)

    def test_r3_pending_tests(self):
        self.fixture(features=False)
        self.write("features/diag.feature", DIAG)
        self.write("features/later.feature", self.LATER % "@spec-4.1")
        failing = [{"uri": "features/later.feature", "elements": [
            {"line": 4, "steps": [step("Then ", "nothing", 5, {"status": "failed"})]}]}]
        self.assertIn("4.1   pending   features/later.feature:4\n", self.trace(failing)[0])
        self.write("features/later.feature", self.LATER % "@spec-9.1")
        out, _ = self.trace(godog() + failing)
        self.assertIn("9.1   proven   features/diag.feature:7, :15, features/later.feature:4\n",
                      out)

    def test_r3_milestone_with_results(self):
        self.fixture()
        self.assertEqual(self.trace(godog({7: "failed"}), "--milestone", "2"), (
            "features/diag.feature:7 A UID outside the list is refused\n"
            "features/diag.feature:15 A configuration that names the old listener\n"
            "9.1   contradicted   features/diag.feature:7 failed, :15\n", ""))
        self.assertEqual(self.trace(godog(), "--milestone", "2")[0].splitlines()[-1],
                         "9.1   proven   features/diag.feature:7, :15")

    def test_r3_lint_with_results_is_usage(self):
        self.fixture()
        given = self.report("r.json", godog())
        for form in (("--lint",), ("--lint", "features")):
            with self.subTest(form=form):
                said = self.refused("trace", *form, "--results", given)
                self.assertIn("--lint reads no result file", said)

    def test_r3_each_note_is_one_stderr_line(self):
        self.fixture()
        out, err = self.trace(godog() + [
            {"uri": "features/absent.feature", "elements": [{"line": 3}, {"line": 9}]},
            {"uri": "features/diag.feature", "elements": [{"line": 8}]}])
        self.assertIn("9.1   proven   features/diag.feature:7, :15\n", out)
        self.assertEqual(err, "trace: ../runs/r.json: features/absent.feature names no "
                              "feature file read\n"
                              "trace: ../runs/r.json: features/diag.feature:8 names no test\n")

    def test_r3_several_files(self):
        self.fixture()
        one = self.report("one.json", godog())
        two = self.report("two.json", [{"uri": "features/diag.feature", "elements": [
            {"line": 15, "steps": [step("Then ", "it exits 2", 17, {"status": "failed"})]}]}])
        code, out, err = self.run_cli("trace", "--results", one, two)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("9.1   contradicted   features/diag.feature:7, :15 failed\n", out)

    def test_r3_without_results_the_bytes_of_the_pin(self):
        self.fixture()
        opened(self.repo, 2)
        for form, found in PIN.items():
            with self.subTest(form=form):
                self.assertEqual(self.run_cli(*form), found)

    def test_r1_each_refused_input_exits_2_through_trace(self):
        self.fixture()
        for name, value, why in Reader.CASES:
            with self.subTest(name):
                given = self.report("bad.json", value)
                said = self.refused("trace", "--results", given)
                self.assertIn(given, said)
                self.assertIn(why, said)
                self.assertNotIn("Traceback", said)
        given = self.report("big.json", godog())
        with mock.patch.object(cucumber, "MAX_BYTES", 64):
            self.assertIn(given + ": larger than 64 bytes",
                          self.refused("trace", "--results", given))
        self.assertIn("../runs/absent.json: unreadable",
                      self.refused("trace", "--results", "../runs/absent.json"))

    def test_r2_two_files_one_uri_names_exits_2_through_trace(self):
        self.fixture(features=False)
        self.front("features: app/features, web/features")
        self.write("app/features/diag.feature", DIAG)
        self.write("web/features/diag.feature", DIAG)
        said = self.refused("trace", "--results", self.report("r.json", godog()))
        for name in ("features/diag.feature names 2 feature files",
                     "app/features/diag.feature", "web/features/diag.feature"):
            self.assertIn(name, said)


class Unchanged(Fixture):
    """Row 4."""

    def forms(self, given):
        return (("trace", "--results", given), ("trace", "--milestone", "2", "--results", given),
                ("trace",), ("trace", "--milestone", "2"), ("trace", "--lint"),
                ("trace", "--lint", "--results", given))

    def outputs(self, given):
        found = []
        for form in self.forms(given):
            before = snapshot(self.repo), snapshot(self.runs)
            found.append(self.run_cli(*form))
            self.assertEqual((snapshot(self.repo), snapshot(self.runs)), before, form)
        return found

    def test_unchanged_files_and_ignored_keys(self):
        self.fixture()
        opened(self.repo, 2)
        first = self.outputs(self.report("r.json", godog({15: "failed"})))
        self.assertEqual([code for code, _, _ in first], [0, 0, 0, 0, 0, 2])
        report = godog({15: "failed"})
        for feature in report:
            for element in feature["elements"]:
                for index, found in enumerate(element["steps"]):
                    found["name"] = "a step renamed %d" % index
                    found["match"] = {"location": "other_test.go:%d" % index}
                    found["embeddings"] = [{"mime_type": "image/png", "data": "iVBORw0KGgo="}]
                    if "result" in found:
                        found["result"]["duration"] = 987654321
        self.assertEqual(self.outputs(self.report("r.json", report)), first)

    def test_unchanged_neither_module_starts_a_process(self):
        for module in (cucumber, trace):
            with self.subTest(module=module.__name__):
                with open(module.__file__, encoding="utf-8") as handle:
                    tree = ast.parse(handle.read())
                imported = {alias.name for node in ast.walk(tree)
                            if isinstance(node, ast.Import) for alias in node.names}
                imported |= {node.module for node in ast.walk(tree)
                             if isinstance(node, ast.ImportFrom) and node.module}
                self.assertNotIn("subprocess", imported)
                # cucumber writes nothing at all; trace writes only to its streams
                forbidden = {"system", "popen", "spawnv", "execv"} | (
                    {"write", "makedirs", "rename", "unlink", "remove"} if module is cucumber else set())
                self.assertFalse(forbidden & {node.attr for node in ast.walk(tree)
                                              if isinstance(node, ast.Attribute)})

    def test_unchanged_a_format_1_ledger_exits_2(self):
        self.repo = os.path.join(self.tmp, "spoold")
        os.makedirs(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q", "-b", "main"], check=True)
        os.chdir(self.repo)
        self.ok("init")
        self.write("features/diag.feature", DIAG)
        given = self.report("r.json", godog())
        for form in (("trace", "--results", given),
                     ("trace", "--milestone", "2", "--results", given)):
            with self.subTest(form=form):
                self.assertIn("trace reads a format-2 ledger; this one is format 1",
                              self.refused(*form))


class Readme(unittest.TestCase):
    """the help, the exits table and the README source name `--results`."""

    def test_r5_the_help_names_results(self):
        # Carried in this tool's layout: the help is a page per verb, and its exit codes
        # are one table for every verb.
        from spec import cli
        self.assertIn("[--results FILE...]", cli.DETAIL["trace"][0])
        detail = " ".join(cli.DETAIL["trace"])
        for words in ("--results FILE... reads the Cucumber JSON reports of one run",
                      "a statement reads proven when a citing test passed",
                      "contradicted when one failed", "not with --lint"):
            self.assertIn(words, detail)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["trace", "--help"], out=out, err=err)
        self.assertEqual(code, 0)
        page = out.getvalue() + err.getvalue()
        self.assertIn("[--results FILE...]", page)
        self.assertIn("Cucumber JSON reports of one run", " ".join(page.split()))

    def test_r5_the_readme_source_says_what_results_reads(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "design", "readme", "source.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        part = text.split("### Acceptance tests\n", 1)[1].split("\n#", 1)[0]
        added = part.split("runs no test and no runner. ", 1)[1].strip()
        self.assertLessEqual(added.count(". "), 3)
        for name in ("`trace --results FILE...`", "`--godog.format=cucumber`",
                     "`--format json`", "`--cucumberjson`", "`proven`", "`contradicted`"):
            self.assertIn(name, added)


class FixRound1(Fixture):
    """Reports and feature files at the edges: a file without tests, a uri no path
    holds, results given twice, and a byte order mark."""

    WEB_REFUSED = ('Feature: Web only\n\n  Scenario: Open\n    Given a text\n'
                   '      """\n      never closed\n')

    def test_b1_a_feature_file_without_tests_is_named_by_its_uri(self):
        for name, text in (("no test", "Feature: Web only\n"),
                           ("refused by the reader", self.WEB_REFUSED)):
            with self.subTest(name):
                self.fixture(features=False)
                self.front("features: app/features, web/features")
                self.write("app/features/diag.feature", DIAG)
                self.write("web/features/diag.feature", text)
                self.write("web/r.json", json.dumps([{"uri": "features/diag.feature",
                                                       "elements": [
                    {"line": 7, "steps": [step("Then ", "it holds", 10, PASSED)]},
                    {"line": 15, "steps": [step("Then ", "it exits", 17,
                                                {"status": "failed"})]}]}]))
                code, out, err = self.run_cli("trace", "--results", "web/r.json")
                self.assertEqual(code, 0, out + err)
                self.assertIn("9.1   cited   app/features/diag.feature:7, :15\n", out)
                self.assertIn("trace: web/r.json: features/diag.feature:7 names no test\n"
                              "trace: web/r.json: features/diag.feature:15 names no test\n",
                              err)
                self.assertEqual(err.count("\n"), 2 if name == "no test" else 3, err)
                os.chdir(self.tmp)
                subprocess.run(["rm", "-rf", self.repo], check=True)

    def test_invalid_file_uri_is_one_refusal(self):
        self.fixture()
        for uri in ("file://[bad/diag.feature", "file:features/di\nag.feature",
                    "file:features/%ff.feature", "file://elsewhere/diag.feature",
                    "file://localhost:7/diag.feature", "file://other@localhost/diag.feature"):
            with self.subTest(uri=uri):
                given = self.report("bad.json", [{"uri": uri, "elements": [{"line": 7}]}])
                code, out, err = self.run_cli("trace", "--results", given)
                self.assertEqual(code, 2, out + err)
                self.assertNotIn("other@localhost", err)
                self.assertIn("invalid file URI", err)
                self.assertEqual(len(err.splitlines()), 1)

    def test_b2_a_uri_no_path_can_hold_is_one_note(self):
        self.fixture()
        for name, uri in (("a NUL", "/srv/a\u0000b/diag.feature"),
                          ("a lone surrogate", "/srv/\ud800/diag.feature"),
                          ("a relative NUL", "features/a\u0000b.feature")):
            with self.subTest(name):
                given = self.report("odd.json", json.dumps([{"uri": uri, "elements": [
                    {"line": 7, "steps": [step("Then ", "it holds", 8, PASSED)]}]}]).encode())
                code, out, err = self.run_cli("trace", "--results", given)
                self.assertEqual(code, 0, out + err)
                self.assertEqual(err.count("\n"), 1, err)
                self.assertIn("names no feature file read\n", err)
                self.assertNotIn("Traceback", out + err)

    def test_b3_a_uri_that_is_a_number_of_any_length_is_refused(self):
        self.fixture()
        for digits in (30, 31, 5000):
            with self.subTest(digits=digits):
                given = self.report("long.json", b'[{"uri": ' + b"7" * digits
                                    + b', "elements": [{"line": 7}]}]')
                said = self.refused("trace", "--results", given)
                self.assertIn(given + ": feature 1 holds no string uri", said)
                with self.assertRaises(Refusal):
                    cucumber.read(given)

    def test_b4_results_given_twice_reads_both_files(self):
        self.fixture()
        failed = self.report("fail.json", godog({15: "failed"}))
        passed = self.report("pass.json", godog())
        for first, second in ((failed, passed), (passed, failed)):
            with self.subTest(first=first):
                code, out, err = self.run_cli("trace", "--results", first, "--results", second)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("9.1   contradicted   features/diag.feature:7, :15 failed\n", out)

    def test_b5_a_feature_with_no_elements_key_holds_no_test(self):
        self.fixture()
        report = godog()
        unrun = {key: value for key, value in report[1].items() if key != "elements"}
        self.assertEqual(self.trace_of([unrun, report[0]]), (
            "4.1   cited   features/notes.feature:7, features/tags.feature:8, :13\n"
            "9.1   proven   features/diag.feature:7, :15\n"
            "3.1   retired by spec record 9; reversed by features/diag.feature:15\n"
            "stale: features/dumps.feature:4 cites 3.1\n", ""))
        self.assertEqual(cucumber.read(self.report("r.json", [unrun])), [])
        for value in (None, "", {}):
            with self.subTest(elements=value):
                with self.assertRaises(Refusal) as caught:
                    cucumber.read(self.report("r.json", [dict(unrun, elements=value)]))
                self.assertIn("feature 1 holds no list elements", str(caught.exception))

    def trace_of(self, value, *form):
        code, out, err = self.run_cli("trace", *form, "--results",
                                      self.report("r.json", value))
        self.assertEqual(code, 0, out + err)
        return out, err

    def test_n1_a_uri_is_written_on_one_line(self):
        self.fixture()
        for uri, shown in (("x\ntrace: forged line", "x\\u000atrace: forged line"),
                           ("x\x1b[2Jy", "x\\u001b[2Jy"), ("a\x7f\x85b", "a\\u007f\\u0085b"),
                           ("a b c\x00", "a\\u2028b\\u2029c\\u0000")):
            with self.subTest(uri=uri):
                _, err = self.trace_of([{"uri": uri, "elements": [{"line": 3}]}])
                self.assertEqual(err, "trace: ../runs/r.json: %s names no feature file read\n"
                                 % shown)
        _, err = self.trace_of([{"uri": "features/diag.feature\r", "elements": []},
                                {"uri": "features/diag.feature", "elements": [{"line": 8}]}])
        self.assertEqual(err, "trace: ../runs/r.json: features/diag.feature:8 names no test\n")
        self.write("app/features/e\x1b.feature", DIAG)
        self.write("web/features/e\x1b.feature", DIAG)
        self.front("features: app/features, web/features")
        said = self.refused("trace", "--results", self.report("r.json", [
            {"uri": "features/e\x1b.feature", "elements": [{"line": 7}]}]))
        self.assertIn("the uri features/e\\u001b.feature names 2 feature files", said)

    def test_n2_a_result_file_that_is_no_regular_file_is_refused(self):
        self.fixture()
        fifo = os.path.join(self.runs, "fifo.json")
        os.mkfifo(fifo)
        lib = os.path.dirname(os.path.dirname(os.path.abspath(spec.__file__)))
        done = subprocess.run([sys.executable, "-m", "spec", "trace",
                               "--results", "../runs/fifo.json"], cwd=self.repo,
                              env=dict(os.environ, PYTHONPATH=lib), capture_output=True,
                              text=True, timeout=scaled(scaled(5)))
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("../runs/fifo.json: not a regular file", done.stderr)
        for given in (self.runs, os.devnull):
            with self.subTest(given=given):
                said = self.refused("trace", "--results", given)
                self.assertIn(given + ": not a regular file", said)

    def test_n6_a_byte_order_mark_is_skipped(self):
        self.fixture()
        out, err = self.trace_of(b"\xef\xbb\xbf" + json.dumps(godog()).encode())
        self.assertIn("9.1   proven   features/diag.feature:7, :15\n", out)
        self.assertEqual(err, "")
        said = self.refused("trace", "--results", self.report(
            "r.json", b"\xef\xbb\xbf\xef\xbb\xbf" + json.dumps(godog()).encode()))
        self.assertIn("not JSON", said)


# The tests whose subject this store does not hold, each with its reason
for _class, _name, _why in (
        ('Readme', 'test_r5_the_readme_source_says_what_results_reads',
         "no subject here: the source's README source"),
        ('Unchanged', 'test_unchanged_a_format_1_ledger_exits_2',
         'no subject here: a format-1 ledger and init'),
):
    setattr(globals()[_class], _name,
            unittest.skip(_why)(getattr(globals()[_class], _name)))
