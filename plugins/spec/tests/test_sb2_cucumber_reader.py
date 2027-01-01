"""d49 (design d44 section 6): the Gherkin subset reader, `spec.gherkin`, and the
Cucumber JSON result reader, `spec.cucumber`, as a library. Each method's name carries
its acceptance row (`-k r1` to `-k r6`). Every feature file and report is written here for
the design's made-up daemon, spoold; no file of another project is copied."""

import json
import os
import shutil
import tempfile
import unittest

from spec import cucumber, gherkin
from spec.store import Refusal

HERE = os.path.dirname(os.path.abspath(__file__))
DIAG = os.path.join(HERE, "fixtures", "sb2", "diag.feature")
ROOT = "/work/spoold"
URI = "features/limits.feature"

LIMITS = """@milestone-2
Feature: Spool limits

  @adr-4.1
  Scenario Outline: A job over the limit is refused
    Given spoold runs with max_jobs <max>
    When <n> jobs are queued
    Then the reply is "<reply>"

    @pending
    Examples: built later
      | max | n | reply |
      | 1   | 2 | full  |
      | 2   | 3 | full  |

    @adr-4.2
    Examples:
      | max | n | reply |
      | 5   | 1 | ok    |

  Scenario Outline: No table at all
    Given spoold runs

  Scenario Outline: An empty table
    Given spoold runs with <x>

    Examples:
      | x |
"""


def read_diag():
    with open(DIAG, encoding="utf-8") as handle:
        return gherkin.tests("features/diag.feature", handle.read())


def one_sentence(test, exc):
    text = str(exc)
    test.assertTrue(text.endswith("."), text)
    test.assertNotIn(". ", text)
    test.assertNotIn("\n", text)


class Subset(unittest.TestCase):
    """Rows 1 to 3: the tests of one feature text, and what the subset refuses."""

    def test_r1_diag_feature_gives_its_two_scenarios(self):
        found = read_diag()
        self.assertEqual([(t.line, t.end, t.outline, t.rows) for t in found],
                         [(7, 10, None, ()), (15, 17, None, ())])
        self.assertEqual(found[0].tags, ("@adr-9.1", "@milestone-2"))
        self.assertEqual(found[1].tags, ("@adr-9", "@milestone-2", "@reverses-adr-3.1"))
        self.assertEqual(found[0].name, "A UID outside the list is refused")
        self.assertEqual(found[0].path, "features/diag.feature")

    def test_r1_each_table_is_a_test_with_its_own_tags_and_rows(self):
        found = gherkin.tests(URI, LIMITS)
        first, second = found[0], found[1]
        self.assertEqual((first.line, first.outline, first.end, first.rows), (11, 5, 19, (13, 14)))
        self.assertEqual(first.tags, ("@adr-4.1", "@milestone-2", "@pending"))
        self.assertEqual(first.name, "A job over the limit is refused / built later")
        self.assertEqual((second.line, second.outline, second.end, second.rows), (17, 5, 19, (19,)))
        self.assertEqual(second.tags, ("@adr-4.1", "@adr-4.2", "@milestone-2"))

    def test_r1_an_outline_with_no_table_is_one_test_and_an_empty_table_none(self):
        found = gherkin.tests(URI, LIMITS)
        self.assertEqual([t.line for t in found], [11, 17, 21])
        self.assertEqual((found[2].outline, found[2].end, found[2].rows), (None, 22, ()))
        self.assertEqual(found[2].tags, ("@milestone-2",))

    def test_r2_every_keyword_and_synonym_is_read(self):
        text = "\n".join([
            "# a comment before the header",                 # 1
            "# language: en",                                # 2
            "@f",                                            # 3
            "Feature: spool",                                # 4
            "  Background:",                                 # 5
            "    Given spoold runs",                         # 6
            "  @r",                                          # 7
            "  Rule: one",                                   # 8
            "    Background:",                               # 9
            "      Given a queue",                           # 10
            "    Scenario: plain",                           # 11
            "      Given x",                                 # 12
            "    # a comment inside",                        # 13
            "    @e",                                        # 14
            "    Example: synonym",                          # 15
            "      Given y",                                 # 16
            "    Scenario Outline: outline",                 # 17
            "      Given <a>",                               # 18
            "      Examples:",                               # 19
            "        | a |",                                 # 20
            "        | 1 |",                                 # 21
            "    Scenario Template: template",               # 22
            "      Given <a>",                               # 23
            "      @s",                                      # 24
            "      Scenarios:",                              # 25
            "        | a |",                                 # 26
            "        | 2 |",                                 # 27
        ])
        found = gherkin.tests("x.feature", text)
        self.assertEqual([(t.line, t.outline, t.rows) for t in found],
                         [(11, None, ()), (15, None, ()), (19, 17, (21,)), (25, 22, (27,))])
        self.assertEqual(found[1].tags, ("@e", "@f", "@r"))
        self.assertEqual(found[3].tags, ("@f", "@r", "@s"))
        for word in ("Business Need", "Ability"):
            found = gherkin.tests("x.feature", "@f\n%s: spool\n  Scenario: a\n    Given x\n" % word)
            self.assertEqual([(t.line, t.tags) for t in found], [(3, ("@f",))])

    def test_r2_a_language_header_other_than_en_is_refused_with_its_line(self):
        with self.assertRaises(gherkin.NotEnglish) as caught:
            gherkin.tests("fr.feature", "# hello\n# language: fr\nFonctionnalité: x\n")
        self.assertEqual((caught.exception.path, caught.exception.line), ("fr.feature", 2))
        self.assertIsInstance(caught.exception, gherkin.NotSubset)
        one_sentence(self, caught.exception)

    def test_r2_an_open_doc_string_and_a_dangling_tag_are_refused_with_a_line(self):
        cases = [
            ("Feature: f\n  Scenario: a\n    Given x\n      \"\"\"\n      text\n", 4),
            ("Feature: f\n  Scenario: a\n    Given x\n  @late\n", 4),
            ("Feature: f\n  Scenario: a\n    Given x\n  @a b\n  Scenario: b\n", 4),
            ("text before the feature\nFeature: f\n", 1),
            ("@t\nFeature: f\n  @b\n  Background:\n    Given x\n", 3),
        ]
        for text, line in cases:
            with self.subTest(text=text):
                with self.assertRaises(gherkin.NotSubset) as caught:
                    gherkin.tests("bad.feature", text)
                self.assertNotIsInstance(caught.exception, gherkin.NotEnglish)
                self.assertEqual((caught.exception.path, caught.exception.line),
                                 ("bad.feature", line))
                one_sentence(self, caught.exception)

    def test_r2_a_doc_string_holding_a_title_adds_no_test(self):
        text = ("Feature: f\n  Scenario: a\n    Given a note\n      ```\n"
                "      Scenario: inside\n      @tag\n      ```\n    Then x\n")
        found = gherkin.tests("x.feature", text)
        self.assertEqual([(t.line, t.end, t.tags) for t in found], [(2, 8, ())])

    def test_r3_a_hash_inside_a_tag_is_part_of_the_tag(self):
        text = "Feature: f\n  @spool#2 #a note\n  Scenario: a\n    Given x\n"
        self.assertEqual(gherkin.tests("x.feature", text)[0].tags, ("@spool#2",))

    def test_r3_examples_text_in_a_rule_description_is_description(self):
        text = "Feature: f\n  Rule: r\n  Examples: below follow\n  Scenario: s\n    Given x\n"
        self.assertEqual([(t.line, t.outline) for t in gherkin.tests("x.feature", text)],
                         [(4, None)])

    def test_r3_title_text_in_a_scenario_description_keeps_the_feature_tags(self):
        text = "@ft\nFeature: f\n  Scenario: a\n    Feature: text\n  Scenario: b\n    Given x\n"
        found = gherkin.tests("x.feature", text)
        self.assertEqual([(t.line, t.tags) for t in found], [(3, ("@ft",)), (5, ("@ft",))])

    def test_r3_a_fence_line_in_a_description_opens_no_doc_string(self):
        text = 'Feature: f\n  """ a quote\n  @t\n  Scenario: s\n    Given x\n'
        self.assertEqual([(t.line, t.tags) for t in gherkin.tests("x.feature", text)],
                         [(4, ("@t",))])

    def test_r3_the_feature_synonyms_give_their_tags_to_every_scenario(self):
        for word in ("Ability", "Business Need"):
            text = "@f\n%s: f\n  Scenario: a\n    Given x\n  Scenario: b\n    Given y\n" % word
            self.assertEqual([t.tags for t in gherkin.tests("x.feature", text)],
                             [("@f",), ("@f",)])


def step(status):
    return {"keyword": "Given ", "name": "x", "result": {"status": status}}


def hook(status):
    return {"match": {"location": "hooks.js:1"}, "result": {"status": status}}


SHAPES = {
    # uri and line on each element; an outline row at its own line; godog's ambiguous
    "uri and line": [{"uri": URI, "elements": [
        {"type": "scenario", "line": 4, "steps": [step("passed"), step("passed")]},
        {"type": "scenario", "line": 9, "steps": [step("passed"), step("failed"), step("skipped")]},
        {"type": "scenario", "line": 15, "steps": [step("ambiguous")]},
    ]}],
    # a separate background element before each scenario, and hooks
    "background and hooks": [{"uri": URI, "elements": [
        {"type": "background", "line": 2, "steps": [step("passed")]},
        {"type": "scenario", "line": 4, "before": [hook("passed")],
         "steps": [step("passed"), step("passed")], "after": [hook("passed")]},
        {"type": "background", "line": 2, "steps": [step("passed")]},
        {"type": "scenario", "line": 9, "steps": [step("passed")], "after": [hook("failed")]},
        {"type": "background", "line": 2, "steps": [step("passed")]},
        {"type": "scenario", "line": 15, "steps": [step("passed"), step("ambiguous")]},
    ]}],
    # location as path:line on the feature and each element, no uri and no line
    "location": [{"location": URI + ":1", "elements": [
        {"type": "scenario", "location": URI + ":4", "status": "passed",
         "steps": [step("passed"), step("passed")]},
        {"type": "scenario", "location": URI + ":9", "status": "failed",
         "steps": [step("failed"), {"keyword": "Then ", "name": "y"}]},
        {"type": "scenario_outline", "location": URI + ":15", "status": "failed",
         "steps": [step("ambiguous")]},
    ]}],
}


class Report(unittest.TestCase):
    """Rows 4 and 5: a Cucumber JSON report, and one test's status from it."""

    def read(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            return cucumber.read(path)

    def test_r4_three_runner_shapes_read_to_the_same_results(self):
        want = [cucumber.Result(URI, 4, True), cucumber.Result(URI, 9, False),
                cucumber.Result(URI, 15, False)]
        for name, report in SHAPES.items():
            with self.subTest(shape=name):
                self.assertEqual(self.read(json.dumps(report)), want)

    def test_r4_every_nonpassing_status_fails(self):
        elements = [{"type": "scenario", "line": n, "steps": [step("passed"), step(status)]}
                    for n, status in ((3, "skipped"), (5, "pending"), (7, "undefined"))]
        elements.append({"type": "scenario", "line": 9, "steps": []})
        elements.append({"type": "scenario", "line": 11, "before": [hook("passed")]})
        elements.append({"type": "scenario", "line": 13, "steps": [step("passed")],
                         "before": [hook("skipped")]})
        report = json.dumps([{"uri": URI, "elements": elements}])
        self.assertEqual([(r.line, r.passed) for r in self.read(report)],
                         [(3, False), (5, False), (7, False), (9, False),
                          (11, False), (13, False)])

    def test_r4_text_that_is_not_an_array_of_features_is_unreadable(self):
        for text in ('{"uri": "a.feature"}', "not json", '[{"elements": [{"line": 3}]}]',
                     '[{"uri": "a.feature", "elements": [{"steps": []}]}]', "[1]"):
            with self.subTest(text=text):
                with self.assertRaises(Refusal) as caught:
                    self.read(text)
                self.assertIn("report.json:", str(caught.exception))

    def test_r4_every_shape_the_reader_does_not_expect_is_unreadable(self):
        """Review 1, finding 1: no exception but Refusal leaves the reader for text."""
        def report(**element):
            return json.dumps([{"uri": URI, "elements": [dict({"line": 3}, **element)]}])
        shapes = {
            "steps not a list": report(steps=5),
            "before not a list": report(steps=[], before=True),
            "after not a list": report(steps=[], after={"result": {}}),
            "a step not an object": report(steps=[5]),
            "a hook not an object": report(steps=[step("passed")], after=["passed"]),
            "a step's hooks not a list": report(steps=[dict(step("passed"), before=1)]),
            "a step's hook not an object": report(steps=[dict(step("passed"), after=[None])]),
            "a result not an object": report(steps=[{"keyword": "Given ", "result": "passed"}]),
            "a status not a string": report(steps=[{"result": {"status": 1}}]),
            "a uri not a string": json.dumps([{"uri": 7, "elements": [{"line": 3}]}]),
            "nested past the parser's depth": "[" * 100000 + "]" * 100000,
        }
        for name, text in shapes.items():
            with self.subTest(shape=name):
                with self.assertRaises(Refusal) as caught:
                    self.read(text)
                self.assertIn("report.json:", str(caught.exception))

    def test_r4_a_failed_background_fails_the_next_element(self):
        """Note 11, in the shape Cucumber.js writes."""
        report = json.dumps([{"uri": URI, "elements": [
            {"type": "background", "line": 2, "steps": [step("failed")]},
            {"type": "scenario", "line": 4, "steps": [step("skipped"), step("skipped")]},
            {"type": "scenario", "line": 9, "steps": [step("passed")]},
            {"type": "background", "line": 2, "steps": [step("passed"), step("skipped")]},
            {"type": "scenario", "line": 12, "steps": [step("passed")]},
            {"type": "background", "line": 2, "steps": [step("passed")],
             "after": [hook("ambiguous")]},
        ]}, {"uri": "features/next.feature", "elements": [
            {"type": "scenario", "line": 3, "steps": [step("passed")]},
        ]}])
        self.assertEqual([(r.line, r.passed) for r in self.read(report)],
                         [(4, False), (9, True), (12, False), (3, True)])

    def test_r4_a_null_line_is_read_from_the_location(self):
        """Review 1, note 5: `"line": null` reads as a line that is absent."""
        report = json.dumps([{"elements": [{"line": None, "location": URI + ":3",
                                            "steps": [step("passed")]}]}])
        self.assertEqual(self.read(report), [cucumber.Result(URI, 3, True)])

    def test_r4_a_location_in_another_file_than_the_uri_is_refused(self):
        """A line read from a location that names another file is no line of the uri."""
        report = json.dumps([{"uri": "a.feature", "elements": [
            {"location": "b.feature:9", "steps": [step("passed")]}]}])
        with self.assertRaises(Refusal) as caught:
            self.read(report)
        for words in ("feature 1, element 1", "b.feature", "a.feature"):
            self.assertIn(words, str(caught.exception))

    def test_r4_a_location_in_the_uri_file_by_another_spelling_is_read(self):
        for uri, where in ((URI, "./" + URI), ("./" + URI, URI),
                           (URI, URI.replace("/", "\\")),
                           (ROOT + "/" + URI, "file:" + ROOT + "/" + URI)):
            with self.subTest(uri=uri, location=where):
                report = json.dumps([{"uri": uri, "elements": [
                    {"location": where + ":4", "steps": [step("passed")]}]}])
                self.assertEqual(self.read(report), [cucumber.Result(uri, 4, True)])

    def refused(self, uri, where, folder=None):
        """The report of one element, `where` its location and no line, read from
        `folder`, is refused for a location in another file than `uri`."""
        report = json.dumps([{"uri": uri, "elements": [
            {"location": where + ":3", "steps": [step("passed")]}]}])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(folder or tmp, "report.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(report)
            with self.assertRaises(Refusal) as caught:
                cucumber.read(path)
        self.assertIn("in another file than the uri", str(caught.exception))

    def tree(self, *names):
        """A folder holding the feature files `names`, each with a scenario at line 3."""
        top = os.path.realpath(tempfile.mkdtemp(prefix="sb2-"))
        self.addCleanup(shutil.rmtree, top)
        for name in names:
            os.makedirs(os.path.dirname(os.path.join(top, name)), exist_ok=True)
            with open(os.path.join(top, name), "w", encoding="utf-8") as handle:
                handle.write("Feature: f\n\n  Scenario: s\n    Given a\n")
        return top

    def test_r4_a_relative_name_against_an_absolute_one_is_refused(self):
        """Review 2 of pile B, finding 1: a relative name and an absolute one with
        the same last components are never taken as one file."""
        top = self.tree("other/b.feature", "x/b.feature")
        for uri, where, folder in (
                ("b.feature", os.path.join(top, "x", "b.feature"), "other"),
                (os.path.join(top, "other", "b.feature"), "b.feature", "x"),
                ("b.feature", "/elsewhere/b.feature", "other"),
                ("file://" + ROOT + "/" + URI, URI, None),
                (URI, ROOT + "/" + URI, None)):
            with self.subTest(uri=uri, location=where):
                self.refused(uri, where, folder and os.path.join(top, folder))

    def test_r4_two_absolute_names_of_two_files_are_refused(self):
        top = self.tree("other/b.feature", "x/b.feature")
        self.refused(os.path.join(top, "x", "b.feature"),
                     os.path.join(top, "other", "b.feature"), top)
        self.refused(ROOT + "/x/b.feature", ROOT + "/other/b.feature")

    def test_r4_an_absolute_name_no_file_system_can_hold_is_refused(self):
        self.refused(ROOT + "/a\x00.feature", ROOT + "/a\x00.feature")

    def test_r4_two_relative_names_with_no_components_are_refused(self):
        self.refused(".", "./")

    def test_r4_two_absolute_names_of_one_file_by_a_linked_folder_are_read(self):
        top = self.tree("real/b.feature")
        os.symlink(os.path.join(top, "real"), os.path.join(top, "link"))
        uri = os.path.join(top, "link", "b.feature")
        report = json.dumps([{"uri": uri, "elements": [
            {"location": os.path.join(top, "real", "b.feature") + ":3",
             "steps": [step("passed")]}]}])
        path = os.path.join(top, "report.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(report)
        self.assertEqual(cucumber.read(path), [cucumber.Result(uri, 3, True)])

    def test_r4_with_no_uri_the_location_gives_path_and_line(self):
        report = json.dumps([{"elements": [
            {"location": "b.feature:9", "steps": [step("passed")]}]}])
        self.assertEqual(self.read(report), [cucumber.Result("b.feature", 9, True)])

    def test_r4_an_element_line_ignores_the_location(self):
        report = json.dumps([{"uri": "a.feature", "elements": [
            {"line": 4, "location": "b.feature:9", "steps": [step("passed")]}]}])
        self.assertEqual(self.read(report), [cucumber.Result("a.feature", 4, True)])

    def status(self, test, found):
        test = test._replace(path=os.path.join(ROOT, test.path))
        states, _ = cucumber.outcomes([test], [(os.path.join(ROOT, "report.json"), found)])
        return states.get((test.path, test.line))

    def test_r5_a_plain_scenario_passed_failed_and_absent(self):
        first = read_diag()[0]
        for uri, line, passed, want in (("features/diag.feature", 7, True, "passed"),
                                        ("features/diag.feature", 7, False, "failed"),
                                        ("features/diag.feature", 15, True, None),
                                        ("features/other.feature", 7, True, None)):
            with self.subTest(uri=uri, line=line, passed=passed):
                self.assertEqual(self.status(first, [cucumber.Result(uri, line, passed)]), want)

    def test_r5_a_table_by_its_row_lines(self):
        table = gherkin.tests(URI, LIMITS)[0]
        for rows, want in (([(13, True), (14, True)], "passed"),
                           ([(13, True), (14, False)], "failed"),
                           ([(13, True)], None), ([(19, True)], None)):
            with self.subTest(rows=rows):
                found = [cucumber.Result(URI, *row) for row in rows]
                self.assertEqual(self.status(table, found), want)

    def test_r5_an_outline_line_counts_for_each_table_and_failure_wins(self):
        tables = gherkin.tests(URI, LIMITS)[:2]
        passed = [cucumber.Result(URI, 5, True)] * 3
        failed = passed[:2] + [cucumber.Result(URI, 5, False)]
        for table in tables:
            self.assertEqual(self.status(table, passed), "passed")
            self.assertEqual(self.status(table, failed), "failed")

    def test_r5_a_relative_and_an_absolute_uri_both_match(self):
        relative = gherkin.tests(URI, LIMITS)[2]
        absolute = gherkin.tests(os.path.join(ROOT, URI), LIMITS)[2]
        for uri in (URI, os.path.join(ROOT, URI), "./" + URI):
            for test in (relative, absolute):
                with self.subTest(uri=uri, path=test.path):
                    self.assertEqual(self.status(test, [cucumber.Result(uri, 21, True)]), "passed")


class Folder(unittest.TestCase):
    """Row 6: every feature file below a folder, a refused file one problem line."""

    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="d49-")
        self.addCleanup(shutil.rmtree, self.top)
        self.folder = os.path.join(self.top, "features")
        os.makedirs(os.path.join(self.folder, "deep"))

    def put(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_r6_a_refused_file_is_one_problem_and_the_others_are_read(self):
        shutil.copy(DIAG, os.path.join(self.folder, "diag.feature"))
        self.put("deep/limits.feature", LIMITS)
        refused = self.put("fr.feature", "# language: fr\nFonctionnalité: x\n")
        self.put("notes.txt", "Feature: not read\n  Scenario: a\n")
        found, problems = gherkin.read_folder(self.folder)
        self.assertEqual([(os.path.relpath(t.path, self.folder), t.line) for t in found],
                         [("deep/limits.feature", 11), ("deep/limits.feature", 17),
                          ("deep/limits.feature", 21), ("diag.feature", 7),
                          ("diag.feature", 15)])
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith(refused + ":1: "), problems[0])

    def test_r6_a_link_that_leaves_the_folder_is_not_followed(self):
        outside = os.path.join(self.top, "outside")
        os.makedirs(outside)
        with open(os.path.join(outside, "away.feature"), "w", encoding="utf-8") as handle:
            handle.write("Feature: away\n  Scenario: a\n    Given x\n")
        os.symlink(os.path.join(outside, "away.feature"), os.path.join(self.folder, "away.feature"))
        os.symlink(outside, os.path.join(self.folder, "deep", "out"))
        shutil.copy(DIAG, os.path.join(self.folder, "diag.feature"))
        found, problems = gherkin.read_folder(self.folder)
        self.assertEqual([os.path.basename(t.path) for t in found], ["diag.feature"] * 2)
        self.assertEqual(problems, [])

    def test_r6_a_subfolder_that_cannot_be_listed_is_one_problem(self):
        """Review 1, finding 2: the files beside it are still read."""
        shutil.copy(DIAG, os.path.join(self.folder, "diag.feature"))
        locked = os.path.join(self.folder, "deep")
        self.put("deep/limits.feature", LIMITS)
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o700)
        found, problems = gherkin.read_folder(self.folder)
        self.assertEqual([os.path.basename(t.path) for t in found], ["diag.feature"] * 2)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith(locked + ":1: "), problems[0])

    def test_r6_a_folder_absent_or_not_a_folder_is_one_problem(self):
        """Note 10."""
        plain = self.put("diag.feature", "Feature: f\n")
        for folder in (os.path.join(self.top, "absent"), plain):
            with self.subTest(folder=folder):
                found, problems = gherkin.read_folder(folder)
                self.assertEqual(found, [])
                self.assertEqual(len(problems), 1)
                self.assertTrue(problems[0].startswith(folder + ":1: "), problems[0])

    def test_r6_an_unreadable_file_names_its_line(self):
        path = os.path.join(self.folder, "latin.feature")
        with open(path, "wb") as handle:
            handle.write(b"Feature: f\n  Scenario: caf\xe9\n")
        found, problems = gherkin.read_folder(self.folder)
        self.assertEqual(found, [])
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith(path + ":2: "), problems[0])


if __name__ == "__main__":
    unittest.main()
