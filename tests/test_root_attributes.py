"""hq R21 (the stage 1c review's F1): git attributes cannot change what a list's file holds.

`.gitattributes` and `**/.gitattributes` are structural lines of the root list; scripts/root-hygiene
refuses, in the tree and in a range, a rule that sets `working-tree-encoding`, `filter`, `diff`, a
`merge` driver other than git's built-in ones, `eol=crlf` or `ident` (the review's probes a1 and
a2); `merge=union`, which the tree's own attribute files set, stays green. scripts/root-gates
--check is red where the list on disk is not strict UTF-8 without a byte-order mark, or, in a
clean worktree, differs from HEAD's blob."""

import unittest

from test_import import git
from test_root_gates import GatesBase, instructionguard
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


if __name__ == "__main__":
    unittest.main()
