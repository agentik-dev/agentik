"""hq R25 (widening R18; the stage 1c review's N2): the nine repository and object override
variables are out of every git call of scripts/import, scripts/check-affected and
scripts/importlock.py, as of scripts/root-gates and scripts/root-hygiene (test_root_gates'
OverrideTest, test_root_hygiene's OverrideRangeTest): each set to a second repository, or a file
or ref of it, leaves what is read on the first, and a logging git sees none of them."""

import subprocess
import unittest

from test_import import AFFECTED, ENV, IMPORT, PY, ROOT, Base, commit, git
from test_root_gates import OVERRIDES, logged_overrides

LOCKLIB = ("import sys; sys.path.insert(0, sys.argv[1]); import importlock as l; "
           "root = l.top(); print(root, l.main_checkout(root)); "
           "print(sorted(l.read_lock(root).items())); "
           "print(l._trees_at(root, ['HEAD', 'HEAD~1'], 'plugins/one')); "
           "print([l.lock_fault(root, row[0], row) for row in l.read_lock(root).values()])")


class OverrideScriptsTest(Base):
    def setUp(self):
        super().setUp()
        self.tmp_root = self.tmp
        self.assertEqual(self.imp().returncode, 0)
        commit(self.mono, {"notes.md": "a note\n"}, "a root change")
        second = self.tmp / "mono-second"
        git(self.tmp, "clone", "-q", "file://" + str(self.mono), str(second))
        commit(second, {"plugins/one/a.txt": "changed in the second\n",
                        "README.md": "the second\n"}, "the second's own change")
        shallow = self.tmp / "shallow"
        shallow.write_text(git(self.mono, "rev-parse", "HEAD") + "\n")
        git(self.mono, "fetch", "-q", "file://" + str(second),
            "main:refs/namespaces/other/refs/heads/main")
        dot_git = str(second / ".git")
        self.values = {"GIT_DIR": dot_git, "GIT_WORK_TREE": str(second),
                       "GIT_INDEX_FILE": str(second / ".git" / "index"),
                       "GIT_OBJECT_DIRECTORY": str(second / ".git" / "objects"),
                       "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(second / ".git" / "objects"),
                       "GIT_REPLACE_REF_BASE": "refs/namespaces/other/refs/",
                       "GIT_SHALLOW_FILE": str(shallow), "GIT_COMMON_DIR": dot_git,
                       "GIT_NAMESPACE": "other"}
        # uncommitted work in the first repository, which check-affected reads
        (self.mono / "plugins/one/a.txt").write_text("changed in the first\n")

    def runs(self, extra):
        env = dict(ENV, **extra)
        return [subprocess.run(cmd, cwd=str(self.mono), env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
                for cmd in ([PY, str(IMPORT), "--verify"],
                            [PY, str(AFFECTED), "--why", "--no-exempt", "--base", "HEAD~1"],
                            [PY, "-c", LOCKLIB, str(ROOT / "scripts")])]

    def test_each_variable_leaves_each_script_on_the_first_repository(self):
        clean = [(r.returncode, r.stdout, r.stderr) for r in self.runs({})]
        self.assertEqual([c[0] for c in clean], [0, 0, 0], clean)
        for name in OVERRIDES:
            got = [(r.returncode, r.stdout, r.stderr) for r in self.runs({name: self.values[name]})]
            for script, a, b in zip(("import", "check-affected", "importlock"), got, clean):
                with self.subTest(variable=name, script=script):
                    self.assertEqual(a, b)

    def test_no_git_call_sees_a_variable(self):
        calls = logged_overrides(self, lambda extra: self.runs(dict(self.values, **extra)))
        self.assertTrue(calls)
        for seen in calls:
            self.assertEqual(seen & set(OVERRIDES), set(), seen)


if __name__ == "__main__":
    unittest.main()
