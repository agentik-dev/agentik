"""scripts/gherkin-run (packet gr2-gherkin-run-cells): R1 a cell keeps a line feed its
escape made, R2 an escaped line feed after a row's last `|` is refused, R3 the kept line
feed reaches every reader of the cell, R4 one printed line a scenario. Parse cases run
in-process on the runner loaded as a module; the printed line also runs the runner, under
this interpreter, in a temp folder."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "gherkin-run"
PARITY = ROOT.parents[1] / "scripts" / "parity"

# Each character at which str.splitlines breaks, and the escape R4 prints for it.
BREAKS = {"\n": "\\n", "\x0b": "\\x0b", "\x0c": "\\x0c", "\r": "\\r", "\x1c": "\\x1c",
          "\x1d": "\\x1d", "\x1e": "\\x1e", "\x85": "\\x85", "\u2028": "\\u2028",
          "\u2029": "\\u2029"}


def load():
    """The runner as a module, its file read and run under a name of its own."""
    mod = types.ModuleType("gherkin_run_under_test")
    mod.__file__ = str(RUNNER)
    exec(compile(RUNNER.read_text(encoding="utf-8"), str(RUNNER), "exec"), mod.__dict__)
    return mod


def gherkin_pattern():
    """scripts/parity's GHERKIN pattern, read from its file."""
    match = re.search(r'^GHERKIN = re\.compile\(r"(.*)"\)$',
                      PARITY.read_text(encoding="utf-8"), re.M)
    assert match, "scripts/parity holds no GHERKIN pattern"
    return re.compile(match.group(1))


class Base(unittest.TestCase):
    def setUp(self):
        self.mod = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.top = os.path.realpath(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def cells(self, line):
        return self.mod._cells("f.feature", 1, line)

    def run_feature(self, text, uri="features/a.feature"):
        """(printed text, report feature, ok) of `text` run in-process."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            written, ok = self.mod.run_feature(self.mod.parse(uri, text), uri)
        return out.getvalue(), written, ok

    def run_tool(self, *args, py_flags=()):
        """The runner under this interpreter in the temp folder, its output as bytes; the
        environment holds no bytecode or optimize setting."""
        environ = dict(os.environ, HOME=self.top)
        for name in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX", "PYTHONOPTIMIZE"):
            environ.pop(name, None)
        cmd = [sys.executable] + list(py_flags) + [str(RUNNER)] + list(args)
        return subprocess.run(cmd, cwd=self.top, capture_output=True, env=environ,
                              timeout=30)


class CellTest(Base):
    """R1: a cell is trimmed of whitespace at its ends but keeps a line feed an escape made."""

    def test_an_escaped_line_feed_at_a_cell_end_is_kept(self):
        for line, want in [
                ("| x\\n |", ["x\n"]),
                ("| \\nx |", ["\nx"]),
                ("| \\n |", ["\n"]),
                ("| a \\n b |", ["a \n b"]),
                ("| CLAUDE.md\\n | docs/a.md\\n |", ["CLAUDE.md\n", "docs/a.md\n"]),
                ("|\tx\\n\t\u00a0|", ["x\n"]),
                ("| \\n\\nx\\n\\n |", ["\n\nx\n\n"])]:
            self.assertEqual(self.cells(line), want, line)

    def test_other_cells_read_as_before(self):
        for line, want in [
                ("|  x  |", ["x"]),
                ("| x\\\\n |", ["x\\n"]),
                ("| a \\| b | c\\\\d | e\\nf |", ["a | b", "c\\d", "e\nf"]),
                ("|\t\u3000x y\u00a0\t| |", ["x y", ""]),
                ("| \\t |", ["\\t"]),
                ("||", [""])]:
            self.assertEqual(self.cells(line), want, line)

    def test_a_parsed_table_keeps_the_line_feed(self):
        feature = self.mod.parse("f.feature", (
            "Feature: f\n  Scenario: s\n    Given a file\n"
            "      | name       | body |\n"
            "      | CLAUDE.md\\n | x\\n  |\n"))
        rows = feature["scenarios"][0]["steps"][0]["rows"]
        self.assertEqual(rows, [["name", "body"], ["CLAUDE.md\n", "x\n"]])


class RowEndTest(Base):
    """R2: an escaped line feed after a row's last `|` is refused; whitespace passes."""

    SENTENCE = "The table row does not end with `|`."

    def test_an_escaped_line_feed_after_the_last_bar_is_refused(self):
        for line in ("| a | \\n", "| a |\\n", "| a |\t\\n\t", "| a | \\n\\n"):
            with self.assertRaises(self.mod.Refused) as caught:
                self.mod._cells("f.feature", 7, line)
            self.assertEqual(str(caught.exception), "f.feature:7: " + self.SENTENCE, line)

    def test_whitespace_after_the_last_bar_passes(self):
        for line in ("| a |", "| a | ", "| a |\t \u00a0"):
            self.assertEqual(self.cells(line), ["a"], line)

    def test_the_refusal_names_its_line_and_exits_2_before_any_step_runs(self):
        self.write("features/steps/steps.py",
                   "open(%r, 'w').close()\n" % os.path.join(self.top, "loaded.txt"))
        path = self.write("features/b.feature", (
            "Feature: f\n  Scenario: s\n    Given a file\n"
            "      | name |\n      | CLAUDE.md | \\n\n"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = self.mod._run_direct(
                ["--steps", os.path.join(self.top, "features/steps"), path])
        self.assertEqual(code, 2)
        self.assertEqual(err.getvalue(), "gherkin-run: %s:5: %s\n"
                         % (os.path.relpath(path), self.SENTENCE))
        self.assertFalse(os.path.exists(os.path.join(self.top, "loaded.txt")))


class ReaderTest(Base):
    """R3: the kept line feed reaches ctx.table, an outline's <name> in step text, doc
    string, table cells and scenario name, and the report's cells and element name."""

    def test_every_reader_gets_the_line_feed(self):
        seen = []

        def sees(ctx, value):
            seen.append({"value": value, "table": ctx.table, "text": ctx.text})

        self.mod.STEPS.append((re.compile(r"(?s)the step sees (.*)"), sees))
        printed, written, ok = self.run_feature(
            "Feature: f\n"
            "  Scenario: plain\n"
            "    Given the step sees a table\n"
            "      | CLAUDE.md\\n |\n"
            "  Scenario Outline: named <v>\n"
            "    Given the step sees <v>\n"
            "      | <v> | k<v> |\n"
            "    And the step sees <v>\n"
            '      """\n'
            "      say <v>\n"
            '      """\n'
            "    Examples:\n"
            "      | v    |\n"
            "      | x\\n  |\n")
        self.assertTrue(ok, printed)
        self.assertEqual(seen, [
            {"value": "a table", "table": [["CLAUDE.md\n"]], "text": None},
            {"value": "x\n", "table": [["x\n", "kx\n"]], "text": None},
            {"value": "x\n", "table": None, "text": "say x\n"}])
        elements = [e for e in written["elements"] if e["type"] == "scenario"]
        self.assertEqual([e["name"] for e in elements], ["plain", "named x\n"])
        self.assertEqual(elements[0]["steps"][0]["rows"], [{"cells": ["CLAUDE.md\n"]}])
        self.assertEqual(elements[1]["steps"][0]["name"], "the step sees x\n")
        self.assertEqual(elements[1]["steps"][0]["rows"], [{"cells": ["x\n", "kx\n"]}])
        self.assertEqual(elements[1]["steps"][1]["doc_string"]["value"], "say x\n")


class PrintedLineTest(Base):
    """R4: each line-breaking character of a printed name is printed as its escape; the
    report keeps the real characters; one printed line a scenario."""

    def test_each_line_break_is_printed_as_its_escape(self):
        self.mod.STEPS.append((re.compile(r"ok"), lambda ctx: None))
        titles = [c for c in BREAKS if c != "\n"]
        text = "Feature: f\n" + "".join(
            "  Scenario: a%sb\n    Given ok\n" % c for c in titles) + (
            "  Scenario: t\tq\\n\x1fz\n    Given ok\n"
            "  Scenario Outline: o <v>\n    Given ok\n"
            "    Examples:\n      | v |\n      | x\\ny\\n |\n")
        printed, written, ok = self.run_feature(text)
        self.assertTrue(ok, printed)
        lines = printed.split("\n")
        self.assertEqual(lines[-1], "")
        want = ["features/a.feature:%d passed a%sb" % (2 + 2 * i, BREAKS[c])
                for i, c in enumerate(titles)]
        n = 2 + 2 * len(titles)
        want += ["features/a.feature:%d passed t\tq\\n\x1fz" % n,
                 "features/a.feature:%d passed o x\\ny\\n" % (n + 6)]
        self.assertEqual(lines[:-1], want)
        names = [e["name"] for e in written["elements"]]
        self.assertEqual(names, ["a%sb" % c for c in titles] + ["t\tq\\n\x1fz", "o x\ny\n"])

    def test_parity_counts_one_line_a_scenario(self):
        self.write("features/steps/steps.py",
                   "from gherkin_run import step\n\n\n@step(r'ok')\ndef ok(ctx):\n    pass\n")
        self.write("features/a.feature", (
            "Feature: f\n"
            "  Scenario: a\u2028features/fake.feature:9 passed b\n    Given ok\n"
            "  Scenario Outline: <v>\n    Given ok\n"
            "    Examples:\n      | v |\n"
            "      | x\\nfeatures/fake.feature:1 passed y |\n"))
        p = self.run_tool("--out", "out/report.json", "features")
        out = p.stdout.decode("utf-8")
        self.assertEqual(p.returncode, 0, out + p.stderr.decode("utf-8", "replace"))
        self.assertEqual(out.splitlines(), [
            "features/a.feature:2 passed a\\u2028features/fake.feature:9 passed b",
            "features/a.feature:8 passed x\\nfeatures/fake.feature:1 passed y"])
        pattern = gherkin_pattern()
        self.assertEqual(sum(1 for line in out.splitlines() if pattern.match(line)), 2)
        with open(os.path.join(self.top, "out/report.json"), encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertEqual([e["name"] for e in report[0]["elements"]], [
            "a\u2028features/fake.feature:9 passed b",
            "x\nfeatures/fake.feature:1 passed y"])


if __name__ == "__main__":
    unittest.main()
