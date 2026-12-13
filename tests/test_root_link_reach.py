"""hq R37 (review 7's F1 and N3): a tracked symbolic link is judged from the commit alone.

A line reaches a `120000` entry of the index where the entry's path, part by part, equals the
line's first k parts for some k (a literal part by equality, a part with `*`, `?` or a bracket
set by a match inside that one part; as a folder on the way, only the parts before the first
`**`), or where the whole line matches the whole path. Every tracked link a line reaches is
refused by the generator and --check at exit 2, whatever its target and whatever lies on disk,
so a linked worktree (where `.git` is a file), the main checkout and a clean clone of one commit
give one exit for every link. Where the index holds a gitlink and the repository's own
`info/attributes` holds a rule, the gitlink's exit 1 comes first, in both scripts."""

import os
import subprocess
import unittest
from pathlib import Path

from test_import import ENV, PY, git
from test_root_attributes import INFO_RULE, write_info
from test_root_gates import GATES, GatesBase
import test_root_hygiene as th
from test_root_hygiene import LIST, RootHygieneBase, commit
from test_root_gitlinks import SHA3, gitlink

OWN_EXTRA = "*/one.md\n"


def gates_in(cwd, *args):
    return subprocess.run([PY, str(GATES), *args], cwd=str(cwd), env=ENV,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def status(cwd):
    return git(cwd, "status", "--porcelain", "--untracked-files=all")


class CommitAloneBase(GatesBase):
    """The fixture's list written and committed on main, with alpha's own glob line `*/one.md`
    and a tracked README.md; self.tmp holds the scratch repository's checkout at `mono`."""

    def setUp(self):
        super().setUp()
        self.tmp = Path(self._tmp.name).resolve()
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(own.read_text() + OWN_EXTRA)
        (self.repo / "README.md").write_text("readme\n")
        self.stage()
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.commit_all()
        self.base = git(self.repo, "rev-parse", "HEAD")


class TheReviewsF1Test(CommitAloneBase):
    """Review 7's F1: a committed link whose target resolves differently in a linked worktree
    and in a clean clone of the same commit. Before R37 the worktree's two runs exit 0."""

    def worktree_run(self, target, beside_clone=None):
        wt = self.tmp / "a" / "wt"
        git(self.repo, "worktree", "add", "-q", "-b", "side", str(wt))
        self.assertTrue((wt / ".git").is_file())
        os.symlink(target, str(wt / "lnk"))
        git(wt, "add", "--", "lnk")
        gen = gates_in(wt)
        git(wt, "commit", "-q", "-m", "a link")
        self.assertEqual(status(wt), "")
        if beside_clone:
            (self.tmp / "b" / beside_clone).mkdir(parents=True)
        clone = self.tmp / "b" / "clone"
        git(self.tmp, "clone", "-q", "-b", "side", "--", str(self.repo), str(clone))
        git(clone, "branch", "-q", "main", "origin/main")   # --check's base (hq R8)
        self.assertTrue((clone / ".git").is_dir())
        self.assertEqual(status(clone), "")
        runs = [("worktree, the generator", gen), ("worktree, --check", gates_in(wt, "--check")),
                ("clone, --check", gates_in(clone, "--check")),
                ("clone, the generator", gates_in(clone))]
        for where, out in runs:
            self.assertEqual(out.returncode, 2, (where, out.stdout + out.stderr))
            self.assertIn("names a symbolic link, 'lnk'", out.stdout + out.stderr, where)
        for tree in (wt, clone):
            self.assertEqual(git(tree, "show", "HEAD:" + LIST) + "\n",
                             (tree / LIST).read_text(), tree)

    def test_a_link_to_dot_git(self):
        self.worktree_run(".git")

    def test_a_link_that_leaves_the_repository(self):
        """`../ext`: none beside the worktree, a folder beside the clone."""
        self.worktree_run("../ext", beside_clone="ext")
        self.assertFalse(os.path.lexists(str(self.tmp / "a" / "ext")))


class ThePropertyTest(CommitAloneBase):
    """hq R37's property: each placement with each target, committed; the generator and --check
    in a linked worktree, in the main checkout and in a clean clone of the commit give one exit
    code; the placements a line reaches give 2, the one no line reaches gives 0. The targets are
    given from the top: a tracked file, a tracked folder, nothing, `.git` (a file in the linked
    worktree, a folder in the other two) and a path outside the repository (`../ext`: a folder
    beside the clones, nothing beside the worktrees, a plain file beside the main checkout)."""

    PLACES = [("lnk", True), ("tools/lnk", True), ("plugins/alpha/dec", True),
              ("plugins/alpha/.claude", True), ("x/y/.gitattributes", True),
              ("tools/a/b/lnk", False)]
    TARGETS = ["README.md", "packages/beta", "nowhere", ".git", "../ext"]

    def place(self, i, path, target):
        """Branch p<i> from the base in the main checkout, holding the link; the list rewritten
        by the generator before the commit where it writes one."""
        branch = "p%d" % i
        git(self.repo, "checkout", "-q", "-B", branch, self.base)
        if path == "plugins/alpha/.claude":
            git(self.repo, "rm", "-q", "-r", "--", path)
        full = self.repo / path
        full.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(os.path.relpath(target, os.path.dirname(path) or "."), str(full))
        git(self.repo, "add", "--", path)
        self.run_gates()
        git(self.repo, "add", "-f", "--", LIST)
        git(self.repo, "commit", "-q", "-m", "%s -> %s" % (path, target))
        return branch

    def three(self, i, branch):
        wt = self.tmp / "a" / ("w%d" % i)
        git(self.repo, "worktree", "add", "-q", "--detach", str(wt), branch)
        clone = self.tmp / "b" / ("c%d" % i)
        git(self.tmp, "clone", "-q", "-b", branch, "--", str(self.repo), str(clone))
        git(clone, "branch", "-q", "main", "origin/main")   # --check's base (hq R8)
        self.assertTrue((wt / ".git").is_file())
        return [("linked worktree", wt), ("main checkout", self.repo), ("clone", clone)]

    def test_one_exit_code_in_the_three_trees_for_every_pair(self):
        (self.tmp / "b" / "ext").mkdir(parents=True)
        (self.tmp / "ext").write_text("a plain file beside the main checkout\n")
        i = 0
        for path, reached in self.PLACES:
            for target in self.TARGETS:
                i += 1
                with self.subTest(path=path, target=target):
                    trees = self.three(i, self.place(i, path, target))
                    codes = []
                    for where, tree in trees:
                        self.assertEqual(status(tree), "", where)
                        for args in (("--check",), ()):
                            out = gates_in(tree, *args)
                            codes.append(out.returncode)
                            if reached:
                                self.assertIn(path, out.stdout + out.stderr, (where, args))
                            else:
                                self.assertEqual(out.returncode, 0,
                                                 (where, args, out.stdout + out.stderr))
                    self.assertEqual(codes, [2 if reached else 0] * 6, codes)
        self.assertFalse(os.path.lexists(str(self.tmp / "a" / "ext")))


class TheOrderGatesTest(GatesBase):
    """Review 7's N3: a gitlink in the index with a rule in info/attributes is exit 1 naming
    the gitlink, from the generator and --check; before R37 it was exit 2, the attribute file
    named."""

    def test_the_gitlink_first(self):
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        gitlink(self.repo, "plugins/submod", SHA3)
        git(self.repo, "commit", "-q", "-m", "a gitlink")
        write_info(self.repo, INFO_RULE)
        for args in ((), ("--check",)):
            with self.subTest(args=args):
                out = self.run_gates(*args)
                self.assertEqual(out.returncode, 1, (args, out.stdout + out.stderr))
                self.assertIn("'plugins/submod' is a gitlink", out.stdout, args)


class TheOrderHygieneTest(RootHygieneBase):
    """Review 7's N3 for scripts/root-hygiene: the tree scan and the range."""

    def test_the_gitlink_first(self):
        commit(self.mono, {LIST: th.GateRangeTest.ROOT_LIST}, "the list")
        git(self.mono, "checkout", "-q", "-b", "side")
        gitlink(self.mono, "plugins/submod", SHA3)
        git(self.mono, "commit", "-q", "-m", "a gitlink")
        write_info(self.mono, INFO_RULE)
        for what, args in (("the tree scan", ("--require-private",)),
                           ("the range", ("--require-private", "--range", "main..side"))):
            with self.subTest(what=what):
                out = self.run_hygiene(*args)
                self.assertEqual(out.returncode, 1, (what, out.stdout + out.stderr))
                self.assertIn("plugins/submod  edit-gates  a gitlink", out.stdout, what)


if __name__ == "__main__":
    unittest.main()
