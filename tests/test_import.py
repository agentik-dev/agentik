"""Tests of scripts/import and scripts/check-affected against tiny repos in a temporary folder."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMPORT = ROOT / "scripts" / "import"
AFFECTED = ROOT / "scripts" / "check-affected"
PY = "/usr/bin/python3"


def _env():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "author@example.invalid",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "author@example.invalid",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    })
    return env


ENV = _env()


def git(cwd, *args):
    out = subprocess.run(["git", *args], cwd=str(cwd), env=ENV, check=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return out.stdout.strip()


def make_repo(path, files):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    commit(path, files, "first")
    return path


def commit(path, files, message):
    for name, text in files.items():
        f = path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        git(path, "add", "--", name)
    git(path, "commit", "-q", "-m", message)
    return git(path, "rev-parse", "HEAD")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.one = make_repo(self.tmp / "src-one", {
            "a.txt": "one\n",
            "Makefile": "check:\n\t@echo one-check\n",
        })
        self.two = make_repo(self.tmp / "src-two", {
            "b.txt": "two\n",
            "Makefile": "check:\n\t@exit 3\n",
        })
        self.mono = make_repo(self.tmp / "mono", {
            "README.md": "mono\n",
            "components.tsv": "# name\tprefix\tsource\none\tplugins/one\tsrc-one\n"
                              "two\tpackages/two\tsrc-two\n",
            "depends.tsv": "# name\tdepends on\none\ntwo\n",
        })

    def tearDown(self):
        self._tmp.cleanup()

    def run_script(self, script, *args, cwd=None):
        return subprocess.run([PY, str(script), *args], cwd=str(cwd or self.mono), env=ENV,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def imp(self, *args):
        return self.run_script(IMPORT, "--sources", str(self.tmp), *args)

    def head(self):
        return git(self.mono, "rev-parse", "HEAD")

    def lines(self, out):
        return out.stdout.splitlines()


class ImportTest(Base):
    def test_add_then_current(self):
        out = self.imp()
        self.assertEqual(out.returncode, 0, out.stderr)
        one = git(self.one, "rev-parse", "main")
        two = git(self.two, "rev-parse", "main")
        self.assertEqual(self.lines(out), ["added one " + one[:12], "added two " + two[:12]])
        self.assertEqual((self.mono / "plugins/one/a.txt").read_text(), "one\n")
        self.assertEqual(git(self.mono, "rev-parse", "HEAD:plugins/one"),
                         git(self.one, "rev-parse", "main^{tree}"))
        git(self.mono, "merge-base", "--is-ancestor", one, "HEAD")
        lock = (self.mono / "import.lock").read_text()
        self.assertIn("one\tplugins/one\t%s\t%s" % (one, git(self.one, "rev-parse", "main^{tree}")), lock)
        self.assertEqual(git(self.mono, "status", "--short"), "")
        before = self.head()
        again = self.imp()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.lines(again), ["current one " + one[:12], "current two " + two[:12]])
        self.assertEqual(self.head(), before)

    def test_default_sources_is_the_parent_of_the_top(self):
        out = self.run_script(IMPORT)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([l.split()[0] for l in self.lines(out)], ["added", "added"])

    def test_new_source_commit_is_pulled_as_one_merge(self):
        self.assertEqual(self.imp().returncode, 0)
        before = self.head()
        new = commit(self.one, {"a.txt": "one, again\n"}, "second")
        out = self.imp()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.lines(out)[0], "pulled one " + new[:12])
        self.assertTrue(self.lines(out)[1].startswith("current two "))
        merges = git(self.mono, "rev-list", "--merges", before + "..HEAD").split()
        self.assertEqual(len(merges), 1)
        git(self.mono, "merge-base", "--is-ancestor", new, "HEAD")
        self.assertEqual((self.mono / "plugins/one/a.txt").read_text(), "one, again\n")
        self.assertIn(new, (self.mono / "import.lock").read_text())
        self.assertEqual(git(self.mono, "status", "--short"), "")

    def test_verify_pure_then_history_then_red(self):
        self.assertEqual(self.imp().returncode, 0)
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([l.split()[:3] for l in self.lines(out)],
                         [["ok", "pure", "one"], ["ok", "pure", "two"]])
        commit(self.mono, {"plugins/one/a.txt": "edited here\n"}, "edit one")
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([l.split()[:3] for l in self.lines(out)],
                         [["ok", "history", "one"], ["ok", "pure", "two"]])
        lock = self.mono / "import.lock"
        two = git(self.two, "rev-parse", "main")
        lock.write_text(lock.read_text().replace(two, "f" * 40))
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 1)
        self.assertEqual([l.split()[:2] for l in self.lines(out)],
                         [["ok", "history"], ["red", "two"]])

    def test_verify_red_on_a_missing_lock_row(self):
        self.assertEqual(self.imp().returncode, 0)
        lock = self.mono / "import.lock"
        lock.write_text("".join(l for l in lock.read_text().splitlines(True)
                                if not l.startswith("two\t")))
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 1)
        self.assertEqual(self.lines(out)[1].split()[:2], ["red", "two"])

    def assertRefused(self, out, word):
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertEqual(out.stdout, "")
        self.assertEqual(len(out.stderr.splitlines()), 1, out.stderr)
        self.assertIn(word, out.stderr)

    def test_refuses_a_dirty_tree(self):
        (self.mono / "README.md").write_text("changed\n")
        before = self.head()
        self.assertRefused(self.imp(), "dirty")
        self.assertEqual(self.head(), before)

    def test_refuses_a_source_off_main(self):
        git(self.two, "checkout", "-q", "-b", "other")
        before = self.head()
        self.assertRefused(self.imp(), "not on main")
        self.assertEqual(self.head(), before)
        self.assertFalse((self.mono / "plugins/one").exists())

    def test_refuses_a_dirty_source(self):
        (self.one / "a.txt").write_text("uncommitted\n")
        self.assertRefused(self.imp(), "dirty")
        self.assertFalse((self.mono / "plugins/one").exists())

    def test_refuses_a_missing_source(self):
        self.assertRefused(self.run_script(IMPORT, "--sources", str(self.tmp / "nowhere")), "missing")


class CheckAffectedTest(Base):
    def setUp(self):
        super().setUp()
        self.pre = self.head()
        self.assertEqual(self.imp().returncode, 0)
        self.imported = self.head()
        git(self.mono, "checkout", "-q", "-b", "work")

    def affected(self, *args):
        return self.run_script(AFFECTED, *args)

    def test_untouched_import_prints_nothing(self):
        out = self.affected()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.lines(out), [])
        out = self.affected("--base", self.pre)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn("one", self.lines(out))
        self.assertNotIn("two", self.lines(out))

    def test_change_under_a_prefix_prints_that_component(self):
        commit(self.mono, {"plugins/one/a.txt": "edited\n"}, "edit one")
        out = self.affected()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.lines(out), ["one"])

    def test_change_at_the_root_prints_root(self):
        commit(self.mono, {"notes.txt": "root file\n"}, "root edit")
        out = self.affected()
        self.assertEqual(self.lines(out), ["root"])

    def test_explicit_base(self):
        commit(self.mono, {"plugins/one/a.txt": "edited\n"}, "edit one")
        mid = self.head()
        commit(self.mono, {"packages/two/b.txt": "edited\n"}, "edit two")
        self.assertEqual(self.lines(self.affected("--base", mid)), ["two"])
        self.assertEqual(self.lines(self.affected("--base", self.imported)), ["one", "two"])

    def test_run_exits_with_the_first_failure(self):
        commit(self.mono, {"plugins/one/a.txt": "edited\n"}, "edit one")
        out = self.affected("--run")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("one-check", out.stdout)
        commit(self.mono, {"packages/two/b.txt": "edited\n"}, "edit two")
        out = self.affected("--run")
        # make exits 2 when a recipe fails; check-affected passes make's code on.
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("two's check exited 2", out.stderr)


if __name__ == "__main__":
    unittest.main()
