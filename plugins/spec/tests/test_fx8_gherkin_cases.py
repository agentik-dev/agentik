"""The shared feature-file cases: `scripts/gherkin-lines.json`, vendored by the commons sync,
holds `.feature` texts with the tests this repo's reader takes from each. `gherkin.tests()` is
held to every case: for a case with no `reader_refused`, the tests it returns equal the case's
`tests` in count and order, each by its `line`, the lines of its data rows as `rows` and its tags
as `tags`; for a case with `reader_refused`, the reader refuses the text at that line. The key
`refused` is a runner's and is not read here. A file whose `schema` is not
`agentik.gherkin-lines/1`, or that holds no case, is refused.
"""

import copy
import json
import os
import unittest

from spec import gherkin
from tests.test_s2_intake import ROOT

CASES = os.path.join(ROOT, "scripts", "gherkin-lines.json")
SCHEMA = "agentik.gherkin-lines/1"


class BadCases(ValueError):
    """A case file this test does not read."""


def load(raw):
    """The cases of the file's text `raw`, refused where its schema is another or it has none."""
    doc = json.loads(raw)
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise BadCases("the case file's schema is not %s" % SCHEMA)
    cases = doc.get("cases")
    if not isinstance(cases, list) or not cases:
        raise BadCases("the case file holds no case")
    return cases


def mismatches(cases):
    """One line for each case the reader does not hold, naming the case's `id`."""
    found = []
    for case in cases:
        path = case["id"] + ".feature"
        try:
            got = gherkin.tests(path, case["text"])
        except gherkin.NotSubset as exc:
            if exc.line != case.get("reader_refused"):
                found.append("%s: the reader refused it at line %d (%s); the file says %s"
                             % (case["id"], exc.line, exc, case.get("reader_refused")))
            continue
        if "reader_refused" in case:
            found.append("%s: the reader took it; the file says it refuses it at line %d"
                         % (case["id"], case["reader_refused"]))
            continue
        given = [{"line": t.line, "rows": list(t.rows), "tags": list(t.tags)} for t in got]
        if given != case["tests"]:
            found.append("%s: the reader gave %s; the file says %s"
                         % (case["id"], json.dumps(given), json.dumps(case["tests"])))
    return found


def read_cases():
    with open(CASES, encoding="utf-8") as fh:
        return load(fh.read())


class TheSharedCases(unittest.TestCase):
    def test_the_reader_holds_every_case(self):
        cases = read_cases()
        self.assertEqual(len(cases), 23)
        self.assertEqual(len([c for c in cases if "reader_refused" in c]), 2)
        self.assertEqual(mismatches(cases), [])

    def test_one_line_changed_in_a_copy_fails_and_names_the_case(self):
        cases = copy.deepcopy(read_cases())
        case = next(c for c in cases if "reader_refused" not in c and c["tests"])
        case["tests"][0]["line"] += 1
        found = mismatches(cases)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith(case["id"] + ": the reader gave "), found[0])

    def test_a_refusal_at_another_line_fails_and_names_the_case(self):
        cases = copy.deepcopy(read_cases())
        case = next(c for c in cases if "reader_refused" in c)
        case["reader_refused"] += 1
        found = mismatches(cases)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith(case["id"] + ": the reader refused it at line "),
                        found[0])

    def test_another_schema_or_no_case_is_refused(self):
        for raw in ('{"schema": "agentik.gherkin-lines/2", "cases": [{"id": "x"}]}',
                    '{"cases": [{"id": "x"}]}', '[]',
                    '{"schema": "agentik.gherkin-lines/1", "cases": []}',
                    '{"schema": "agentik.gherkin-lines/1"}'):
            with self.subTest(raw=raw):
                with self.assertRaises(BadCases):
                    load(raw)


if __name__ == "__main__":
    unittest.main()
