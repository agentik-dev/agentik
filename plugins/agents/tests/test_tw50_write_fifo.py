#!/usr/bin/python3
"""Fill row tw50-write-fifo: the write screen's FIFO attributes files after tw45.

n402 and n404, an untracked attributes file that is a FIFO, a socket or a device, in or above
the folder of a tracked file, is refused by its kind before `tracked_routes`' `check-attr` and
before the listing's `git status`, either of which would open it and stall to the timeout; a
tracked one still stalls that `git status` first (`test_tw45_write_attrs.py`). n403, under
`split` the `.gitattributes` of each folder of a changed path is screened too, so one in a
folder `git status` lists as ignored whole is refused by its kind before `unions()` reads.

Run as `python3 tests/test_tw50_write_fifo.py [Class]`. Every repo a throwaway in a temp
folder, every key made up; no turn and no check runs. Stdlib, 3.9.
"""
import os
import sys
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)

W = S.W


class Timed(S.Screen):
    base_files = {"m.py": "x = 1\n", "doc/t.md": "t\n"}

    def timed_settle(self, split, limit=4):
        with mock.patch.object(W, "TIMEOUT_SEC", scaled(limit)):
            t = time.monotonic()
            rec = self.settle(split=split)
        return rec, time.monotonic() - t

    def assert_kind(self, want):
        for split in (True, False):
            with self.subTest(split=split):
                rec, took = self.timed_settle(split)
                self.assertEqual((rec["commit"], rec["refused"]), ("refused:kind", want), rec)
                self.assertLess(took, scaled(3))
        self.assertEqual(self.branch_head(), self.base)


# -- n402: a configured driver's `check-attr` before the listing ---------------------------------

class TrackedRoutesTest(Timed):
    def test_an_untracked_fifo_is_refused_before_tracked_routes(self):
        self.git("config", "merge.mine.driver", "true")
        os.mkfifo(os.path.join(self.tree, "doc", ".gitattributes"))
        self.put("a.md", "a\n")
        self.assert_kind(["doc/.gitattributes"])

    def test_a_filter_still_gates_a_regular_file(self):
        self.git("config", "filter.mine.clean", "cat")
        self.put("doc/.gitattributes", "*.md filter=mine\n")
        rec, _took = self.timed_settle(True)
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["doc/t.md"]), rec)


# -- n404: the listing's `git status` hashing a tracked file -------------------------------------

class ListingTest(Timed):
    def test_a_fifo_above_a_hashed_file(self):
        os.mkfifo(os.path.join(self.tree, ".gitattributes"))
        self.put("doc/t.md", "u\n")
        self.assert_kind([".gitattributes"])

    def test_a_fifo_beside_a_hashed_file(self):
        os.mkfifo(os.path.join(self.tree, "doc", ".gitattributes"))
        self.put("doc/t.md", "u\n")
        self.assert_kind(["doc/.gitattributes"])

    def test_a_fifo_in_a_folder_of_no_tracked_file_is_left_to_the_listing(self):
        """No tracked file under `new/`: `git status` opens none there, and n383's screen
        after the listing refuses it, with the listing's paths in the record."""
        os.makedirs(os.path.join(self.tree, "new"))
        os.mkfifo(os.path.join(self.tree, "new", ".gitattributes"))
        self.put("new/a.md", "a\n")
        rec, _took = self.timed_settle(True)
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:kind", ["new/.gitattributes"]),
                         rec)
        self.assertIn("new/a.md", rec["paths"])


# -- n403: under `split`, a folder `git status` lists as ignored whole ---------------------------

class IgnoredFolderTest(Timed):
    base_files = {"m.py": "x = 1\n", ".gitignore": "gen/\n", ".gitattributes": "*.md -diff\n"}

    def setUp(self):
        super().setUp()
        S.put(os.path.join(self.repo, "gen", "keep.txt"), "k\n")
        self.git("add", "-f", "gen/keep.txt")
        self.git("commit", "-qm", "keep")
        self.base = self.git("rev-parse", "HEAD")
        self.git("reset", "-q", "--hard", self.base, cwd=self.tree)
        self.w["from_sha"] = self.base
        self.git("rm", "-q", "-r", "--cached", "gen", cwd=self.tree)
        os.mkfifo(os.path.join(self.tree, "gen", ".gitattributes"))
        self.put(".gitattributes", "*.py -diff\n")

    def test_a_fifo_in_an_ignored_folder_of_a_changed_path(self):
        self.assertEqual(W.listing(self.tree)[1], ["gen/"])
        rec, took = self.timed_settle(True)
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:kind", ["gen/.gitattributes"]),
                         rec)
        self.assertLess(took, scaled(3))

    def test_without_split_the_folder_is_nested_first(self):
        rec, _took = self.timed_settle(False)
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:nested", ["gen"]), rec)


if __name__ == "__main__":
    unittest.main()
