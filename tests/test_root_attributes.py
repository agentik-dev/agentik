"""hq R21 (the stage 1c review's F1): git attributes cannot change what a list's file holds.

`.gitattributes` and `**/.gitattributes` are structural lines of the root list; scripts/root-hygiene
refuses, in the tree and in a range, a rule that sets `working-tree-encoding`, `filter`, `diff`, a
`merge` driver other than git's built-in ones, `eol=crlf` or `ident` (the review's probes a1 and
a2); `merge=union`, which the tree's own attribute files set, stays green. scripts/root-gates
--check is red where the list on disk is not strict UTF-8 without a byte-order mark, or, in a
clean worktree, differs from HEAD's blob. Where the repository's own `info/attributes` holds a
line that is neither blank nor a comment, both scripts are exit 2 before any scan (hq R34). An
attribute is read from the index alone, never from an untracked `.gitattributes`, and never from
the system attributes file (hq R40)."""

import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from test_import import ENV, PY, git
from test_root_gates import GATES, GatesBase, instructionguard, logged_overrides, root_gates
import test_root_hygiene as th
from test_root_hygiene import LIST, RootHygieneBase, commit

# each rule the screen refuses, with the attribute its row names
REFUSED = [
    (".claude/edit-gates working-tree-encoding=UTF-16LE\n", "working-tree-encoding"),
    (".claude/edit-gates filter=lfs\n", "filter"),
    ("*.md filter\n", "filter"),
    (".claude/edit-gates diff=hide\n", "diff"),
    ("*.md diff\n", "diff"),
    ("*.md merge=ours-driver\n", "merge"),
    (".claude/edit-gates eol=crlf\n", "eol"),
    ("*.md ident\n", "ident"),
    ("[attr]sneak filter=x\n* sneak\n", "filter"),
    ('"plugins/one/a b.md" working-tree-encoding=UTF-16\n', "working-tree-encoding"),
]
# rules that stay green: the tree's own, the built-in drivers, unsetting and unspecifying
ALLOWED = ("notes/log.jsonl merge=union\nspec/log.jsonl merge=union\n"
           "# a comment filter=x\n\n*.bin -diff -merge binary\n*.txt merge=text !filter -ident\n"
           "*.dat merge=binary merge eol=lf text\n")


class AttributeRangeTest(RootHygieneBase):
    """The range screen and the tree scan of scripts/root-hygiene on a side branch's
    .gitattributes, at the top and one level down."""

    def setUp(self):
        super().setUp()
        commit(self.mono, {LIST: th.GateRangeTest.ROOT_LIST}, "the list")
        git(self.mono, "checkout", "-q", "-b", "side")

    def screen(self):
        return self.run_hygiene("--require-private", "--range", "main..side")

    def tree(self):
        return self.run_hygiene("--require-private")

    def test_each_refused_rule_is_red_in_the_range_and_the_tree(self):
        """Every refused rule in one commit, at the top and one level down: one row a rule,
        each naming its file, its line and the attribute."""
        text = "".join(rule for rule, _ in REFUSED)
        where = (".gitattributes", "plugins/one/.gitattributes")
        sha = commit(self.mono, {w: text for w in where}, "the attributes")
        lines = text.splitlines()
        for out, lead in ((self.screen(), sha[:12] + "  "), (self.tree(), "")):
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            for w in where:
                for rule, attr in REFUSED:
                    line = rule.splitlines()[0] if attr != "filter" or "sneak" not in rule \
                        else "[attr]sneak filter=x"
                    n = lines.index(line) + 1
                    self.assertIn("%s%s  edit-gates  line %d %r sets %s"
                                  % (lead, w, n, line, attr), out.stdout)
        self.assertIn("with a hit: %s" % sha[:12], self.last(self.screen()))

    def test_the_built_in_drivers_and_unset_attributes_are_green(self):
        commit(self.mono, {".gitattributes": ALLOWED, "plugins/one/.gitattributes": ALLOWED},
               "the attributes the tree sets")
        out = self.screen()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        out = self.tree()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_the_reviews_probe_a1_and_a2(self):
        """F1's probes: the attribute alone, the list untouched, is red in the range and the
        tree scan, though git leaves the branch worktree's list as it was."""
        for rule in (".claude/edit-gates working-tree-encoding=UTF-16LE\n",
                     ".claude/edit-gates eol=crlf\n"):
            with self.subTest(rule=rule):
                commit(self.mono, {".gitattributes": rule}, "a1 or a2")
                self.assertEqual(git(self.mono, "status", "--porcelain"), "")
                self.assertEqual(self.screen().returncode, 1)
                self.assertEqual(self.tree().returncode, 1)
                git(self.mono, "reset", "-q", "--hard", "main")


# hq R28 on R21: an attribute that can change a list's bytes on checkout, set on a list file
# alone, read with git check-attr (the attribute's name the row gives)
ON_LISTS = [(LIST + " text\n", "text"), ("plugins/*/.claude/edit-gates eol=lf\n", "eol"),
            ("edit-gates text=auto\n", "text")]


class ListAttributeTest(RootHygieneBase):
    """hq R28 (on R21): text, eol or ident set on .claude/edit-gates or a component's list, as
    git check-attr reads it, is red in the range and the tree; the same attributes on other
    files are not; a .gitattributes an imported commit brings is screened too."""

    def setUp(self):
        super().setUp()
        commit(self.mono, {LIST: th.GateRangeTest.ROOT_LIST,
                           "plugins/one/" + LIST: th.GateRangeTest.OWN}, "the lists")
        git(self.mono, "checkout", "-q", "-b", "side")

    def test_an_attribute_set_on_a_list_is_red(self):
        for rule, attr in ON_LISTS:
            with self.subTest(rule=rule):
                sha = commit(self.mono, {".gitattributes": rule}, "an attribute on a list")
                path = LIST if rule.startswith(LIST) else "plugins/one/" + LIST
                try:
                    for out, lead in ((self.run_hygiene("--require-private", "--range",
                                                        "main..side"), sha[:12] + "  "),
                                      (self.run_hygiene("--require-private"), "")):
                        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
                        self.assertIn("%s%s  edit-gates  git check-attr reads %s="
                                      % (lead, path, attr), out.stdout)
                finally:
                    git(self.mono, "reset", "-q", "--hard", "main")

    def test_the_same_attributes_on_other_files_are_green(self):
        commit(self.mono, {".gitattributes": "*.md text eol=lf\n*.txt text\n"}, "text files")
        out = self.run_hygiene("--require-private", "--range", "main..side")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.run_hygiene("--require-private").returncode, 0)

    def test_an_imported_commits_attributes_are_screened(self):
        commit(self.one, {".gitattributes": "*.txt filter=sneak\n"}, "a source's attribute")
        self.assertEqual(self.imp().returncode, 0)
        out = self.run_hygiene("--require-private", "--range", "main..side")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("plugins/one/.gitattributes  edit-gates  line 1 '*.txt filter=sneak' sets "
                      "filter", out.stdout)


class AttrTreeHygieneTest(RootHygieneBase):
    """hq R32 (review 5's N1): attr.tree in the repository's own configuration, naming a
    commit without the .gitattributes file, changes nothing the tree scan's check-attr reads."""

    def setUp(self):
        super().setUp()
        commit(self.mono, {LIST: th.GateRangeTest.ROOT_LIST}, "the list")
        self.plain = git(self.mono, "rev-parse", "HEAD")
        git(self.mono, "checkout", "-q", "-b", "side")

    def test_text_then_ident_set_on_the_list_under_attr_tree(self):
        for attr in ("text", "ident"):
            with self.subTest(attr=attr):
                commit(self.mono, {".gitattributes": "%s %s\n" % (LIST, attr)},
                       "an attribute on the list")
                git(self.mono, "config", "attr.tree", self.plain)
                try:
                    out = self.run_hygiene("--require-private")
                    self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
                    self.assertIn("%s  edit-gates  git check-attr reads %s=" % (LIST, attr),
                                  out.stdout)
                finally:
                    git(self.mono, "config", "--unset", "attr.tree")
                    git(self.mono, "reset", "-q", "--hard", "main")


class AttrTreeCheckTest(GatesBase):
    """hq R32 (review 5's N1): the same for scripts/root-gates --check."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        self.plain = git(self.repo, "rev-parse", "HEAD")

    def test_text_then_ident_set_on_the_list_under_attr_tree(self):
        for attr in ("text", "ident"):
            with self.subTest(attr=attr):
                (self.repo / ".gitattributes").write_text("%s %s\n" % (LIST, attr))
                git(self.repo, "add", "--", ".gitattributes")
                git(self.repo, "commit", "-q", "-m", "an attribute on the list")
                git(self.repo, "config", "attr.tree", self.plain)
                try:
                    out = self.run_gates("--check")
                    self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
                    self.assertIn("git check-attr reads %s=" % attr, out.stdout)
                finally:
                    git(self.repo, "config", "--unset", "attr.tree")
                    git(self.repo, "reset", "-q", "--hard", self.plain)


class AttributeLinesTest(GatesBase):
    """The generator writes `.gitattributes` and `**/.gitattributes`, and the session
    component's reader gates an attribute file at the top and at any depth by them."""

    def test_the_lines_and_the_readers_match(self):
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = (self.repo / LIST).read_text().splitlines()
        for line in (".gitattributes", "**/.gitattributes", "scripts/root-hygiene"):
            self.assertEqual(lines.count(line), 1, line)
        guard, env = instructionguard(), self.guard_env()
        for rel in (".gitattributes", "plugins/alpha/.gitattributes",
                    "plugins/alpha/x/y/.gitattributes", "scripts/root-hygiene"):
            self.assertTrue(guard.gated(str(self.repo / rel), env, {}), rel)


class ListBytesTest(GatesBase):
    """--check is red where the list on disk is not strict UTF-8 without a byte-order mark, or,
    in a clean worktree, differs from the bytes of HEAD's blob."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        self.path = self.repo / LIST
        self.text = self.path.read_text()

    def check(self):
        return self.run_gates("--check")

    def test_utf16_and_a_byte_order_mark_are_red(self):
        for data, says in ((self.text.encode("utf-16-le"), "UTF-8"),
                           (self.text.encode("utf-16"), "UTF-8"),
                           (b"\xef\xbb\xbf" + self.text.encode("utf-8"), "byte-order mark")):
            with self.subTest(says=says, head=data[:2]):
                self.path.write_bytes(data)
                out = self.check()
                self.assertNotEqual(out.returncode, 0, out.stdout + out.stderr)
                self.assertIn(says, out.stdout + out.stderr)

    def test_a_list_that_differs_from_heads_blob_in_a_clean_worktree_is_red(self):
        git(self.repo, "update-index", "--assume-unchanged", LIST)
        self.path.write_text(self.text + "# a comment git does not see\n")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        out = self.check()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("differs from HEAD:%s" % LIST, out.stdout)

    def test_a_fresh_checkout_under_an_encoding_attribute_is_red(self):
        """The review's a1 after its merge: the attribute turns a fresh checkout's list into
        UTF-16, which git sees as clean."""
        (self.repo / ".gitattributes").write_text(LIST + " working-tree-encoding=UTF-16LE\n")
        git(self.repo, "add", "--", ".gitattributes")
        git(self.repo, "commit", "-q", "-m", "the attribute alone")
        self.path.unlink()
        git(self.repo, "checkout", "--", LIST)
        self.assertNotEqual(self.path.read_bytes(), self.text.encode("utf-8"))
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        out = self.check()
        self.assertNotEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_an_attribute_set_on_the_list_is_red(self):
        """hq R28 on R21: --check reads git check-attr on the lists."""
        for rule, attr in ON_LISTS[:1] + [(LIST + " ident\n", "ident"),
                                          ("plugins/alpha/.claude/edit-gates eol=lf\n", "eol")]:
            with self.subTest(rule=rule):
                (self.repo / ".gitattributes").write_text(rule)
                git(self.repo, "add", "--", ".gitattributes")
                git(self.repo, "commit", "-q", "-m", "an attribute on a list")
                out = self.check()
                self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
                self.assertIn("git check-attr reads %s=" % attr, out.stdout)

    def test_the_committed_list_is_green(self):
        out = self.check()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


# hq R34 (review 6's N1): the repository's own attribute file, which ranks above every tracked
# .gitattributes; a file of blank lines and comments alone, as git's attribute reader splits it
INFO_RULE = "%s -text\n" % LIST
INFO_BLANK = "# a comment\n\n   \n\t# an indented comment\n \t\r\n"


def info_attributes(repo):
    """The repository's own attribute file, where `git rev-parse --git-path` puts it."""
    return Path(git(repo, "rev-parse", "--path-format=absolute", "--git-path",
                    "info/attributes"))


def write_info(repo, text):
    path = info_attributes(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


class InfoAttributesHygieneTest(RootHygieneBase):
    """hq R34: `.claude/edit-gates -text` in info/attributes, the tree setting `text` on the
    list: the tree scan and the range are exit 2 before any scan, naming the file; a file of
    blank lines and comments alone, and no file, change nothing. Before R34 the range was 0."""

    def setUp(self):
        super().setUp()
        commit(self.mono, {LIST: th.GateRangeTest.ROOT_LIST}, "the list")
        git(self.mono, "checkout", "-q", "-b", "side")
        commit(self.mono, {".gitattributes": "%s text\n" % LIST}, "text on the list")
        self.runs = (("the tree scan", ("--require-private",)),
                     ("the range", ("--require-private", "--range", "main..side")))

    def test_a_rule_there_is_exit_2_naming_the_file(self):
        path = write_info(self.mono, INFO_RULE)
        for what, args in self.runs:
            out = self.run_hygiene(*args)
            self.assertEqual(out.returncode, 2, (what, out.stdout + out.stderr))
            self.assertIn(str(path), out.stderr, what)
            self.assertIn("hq R34", out.stderr, what)
            self.assertEqual(out.stdout, "", what)

    def test_blank_lines_and_comments_alone_and_no_file_change_nothing(self):
        bare = [self.run_hygiene(*args) for _, args in self.runs]
        for (what, _), out in zip(self.runs, bare):
            self.assertEqual(out.returncode, 1, (what, out.stdout + out.stderr))
            self.assertIn("%s  edit-gates  git check-attr reads text=set" % LIST, out.stdout)
        write_info(self.mono, INFO_BLANK)
        for (what, args), was in zip(self.runs, bare):
            out = self.run_hygiene(*args)
            self.assertEqual((out.returncode, out.stdout), (was.returncode, was.stdout), what)

    def test_a_linked_worktree_reads_the_common_file(self):
        """A worktree of the repository (as the gate job's) shares its info/attributes."""
        git(self.mono, "checkout", "-q", "main")
        other = self.tmp / "other"
        git(self.mono, "worktree", "add", "-q", str(other), "side")
        path = write_info(self.mono, INFO_RULE)
        self.assertEqual(info_attributes(other), path)
        for what, args in self.runs:
            out = subprocess.run([PY, str(th.ROOT_HYGIENE), *args], cwd=str(other),
                                 env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True)
            self.assertEqual(out.returncode, 2, (what, out.stdout + out.stderr))
            self.assertIn(str(path), out.stderr, what)


class InfoAttributesGatesTest(GatesBase):
    """hq R34: the same for scripts/root-gates, --check and the generator; the generator
    writes nothing. Before R34 --check was 0 and the generator wrote the list."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_gates().returncode, 0)
        (self.repo / ".gitattributes").write_text("%s text\n" % LIST)
        self.commit_all()
        self.before = (self.repo / LIST).read_bytes()

    def test_a_rule_there_is_exit_2_naming_the_file(self):
        path = write_info(self.repo, INFO_RULE)
        for args in (("--check",), ()):
            if not args:   # the generator: with no list on disk, it writes none
                (self.repo / LIST).unlink()
            out = self.run_gates(*args)
            self.assertEqual(out.returncode, 2, (args, out.stdout + out.stderr))
            self.assertIn(str(path), out.stderr, args)
            self.assertIn("hq R34", out.stderr, args)
            self.assertEqual(out.stdout, "", args)
        self.assertFalse((self.repo / LIST).exists())

    def test_blank_lines_and_comments_alone_and_no_file_change_nothing(self):
        bare = [self.run_gates(*args) for args in (("--check",), ())]
        self.assertEqual(bare[0].returncode, 1, bare[0].stdout + bare[0].stderr)
        self.assertIn("git check-attr reads text=set", bare[0].stdout)
        self.assertEqual(bare[1].returncode, 0, bare[1].stdout + bare[1].stderr)
        write_info(self.repo, INFO_BLANK)
        for args, was in zip((("--check",), ()), bare):
            out = self.run_gates(*args)
            self.assertEqual((out.returncode, out.stdout), (was.returncode, was.stdout), args)
        self.assertEqual((self.repo / LIST).read_bytes(), self.before)


class CommitAttributesTest(GatesBase):
    """hq R40 (the probe of review 8's N5, its cases d1a to d1e): no decision about an attribute
    reads a `.gitattributes` the index does not hold. A commit sets `text` or `eol` on a list; an
    untracked `.gitattributes` beside it unsets it, ignored by a `.gitignore` of the commit, or in
    d1d by the global excludes file alone (set here through XDG_CONFIG_HOME), so the status prints
    nothing. The generator, --check, the tree scan and the range then give in that linked worktree
    the exits of a clean clone of the same commit. Before R40 --check and the tree scan exit 0 in
    the worktree and 1 in the clone."""

    RUNS = (("generator", GATES, ()), ("--check", GATES, ("--check",)),
            ("tree scan", th.ROOT_HYGIENE, ("--require-private",)),
            ("range", th.ROOT_HYGIENE, ("--require-private", "--range", "main..HEAD")))

    def setUp(self):
        super().setUp()
        self.tmp = Path(self._tmp.name).resolve()
        self.xdg = self.tmp / "xdg"
        (self.xdg / "git").mkdir(parents=True)
        private = self.tmp / "private.tsv"
        private.write_text("person\t%s\nsibling\t%s\n" % (th.TERM, th.SIB))
        self.env = dict(ENV, XDG_CONFIG_HOME=str(self.xdg), AGENTIK_HYGIENE_PRIVATE=str(private))
        (self.repo / "README.md").write_text("readme\n")
        # the list's ledger lines are words of the scan's sibling group: allowed, so the tree
        # scan's exit is the attributes' alone
        (self.repo / ".hygiene-allow").write_text(LIST + ": sibling\n")
        self.stage()
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.commit_all()

    def git(self, cwd, *args):
        out = subprocess.run(["git", *args], cwd=str(cwd), env=self.env, check=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return out.stdout.strip()

    def write(self, root, files):
        for name, text in files.items():
            f = root / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)

    def two_trees(self, tracked, untracked):
        """side: tracked committed with its list; a linked worktree of side holding untracked,
        and a clean clone of side holding none."""
        git(self.repo, "checkout", "-q", "-b", "side")
        self.write(self.repo, tracked)
        git(self.repo, "add", "-f", "--", *tracked)
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        git(self.repo, "add", "-f", "--", LIST)
        git(self.repo, "commit", "-q", "-m", "the case's tracked files")
        git(self.repo, "checkout", "-q", "main")
        wt = self.tmp / "a" / "wt"
        git(self.repo, "worktree", "add", "-q", "--detach", str(wt), "side")
        self.write(wt, untracked)
        clone = self.tmp / "b" / "clone"
        git(self.tmp, "clone", "-q", "-b", "side", "--", str(self.repo), str(clone))
        git(clone, "branch", "-q", "main", "origin/main")
        self.assertTrue((wt / ".git").is_file())
        return [("linked worktree", wt), ("clone", clone)]

    def codes(self, tree, ignored=()):
        """The four exits in tree, with no status line before or after; each of ignored shows
        only as ignored."""
        status = ("status", "--porcelain", "--untracked-files=all")
        self.assertEqual(self.git(tree, *status), "", tree)
        shown = self.git(tree, *status, "--ignored").splitlines()
        for name in ignored:
            self.assertIn("!! " + name, shown, tree)
        got = {}
        for what, script, args in self.RUNS:
            out = subprocess.run([PY, str(script), *args], cwd=str(tree), env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            got[what] = (out.returncode, out.stdout + out.stderr)
        self.assertEqual(self.git(tree, *status), "", tree)
        return got

    def same_as_the_clone(self, tracked, untracked, expected):
        trees = self.two_trees(tracked, untracked)
        got = {where: self.codes(tree, untracked if where == "linked worktree" else ())
               for where, tree in trees}
        for where, runs in got.items():
            for what, code in expected.items():
                self.assertEqual(runs[what][0], code, (where, what, runs[what][1]))
        return got

    REFUSED = {"generator": 0, "--check": 1, "tree scan": 1, "range": 1}

    def test_d1a_an_ignored_file_beside_the_list_unsets_text(self):
        self.same_as_the_clone({".gitattributes": LIST + " text\n",
                                ".claude/.gitignore": ".gitattributes\n"},
                               {".claude/.gitattributes": "edit-gates -text\n"}, self.REFUSED)

    def test_d1b_an_ignored_file_in_a_component_unspecifies_eol(self):
        self.same_as_the_clone({".gitattributes": "plugins/alpha/.claude/edit-gates eol=lf\n",
                                ".gitignore": "/plugins/alpha/.gitattributes\n"},
                               {"plugins/alpha/.gitattributes": ".claude/edit-gates !eol\n"},
                               self.REFUSED)

    def test_d1c_an_ignored_file_in_the_lists_own_folder(self):
        self.same_as_the_clone({".gitattributes": "plugins/*/.claude/edit-gates text\n",
                                ".gitignore": "/plugins/alpha/.claude/*\n"
                                              "!/plugins/alpha/.claude/edit-gates\n"},
                               {"plugins/alpha/.claude/.gitattributes": "edit-gates -text\n"},
                               self.REFUSED)

    def test_d1d_ignored_by_the_global_excludes_file_alone(self):
        (self.xdg / "git" / "ignore").write_text(".gitattributes\n")
        self.same_as_the_clone({".gitattributes": LIST + " text\n"},
                               {".claude/.gitattributes": "edit-gates -text\n"}, self.REFUSED)

    def test_d1e_a_macro_unset_by_an_ignored_file(self):
        self.same_as_the_clone({".gitattributes": "[attr]listy text eol=lf\n%s listy\n" % LIST,
                                ".claude/.gitignore": ".gitattributes\n"},
                               {".claude/.gitattributes": "edit-gates -text -eol\n"},
                               self.REFUSED)

    def test_an_ignored_file_that_sets_ident_changes_no_exit(self):
        """The other direction: the ignored file is not in the commit, so it sets nothing."""
        self.same_as_the_clone({".claude/.gitignore": ".gitattributes\n"},
                               {".claude/.gitattributes": "edit-gates ident\n"},
                               {"generator": 0, "--check": 0, "tree scan": 0, "range": 0})

    def test_a_tracked_file_that_sets_ident_is_refused_as_before(self):
        got = self.same_as_the_clone({".gitattributes": LIST + " ident\n"}, {}, self.REFUSED)
        for where, runs in got.items():
            self.assertIn("git check-attr reads ident=set", runs["--check"][1], where)
            self.assertIn("%s  edit-gates  git check-attr reads ident=set" % LIST,
                          runs["tree scan"][1], where)


class AttrNoSystemTest(GatesBase):
    """hq R40: GIT_ATTR_NOSYSTEM unset in the caller's environment, both scripts run every git
    call with it set, so the system attributes file is not read: in the environment each script
    builds, and in each call a logging git sees."""

    def setUp(self):
        super().setUp()
        self.tmp_root = self._tmp.name
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()

    def test_root_gates_builds_it(self):
        rg = root_gates()
        self.assertEqual(rg.git_env({"PATH": os.defpath}).get("GIT_ATTR_NOSYSTEM"), "1")
        self.assertEqual(rg.git_env({"GIT_ATTR_NOSYSTEM": "0"}).get("GIT_ATTR_NOSYSTEM"), "1")
        with mock.patch.dict(os.environ), mock.patch.object(rg.importlock, "git"):
            os.environ.pop("GIT_ATTR_NOSYSTEM", None)
            rg.isolate()
            self.assertEqual(os.environ.get("GIT_ATTR_NOSYSTEM"), "1")

    def test_root_hygiene_builds_it(self):
        rh = th.root_hygiene()
        self.assertEqual(rh.scrub({"PATH": os.defpath}).get("GIT_ATTR_NOSYSTEM"), "1")
        self.assertEqual(rh.SCRATCH_ENV.get("GIT_ATTR_NOSYSTEM"), "1")
        self.assertEqual(rh.gates().git_env({}).get("GIT_ATTR_NOSYSTEM"), "1")

    def test_every_git_call_sees_it(self):
        self.assertNotIn("GIT_ATTR_NOSYSTEM", ENV)
        for what, script, args in (("--check", GATES, ("--check",)),
                                   ("the generator", GATES, ()),
                                   ("the tree scan", th.ROOT_HYGIENE, ("--require-private",))):
            with self.subTest(what=what):
                (Path(self.tmp_root) / "override-git" / "log").unlink(missing_ok=True)
                calls = logged_overrides(self, lambda extra: subprocess.run(
                    [PY, str(script), *args], cwd=str(self.repo), env=dict(ENV, **extra),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE))
                self.assertTrue(calls, what)
                self.assertEqual([c for c in calls if "GIT_ATTR_NOSYSTEM" not in c], [], what)


if __name__ == "__main__":
    unittest.main()
