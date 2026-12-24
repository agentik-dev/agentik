#!/usr/bin/python3
"""Fill row tw45-write-attrs: the commit screen's attributes reads after tw41.

n383, a changed attributes file that is a FIFO, a socket or a device is refused by its kind
before `unions()` and `_routing` read, and `unions()` reads none; as at main, a tracked one
still stalls the listing's `git status` first where it must hash a tracked file in or below its
folder, and with a configured filter or merge driver `tracked_routes` first (an untracked one
there is refused before both, n402 and n404, `test_tw50_write_fifo.py`).
n382, the order: `unions()` and `_routing` come before `kinds`, so a link in place of an
attributes file is read as gone there and refused by its kind after. n384, `_less_index` takes
the empty index by a failed `rev-parse`'s own code, never by the copy's error. n385, a cone-mode
sparse checkout with a sparse index: `_less_index` builds its index from it, and the deleted or
emptied file's `ls-tree` reads the paths outside the cone.

Run as `python3 tests/test_tw45_write_attrs.py [Class]`. Every repo a throwaway in a temp
folder, every key made up; no turn and no check runs. Stdlib, 3.9.
"""
import hashlib
import os
import re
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
BASE = {"m.py": "x = 1\n", ".gitattributes": "[attr]u merge=union\n*.txt merge=union\n",
        "sub/.gitattributes": "*.txt -merge\n", "sub/x.txt": "x\n"}


def git_version():
    out = S.subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    return tuple(int(n) for n in re.findall(r"\d+", out)[:2])


# -- n383: a FIFO in place of an attributes file -----------------------------------------------

class FifoTest(S.Screen):
    base_files = dict(BASE)

    def timed_settle(self, split, limit):
        with mock.patch.object(W, "TIMEOUT_SEC", scaled(limit)):
            t = time.monotonic()
            rec = self.settle(split=split)
        return rec, time.monotonic() - t

    def test_an_untracked_fifo_is_refused_by_its_kind_before_any_check(self):
        os.makedirs(os.path.join(self.tree, "doc"))
        os.mkfifo(os.path.join(self.tree, "doc", ".gitattributes"))
        self.put("doc/a.md", "a\n")
        self.put(".gitattributes", "*.md -diff\n")
        for split in (True, False):
            with self.subTest(split=split):
                rec, took = self.timed_settle(split, 4)
                self.assertEqual((rec["commit"], rec["refused"]),
                                 ("refused:kind", ["doc/.gitattributes"]), rec)
                self.assertLess(took, scaled(3))
        self.assertEqual(self.branch_head(), self.base)

    def test_unions_reads_none_where_a_changed_one_is_a_fifo(self):
        p = os.path.join(self.tree, "sub", ".gitattributes")
        os.unlink(p)
        os.mkfifo(p)
        self.put(".gitattributes", "*.md -diff\n")
        with mock.patch.object(W, "_now_was", side_effect=AssertionError("check-attr asked")), \
                mock.patch.object(W, "TIMEOUT_SEC", 3):    # main's `update-index` stalls on it
            self.assertEqual(W.unions(self.tree, [".gitattributes", "sub/.gitattributes"],
                                      self.base), [])

    def test_a_tracked_fifo_stalls_the_listing_first(self):
        """What holds, as at main: the listing's `git status` opens it before the screen."""
        p = os.path.join(self.tree, "sub", ".gitattributes")
        os.unlink(p)
        os.mkfifo(p)
        rec, _took = self.timed_settle(True, 2)
        self.assertEqual(rec["commit"], "refused:git", rec)
        self.assertEqual(self.branch_head(), self.base)


# -- n382: the order of the reads --------------------------------------------------------------

class OrderTest(S.Screen):
    base_files = dict(BASE)

    def test_a_link_is_read_by_unions_first_and_refused_by_kinds(self):
        p = os.path.join(self.tree, "sub", ".gitattributes")
        os.unlink(p)
        os.symlink("*.txt u", p)
        self.put("sub/x.txt", "y\n")
        calls = []
        for name in ("unions", "kinds"):
            real = getattr(W, name)
            patch = mock.patch.object(W, name, side_effect=lambda *a, _n=name, _f=real, **k:
                                      calls.append(_n) or _f(*a, **k))
            patch.start()
            self.addCleanup(patch.stop)
        rec = self.settle(split=False)
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:kind", ["sub/.gitattributes"]),
                         rec)
        self.assertEqual(calls, ["unions", "kinds"])


# -- n384: a failed `rev-parse` --------------------------------------------------------------

class LessIndexRcTest(S.Screen):
    base_files = dict(BASE)

    def test_a_failed_rev_parse_takes_the_empty_index_by_its_code(self):
        real = W.git

        def fake(path, *args, **kw):
            rc, out, err = real(path, *args, **kw)
            return (128, out, err) if args[:1] == ("rev-parse",) else (rc, out, err)

        d = os.path.join(self.d, "less")
        os.mkdir(d)
        with mock.patch.object(W, "git", side_effect=fake), \
                mock.patch.object(W.shutil, "copyfile") as copy:
            got = W._less_index(self.tree, ["sub/.gitattributes"], d)
        self.assertEqual(got, os.path.join(d, "none"))
        copy.assert_not_called()

    def test_a_good_rev_parse_still_builds_the_index(self):
        d = os.path.join(self.d, "less")
        os.mkdir(d)
        self.assertEqual(W._less_index(self.tree, ["sub/.gitattributes"], d),
                         os.path.join(d, "index"))


# -- n385: a cone-mode sparse checkout with a sparse index ---------------------------------------

class SparseIndexTest(S.Screen):
    """`core.attributesFile` sets `merge=union` and the top file unsets it; the cone is `in`."""
    base_files = {"m.py": "x = 1\n", ".gitattributes": "*.txt -merge\n", "in/a.md": "a\n",
                  "out/x.txt": "x\n"}

    def setUp(self):
        super().setUp()
        S.put(os.path.join(self.d, "attrs"), "*.txt merge=union\n")
        self.git("config", "core.attributesFile", os.path.join(self.d, "attrs"))
        self.git("sparse-checkout", "set", "--cone", "--sparse-index", "in", cwd=self.tree)
        self.assertFalse(os.path.lexists(os.path.join(self.tree, "out")))
        self.assertIn("out/", self.git("ls-files", "--sparse", cwd=self.tree).split("\n"))

    def index_sum(self):
        p = os.path.join(self.tree, self.git("rev-parse", "--git-path", "index", cwd=self.tree))
        with open(p, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    def test_less_index_is_built_from_a_sparse_index(self):
        before = self.index_sum()
        d = os.path.join(self.d, "less")
        os.mkdir(d)
        self.assertEqual(W._less_index(self.tree, [".gitattributes"], d), os.path.join(d, "index"))
        self.assertEqual(self.index_sum(), before)

    def test_emptying_the_top_file_reads_a_path_outside_the_cone(self):
        self.put(".gitattributes", "")
        self.assertEqual(W.unions(self.tree, [".gitattributes"], self.base), [".gitattributes"])
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", [".gitattributes"]),
                         rec)
        self.assertEqual(self.branch_head(), self.base)


class SparseIndexEntryTest(SparseIndexTest):
    """A file inside the left-out folder unsets it again: git 2.43 reads it from the sparse
    directory entry; an older git reads none outside the cone, so the read refuses (the
    docstring's limit)."""
    base_files = dict(SparseIndexTest.base_files, **{"out/.gitattributes": "*.txt -merge\n"})

    def test_emptying_the_top_file_reads_a_path_outside_the_cone(self):
        self.put(".gitattributes", "")
        want = [] if git_version() >= (2, 43) else [".gitattributes"]
        self.assertEqual(W.unions(self.tree, [".gitattributes"], self.base), want)

    def test_a_changed_file_inside_the_sparse_entry(self):
        """n406 (tw45 review 1, probe E): the helper writes `out/.gitattributes` into the
        left-out folder and empties the top file, so `out/x.txt` newly reads `merge=union`.
        n417: run on git 2.43 and later, as its sibling reads that version; no older git ran it."""
        if git_version() < (2, 43):
            self.skipTest("git before 2.43 reads no sparse directory entry's attributes")
        before = self.index_sum()
        self.put("out/.gitattributes", "*.txt -diff\n")
        self.put(".gitattributes", "")
        both = [".gitattributes", "out/.gitattributes"]
        self.assertEqual(sorted(W.listing(self.tree)[0]), both)
        self.assertEqual(W.unions(self.tree, both, self.base), both)
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", both), rec)
        self.assertEqual(self.index_sum(), before)
        self.assertEqual(self.branch_head(), self.base)


if __name__ == "__main__":
    unittest.main()
