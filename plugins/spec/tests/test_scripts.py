"""Release metadata and test discovery in disposable trees."""

import contextlib
import io
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest import mock


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class Scripts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)


class Stamp(Scripts):
    def setUp(self):
        super().setUp()
        self.stamp = runpy.run_path(str(SCRIPTS / "stamp"))
        self.manifest = self.root / "plugin.json"
        self.manifest.write_bytes(b"before\r\n")
        self.manifest.chmod(0o640)

    def test_numeric_and_lexical_prerelease_order(self):
        rank = self.stamp["precedence"]
        ordered = ["1.0.0-2", "1.0.0-10", "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0"]
        self.assertEqual(sorted(reversed(ordered), key=rank), ordered)
        self.assertEqual(rank("1.0.0+x"), rank("1.0.0+y"))
        for version in ("1.0.0-alpha.9", "1.0.0-rc9", "1.0.9+build.8"):
            self.assertGreater(rank(self.stamp["next_of"](version)), rank(version))

    def test_staging_never_opens_a_preexisting_stamp_link(self):
        target = self.root / "other"
        target.write_bytes(b"unchanged")
        (self.root / "plugin.json.stamp").symlink_to(target)
        self.stamp["write_manifest"](self.manifest, "after\r\n")
        self.assertEqual(target.read_bytes(), b"unchanged")
        self.assertEqual(self.manifest.read_bytes(), b"after\r\n")
        self.assertEqual(self.manifest.stat().st_mode & 0o777, 0o640)

    def test_failed_replace_leaves_only_the_original(self):
        with mock.patch.object(os, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                self.stamp["write_manifest"](self.manifest, "after")
        self.assertEqual(list(self.root.iterdir()), [self.manifest])
        self.assertEqual(self.manifest.read_bytes(), b"before\r\n")


CASE = """import unittest

class Example(unittest.TestCase):
    def test_one(self):
        pass
"""


class TestSuite(Scripts):
    def setUp(self):
        super().setUp()
        self.suite = runpy.run_path(str(SCRIPTS / "test-suite"))
        self.tests = self.root / "cases"
        self.tests.mkdir()
        (self.tests / "__init__.py").touch()
        (self.tests / "test_first.py").write_text(CASE, encoding="utf-8")

    def execute(self, *args, copies=1):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.dict(
                os.environ, {"PYTHONPATH": "", "PYTHONDONTWRITEBYTECODE": "1"}):
            code = self.suite["main"](["--jobs", "1", "-t", str(self.root), "-s",
                                       str(self.tests), *args, "--"] + [sys.executable] * copies)
        return code, output.getvalue()

    def test_discovery_counts_packages_and_alone_modules_once(self):
        for name in ("sub", "ignored"):
            folder = self.tests / name
            folder.mkdir()
            (folder / "test_more.py").write_text(CASE, encoding="utf-8")
        (self.tests / "sub" / "__init__.py").touch()
        code, output = self.execute("--alone", "cases.test_first", "--times")
        self.assertEqual(code, 0, output)
        self.assertIn("Ran 2 of 2 discovered tests", output)
        self.assertIn("cases.test_first (alone)", output)
        self.assertNotIn("ignored", output)

    def test_same_interpreter_in_two_slots_has_separate_counts(self):
        code, output = self.execute(copies=2)
        self.assertEqual(code, 0, output)
        self.assertEqual(output.count("Ran 1 of 1 discovered tests"), 2)

    def test_count_mismatch_fails_even_when_every_module_passed(self):
        (self.tests / "test_first.py").write_text(CASE + """
def load_tests(loader, suite, pattern):
    if pattern is not None:
        suite.addTest(Example("test_one"))
    return suite
""", encoding="utf-8")
        code, output = self.execute()
        self.assertEqual(code, 1, output)
        self.assertIn("FAILED (ran 1 of 2 discovered)", output)
