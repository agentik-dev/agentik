#!/usr/bin/python3
"""Fill row tw41-attr-routes: the commit screen's attributes reads and the overlap's names.

n350, `unions()` reads with the worktree's index less the changed attributes files, so a
tracked attributes file a sparse checkout leaves out reads as the base's, not as deleted; n370,
`_routing` takes the same read, so a deleted `sub/.gitattributes` no longer routes `sub/x.txt`
by the index's copy; n371, a changed attributes file that is no regular file opens no
`check-attr`: git never follows the worktree's link (it reads a link's text only from an index
or a tree) and `kinds` refuses a link, a folder or a FIFO, so none is ever committed; n373,
`write.shown` escapes a lone surrogate as `run.shown` does, and `trial.overlap` keys each
helper's files by the shown name, so a name literally holding an escape keeps its overlap.

Run as `python3 tests/test_tw41_attr_routes.py [Class]`. Every repo a throwaway in a temp
folder, every key made up; no turn and no check runs. Stdlib, 3.9.
"""
import os
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)
from apilane import run as RUN  # noqa: E402
from apilane import trial as T  # noqa: E402

W = S.W
UNION_UNSET = {"m.py": "x = 1\n", ".gitattributes": "*.txt merge=union\n",
               "sub/.gitattributes": "*.txt -merge\n", "sub/x.txt": "x\n"}


def attr(case, rel, which="merge"):
    return case.git("check-attr", which, "--", rel, cwd=case.tree).rsplit(": ", 1)[-1]


# -- n350: a sparse checkout that leaves out only an attributes file ---------------------------

class SparseTest(S.Screen):
    base_files = dict(UNION_UNSET)

    def setUp(self):
        super().setUp()
        self.git("sparse-checkout", "set", "--no-cone", "/*", "!/sub/.gitattributes",
                 cwd=self.tree)
        self.assertFalse(os.path.lexists(os.path.join(self.tree, "sub", ".gitattributes")))
        self.assertEqual(attr(self, "sub/x.txt"), "unset")     # git reads the index's copy

    def test_a_file_left_out_reads_as_the_bases_and_the_commit_is_made(self):
        self.put("sub/x.txt", "y\n")
        self.put("doc/.gitattributes", "*.md -diff\n")
        self.assertEqual(W.unions(self.tree, ["doc/.gitattributes", "sub/x.txt"], self.base), [])
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("ok", []), rec)
        self.assertEqual(self.git("check-attr", "--source", rec["head"], "merge", "--",
                                  "sub/x.txt").rsplit(": ", 1)[-1], "unset")

    def test_a_union_a_changed_file_adds_is_still_refused(self):
        self.put("doc/.gitattributes", "*.md merge=union\n")
        self.put("doc/a.md", "a\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["doc/.gitattributes"]),
                         rec)


# -- n370: `_routing` reads a deleted attributes file as gone ----------------------------------

class RoutingDeletedTest(S.Screen):
    base_files = {"m.py": "x = 1\n", ".gitattributes": "*.txt merge=mine\n",
                  "sub/.gitattributes": "*.txt -merge\n", "sub/x.txt": "x\n"}

    def setUp(self):
        super().setUp()
        self.git("config", "merge.mine.driver", "true")

    def test_deleting_a_file_that_unset_a_driver_refuses_the_route(self):
        os.unlink(os.path.join(self.tree, "sub", ".gitattributes"))
        self.put("sub/x.txt", "y\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["sub/x.txt"]), rec)
        self.assertEqual(self.branch_head(), self.base)

    def test_a_file_left_out_by_a_sparse_checkout_routes_nothing(self):
        self.git("sparse-checkout", "set", "--no-cone", "/*", "!/sub/.gitattributes",
                 cwd=self.tree)
        self.put("sub/x.txt", "y\n")
        self.put("doc/.gitattributes", "*.md -diff\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("ok", []), rec)

    def test_a_link_in_place_of_the_file_reads_as_gone_and_refuses_the_route(self):
        os.unlink(os.path.join(self.tree, "sub", ".gitattributes"))
        os.symlink("*.txt -merge", os.path.join(self.tree, "sub", ".gitattributes"))
        self.put("sub/x.txt", "y\n")
        rec = self.settle(split=False)
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["sub/x.txt"]), rec)


# -- n371: a changed attributes file that is a link, a folder or no file -----------------------

class GitReadsALinkTest(S.Screen):
    """The pin of what git does (2.54 here; the rule is git's since 2.32)."""
    base_files = {"m.py": "x = 1\n", "sub/x.txt": "x\n"}

    def test_git_reads_a_links_text_from_a_tree_and_never_follows_it(self):
        S.put(os.path.join(self.d, "target"), "*.txt merge=union\n")
        link = os.path.join(self.repo, "sub", ".gitattributes")
        os.symlink(os.path.join(self.d, "target"), link)
        self.assertEqual(self.git("check-attr", "merge", "--", "sub/x.txt"),
                         "sub/x.txt: merge: unspecified")
        os.unlink(link)
        os.symlink("*.txt merge=union", link)
        self.git("add", "--", "sub/.gitattributes")
        self.git("commit", "-qm", "link")
        self.assertEqual(self.git("check-attr", "--source", "HEAD", "merge", "--", "sub/x.txt"),
                         "sub/x.txt: merge: union")
        self.assertEqual(self.git("check-attr", "--cached", "merge", "--", "sub/x.txt"),
                         "sub/x.txt: merge: union")


class NoFileTest(S.Screen):
    """A link, a folder or a FIFO in place of a changed attributes file opens no `check-attr`
    of its own: git never follows the worktree's link, and each is refused as `refused:kind`, so
    the screen never commits one and its text is never read from a tree. A FIFO among other
    changed attributes files opens none either (n383, `test_tw45_write_attrs.py`), and an
    untracked one in or above the folder of a tracked file is refused before the listing (n404,
    `test_tw50_write_fifo.py`); a tracked one, where the listing's `git status` must hash a
    tracked file in or below its folder, stalls that `git status` first: `refused:git` at the
    timeout."""
    base_files = {"m.py": "x = 1\n", ".gitattributes": "[attr]u merge=union\n*.txt merge=union\n",
                  "sub/.gitattributes": "*.txt -merge\n", "sub/x.txt": "x\n"}

    def swap(self, make):
        p = os.path.join(self.tree, "sub", ".gitattributes")
        if os.path.lexists(p):
            os.unlink(p)
        make(p)
        self.assertIsNone(W._attr_lines(p))
        with mock.patch.object(W, "_now_was", side_effect=AssertionError("check-attr asked")):
            self.assertEqual(W.unions(self.tree, ["sub/.gitattributes"], self.base), [])

    def test_a_link_opens_no_check_and_is_refused_by_its_kind(self):
        for text in ("*.txt merge=union", "*.txt u", "*.txt -diff"):
            with self.subTest(text=text):
                self.swap(lambda p: os.symlink(text, p))
                self.put("sub/x.txt", "y\n")
                for split in (True, False):
                    rec = self.settle(split=split)
                    self.assertEqual((rec["commit"], rec["refused"]),
                                     ("refused:kind", ["sub/.gitattributes"]), rec)
                self.assertEqual(self.branch_head(), self.base)
                os.unlink(os.path.join(self.tree, "sub", ".gitattributes"))

    def test_a_folder_opens_no_check_and_is_refused_by_its_kind(self):
        self.swap(os.mkdir)
        self.put("sub/.gitattributes/f", "*.txt merge=union\n")
        rec = self.settle()
        self.assertIn(rec["commit"], ("refused:kind", "refused:nested"), rec)
        self.assertEqual(self.branch_head(), self.base)

    def test_a_fifo_opens_no_check_and_is_the_screens_odd_entry(self):
        self.swap(os.mkfifo)
        self.assertEqual(W.odd(self.tree)[0], ["sub/.gitattributes"])

    def test_a_deleted_file_still_opens_the_check(self):
        os.unlink(os.path.join(self.tree, "sub", ".gitattributes"))
        self.assertEqual(W._attr_lines(os.path.join(self.tree, "sub", ".gitattributes")), [])
        self.assertEqual(W.unions(self.tree, ["sub/.gitattributes"], self.base),
                         ["sub/.gitattributes"])


# -- n373: a lone surrogate, and a name literally holding an escape ----------------------------

class ShownSurrogateTest(unittest.TestCase):
    def test_a_lone_surrogate_is_escaped_as_run_shown_does(self):
        for text in ("a\udcffb", "\ud800", "x\udfffy"):
            self.assertEqual(W.shown(text), RUN.shown(text))
        self.assertEqual(W.shown("a\udcffb"), "a\\udcffb")

    def test_raw_reads_back_exactly_what_shown_writes(self):
        for name in ("a\udcffb", "a​b", "a\x85b", "a b", "a\x1bb", "a\nb",
                     "a\\u200bb", "a\\x85b", "a\\u000ab", "a\\udcffb", "aéb"):
            self.assertEqual(W.shown(T._raw(W.shown(name))), W.shown(name), ascii(name))
        self.assertEqual(T._raw("a\\udcffb"), "a\udcffb")


class OverlapLiteralTest(S.Screen):
    def overlap(self, names):
        for name in names:
            self.put(name, "x\n")
        rec = self.settle()
        self.assertEqual(rec["commit"], "ok", rec)
        return T.overlap(self.repo, self.base, [
            {"branch": "c1", "head": rec["head"], "paths": rec["paths"]},
            {"branch": "c2", "head": "0" * 40, "paths": rec["paths"]}])

    def test_a_name_holding_an_escape_shown_writes_keeps_its_overlap(self):
        names = ["a\\u200bb.txt", "a\\x85b.txt", "a\\u2028b.txt", "a\\x1bb.txt"]
        got = self.overlap(names)
        self.assertEqual([(f["path"], f["helpers"]) for f in got["files"]],
                         [(n, ["c1", "c2"]) for n in sorted(names)], got)

    def test_a_hidden_character_name_is_still_counted_once(self):
        got = self.overlap(["a​b.txt"])
        self.assertEqual([(f["path"], f["helpers"]) for f in got["files"]],
                         [("a\\u200bb.txt", ["c1", "c2"])], got)

    def test_one_helpers_two_names_shown_alike_are_never_its_own_overlap(self):
        # review 1 F1: two files of one helper that show alike share a key, never an overlap
        for name in ["a\u2028b.txt", "a\\u2028b.txt"]:   # the character, then its escape's text
            self.put(name, "x\n")
        rec = self.settle()
        self.assertEqual(rec["commit"], "ok", rec)
        c1 = {"branch": "c1", "head": rec["head"], "paths": rec["paths"]}
        self.assertEqual(T.overlap(self.repo, self.base, [c1])["files"], [])
        idle = {"branch": "c2", "head": self.base, "paths": []}
        self.assertEqual(T.overlap(self.repo, self.base, [c1, idle])["files"], [])


if __name__ == "__main__":
    unittest.main()
