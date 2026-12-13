"""Tests of a lock row's soundness: the history holds its import, as git subtree add and pull
write it. A row rewritten to vouch for an edit no source made is red in --verify and exempts
nothing in check-affected."""

import unittest

from test_import import AFFECTED, Base, commit, git


class ForgedRowTest(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.imp().returncode, 0)
        self.lock = self.mono / "import.lock"
        self.added = git(self.one, "rev-parse", "main")
        git(self.mono, "checkout", "-q", "-b", "work")
        self.base = self.head()

    def forge(self, *parents, message="forged"):
        """Edit plugins/one, make a commit of the edited tree, merge it with -s ours and write it
        into one's lock row with that tree."""
        commit(self.mono, {"plugins/one/a.txt": "edited here\n"}, "edit one")
        tree = git(self.mono, "rev-parse", "HEAD:plugins/one")
        args = []
        for p in parents:
            args += ["-p", p]
        forged = git(self.mono, "commit-tree", tree, *args, "-m", "forged source")
        git(self.mono, "merge", "-q", "-s", "ours", "--allow-unrelated-histories", "-m", message,
            forged)
        old = git(self.one, "rev-parse", "main^{tree}")
        self.lock.write_text(self.lock.read_text().replace(self.added, forged).replace(old, tree))
        git(self.mono, "commit", "-q", "-m", "lock", "--", "import.lock")
        return forged

    def assertRed(self):
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.lines(out)[0].split()[:2], ["red", "one"], out.stdout)
        self.assertEqual(self.lines(out)[1].split()[:2], ["ok", "pure"], out.stdout)
        out = self.run_script(AFFECTED, "--base", self.base)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("one", self.lines(out))
        out = self.run_script(AFFECTED, "--base", self.base, "--why")
        self.assertIn("one changed", self.lines(out))

    def test_an_unrelated_commit_merged_with_ours_is_red(self):
        self.forge()
        self.assertRed()

    def test_a_child_of_the_added_commit_merged_with_ours_is_red(self):
        self.forge(self.added)
        self.assertRed()

    def test_an_ours_merge_that_names_the_prefix_is_red(self):
        self.forge(self.added, message="Merge\n\ngit-subtree-dir: plugins/one\n")
        self.assertRed()

    def test_a_hand_made_add_merge_into_a_present_prefix_is_red(self):
        commit(self.mono, {"plugins/one/a.txt": "edited here\n"}, "edit one")
        tree = git(self.mono, "rev-parse", "HEAD:plugins/one")
        forged = git(self.mono, "commit-tree", tree, "-m", "forged source")
        merge = git(self.mono, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-p", forged, "-m",
                    "Add 'plugins/one/' from commit '%s'\n\ngit-subtree-dir: plugins/one\n"
                    "git-subtree-split: %s" % (forged, forged))
        git(self.mono, "merge", "-q", "--ff-only", merge)
        old = git(self.one, "rev-parse", "main^{tree}")
        self.lock.write_text(self.lock.read_text().replace(self.added, forged).replace(old, tree))
        git(self.mono, "commit", "-q", "-m", "lock", "--", "import.lock")
        self.assertRed()


    def test_a_merge_whose_prefix_is_not_the_locked_tree_is_red(self):
        """R2b: the merge's tree at the prefix is held to the locked tree. A hand-made commit
        merged with -s ours and an edit in the merge itself changes the prefix to a tree that
        is not the locked one."""
        locked = git(self.mono, "rev-parse", "%s^{tree}" % self.added)
        made = git(self.mono, "commit-tree", locked, "-p", self.added, "-m", "made by hand")
        git(self.mono, "merge", "-q", "--no-commit", "-s", "ours", made)
        (self.mono / "plugins/one/a.txt").write_text("edited in the merge\n")
        git(self.mono, "add", "plugins/one/a.txt")
        git(self.mono, "commit", "-q", "-m", "merge")
        self.lock.write_text(self.lock.read_text().replace(self.added, made))
        git(self.mono, "commit", "-q", "-m", "lock", "--", "import.lock")
        self.assertRed()


    def pre_import(self):
        """The first commit of HEAD's first-parent line, from before the import."""
        return git(self.mono, "rev-list", "--first-parent", "HEAD").split()[-1]

    def relock(self, forged, tree):
        old = git(self.one, "rev-parse", "main^{tree}")
        self.lock.write_text(self.lock.read_text().replace(self.added, forged).replace(old, tree))
        git(self.mono, "commit", "-q", "-m", "lock", "--", "import.lock")

    def test_a_real_subtree_add_on_a_side_branch_joined_with_ours_is_red(self):
        """A hand-made root commit of an edited tree, added by git subtree add on a branch from
        before the import, the branch joined with -s ours: the prefix at HEAD never came
        through that add, so it vouches for nothing."""
        commit(self.mono, {"plugins/one/a.txt": "edited here\n"}, "edit one")
        tree = git(self.mono, "rev-parse", "HEAD:plugins/one")
        forged = git(self.mono, "commit-tree", tree, "-m", "hand-made source")
        git(self.mono, "checkout", "-q", "-b", "side", self.pre_import())
        git(self.mono, "subtree", "add", "-q", "--prefix=plugins/one", forged)
        git(self.mono, "checkout", "-q", "work")
        git(self.mono, "merge", "-q", "-s", "ours", "-m", "join side", "side")
        self.relock(forged, tree)
        self.assertRed()

    def test_a_hand_made_add_merge_on_a_side_branch_joined_with_ours_is_red(self):
        """As above, with the add merge written by commit-tree, not git subtree."""
        commit(self.mono, {"plugins/one/a.txt": "edited here\n"}, "edit one")
        tree = git(self.mono, "rev-parse", "HEAD:plugins/one")
        forged = git(self.mono, "commit-tree", tree, "-m", "hand-made source")
        pre = self.pre_import()
        git(self.mono, "checkout", "-q", "-b", "side", pre)
        git(self.mono, "read-tree", "--prefix=plugins/one/", "-u", forged)
        mtree = git(self.mono, "write-tree")
        merge = git(self.mono, "commit-tree", mtree, "-p", pre, "-p", forged, "-m",
                    "Add\n\ngit-subtree-dir: plugins/one\n")
        git(self.mono, "reset", "-q", "--hard", merge)
        git(self.mono, "checkout", "-q", "work")
        git(self.mono, "merge", "-q", "-s", "ours", "-m", "join side", "side")
        self.relock(forged, tree)
        self.assertRed()

    def test_a_merge_not_what_a_real_merge_gives_is_red_over_a_local_edit(self):
        """The merge's tree at the prefix is held to what a real merge of the locked commit
        into its first parent gives, also where the prefix had edits of its own before it."""
        commit(self.mono, {"plugins/one/local.txt": "local\n"}, "local edit")
        locked = git(self.mono, "rev-parse", "%s^{tree}" % self.added)
        made = git(self.mono, "commit-tree", locked, "-p", self.added, "-m", "made by hand")
        git(self.mono, "merge", "-q", "--no-commit", "-s", "ours", made)
        (self.mono / "plugins/one/a.txt").write_text("edited in the merge\n")
        git(self.mono, "add", "plugins/one/a.txt")
        git(self.mono, "commit", "-q", "-m", "merge")
        self.lock.write_text(self.lock.read_text().replace(self.added, made))
        git(self.mono, "commit", "-q", "-m", "lock", "--", "import.lock")
        self.assertRed()


class GenuineRowTest(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.imp().returncode, 0)

    def verify(self):
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        return [l.split()[:3] for l in self.lines(out)]

    def test_an_added_row_is_sound(self):
        self.assertEqual(self.verify(), [["ok", "pure", "one"], ["ok", "pure", "two"]])

    def test_a_pulled_row_is_sound(self):
        commit(self.one, {"a.txt": "one, again\n"}, "second")
        commit(self.one, {"c.txt": "third\n"}, "third")
        self.assertEqual(self.imp().returncode, 0)
        self.assertEqual(self.verify(), [["ok", "pure", "one"], ["ok", "pure", "two"]])

    def test_a_pull_over_a_local_edit_is_sound(self):
        commit(self.mono, {"plugins/one/local.txt": "local\n"}, "local edit")
        commit(self.one, {"a.txt": "one, again\n"}, "second")
        self.assertEqual(self.imp().returncode, 0)
        self.assertEqual(self.verify(), [["ok", "history", "one"], ["ok", "pure", "two"]])

    def test_two_pulls_are_sound(self):
        commit(self.one, {"a.txt": "one, again\n"}, "second")
        self.assertEqual(self.imp().returncode, 0)
        commit(self.one, {"a.txt": "one, a third time\n"}, "third")
        self.assertEqual(self.imp().returncode, 0)
        self.assertEqual(self.verify(), [["ok", "pure", "one"], ["ok", "pure", "two"]])

    def test_a_pull_merged_with_its_conflict_free_three_way_result_is_sound(self):
        commit(self.mono, {"plugins/one/local.txt": "local\n"}, "local edit")
        commit(self.one, {"c.txt": "third\n"}, "third")
        self.assertEqual(self.imp().returncode, 0)
        commit(self.one, {"a.txt": "one, again\n"}, "fourth")
        self.assertEqual(self.imp().returncode, 0)
        self.assertEqual(self.verify(), [["ok", "history", "one"], ["ok", "pure", "two"]])


class BranchImportTest(Base):
    """The import made on a branch, merged into main with a merge commit of its own."""

    def test_an_import_merged_from_a_branch_is_sound(self):
        git(self.mono, "checkout", "-q", "-b", "imp")
        self.assertEqual(self.imp().returncode, 0)
        git(self.mono, "checkout", "-q", "main")
        commit(self.mono, {"notes.txt": "meanwhile\n"}, "root edit")
        git(self.mono, "merge", "-q", "--no-ff", "-m", "Merge imp", "imp")
        commit(self.one, {"a.txt": "one, again\n"}, "second")
        self.assertEqual(self.imp().returncode, 0)
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual([l.split()[:3] for l in self.lines(out)],
                         [["ok", "pure", "one"], ["ok", "pure", "two"]])

    def test_a_prefix_removed_and_brought_back_by_hand_is_red(self):
        self.assertEqual(self.imp().returncode, 0)
        tree = git(self.mono, "rev-parse", "HEAD:plugins/one")
        git(self.mono, "rm", "-q", "-r", "plugins/one")
        git(self.mono, "commit", "-q", "-m", "drop one")
        git(self.mono, "read-tree", "--prefix=plugins/one/", "-u", tree)
        git(self.mono, "commit", "-q", "-m", "one again, by hand")
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.lines(out)[0].split()[:2], ["red", "one"], out.stdout)


if __name__ == "__main__":
    unittest.main()
