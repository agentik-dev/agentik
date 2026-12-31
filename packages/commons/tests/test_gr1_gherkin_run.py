"""scripts/gherkin-run (packet gr1-gherkin-run): the standard-library runner of feature
files. R1 the file and its usage, R2 the subset and its refusals before any step runs, R3
the Cucumber JSON report as agentik-spec's trace reads it (a feature's `uri`, each
element's `line` and `type`, each step's `result.status`), R4 the steps and their
context, R5 the shared case file `scripts/gherkin-lines.json`. Each feature and steps file
is written by the test under a temp folder; the runner runs under this interpreter."""
import ast
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "gherkin-run"
CASES = ROOT / "scripts" / "gherkin-lines.json"


def load():
    """The runner as a module, its file read and run under a name of its own."""
    mod = types.ModuleType("gherkin_run_under_test")
    mod.__file__ = str(RUNNER)
    exec(compile(RUNNER.read_text(encoding="utf-8"), str(RUNNER), "exec"), mod.__dict__)
    return mod


STEPS = r'''
import json
import os

from gherkin_run import step


def mark(word):
    with open("ran.txt", "a") as fh:
        fh.write(word + "\n")


@step(r"a widget")
def widget(ctx):
    mark("widget")
    if os.environ.get("BREAK") == "background":
        raise AssertionError("the background breaks")


@step(r"it is painted (red|blue)")
def painted(ctx, colour):
    mark("paint " + colour)
    ctx.colour = colour


@step(r"it is (red|blue)")
def check(ctx, colour):
    mark("check " + colour)
    assert ctx.colour == colour
    assert os.environ.get("BREAK") != colour, "broken on " + colour


@step(r"the step sees its argument")
def argument(ctx):
    with open("argument.json", "a") as fh:
        fh.write(json.dumps({"table": ctx.table, "text": ctx.text}) + "\n")


@step(r"a cleanup named (\w+)")
def cleanup(ctx, name):
    def done():
        mark("cleanup " + name)
        if name.startswith("bad"):
            raise RuntimeError("the cleanup " + name + " breaks")
    ctx.cleanup(done)


@step(r"the scenario fails")
def fails(ctx):
    raise AssertionError("as written")
'''

WIDGETS = """@feat
Feature: Widgets
  A description line.

  Background:
    Given a widget

  @plain
  Scenario: a plain widget
    When it is painted red
    Then it is red

  @outline
  Scenario Outline: a <colour> widget
    When it is painted <colour>
    Then it is <colour>

    @first
    Examples:
      | colour |
      | red    |

    @second
    Examples: more
      | colour |
      | blue   |
      | red    |
"""

LINES = [5, 9, 5, 21, 5, 26, 5, 27]
TYPES = ["background", "scenario"] * 4
VALID = "Feature: first\n  Scenario: runs\n    Given a widget\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.top = os.path.realpath(self.tmp.name)
        self.write("features/steps/steps.py", STEPS)

    def write(self, rel, text):
        path = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def run_tool(self, *args, **env):
        environ = dict(os.environ, HOME=self.top, PYTHONDONTWRITEBYTECODE="1")
        environ.pop("BREAK", None)
        environ.update(env)
        return subprocess.run([sys.executable, str(RUNNER)] + list(args), cwd=self.top,
                              capture_output=True, text=True, env=environ, timeout=60)

    def read(self, rel):
        with open(os.path.join(self.top, rel), encoding="utf-8") as fh:
            return fh.read()

    def report(self, rel="out/report.json"):
        return json.loads(self.read(rel))

    def ran(self):
        path = os.path.join(self.top, "ran.txt")
        return self.read("ran.txt").splitlines() if os.path.exists(path) else []


class FileTest(Base):
    """R1: one stdlib file at the floor, its usage and its help."""

    def test_steps_can_share_a_fixture_by_module_name(self):
        runner = load()
        self.write("bindings/_fixture.py", "pattern = 'shared'\n")
        self.write("bindings/case.py",
                   "import sys\nfrom gherkin_run import step\n"
                   "@step(sys.modules['gherkin_steps__fixture'].pattern)\ndef run(ctx): pass\n")
        with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", sys.path.copy()):
            self.assertIsNone(runner._load(os.path.join(self.top, "bindings")))
            self.assertEqual([rx.pattern for rx, _ in runner.STEPS], ["shared"])

    def test_a_second_load_cannot_see_removed_fixture_modules(self):
        runner = load()
        self.write("first/_fixture.py", "pattern = 'first'\n")
        self.write("second/case.py", "import sys\nassert 'gherkin_steps__fixture' not in sys.modules\n")
        with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", sys.path.copy()):
            self.assertIsNone(runner._load(os.path.join(self.top, "first")))
            self.assertIsNone(runner._load(os.path.join(self.top, "second")))

    def test_fresh_bindings_for_each_load_and_distinct_module_names(self):
        runner = load()
        folder = Path(self.top, "bindings")
        for name, pattern in (("a-b", "one"), ("a_b", "two")):
            self.write("bindings/%s.py" % name,
                       "from gherkin_run import step\n@step(%r)\ndef run(ctx): pass\n" % pattern)
        with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", sys.path.copy()):
            for _ in range(2):
                self.assertIsNone(runner._load(str(folder)))
                self.assertEqual([rx.pattern for rx, _ in runner.STEPS], ["one", "two"])
                self.assertEqual(len({fn.__module__ for _, fn in runner.STEPS}), 2)

    def test_shape(self):
        text = RUNNER.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/usr/bin/python3\n"))
        self.assertTrue(os.access(str(RUNNER), os.X_OK))
        names = set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module.split(".")[0])
        stdlib = {"importlib", "inspect", "json", "os", "re", "subprocess", "sys", "time",
                  "traceback", "types"}
        self.assertLessEqual(names, stdlib)

    def test_help_prints_the_usage_and_the_subset(self):
        p = self.run_tool("--help")
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertIn("gherkin-run [--steps DIR] [--out REPORT] FEATURE_OR_DIR...", p.stdout)
        for word in ("Background", "Scenario Template", "Scenarios", "Rule", "language"):
            self.assertIn(word, p.stdout)

    def test_usage_errors_exit_two(self):
        self.write("features/a.feature", VALID)
        os.makedirs(os.path.join(self.top, "empty"))
        for args in ((), ("--steps",), ("--out",), ("--bogus", "features"), ("missing",),
                     ("empty",), ("--steps", "nowhere", "features")):
            p = self.run_tool(*args)
            self.assertEqual((p.returncode, p.stdout), (2, ""), args)
            self.assertTrue(p.stderr.startswith("gherkin-run: "), (args, p.stderr))
        self.assertEqual(self.ran(), [])


class ReportTest(Base):
    """R3: the report and the lines, as agentik-spec's cucumber.py reads them."""

    def test_a_passing_run(self):
        self.write("features/widgets.feature", WIDGETS)
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(p.stdout.splitlines(), [
            "features/widgets.feature:9 passed a plain widget",
            "features/widgets.feature:21 passed a red widget",
            "features/widgets.feature:26 passed a blue widget",
            "features/widgets.feature:27 passed a red widget"])
        report = self.report()
        self.assertEqual([f["uri"] for f in report], ["features/widgets.feature"])
        elements = report[0]["elements"]
        self.assertEqual([e["line"] for e in elements], LINES)
        self.assertEqual([e["type"] for e in elements], TYPES)
        statuses = [s["result"]["status"] for e in elements for s in e["steps"]]
        self.assertEqual(statuses, ["passed"] * 12)
        tags = [sorted(t["name"] for t in e["tags"]) for e in elements if e["type"] == "scenario"]
        self.assertEqual(tags, [["@feat", "@plain"], ["@feat", "@first", "@outline"],
                                ["@feat", "@outline", "@second"],
                                ["@feat", "@outline", "@second"]])

    def test_a_failed_row_fails_its_element_alone(self):
        self.write("features/widgets.feature", WIDGETS)
        p = self.run_tool("--out", "out/report.json", "features/widgets.feature", BREAK="blue")
        self.assertEqual(p.returncode, 1)
        self.assertIn("features/widgets.feature:26 failed a blue widget", p.stdout)
        self.assertEqual(p.stdout.count(" passed "), 3)
        elements = self.report()[0]["elements"]
        self.assertEqual([e["line"] for e in elements], LINES)
        failed = [e["line"] for e in elements
                  if any(s["result"]["status"] != "passed" for s in e["steps"])]
        self.assertEqual(failed, [26])
        row = elements[5]
        self.assertEqual([s["result"]["status"] for s in row["steps"]], ["passed", "failed"])
        self.assertIn("broken on blue", row["steps"][1]["result"]["error_message"])

    def test_a_failed_step_skips_the_rest(self):
        self.write("features/widgets.feature", WIDGETS)
        p = self.run_tool("--out", "out/report.json", "features", BREAK="background")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout.count(" failed "), 4)
        elements = self.report()[0]["elements"]
        self.assertEqual([s["result"]["status"] for s in elements[0]["steps"]], ["failed"])
        self.assertEqual([s["result"]["status"] for s in elements[1]["steps"]],
                         ["skipped", "skipped"])
        self.assertNotIn("paint red", self.ran())

    def statuses(self, text):
        self.write("features/one.feature", text)
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn(" failed ", p.stdout)
        return [s["result"]["status"] for s in self.report()[0]["elements"][0]["steps"]]

    def test_an_undefined_step_skips_the_rest(self):
        got = self.statuses("Feature: f\n  Scenario: s\n    Given a widget\n"
                            "    When nothing binds this\n    Then it is red\n")
        self.assertEqual(got, ["passed", "undefined", "skipped"])

    def test_an_ambiguous_step_skips_the_rest(self):
        self.write("features/steps/more.py", "from gherkin_run import step\n\n\n"
                   "@step(r'a (\\w+)')\ndef any_thing(ctx, what):\n    pass\n")
        got = self.statuses("Feature: f\n  Scenario: s\n    Given a widget\n"
                            "    Then it is red\n")
        self.assertEqual(got, ["ambiguous", "skipped"])
        self.assertEqual(self.ran(), [])

    def test_a_scenario_with_no_step_fails(self):
        self.write("features/one.feature", "Feature: f\n  Scenario: empty\n")
        p = self.run_tool("features")
        self.assertEqual((p.returncode, p.stdout), (1, "features/one.feature:2 failed empty\n"))


    def test_a_scenario_with_no_step_of_its_own_under_a_background_fails(self):
        self.write("features/one.feature", "Feature: f\n  Background:\n    Given a widget\n\n"
                   "  Scenario: empty\n\n  Scenario: full\n    Given a widget\n")
        p = self.run_tool("features")
        self.assertEqual((p.returncode, p.stdout), (1, "features/one.feature:5 failed empty\n"
                                                    "features/one.feature:7 passed full\n"))


    def test_a_scenario_with_no_step_of_its_own_is_failed_in_the_report(self):
        self.write("features/one.feature", (
            "Feature: f\n  Background:\n    Given a widget\n\n  Scenario: empty\n\n"
            "  Scenario Outline: none\n    Examples:\n      | a |\n      | 1 |\n      | 2 |\n"))
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual(p.returncode, 1, p.stderr)
        found, carried = [], []
        for element in self.report()[0]["elements"]:
            entries = element.get("steps", []) + element.get("after", [])
            if element["type"] == "background":
                carried += entries
                continue
            statuses = [e["result"]["status"] for e in carried + entries]
            found.append((element["line"], bool(carried + element["steps"])
                          and all(one == "passed" for one in statuses)))
            carried = []
        self.assertEqual(found, [(5, False), (10, False), (11, False)])

    def test_a_base_exception_fails_its_scenario_and_the_run_goes_on(self):
        self.write("features/steps/stop.py", "from gherkin_run import step\n\n\n"
                   "class Stop(BaseException):\n    pass\n\n\n"
                   "@step(r'the step stops')\ndef stop(ctx):\n    raise Stop('halt')\n")
        self.write("features/one.feature", (
            "Feature: f\n  Scenario: stops\n    Given a cleanup named one\n"
            "    When the step stops\n    Then a widget\n  Scenario: after\n    Given a widget\n"))
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual((p.returncode, p.stdout), (1, "features/one.feature:2 failed stops\n"
                                                    "features/one.feature:6 passed after\n"),
                         p.stderr)
        self.assertEqual(self.ran(), ["cleanup one", "widget"])
        self.assertEqual([s["result"]["status"] for s in self.report()[0]["elements"][0]["steps"]],
                         ["passed", "failed", "skipped"])


class OutTest(Base):
    """F6: --out is checked before any step runs, its temporary file never left behind, and
    an earlier report at that path removed once the arguments parse."""

    def tmp_left(self):
        return [name for here, _, names in os.walk(self.top) for name in names
                if name.endswith(".tmp")]

    def test_an_out_path_that_cannot_be_written(self):
        self.write("features/a.feature", VALID)
        self.write("afile", "")
        os.makedirs(os.path.join(self.top, "folder"))
        os.makedirs(os.path.join(self.top, "ro"))
        os.chmod(os.path.join(self.top, "ro"), 0o555)
        cases = ["afile/r.json", "folder"]
        if os.geteuid() != 0:
            cases.append("ro/r.json")
        try:
            for out in cases:
                with self.subTest(out=out):
                    p = self.run_tool("--out", out, "features")
                    self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
                    self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
                    self.assertTrue(p.stderr.startswith("gherkin-run: %s: " % out), p.stderr)
                    self.assertEqual(self.ran(), [])
                    self.assertEqual(self.tmp_left(), [])
        finally:
            os.chmod(os.path.join(self.top, "ro"), 0o755)

    def test_the_temporary_file_is_removed_when_the_write_fails(self):
        self.write("features/steps/block.py", "import os\n\nfrom gherkin_run import step\n\n\n"
                   "@step(r'a folder takes the report path')\ndef block(ctx):\n"
                   "    os.makedirs('out/report.json')\n")
        self.write("features/a.feature", "Feature: f\n  Scenario: s\n"
                   "    Given a folder takes the report path\n")
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertTrue(p.stderr.startswith("gherkin-run: out/report.json: "), p.stderr)
        self.assertEqual(self.tmp_left(), [])

    def test_an_out_that_names_an_input_is_refused(self):
        self.write("features/a.feature", VALID)
        for out, named in (("features/a.feature", "features/a.feature"),
                           ("features/b.feature", "features"),
                           ("features/steps/steps.py", "features/a.feature"),
                           ("features/steps/new.py", "features")):
            with self.subTest(out=out, named=named):
                p = self.run_tool("--out", out, named)
                self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
                self.assertTrue(p.stderr.startswith("gherkin-run: %s: --out names an input"
                                                    % out), p.stderr)
                self.assertEqual(self.read("features/a.feature"), VALID)
                self.assertEqual(self.read("features/steps/steps.py"), STEPS)
                self.assertFalse(os.path.exists(os.path.join(self.top, "features/b.feature")))
                self.assertEqual(self.ran(), [])

    def test_an_earlier_report_is_removed_by_a_refused_run(self):
        for text, env in (("Feature: f\n  Rule: r\n", {}), (VALID, {"PYTHONOPTIMIZE": "1"})):
            with self.subTest(text=text, env=env):
                self.write("out/report.json", "[]\n")
                self.write("features/a.feature", text)
                p = self.run_tool("--out", "out/report.json", "features", **env)
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertFalse(os.path.exists(os.path.join(self.top, "out", "report.json")))


class RefusalTest(Base):
    """R2: each refusal is path:line and exit 2, before any step of any file runs."""

    def refused(self, text, line):
        self.write("features/a.feature", VALID)
        self.write("features/b.feature", text)
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
        self.assertTrue(p.stderr.startswith("gherkin-run: features/b.feature:%d: " % line),
                        p.stderr)
        self.assertEqual(self.ran(), [])
        self.assertFalse(os.path.exists(os.path.join(self.top, "out")))

    def test_rule(self):
        self.refused("Feature: f\n  Rule: r\n    Scenario: s\n      Given a widget\n", 2)

    def test_examples_outside_an_outline(self):
        self.refused("Feature: f\n  Scenario: s\n    Given a widget\n\n"
                     "    Examples:\n      | a |\n      | 1 |\n", 5)

    def test_a_table_row_with_no_step(self):
        self.refused("Feature: f\n  Scenario: s\n    | a |\n    Given a widget\n", 3)

    def test_a_step_outside_a_scenario(self):
        self.refused("Feature: f\n  Given a widget\n  Scenario: s\n    Given a widget\n", 2)

    def test_a_file_with_no_feature(self):
        self.refused("# only a comment\n\nScenario: s\n  Given a widget\n", 3)

    def test_an_empty_file(self):
        self.refused("# nothing here\n", 1)

    def test_a_language_that_is_not_english(self):
        self.refused("# language: fr\nFonctionnalité: f\n", 1)

    def test_a_step_pattern_bound_twice(self):
        self.write("features/a.feature", VALID)
        self.write("features/steps/twice.py", "from gherkin_run import step\n\n\n"
                   "@step(r'a widget')\ndef again(ctx):\n    pass\n")
        p = self.run_tool("features")
        self.assertEqual((p.returncode, p.stdout), (2, ""))
        self.assertIn("bound twice", p.stderr)
        self.assertEqual(self.ran(), [])

    def test_a_coroutine_or_generator_step_function(self):
        self.write("features/a.feature", VALID)
        for body in ("@step(r'it never runs')\nasync def check(ctx):\n    assert False\n",
                     "@step(r'it never runs')\ndef check(ctx):\n    assert False\n"
                     "    yield\n"):
            with self.subTest(body=body):
                self.write("features/steps/later.py", "from gherkin_run import step\n\n\n"
                           + body)
                p = self.run_tool("features")
                self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
                self.assertEqual(p.stderr.splitlines(), [
                    "gherkin-run: features/steps/later.py: the step pattern 'it never runs' is "
                    "bound to a coroutine or generator function, whose body a call never runs"])
                self.assertEqual(self.ran(), [])

    def test_a_step_whose_call_returns_a_coroutine_or_generator_fails(self):
        self.write("features/a.feature", "Feature: f\n  Scenario: s\n    Then it never runs\n")
        for body in (
                "import functools\n\n\ndef deco(fn):\n    @functools.wraps(fn)\n"
                "    def inner(*args):\n        return fn(*args)\n    return inner\n\n\n"
                "@step(r'it never runs')\n@deco\nasync def check(ctx):\n    assert False\n",
                "class Check:\n    async def __call__(self, ctx):\n        assert False\n\n\n"
                "step(r'it never runs')(Check())\n",
                "def body(ctx):\n    assert False\n    yield\n\n\n"
                "step(r'it never runs')(lambda ctx: body(ctx))\n"):
            with self.subTest(body=body):
                self.write("features/steps/later.py", "from gherkin_run import step\n\n\n"
                           + body)
                p = self.run_tool("--out", "out/report.json", "features")
                self.assertEqual((p.returncode, p.stdout),
                                 (1, "features/a.feature:2 failed s\n"), p.stderr)
                self.assertIn("so its body never ran", p.stderr)
                self.assertNotIn("RuntimeWarning", p.stderr)
                steps = self.report()[0]["elements"][0]["steps"]
                self.assertEqual([s["result"]["status"] for s in steps], ["failed"])

    def test_asserts_stripped(self):
        self.write("features/a.feature", "Feature: f\n  Scenario: s\n    Given a widget\n"
                   "    Then the scenario fails\n")
        p = self.run_tool("--out", "out/report.json", "features", PYTHONOPTIMIZE="1")
        self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
        self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
        self.assertIn("asserts stripped", p.stderr)
        self.assertEqual(self.ran(), [])
        self.assertFalse(os.path.exists(os.path.join(self.top, "out")))

    def test_more_outside_the_subset(self):
        for text, line in (
                ("Feature: f\n  Scenario Outline: o\n    Given a widget\n", 2),
                ("Feature: f\n  Scenario: s\n    Given a widget\n  Background:\n", 4),
                ("Feature: f\n  Scenario: s\n    Given a widget\n    free text\n", 4),
                ("Feature: f\n  Scenario: s\n    Given a widget\n  @t\n", 4),
                ("Feature: f\n  @t\n  Background:\n    Given a widget\n", 2),
                ("Feature: f\n  Scenario: s\n    Given a widget\n      | a | b |\n"
                 "      | 1 |\n", 5),
                ("Feature: f\n  Scenario: s\n    Given a widget\n      | a |\n"
                 '      """\n      x\n      """\n', 5),
                ("Feature: f\n  Scenario: s\n    Given a widget\n      \"\"\"\n      x\n", 4),
                ("Feature: f\nFeature: g\n", 2)):
            with self.subTest(text=text):
                self.refused(text, line)


class StepsTest(Base):
    """R4: the steps' module, their context, their cleanups, and the working folder."""

    def test_table_doc_string_and_substitution(self):
        self.write("features/one.feature", (
            "Feature: f\n"
            "  Scenario: plain\n"
            "    Given the step sees its argument\n"
            "      | a \\| b | c\\\\d | e\\nf |\n"
            "      | 1      | 2     | 3     |\n"
            "    And the step sees its argument\n"
            '      """text\n'
            "      Scenario: not a title\n"
            "        indented\n"
            "    under the fence\n"
            '      \\"\\"\\"\n'
            '      """\n'
            "  Scenario Outline: o\n"
            "    Given the step sees its argument\n"
            "      | <word> | x<word>x |\n"
            "    And the step sees its argument\n"
            "      ```\n"
            "      say <word>\n"
            "      ```\n"
            "    Examples:\n"
            "      | word |\n"
            "      | hi   |\n"))
        p = self.run_tool("features")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        got = [json.loads(line) for line in self.read("argument.json").splitlines()]
        self.assertEqual(got, [
            {"table": [["a | b", "c\\d", "e\nf"], ["1", "2", "3"]], "text": None},
            {"table": None, "text": 'Scenario: not a title\n  indented\nunder the fence\n"""'},
            {"table": [["hi", "xhix"]], "text": None},
            {"table": None, "text": "say hi"}])

    def test_a_background_table_reaches_the_step_as_rows_of_cells(self):
        self.write("features/one.feature", (
            "Feature: f\n  Background:\n    Given the step sees its argument\n"
            "      | name | value |\n      | a    | 1     |\n"
            "  Scenario: s\n    Given the step sees its argument\n      | name |\n"))
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        got = [json.loads(line) for line in self.read("argument.json").splitlines()]
        self.assertEqual(got, [{"table": [["name", "value"], ["a", "1"]], "text": None},
                               {"table": [["name"]], "text": None}])
        steps = self.report()[0]["elements"][0]["steps"]
        self.assertEqual(steps[0]["rows"], [{"cells": ["name", "value"]}, {"cells": ["a", "1"]}])

    def test_a_background_doc_string_reaches_the_step_as_its_text(self):
        self.write("features/one.feature", (
            "Feature: f\n  Background:\n    Given the step sees its argument\n"
            '      """\n      Scenario: held text\n        indented\n      """\n'
            "  Scenario: s\n    Given a widget\n"))
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual((p.returncode, p.stdout), (0, "features/one.feature:8 passed s\n"),
                         p.stderr)
        got = [json.loads(line) for line in self.read("argument.json").splitlines()]
        self.assertEqual(got, [{"table": None, "text": "Scenario: held text\n  indented"}])
        steps = self.report()[0]["elements"][0]["steps"]
        self.assertEqual(steps[0]["doc_string"]["value"], "Scenario: held text\n  indented")

    def test_a_step_that_changes_folder_moves_neither_the_report_nor_the_next_scenario(self):
        self.write("features/steps/move.py", "import os\n\nfrom gherkin_run import step\n\n\n"
                   "@step(r'the step moves to (\\w+)')\ndef move(ctx, where):\n"
                   "    os.makedirs(where, exist_ok=True)\n    os.chdir(where)\n")
        self.write("features/one.feature", (
            "Feature: f\n  Scenario: moves\n    Given the step moves to elsewhere\n"
            "    Then the scenario fails\n  Scenario: stays\n    Given a widget\n"))
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual(p.stdout.splitlines(), ["features/one.feature:2 failed moves",
                                                 "features/one.feature:5 passed stays"],
                         p.stderr)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.ran(), ["widget"])
        self.assertFalse(os.path.exists(os.path.join(self.top, "elsewhere", "out")))
        self.assertEqual([s["result"]["status"] for s in self.report()[0]["elements"][0]["steps"]],
                         ["passed", "failed"])

    def test_tags_with_a_comment_and_an_english_header(self):
        self.write("features/one.feature", "# language: en\n@a @b # a note @c\nFeature: f\n"
                   "  @d  #e\n  Scenario: s\n    Given a widget\n")
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual(p.returncode, 0, p.stderr)
        element = self.report()[0]["elements"][0]
        self.assertEqual([t["name"] for t in element["tags"]], ["@a", "@b", "@d"])

    def test_cleanups_run_in_reverse_after_pass_and_fail(self):
        self.write("features/one.feature", (
            "Feature: f\n  Scenario: passes\n    Given a cleanup named one\n"
            "    And a cleanup named two\n"
            "  Scenario: fails\n    Given a cleanup named three\n    Then the scenario fails\n"))
        p = self.run_tool("features")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.ran(), ["cleanup two", "cleanup one", "cleanup three"])
        self.assertEqual(p.stdout.splitlines(), ["features/one.feature:2 passed passes",
                                                 "features/one.feature:5 failed fails"])

    def test_a_cleanup_that_raises_fails_the_scenario(self):
        self.write("features/one.feature", (
            "Feature: f\n  Scenario: breaks\n    Given a cleanup named good\n"
            "    And a cleanup named bad\n  Scenario: after\n    Given a widget\n"))
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout.splitlines(), ["features/one.feature:2 failed breaks",
                                                 "features/one.feature:5 passed after"])
        self.assertEqual(self.ran(), ["cleanup bad", "cleanup good", "widget"])
        element = self.report()[0]["elements"][0]
        self.assertEqual([s["result"]["status"] for s in element["steps"]], ["passed"] * 2)
        self.assertEqual([h["result"]["status"] for h in element["after"]], ["failed", "passed"])

    def test_the_module_name_and_the_working_folder(self):
        self.write("tests/__init__.py", "")
        self.write("tests/helper.py", "WORD = 'from the repo'\n")
        self.write("checks/one.py", "import gherkin_run\nfrom tests import helper\n\n\n"
                   "@gherkin_run.step(r'the repo is importable')\ndef seen(ctx):\n"
                   "    assert helper.WORD == 'from the repo'\n")
        self.write("features/one.feature", "Feature: f\n  Example: e\n"
                   "    * the repo is importable\n")
        p = self.run_tool("--steps", "checks", os.path.join(self.top, "features"))
        self.assertEqual((p.returncode, p.stdout), (0, "features/one.feature:2 passed e\n"),
                         p.stderr)


class CaseFileTest(unittest.TestCase):
    """R5: the runner's parser over every case of scripts/gherkin-lines.json; each element's
    line and tags held to the reader's tests there, and each refusal to its line."""

    NAMED = {"plain", "tagged-feature", "background", "outline-two-tables", "spellings",
             "doc-string-keyword-line", "tag-comment", "rule", "examples-outside-outline",
             "row-with-no-step", "step-outside-scenario", "no-feature", "language-fr"}

    def test_the_cases_the_packet_names_are_there(self):
        data = json.loads(CASES.read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], "agentik.gherkin-lines/1")
        ids = [case["id"] for case in data["cases"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual(self.NAMED, set(ids))
        self.assertEqual(oct(CASES.stat().st_mode & 0o777), oct(0o644))

    def test_every_case(self):
        runner = load()
        for case in json.loads(CASES.read_text(encoding="utf-8"))["cases"]:
            with self.subTest(case=case["id"]):
                if "refused" in case:
                    with self.assertRaises(runner.Refused) as caught:
                        runner.parse("case.feature", case["text"])
                    self.assertEqual(caught.exception.line, case["refused"])
                    continue
                self.assertNotIn("reader_refused", case)
                want = [(row, test["tags"]) for test in case["tests"]
                        for row in (test["rows"] or [test["line"]])]
                got = [(one["line"], sorted(set(t["name"] for t in one["tags"])))
                       for one in runner.parse("case.feature", case["text"])["scenarios"]]
                self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
