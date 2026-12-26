#!/usr/bin/python3
"""Fill row tw14-screen: the lane's screen of a helper's tree before its commit (the adversarial
review of the commit path). B1, a gated name spelled with a character the volume folds; B2, a
git folder's layout committed under a plain folder; B3's write side, an attributes file that
sets `merge=union`; B4, a screened file swapped between the screen and `git add`; B5, a file
over the size bound (review 1 N3: `refused:size`); review 1 F1, a git folder's `HEAD` and its
store split across two branches; n176's rest, a configured clean filter the listing's
`git status` runs on a path a helper's attributes file routes.

Run as `python3 tests/test_tw14_screen.py [Class]`. Every repo a throwaway in a temp folder,
every key made up; no turn and no check runs. Stdlib, 3.9.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
from apilane import write as W  # noqa: E402

S = chr(0x17F)     # the long s, which APFS folds to `s`


def put(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as fh:
        fh.write(text)


class Screen(unittest.TestCase):
    base_files = {"m.py": "x = 1\n", "n.txt": "n\n"}

    def git(self, *a, cwd=None):
        p = subprocess.run(["git", "-C", cwd or self.repo] + list(a), check=True,
                           capture_output=True)
        return p.stdout.decode().strip()

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="tw14-"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.home = os.path.join(self.d, "home")
        os.makedirs(self.home)
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        self.git("config", "maintenance.auto", "false")
        self.git("config", "gc.auto", "0")
        self.git("config", "user.email", "made-up@localhost")
        self.git("config", "user.name", "A")
        for rel, text in self.base_files.items():
            put(os.path.join(self.repo, rel), text)
        self.git("add", "--", *self.base_files)
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.tree = os.path.join(self.repo, ".claude", "worktrees", "c1")
        self.w = {"repo": self.repo, "worktree": self.tree, "branch": "c1", "from": "main",
                  "from_sha": self.base}
        self.assertIsNone(W.make(self.w))

    def put(self, rel, text, mode="w"):
        put(os.path.join(self.tree, rel), text, mode)

    def settle(self, split=True, **kw):
        return W.settle(self.w, state="ok", label="t", run="c1", home=self.home, split=split,
                        **kw)

    def branch_head(self):
        return self.git("rev-parse", "c1")


# -- B1 (S1): a gated name a folding volume reads as the real one ---------------------------------

class FoldTest(Screen):
    def test_b1_a_long_s_settings_file_is_refused_with_and_without_a_check(self):
        self.put(".claude/%settings.json" % S, '{"hooks": {}}\n')
        for split in (True, False):
            rec = self.settle(split=split)
            self.assertEqual(rec["commit"], "refused:gated", (split, rec))
        self.assertEqual(self.branch_head(), self.base)

    def test_b1_folded_fixed_names_and_a_folded_hooks_part_are_gated(self):
        names = ["DECI%sION%s.md" % (S, S), "docs/%settings.local.json" % S,
                 ".claude/hoo%ss/x.sh" % chr(0x212A), "CLAUDE.MD"]
        self.assertEqual(W.gated(self.tree, self.repo, self.home, names), names)

    def test_b1_an_ordinary_name_with_a_non_ascii_letter_commits(self):
        self.put("docs/caf%s.md" % chr(0xE9), "x\n")
        self.assertEqual(self.settle()["commit"], "ok")

    def test_b1_check_paths_reads_a_folded_make_name_and_top(self):
        self.assertEqual(W.check_paths(["MAKEFILE", "SCRIPTS/x", "src/a.py"], []),
                         ["MAKEFILE", "SCRIPTS/x"])


# -- B2 (S1): a git folder's layout under a plain folder -----------------------------------------

class DirectoryNames(unittest.TestCase):
    def test_only_real_directories_use_the_shared_child_test(self):
        from _vendor.agentik_core import settle
        with mock.patch.object(W.os, "lstat") as lookup, \
                mock.patch.object(W.os, "listdir") as children, \
                mock.patch.object(settle, "has_git_layout", wraps=settle.has_git_layout) as check:
            lookup.return_value.st_mode = W.stat.S_IFDIR
            for names, expected in ((["Head", "objectſ", "REFS"], True),
                                    (["HEAD", "commonDIR"], True),
                                    (["HEAD", "refs.md"], False)):
                children.return_value = names
                self.assertEqual(W._gitdir("folder"), expected)
            self.assertEqual(check.call_count, 3)
            lookup.return_value.st_mode = W.stat.S_IFLNK
            self.assertFalse(W._gitdir("folder"))
            self.assertEqual(children.call_count, 3)
            lookup.side_effect = OSError()
            self.assertFalse(W._gitdir("folder"))


class BareTest(Screen):
    def plant(self):
        self.put("fixtures/repo/HEAD", "ref: refs/heads/main\n")
        self.put("fixtures/repo/config", "[core]\n\tworktree = ..\n")
        self.put("fixtures/repo/objects/info/keep", "")
        self.put("fixtures/repo/refs/heads/keep", "")

    def test_b2_a_bare_layout_is_refused_nested_with_and_without_a_check(self):
        self.plant()
        for split in (True, False):
            rec = self.settle(split=split)
            self.assertEqual(rec["commit"], "refused:nested", (split, rec))
            self.assertIn("fixtures/repo", rec["refused"])
        self.assertEqual(self.branch_head(), self.base)

    def test_b2_a_commondir_layout_is_refused(self):
        self.put("fixtures/a/HEAD", "ref: refs/heads/main\n")
        self.put("fixtures/a/commondir", "../b\n")
        self.assertEqual(self.settle()["commit"], "refused:nested")

    def test_b2_a_folder_with_a_head_file_alone_commits(self):
        self.put("docs/HEAD", "x\n")
        self.put("docs/refs.md", "x\n")
        self.assertEqual(self.settle()["commit"], "ok")


# -- review 1 F1: a git folder split across two branches of one base ----------------------------

# n276: with no `repositoryformatversion` git refuses the folder (exit 128) and runs nothing,
# so the "not run" assertion could not fail; the review's check script's text.
FSMONITOR = ('[core]\n\trepositoryformatversion = 0\n\tbare = false\n\tworktree = ..\n'
             '\tfsmonitor = "touch %s; false"\n')


class SplitTest(Screen):
    """The reviewer's probe: one branch holds a git folder's store, another its `HEAD` and a
    `config` naming a command; each settles alone, and a merge would assemble the folder."""

    def worktree(self, name):
        tree = os.path.join(self.repo, ".claude", "worktrees", name)
        w = dict(self.w, worktree=tree, branch=name)
        self.assertIsNone(W.make(w))
        return w

    def settle_in(self, w, files, split):
        for rel, text in files.items():
            put(os.path.join(w["worktree"], rel), text)
        return W.settle(w, state="ok", label="t", run=w["branch"], home=self.home, split=split)

    def test_f1_the_head_half_is_refused_and_a_merge_runs_no_command(self):
        mark = os.path.join(self.d, "marked")
        for split in (True, False):
            n = "s%d" % split
            store = self.settle_in(self.worktree(n + "a"), {"fx/u/objects/info/keep": "",
                                                            "fx/u/refs/heads/keep": ""}, split)
            self.assertEqual(store["commit"], "ok", (split, store))
            head = self.settle_in(self.worktree(n + "b"), {"fx/u/HEAD": "ref: refs/heads/main\n",
                                                           "fx/u/config": FSMONITOR % mark},
                                  split)
            self.assertEqual((head["commit"], head["refused"]),
                             ("refused:nested", ["fx/u/HEAD"]), (split, head))
            self.assertEqual(self.git("rev-parse", n + "b"), self.base)
        self.git("merge", "-q", "--no-edit", "s1a")
        self.git("merge", "-q", "--no-edit", "s1b")
        inner = os.path.join(self.repo, "fx", "u")
        subprocess.run(["git", "status", "--short"], cwd=inner, capture_output=True)
        self.assertFalse(os.path.exists(mark), "the planted command ran")

    def test_f1_every_head_git_accepts_is_refused_and_a_commondir(self):
        oid = "0123456789abcdef" * 4
        for i, (rel, text) in enumerate([("a/HEAD", "ref: refs/heads/main\n"),
                                         ("b/head", "ref:\t refs/heads/x"),
                                         ("c/HEAD", oid[:40] + "\n"),
                                         ("d/HEAD", oid.upper()),
                                         ("e/HEAD", oid[:40] + " trailing\n"),
                                         ("f/commondir", "anything\n")]):
            w = self.worktree("h%d" % i)
            rec = self.settle_in(w, {rel: text}, True)
            self.assertEqual((rec["commit"], rec["refused"]), ("refused:nested", [rel]),
                             (rel, rec))

    def test_f1_a_file_named_head_with_other_bytes_commits(self):
        self.put("docs/HEAD", "The file a release note names: refs/heads are listed below.\n")
        self.put("docs/config", "[core]\n")
        self.put("docs/HEAD.md", "ref: refs/heads/main\n")
        self.assertEqual(self.settle()["commit"], "ok")


# -- B3, the write side: an attributes file that sets merge=union --------------------------------

class UnionTest(Screen):
    def test_b3_an_attributes_file_setting_merge_union_is_refused(self):
        self.put("docs/.gitattributes", "# joined\n*.py   merge=union\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]),
                         ("refused:gated", ["docs/.gitattributes"]), rec)

    def test_b3_an_ordinary_attributes_file_commits(self):
        self.put(".gitattributes", "*.py diff=python\n# merge=union is not set here\n")
        self.assertEqual(self.settle()["commit"], "ok")


# -- B4: a screened file swapped between the screen and the add ----------------------------------

class SwapTest(Screen):
    def test_b4_a_file_swapped_for_a_link_after_the_screen_is_not_committed(self):
        self.put("a.py", "x = 2\n")

        def swap(_paths):
            p = os.path.join(self.tree, "a.py")
            os.unlink(p)
            os.symlink("/etc/passwd", p)
        rec = self.settle(before_commit=swap)
        self.assertEqual(rec["commit"], "refused:git", rec)
        self.assertIn("a.py", rec.get("error") or "")
        self.assertEqual(self.branch_head(), self.base)

    def test_b4_a_file_rewritten_after_the_screen_is_not_committed(self):
        self.put("a.py", "x = 2\n")
        rec = self.settle(before_commit=lambda _p: self.put("a.py", "AGE-SECRET-KEY-1XYZ\n"))
        self.assertEqual(rec["commit"], "refused:git", rec)
        self.assertEqual(self.branch_head(), self.base)

    def test_b4_a_file_the_base_converts_on_add_commits(self):
        put(os.path.join(self.repo, ".gitattributes"), "*.txt text eol=lf\n")
        self.git("add", ".gitattributes")
        self.git("commit", "-qm", "attrs")
        tree = os.path.join(self.repo, ".claude", "worktrees", "c2")
        self.w = dict(self.w, worktree=tree, branch="c2", from_sha=self.git("rev-parse", "HEAD"))
        self.assertIsNone(W.make(self.w))
        put(os.path.join(tree, "c.txt"), "a\r\nb\r\n")
        self.assertEqual(self.settle()["commit"], "ok")


# -- B5: the size bound and the scan in chunks ---------------------------------------------------

class SizeTest(Screen):
    def test_b5_a_file_over_the_bound_is_refused_before_it_is_read(self):
        with open(os.path.join(self.tree, "data.bin"), "wb") as fh:
            fh.truncate(W.SIZE_CAP + 1)
        with mock.patch.object(W, "_scan", side_effect=AssertionError("read")):
            kind, leak = W.kinds(self.tree, ["data.bin"], None, strict=True)
        self.assertEqual((kind, leak), (["data.bin"], []))
        for split in (True, False):     # review 1 N3: the refusal says it is the size
            rec = self.settle(split=split)
            self.assertEqual((rec["commit"], rec["refused"]), ("refused:size", ["data.bin"]), rec)

    def test_n3_another_kind_beside_a_file_over_the_bound_is_refused_as_a_kind(self):
        with open(os.path.join(self.tree, "data.bin"), "wb") as fh:
            fh.truncate(W.SIZE_CAP + 1)
        os.symlink("m.py", os.path.join(self.tree, "l"))
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:kind", ["l"]), rec)

    def test_b5_a_key_across_two_chunks_is_found(self):
        self.put("k.txt", "x" * 13 + "AGE-SECRET-KEY-1ABC\n")
        with mock.patch.object(W, "CHUNK", 16):
            self.assertEqual(W.kinds(self.tree, ["k.txt"], None)[1], ["k.txt"])
            self.assertEqual(W.kinds(self.tree, ["k.txt"], "made-up-value-77")[1], ["k.txt"])


# -- n176's rest: the listing's git status and a configured clean filter -------------------------

class ListingFilterTest(Screen):
    def configure(self):
        self.mark = os.path.join(self.d, "marked")
        self.git("config", "filter.mark.clean", "touch %s; cat" % self.mark)
        later = time.time() + 100      # stat-dirty: the status hashes n.txt again
        os.utime(os.path.join(self.tree, "n.txt"), (later, later))

    def test_n176_the_listing_runs_no_filter_a_helpers_attributes_file_routes(self):
        self.configure()
        self.put(".gitattributes", "*.txt filter=mark\n")
        rec = self.settle()
        self.assertFalse(os.path.exists(self.mark), "the clean filter ran")
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["n.txt"]), rec)

    def test_n176_a_route_the_base_holds_still_commits(self):
        put(os.path.join(self.repo, ".git", "info", "attributes"), "*.txt filter=mark\n")
        self.configure()
        self.put("n.txt", "m\n")
        self.assertEqual(self.settle()["commit"], "ok")


if __name__ == "__main__":
    unittest.main()
