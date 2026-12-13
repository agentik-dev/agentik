"""Tests of review 1's findings: a lock row tied to its commit, a rewritten or rewound source,
a conflicting pull, a source below a repository's top, an untracked file at an absent prefix,
nested prefixes, and check-affected's base with no local main."""

import unittest

from test_import import AFFECTED, Base, commit, git


class LockTiedToCommitTest(Base):
    """B1: a lock row whose tree is not its commit's tree is red, and its component is named."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.imp().returncode, 0)
        self.lock = self.mono / "import.lock"

    def test_edited_tree_written_into_the_lock_is_red_and_affected(self):
        base = self.head()
        commit(self.mono, {"plugins/one/a.txt": "edited\n"}, "edit one")
        old = git(self.one, "rev-parse", "main^{tree}")
        new = git(self.mono, "rev-parse", "HEAD:plugins/one")
        self.lock.write_text(self.lock.read_text().replace(old, new))
        git(self.mono, "commit", "-q", "-am", "lock")
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertEqual(self.lines(out)[0].split()[:2], ["red", "one"])
        out = self.run_script(AFFECTED, "--base", base)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("one", self.lines(out))

    def test_another_components_commit_is_red(self):
        one = git(self.one, "rev-parse", "main")
        two = git(self.two, "rev-parse", "main")
        self.lock.write_text(self.lock.read_text().replace(one, two))
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertEqual(self.lines(out)[0].split()[:2], ["red", "one"])


class SourceHistoryTest(Base):
    """N1 and N2: a source whose main does not descend from the locked commit is refused."""

    def setUp(self):
        super().setUp()
        commit(self.one, {"x.txt": "x\n"}, "x")
        self.assertEqual(self.imp().returncode, 0)

    def assertRefused(self, out, word):
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertEqual(out.stdout, "")
        self.assertEqual(len(out.stderr.splitlines()), 1, out.stderr)
        self.assertIn(word, out.stderr)

    def test_rewritten_source_is_refused(self):
        git(self.one, "reset", "-q", "--hard", "HEAD~1")
        commit(self.one, {"y.txt": "y\n"}, "y")
        before = self.head()
        self.assertRefused(self.imp(), "does not descend")
        self.assertEqual(self.head(), before)

    def test_rewound_source_is_refused(self):
        git(self.one, "reset", "-q", "--hard", "HEAD~1")
        before = self.head()
        self.assertRefused(self.imp(), "does not descend")
        self.assertEqual(self.head(), before)


class ConflictTest(Base):
    """N3: a conflicting pull is aborted, the tree left clean, the line names prefix and paths."""

    def test_conflicting_pull_is_aborted(self):
        self.assertEqual(self.imp().returncode, 0)
        commit(self.mono, {"plugins/one/a.txt": "edited here\n"}, "edit one")
        commit(self.one, {"a.txt": "edited there\n"}, "edit source")
        out = self.imp()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(len(out.stderr.splitlines()), 1, out.stderr)
        self.assertIn("plugins/one", out.stderr)
        self.assertIn("plugins/one/a.txt", out.stderr)
        self.assertEqual(git(self.mono, "status", "--short"), "")
        self.assertFalse((self.mono / ".git" / "MERGE_HEAD").exists())


class PreflightTest(Base):
    """N4, N5 and N6: refusals before any change."""

    def assertRefused(self, out, word):
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertEqual(out.stdout, "")
        self.assertEqual(len(out.stderr.splitlines()), 1, out.stderr)
        self.assertIn(word, out.stderr)

    def components(self, extra):
        tsv = self.mono / "components.tsv"
        tsv.write_text(tsv.read_text() + extra)
        git(self.mono, "commit", "-q", "-am", "components")

    def test_source_below_a_repositorys_top_is_refused(self):
        (self.one / "sub").mkdir()
        self.components("three\tplugins/three\tsrc-one/sub\n")
        self.assertRefused(self.imp(), "top")
        self.assertFalse((self.mono / "plugins/one").exists())

    def test_untracked_file_at_an_absent_prefix_is_refused(self):
        (self.mono / "packages/two").mkdir(parents=True)
        (self.mono / "packages/two/stray.txt").write_text("stray\n")
        self.assertRefused(self.imp(), "packages/two")
        self.assertFalse((self.mono / "plugins/one").exists())

    def test_nested_prefixes_are_refused(self):
        self.components("inner\tplugins/one/inner\tsrc-two\n")
        self.assertRefused(self.imp(), "nested")
        self.assertFalse((self.mono / "plugins/one").exists())
        self.assertRefused(self.imp("--verify"), "nested")


class NoLocalMainTest(Base):
    """N8: with no local main the base is origin/main, else one line and exit 2."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.imp().returncode, 0)
        self.imported = self.head()
        git(self.mono, "checkout", "-q", "-b", "work")
        git(self.mono, "branch", "-q", "-D", "main")
        commit(self.mono, {"plugins/one/a.txt": "edited\n"}, "edit one")

    def affected(self, *args):
        return self.run_script(AFFECTED, *args)

    def test_no_main_is_one_line_and_exit_2(self):
        out = self.affected()
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertEqual(len(out.stderr.splitlines()), 1, out.stderr)
        self.assertNotIn("Traceback", out.stderr)

    def test_origin_main_is_the_fallback(self):
        git(self.mono, "update-ref", "refs/remotes/origin/main", self.imported)
        out = self.affected()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.lines(out), ["one"])


if __name__ == "__main__":
    unittest.main()
