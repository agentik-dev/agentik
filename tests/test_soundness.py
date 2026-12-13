"""Tests of a lock row's soundness: the history holds its import, as git subtree add and pull
write it. Review 2's N1 of row mr1-import: a crafted row passed --verify and check-affected."""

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
        into one's lock row with that tree (review 2's N1, probe3 F)."""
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


if __name__ == "__main__":
    unittest.main()
