"""Spec release script checks run only against a temporary manifest."""

import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest import mock


class Stamp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.manifest = self.root / "plugin.json"
        self.original = b'{\r\n  "version": "0.4.0"\r\n}\r\n'
        self.manifest.write_bytes(self.original)
        self.manifest.chmod(0o640)
        self.script = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/stamp"))

    def run_stamp(self, *args, base="0.4.0"):
        main = self.script["main"]
        with mock.patch.dict(main.__globals__, MANIFEST=str(self.manifest),
                             base_version=lambda *_: base), \
                mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return main(list(args))

    def test_existing_scratch_file_is_preserved(self):
        scratch = self.root / "plugin.json.stamp"
        scratch.write_bytes(b"separate work")
        self.assertEqual(self.run_stamp(), 0)
        self.assertEqual(scratch.read_bytes(), b"separate work")
        self.assertEqual(self.manifest.read_bytes(), self.original.replace(b"0.4.0", b"0.4.1"))
        self.assertEqual(self.manifest.stat().st_mode & 0o777, 0o640)

    def test_failed_replace_leaves_only_the_original(self):
        with mock.patch.object(os, "replace", side_effect=OSError):
            self.assertEqual(self.run_stamp(), 2)
        self.assertEqual(list(self.root.iterdir()), [self.manifest])
        self.assertEqual(self.manifest.read_bytes(), self.original)

    def test_requested_version_is_checked_even_when_there_is_no_base(self):
        for version in ("invalid", "0.4.1\n"):
            with self.subTest(version=version):
                self.assertEqual(self.run_stamp("--version", version, base=None), 2)
                self.assertEqual(self.manifest.read_bytes(), self.original)

    def test_prerelease_order_is_preserved(self):
        rank = self.script["precedence"]
        for version in ("1.0.0-alpha.9", "1.0.0-rc9", "1.0.9+build.8"):
            with self.subTest(version=version):
                self.assertEqual(self.run_stamp(base=version), 0)
                self.assertGreater(rank(json.loads(self.manifest.read_bytes())["version"]),
                                   rank(version))
