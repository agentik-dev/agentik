"""hq R37 (review 7's F1 and N3): a tracked symbolic link is judged from the commit alone.

A line reaches a `120000` entry of the index where the entry's path, part by part, equals the
line's first k parts for some k (a literal part by equality, a part with `*`, `?` or a bracket
set by a match inside that one part; as a folder on the way, only the parts before the first
`**`), or where the whole line matches the whole path. Every tracked link a line reaches is
refused by the generator and --check at exit 2, whatever its target and whatever lies on disk,
so a linked worktree (where `.git` is a file), the main checkout and a clean clone of one commit
give one exit for every link. Where the index holds a gitlink and the repository's own
`info/attributes` holds a rule, the gitlink's exit 1 comes first, in both scripts. A literal part
is compared with a tracked link's path as the volume compares names, NFD then casefold(), so no
spelling of a tracked link is read on disk (hq R40)."""

import os
import subprocess
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from test_import import ENV, PY, git
from test_root_attributes import INFO_RULE, write_info
from test_root_gates import GATES, GatesBase, root_gates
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


def fold(name):
    """The volume's comparison of two names (hq R40): Unicode normalization (NFD), then
    str.casefold()."""
    return unicodedata.normalize("NFD", name).casefold()


def nfd(name):
    return unicodedata.normalize("NFD", name)


class FoldedNameTest(GatesBase):
    """hq R40 (review 8's F1): a literal part of a line that differs from a tracked link's path
    by letter case or by Unicode normalization form alone reaches that link from the index alone,
    in the three literal walks (`line_links`, `names_link`, `own_lines`' R10 loop), so a volume
    that folds names and one that does not give one exit; the refusal names the line and the link
    as the index spells it. Before R40 the decision was the disk's: an `lstat` of the line's
    spelling, which this Mac's volume folds onto the link, and the words named the line's
    spelling, which the index does not hold. Each link is made in the index with
    `update-index --cacheinfo`, never by relying on the disk, then checked out. The fixture:
    alpha's own list holds no glob line that reaches a link, and README.md is tracked."""

    def setUp(self):
        super().setUp()
        self.tmp = Path(self._tmp.name).resolve()
        (self.repo / "README.md").write_text("readme\n")

    def base(self, own_extra="", files=None):
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(own.read_text() + own_extra)
        for name, text in (files or {}).items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text)
        self.stage()
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.commit_all()

    def two_trees(self, place, target, drop=None):
        """The link committed on branch side in a linked worktree (`.git` a file), made in the
        index and then checked out; a clean clone of side."""
        wt = self.tmp / "a" / "wt"
        git(self.repo, "worktree", "add", "-q", "-b", "side", str(wt))
        if drop:
            git(wt, "rm", "-q", "-r", "--", drop)
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(wt), env=ENV,
                              input=target, stdout=subprocess.PIPE, text=True,
                              check=True).stdout.strip()
        git(wt, "-c", "core.precomposeunicode=false", "update-index", "--add", "--cacheinfo",
            "120000,%s,%s" % (blob, place))
        git(wt, "commit", "-q", "-m", "a link")
        git(wt, "-c", "core.precomposeunicode=false", "checkout", "--", place)
        self.assertEqual(os.readlink(str(wt / place)), target)
        clone = self.tmp / "b" / "clone"
        git(self.tmp, "clone", "-q", "-b", "side", "--", str(self.repo), str(clone))
        git(clone, "branch", "-q", "main", "origin/main")   # --check's base (hq R8)
        self.assertTrue((wt / ".git").is_file())
        self.assertTrue((clone / ".git").is_dir())
        return [("linked worktree", wt), ("clone", clone)]

    def refused(self, trees, words, clean=True):
        """The generator and --check exit 2 in each tree, naming words; nothing is written. A
        name in another normalization form than this Mac's git writes prints a status line
        (core.precomposeunicode), so those pairs do not assert its absence."""
        for where, tree in trees:
            before = status(tree)
            if clean:
                self.assertEqual(before, "", where)
            for args in (("--check",), ()):
                out = gates_in(tree, *args)
                self.assertEqual(out.returncode, 2, (where, args, out.stdout + out.stderr))
                self.assertIn(words, out.stdout + out.stderr, (where, args))
            self.assertEqual(status(tree), before, where)
            self.assertEqual(git(tree, "show", "HEAD:" + LIST) + "\n",
                             (tree / LIST).read_text(), where)

    def no_disk_read(self, tree, call):
        """call(module, root) with os.path.islink raising for any path a tracked link's path
        equals under the volume's fold: the decision is the index's alone, on any volume."""
        rg = root_gates()
        root = Path(git(tree, "rev-parse", "--show-toplevel")).resolve()
        folded = {fold(n) for n, m in rg.modes(root).items() if rg.SYMLINK in m}
        real = os.path.islink

        def islink(path):
            rel = os.path.relpath(os.fsdecode(path), str(root))
            if fold(rel) in folded:
                raise AssertionError("os.path.islink(%r): a tracked link read on disk" % rel)
            return real(path)

        with mock.patch("os.path.islink", islink):
            return call(rg, root)

    # the pairs: (own lines added, files added, the link, its target, a path removed first,
    # the words)
    AGENTS = ("", {}, "plugins/alpha/agents.md", "../../README.md", None,
              "'plugins/alpha/AGENTS.md' names a symbolic link, 'plugins/alpha/agents.md'")
    DEC = ("DEC/one.md\n", {}, "plugins/alpha/dec", "../../packages/beta", None,
           "the line 'DEC/one.md' names a symbolic link, 'plugins/alpha/dec'")
    CLAUDE = ("", {}, "plugins/alpha/.CLAUDE", "../../packages/beta", "plugins/alpha/.claude",
              "alpha (plugins/alpha/.claude/edit-gates): plugins/alpha/.CLAUDE is a symbolic "
              "link, and an own list is read through none (hq R10)")
    # the same three by normalization form alone: the line in NFC, the link in NFD. The line
    # `plugins/café/AGENTS.md` is written for a tracked folder `plugins/café` (NFC), so the link
    # `plugins/café/AGENTS.md` (NFD) puts that folder in the index in both forms: hq R22's
    # refusal, with the same fold, comes first and names both
    CAFE = "plugins/café"
    N_AGENTS = ("", {CAFE + "/notes.md": "notes\n"}, nfd(CAFE) + "/AGENTS.md", "../../README.md",
                None, "the tracked paths %r and %r differ by case alone"
                % (nfd(CAFE), CAFE))
    N_DEC = ("déc/one.md\n", {}, nfd("plugins/alpha/déc"), "../../packages/beta", None,
             "the line 'déc/one.md' names a symbolic link, %r"
             % nfd("plugins/alpha/déc"))
    N_CLAUDE = ("", {"components.tsv": "# name\tprefix\tsource\nalpha\tplugins/alpha\tsrc-alpha\n"
                                       "beta\tpackages/beta\tsrc-beta\n"
                                       "gamma\t%s\tsrc-gamma\n" % CAFE},
                nfd(CAFE), "../packages/beta", None,
                "gamma (%s/.claude/edit-gates): %s is a symbolic link, and an own list is read "
                "through none (hq R10)" % (CAFE, nfd(CAFE)))

    def trees_of(self, pair):
        own, files, place, target, drop, words = pair
        self.base(own, files)
        return self.two_trees(place, target, drop=drop), words

    def test_a_structural_line_spelled_otherwise_than_the_link(self):
        """The link plugins/alpha/agents.md; alpha's structural line plugins/alpha/AGENTS.md:
        the generator and --check in a linked worktree and a clean clone."""
        self.refused(*self.trees_of(self.AGENTS))

    def test_a_structural_line_spelled_otherwise_reads_no_disk(self):
        trees, words = self.trees_of(self.AGENTS)
        for where, tree in trees:
            with self.subTest(where=where):
                found = self.no_disk_read(tree, lambda rg, root: rg.line_links(
                    root, "plugins/alpha/AGENTS.md", rg.links_of(root)))
                self.assertEqual(found, "plugins/alpha/agents.md")
                with self.assertRaises(ValueError) as caught:
                    self.no_disk_read(tree, lambda rg, root: rg.render(root))
                self.assertIn(words, str(caught.exception))

    def test_an_own_line_spelled_otherwise_than_the_link(self):
        """alpha's own line DEC/one.md; the link plugins/alpha/dec: the generator and --check in
        a linked worktree and a clean clone."""
        self.refused(*self.trees_of(self.DEC))

    def test_an_own_line_spelled_otherwise_reads_no_disk(self):
        trees, words = self.trees_of(self.DEC)
        for where, tree in trees:
            with self.subTest(where=where):
                found = self.no_disk_read(tree, lambda rg, root: rg.names_link(
                    root, "plugins/alpha", "DEC/one.md", rg.files_of(root, "plugins/alpha")))
                self.assertEqual(found, "plugins/alpha/dec")
                found = self.no_disk_read(tree, lambda rg, root: rg.line_links(
                    root, "plugins/alpha/DEC/one.md", rg.links_of(root)))
                self.assertEqual(found, "plugins/alpha/dec")
                with self.assertRaises(ValueError) as caught:
                    self.no_disk_read(tree, lambda rg, root: rg.render(root))
                self.assertIn(words, str(caught.exception))

    def test_a_list_folder_spelled_otherwise_than_the_link(self):
        """hq R10's loop: the link plugins/alpha/.CLAUDE in place of alpha's .claude folder: the
        generator and --check in a linked worktree and a clean clone."""
        self.refused(*self.trees_of(self.CLAUDE))

    def test_a_list_folder_spelled_otherwise_reads_no_disk(self):
        trees, words = self.trees_of(self.CLAUDE)
        for where, tree in trees:
            with self.subTest(where=where):
                with self.assertRaises(ValueError) as caught:
                    self.no_disk_read(tree, lambda rg, root: rg.own_lines(
                        root, "plugins/alpha", "alpha (plugins/alpha/.claude/edit-gates)"))
                self.assertIn(words, str(caught.exception))

    def test_a_structural_line_in_another_normalization_form(self):
        """The line plugins/café/AGENTS.md (NFC), the link plugins/café/AGENTS.md (NFD): exit 2
        in both trees by hq R22's refusal; line_links finds the link from the index alone."""
        trees, words = self.trees_of(self.N_AGENTS)
        self.refused(trees, words, clean=False)
        for where, tree in trees:
            with self.subTest(where=where):
                found = self.no_disk_read(tree, lambda rg, root: rg.line_links(
                    root, self.CAFE + "/AGENTS.md", rg.links_of(root)))
                self.assertEqual(found, nfd(self.CAFE) + "/AGENTS.md")
                with self.assertRaises(ValueError) as caught:
                    self.no_disk_read(tree, lambda rg, root: rg.render(root))
                self.assertIn(words, str(caught.exception))

    def test_an_own_line_in_another_normalization_form(self):
        """alpha's own line déc/one.md (NFC); the link plugins/alpha/déc (NFD)."""
        trees, words = self.trees_of(self.N_DEC)
        self.refused(trees, words, clean=False)
        for where, tree in trees:
            with self.subTest(where=where):
                link = nfd("plugins/alpha/déc")
                found = self.no_disk_read(tree, lambda rg, root: rg.names_link(
                    root, "plugins/alpha", "déc/one.md", rg.files_of(root, "plugins/alpha")))
                self.assertEqual(found, link)
                found = self.no_disk_read(tree, lambda rg, root: rg.line_links(
                    root, "plugins/alpha/déc/one.md", rg.links_of(root)))
                self.assertEqual(found, link)
                with self.assertRaises(ValueError) as caught:
                    self.no_disk_read(tree, lambda rg, root: rg.render(root))
                self.assertIn(words, str(caught.exception))

    def test_a_list_folder_in_another_normalization_form(self):
        """hq R10's loop: the component gamma at plugins/café (NFC, its components.tsv line);
        the link plugins/café (NFD) in place of its folder."""
        trees, words = self.trees_of(self.N_CLAUDE)
        self.refused(trees, words, clean=False)
        for where, tree in trees:
            with self.subTest(where=where):
                with self.assertRaises(ValueError) as caught:
                    self.no_disk_read(tree, lambda rg, root: rg.own_lines(
                        root, self.CAFE, "gamma (%s/.claude/edit-gates)" % self.CAFE))
                self.assertIn(words, str(caught.exception))

    def test_a_link_no_line_names_under_the_fold_is_accepted(self):
        """The control: plugins/alpha/other.md, which no line names in any spelling."""
        self.base()
        for where, tree in self.two_trees("plugins/alpha/other.md", "../../README.md"):
            self.assertEqual(status(tree), "", where)
            for args in (("--check",), ()):
                out = gates_in(tree, *args)
                self.assertEqual(out.returncode, 0, (where, args, out.stdout + out.stderr))
            self.assertEqual(status(tree), "", where)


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
