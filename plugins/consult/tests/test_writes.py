"""Failure and publication boundaries of review output and standalone stamping."""

import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest import mock

from consult import ledger, review_core


class Outputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "output"
        self.path.write_bytes(b"original")
        self.stamp = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/stamp"))

    def test_failed_replace_keeps_original_and_removes_staging(self):
        for write in (review_core.write_text, self.stamp["write_manifest"]):
            with self.subTest(writer=write.__name__), mock.patch.object(
                    os, "replace", side_effect=OSError("no space")):
                with self.assertRaises(OSError):
                    write(self.path, "new")
                self.assertEqual(self.path.read_bytes(), b"original")
                self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_interrupted_write_rolls_back(self):
        create = tempfile.NamedTemporaryFile

        def interrupted(**kw):
            fh = create(**kw)
            fh.write = mock.Mock(side_effect=KeyboardInterrupt)
            return fh

        with mock.patch.object(tempfile, "NamedTemporaryFile", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                review_core.write_text(self.path, "new")
        self.assertEqual(self.path.read_bytes(), b"original")
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_review_replaces_link_instead_of_writing_through_it(self):
        link = self.root / "report"
        link.symlink_to(self.path)
        review_core.write_text(link, "result")
        self.assertEqual(self.path.read_bytes(), b"original")
        self.assertEqual(link.read_bytes(), b"result")
        self.assertEqual(link.stat().st_mode & 0o077, 0)

    def test_proposal_subdirectory_cannot_link_into_reviewed_top(self):
        top = self.root / "reviewed"
        top.mkdir()
        (self.root / "1").symlink_to(top)
        with self.assertRaises(ledger.Copy):
            ledger.keep(1, {}, {"nested/new": b"new"}, self.root, [top])
        self.assertEqual(list(top.iterdir()), [])

    def test_manifest_preserves_mode_and_line_endings(self):
        self.path.chmod(0o640)
        self.stamp["write_manifest"](self.path, "after\r\n")
        self.assertEqual(self.path.read_bytes(), b"after\r\n")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)

    def test_strict_semver(self):
        for bad in ("01.2.3", "1.0.0-01", "1.2.3-a..b", "1.2.3+.", "1.2.3\n"):
            with self.subTest(version=bad), self.assertRaises(ValueError):
                self.stamp["precedence"](bad)

    def test_bump_stays_above_the_base(self):
        for version, expected in (("1.2.3-alpha", "1.2.3-alpha.1"),
                                  ("1.2.3-rc9", "1.2.3-rc9.1"),
                                  ("1.2.3-rc.9+build", "1.2.3-rc.10")):
            with self.subTest(version=version):
                self.assertEqual(self.stamp["next_of"](version), expected)
