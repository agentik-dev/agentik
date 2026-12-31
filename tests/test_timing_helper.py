"""Tests of the one factor every test's own time bound goes through: `scaled()` of `_timing.py`,
the same bytes in each component with Python tests, and the two lines of each shell suite."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
NAME = "AGENTIK_TEST_TIME_FACTOR"
FOLDERS = ("packages/agentik_runner/tests", "packages/commons/tests", "plugins/agents/tests",
           "plugins/consult/tests", "plugins/decisions/tests", "plugins/harness/tests",
           "plugins/observer/tests", "plugins/relay/tests/serve", "plugins/respeak/tests",
           "plugins/session/tests", "plugins/spec/tests", "docs/tests")
SHELLS = ("plugins/agents/tests/test-rig.sh", "plugins/respeak/tests/test_bounded.sh",
          "plugins/respeak/tests/test_render.sh")


def differing(root):
    """The folders whose `_timing.py` is missing, or not the bytes most of them hold."""
    held = {f: (root / f / "_timing.py").read_bytes() if (root / f / "_timing.py").is_file()
            else None for f in FOLDERS}
    copies = [b for b in held.values() if b is not None]
    most = max(copies, key=copies.count) if copies else b""
    return [f for f in FOLDERS if held[f] != most]


class CopiesTest(unittest.TestCase):
    def test_each_component_holds_the_same_bytes(self):
        self.assertEqual(differing(ROOT), [])

    def test_every_component_with_python_tests_is_named(self):
        rows = [line.split("\t") for line in (ROOT / "components.tsv").read_text().splitlines()
                if line and not line.startswith("#")]
        found = set()
        for _, prefix, _ in rows:
            tests = ROOT / prefix / "tests"
            for file in tests.rglob("test*.py"):
                if "fixtures" not in file.relative_to(tests).parts:
                    found.add(file.parent.relative_to(ROOT).as_posix())
        self.assertEqual(sorted(found), sorted(FOLDERS))

    def test_a_missing_and_a_changed_copy_are_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            for folder in FOLDERS:
                (top / folder).mkdir(parents=True)
                (top / folder / "_timing.py").write_bytes(b"x = 1\n")
            self.assertEqual(differing(top), [])
            (top / FOLDERS[0] / "_timing.py").write_bytes(b"x = 2\n")
            (top / FOLDERS[7] / "_timing.py").unlink()
            self.assertEqual(differing(top), [FOLDERS[0], FOLDERS[7]])


class ScaledTest(unittest.TestCase):
    """The same cases as relay's internal/testtime/testtime_test.go."""

    def scaled(self, value, seconds):
        file = str(ROOT / FOLDERS[0] / "_timing.py")
        spec = importlib.util.spec_from_file_location("_timing_t", file)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "dont_write_bytecode", True):
            spec.loader.exec_module(module)
        with mock.patch.dict(os.environ):
            os.environ.pop(NAME, None)
            if value is not None:
                os.environ[NAME] = value
            return module.scaled(seconds)

    def test_unset_is_three_times(self):
        self.assertEqual(self.scaled(None, 5), 15)

    def test_one_gives_the_number_itself(self):
        for seconds in (0, 0.25, 5, 600):
            self.assertEqual(self.scaled("1", seconds), seconds)

    def test_a_factor_over_one_is_taken(self):
        self.assertEqual(self.scaled("1.5", 10), 15)
        self.assertEqual(self.scaled("10", 2), 20)

    def test_a_value_under_one_is_three_times(self):
        for value in ("0", "0.99", "-2"):
            self.assertEqual(self.scaled(value, 5), 15, value)

    def test_an_empty_value_is_three_times(self):
        self.assertEqual(self.scaled("", 5), 15)

    def test_no_number_is_three_times(self):
        for value in ("fast", "3x", "nan", "inf"):
            self.assertEqual(self.scaled(value, 5), 15, value)


class ShellTest(unittest.TestCase):
    """The shell suites compute with whole numbers: what is none, or is under 1, is 3."""

    def test_each_suite_reads_the_factor_by_the_same_two_lines(self):
        held = []
        for file in SHELLS:
            lines = (ROOT / file).read_text().splitlines()
            at = [i for i, line in enumerate(lines) if NAME in line]
            self.assertEqual(len(at), 1, file)
            held.append("\n".join(lines[at[0]:at[0] + 2]))
        self.assertEqual(len(set(held)), 1, held)
        for value, want in ((None, "3"), ("1", "1"), ("3", "3"), ("10", "10"), ("", "3"),
                            ("0", "3"), ("1.5", "3"), ("0.99", "3"), ("-2", "3"), ("08", "3"),
                            ("fast", "3"), ("3x", "3"), ("nan", "3"), ("1 2", "3")):
            env = {"PATH": "/usr/bin:/bin", **({} if value is None else {NAME: value})}
            # with a socket as its stdin bash reads the user's own .bashrc
            p = subprocess.run(["/bin/bash", "--norc", "-uc", held[0] + '\necho "$((F))"'], env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, want + "\n", ""), value)


if __name__ == "__main__":
    unittest.main()
