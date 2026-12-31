"""Packet sb3-adopt, the fold's two kinds: an `adopt` line read by its `as`, as the ledger
tool's fold reads an `accept`, an `import` and a `convert` line; the status `imported`; a
conversion read through `before` at a count below its convert line; and the lint's lines for
an `adopt` line that is no conversion or names another `as`. Library calls on a temp folder.
"""

import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "plugin", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from spec import record as rec  # noqa: E402
from spec import speclog  # noqa: E402

IMPORTED = ("---\nspec: 2\ntitle: Limits\nstatus: imported\narea: Queue\ndate: 2026-01-02\n"
            "source: adopted\nadr: 2\n---\n# Spec record 2: Limits\n\n## Statements\n"
            "- 2.0 The daemon keeps two limits: ten jobs, and one printer a job.\n")
CONVERTED = ("---\nspec: 2\ntitle: Limits\nstatus: accepted\narea: Queue\ndate: 2026-01-02\n"
             "source: adopted\nadr: 2\n---\n# Spec record 2: Limits\n\n## Statements\n"
             "- 2.1 `spoold` MUST queue at most ten jobs.\n"
             "- 2.2 `spoold` MUST send a job to one printer.\n\n## Coverage\n"
             "- 2.1 to 2.2: The daemon keeps two limits: ten jobs, and one printer a job.\n")


def adopt_line(number, text, kind, adds, retires=()):
    return {"event": "adopt", "spec": number, "date": "2026-01-02", "digest": rec.digest(text),
            "adds": list(adds), "retires": list(retires), "source": "adopted", "as": kind}


class TheFold(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="spec-fold-")
        self.addCleanup(shutil.rmtree, self.folder, True)

    def store(self, text, events):
        with open(os.path.join(self.folder, "0002-limits.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        with open(os.path.join(self.folder, speclog.LOG), "w", encoding="utf-8") as fh:
            fh.write("".join(speclog.line(event) + "\n" for event in events))
        return speclog.fold(self.folder)

    def test_an_adopt_line_keeps_the_packet_s_key_order(self):
        line = speclog.line(adopt_line(2, IMPORTED, "import", ["2.0"]))
        self.assertTrue(line.startswith('{"event":"adopt","spec":2,"date":"2026-01-02",'
                                        '"digest":"sha256:'), line)
        self.assertTrue(line.endswith('"adds":["2.0"],"retires":[],"source":"adopted",'
                                      '"as":"import"}'), line)

    def test_an_imported_record_reads_imported_while_its_whole_statement_is_in_force(self):
        state = self.store(IMPORTED, [adopt_line(2, IMPORTED, "import", ["2.0"])])
        self.assertEqual(state.status(2), "imported")
        self.assertEqual(sorted(state.live), ["2.0"])
        self.assertEqual(state.converted, {})
        self.assertEqual(speclog.lint(self.folder), [])

    def test_a_converted_record_removes_its_own_whole_statement_as_reworded(self):
        state = self.store(CONVERTED, [
            adopt_line(2, CONVERTED, "import", ["2.0"]),
            {"event": "milestone-open", "milestone": 0, "date": "2026-01-03", "title": "One"},
            adopt_line(2, CONVERTED, "convert", ["2.1", "2.2"], ["2.0"])])
        self.assertEqual(state.converted, {2: 3})
        self.assertEqual(state.status(2), "accepted")
        self.assertEqual(sorted(state.live), ["2.1", "2.2"])
        self.assertEqual(state.removed, {"2.0": ("rewords", None, 2)})
        self.assertEqual(state.reworded, {"2.0": {"2.1", "2.2"}})
        self.assertEqual(speclog.resolve("2.0", state), {"2.1", "2.2"})
        self.assertEqual(speclog.lint(self.folder), [])
        then = speclog.before(state, 2)
        self.assertEqual(then.live, {"2.0": (
            "The daemon keeps two limits: ten jobs, and one printer a job.", 2, "Queue")})
        self.assertEqual(then.status(2), "imported")
        self.assertEqual(sorted(speclog.before(state, 3).live), ["2.1", "2.2"])

    def test_a_second_adopt_line_that_is_no_conversion_and_an_unknown_as(self):
        text = IMPORTED.replace("status: imported", "status: accepted").replace(
            "- 2.0 The daemon keeps two limits: ten jobs, and one printer a job.",
            "- 2.1 `spoold` MUST queue at most ten jobs.")
        self.store(text, [adopt_line(2, text, "accept", ["2.1"]),
                          adopt_line(2, text, "accept", ["2.1"])])
        self.assertIn("log.jsonl:2: a second digest line for spec record 2, whose first is "
                      "line 1", speclog.lint(self.folder))
        self.store(text, [adopt_line(2, text, "merge", ["2.1"])])
        self.assertIn("log.jsonl:1: an adopt line's as is 'merge', not one of accept, import, "
                      "convert", speclog.lint(self.folder))

    def test_a_convert_line_with_no_import_before_it_converts_nothing(self):
        self.store(CONVERTED, [adopt_line(2, CONVERTED, "convert", ["2.1", "2.2"], ["2.0"])])
        self.assertIn("log.jsonl:1: a convert line for spec record 2, and no import line of "
                      "it comes before it", speclog.lint(self.folder))

    def test_an_adopt_line_with_no_as_is_unreadable(self):
        event = adopt_line(2, IMPORTED, "import", ["2.0"])
        del event["as"]
        with self.assertRaises(speclog.Unreadable):
            speclog.parse_event(1, speclog.line(event))

    def test_first_number_that_is_no_number_is_a_lint_problem(self):
        self.assertEqual(speclog.first_number_problems("---\nformat: spec/1\n"
                                                       "first-number: 12\n---\n"), [])
        self.assertEqual(speclog.first_number_problems("---\nformat: spec/1\n"
                                                       "first-number: 0\n---\n"),
                         ["SPEC.md: first-number holds '0', and it holds a number from 1 of "
                          "at most 9 digits"])


if __name__ == "__main__":
    unittest.main()
