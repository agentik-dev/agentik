"""hq R22 (the stage 1c review's F2): no path differs from another by case alone.

scripts/root-hygiene, in a range and in the tree, and scripts/root-gates --check refuse a tree
holding two paths equal after str.casefold(), and any spelling of `.claude/edit-gates` that is
not lowercase; the range screen reads a list's first parent by casefold() when it computes what
a commit removed. Each tree is built in the index with `git update-index --cacheinfo`, so the
tests run on a volume that folds case as on one that does not. Two paths are compared as the
volume compares them, Unicode normalization (NFD) and then casefold() (hq R40)."""

import subprocess
import unicodedata
import unittest

import test_root_hygiene as th
from test_import import ENV, git
from test_root_gates import GatesBase
from test_root_hygiene import LIST, RootHygieneBase, commit, root_hygiene


def put(repo, path, text):
    """Stage text at path through the index alone, never the disk; the path as written, in its
    own normalization form (git's precomposition of arguments off)."""
    blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(repo), env=ENV,
                          input=text, stdout=subprocess.PIPE, text=True, check=True).stdout
    git(repo, "-c", "core.precomposeunicode=false", "update-index", "--add", "--cacheinfo",
        "100644,%s,%s" % (blob.strip(), path))


# hq R40: one name in two Unicode normalization forms, which a volume that folds names (this
# Mac's) holds as one file
NFC = "notes/café.md"
NFD = unicodedata.normalize("NFD", NFC)


def commit_index(repo, message):
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


class CaseRangeTest(RootHygieneBase):
    def setUp(self):
        super().setUp()
        commit(self.mono, {LIST: th.GateRangeTest.ROOT_LIST}, "the list")
        git(self.mono, "checkout", "-q", "-b", "side")

    def screen(self):
        return self.run_hygiene("--require-private", "--range", "main..side")

    def test_the_reviews_probe_d2b_a_capital_list_beside_the_list_is_red(self):
        put(self.mono, ".claude/EDIT-GATES", "# empty!\n")
        sha = commit_index(self.mono, "a list in capitals")
        out = self.screen()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%s  .claude/EDIT-GATES  edit-gates  spells %s otherwise than in lowercase"
                      % (sha[:12], LIST), out.stdout)
        self.assertIn("%s  .claude/EDIT-GATES  edit-gates  differs from %r by case alone"
                      % (sha[:12], LIST), out.stdout)
        if root_hygiene().folds(self.mono):
            # before is the first parent's list, found by casefold(): every pattern removed
            self.assertIn("%s  .claude/EDIT-GATES  edit-gates  removes %r"
                          % (sha[:12], "plugins/one/CLAUDE.md"), out.stdout)

    def test_two_other_paths_equal_after_casefold_are_red(self):
        put(self.mono, "notes/Plan.md", "one\n")
        put(self.mono, "notes/PLAN.md", "two\n")
        sha = commit_index(self.mono, "two spellings")
        out = self.screen()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%s  notes/Plan.md  edit-gates  differs from %r by case alone"
                      % (sha[:12], "notes/PLAN.md"), out.stdout)

    def test_two_folders_equal_after_casefold_are_red(self):
        put(self.mono, "Notes/a.md", "one\n")
        put(self.mono, "notes/b.md", "two\n")
        sha = commit_index(self.mono, "two folder spellings")
        out = self.screen()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%s  notes  edit-gates  differs from 'Notes' by case alone" % sha[:12],
                      out.stdout)

    def test_an_own_list_spelled_otherwise_alone_is_red(self):
        put(self.mono, "plugins/one/.Claude/edit-gates", "CLAUDE.md\n")
        sha = commit_index(self.mono, "an own list in another spelling")
        out = self.screen()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%s  plugins/one/.Claude/edit-gates  edit-gates  spells" % sha[:12],
                      out.stdout)

    def test_two_paths_in_two_normalization_forms_are_red(self):
        """hq R40: R22's fold is the volume's, NFD then casefold(), in the range and the tree."""
        put(self.mono, NFC, "one\n")
        put(self.mono, NFD, "two\n")
        sha = commit_index(self.mono, "two normalization forms")
        names = git(self.mono, "ls-tree", "-r", "-z", "--name-only", "HEAD").split("\0")
        self.assertIn(NFC, names)
        self.assertIn(NFD, names)
        for out, lead in ((self.screen(), sha[:12] + "  "),
                          (self.run_hygiene("--require-private"), "")):
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            for name, other in ((NFC, NFD), (NFD, NFC)):
                self.assertIn("%s%s  edit-gates  differs from %r by case alone"
                              % (lead, name, other), out.stdout)

    def test_the_tree_scan_is_red(self):
        put(self.mono, "notes/Plan.md", "one\n")
        put(self.mono, "notes/PLAN.md", "two\n")
        commit_index(self.mono, "two spellings")
        out = self.run_hygiene("--require-private")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("notes/Plan.md  edit-gates  differs from 'notes/PLAN.md' by case alone",
                      out.stdout)


class CaseCheckTest(GatesBase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()

    def assert_refused(self, path):
        before = (self.repo / LIST).read_bytes()
        for args in (("--check",), ()):
            out = self.run_gates(*args)
            self.assertNotEqual(out.returncode, 0, (args, out.stdout + out.stderr))
            self.assertIn(repr(path), out.stdout + out.stderr, args)
        self.assertEqual((self.repo / LIST).read_bytes(), before)

    def test_a_capital_list_beside_the_list(self):
        put(self.repo, ".claude/EDIT-GATES", "# empty!\n")
        commit_index(self.repo, "a list in capitals")
        self.assert_refused(".claude/EDIT-GATES")

    def test_two_paths_equal_after_casefold(self):
        put(self.repo, "packages/beta/Notes.md", "one\n")
        put(self.repo, "packages/beta/NOTES.md", "two\n")
        commit_index(self.repo, "two spellings")
        self.assert_refused("packages/beta/Notes.md")

    def test_a_list_spelled_otherwise_alone(self):
        put(self.repo, "packages/beta/.claude/Edit-Gates", "CLAUDE.md\n")
        commit_index(self.repo, "an own list in another spelling")
        self.assert_refused("packages/beta/.claude/Edit-Gates")

    def test_two_paths_in_two_normalization_forms(self):
        """hq R40: R22's fold is the volume's, NFD then casefold()."""
        put(self.repo, "packages/beta/" + NFC, "one\n")
        put(self.repo, "packages/beta/" + NFD, "two\n")
        commit_index(self.repo, "two normalization forms")
        self.assert_refused("packages/beta/" + NFD)
        self.assert_refused("packages/beta/" + NFC)


if __name__ == "__main__":
    unittest.main()
