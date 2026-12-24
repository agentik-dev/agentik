#!/usr/bin/python3
"""Row tw15-trial-union: a `merge=union` attribute cannot turn the trial's conflict into a merge.

The adversarial review of the commit path, B3, the trial side: `union` is a driver built into git,
so no configuration names it and `trial.routed` does not skip; a helper's `.gitattributes` with
`*.py merge=union` made two helpers' edits of one line join with no conflict, and the record read
merged 2 of 2, verified. The trial now runs every merge with `union` read as git's three-way text
merge, so a helper's attributes cannot pick a driver that joins a conflict.

Run as `python3 tests/test_tw15_trial_union.py [Class]`. Every repo is a throwaway in a temp
folder, the check a stand-in that runs its command for real; no test starts the real claude.
Stdlib, 3.9.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
from apilane import trial as T  # noqa: E402


def g(cwd, *a):
    return subprocess.run(["git", "-C", cwd] + list(a), check=True, capture_output=True
                          ).stdout.decode().strip()


class Fixture(unittest.TestCase):
    """A throwaway repo, its two helpers' branches and the trial over them."""

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(self.repo)
        g(self.repo, "init", "-q", "-b", "main")
        g(self.repo, "config", "maintenance.auto", "false")
        g(self.repo, "config", "gc.auto", "0")
        g(self.repo, "config", "user.email", "made-up@localhost")
        g(self.repo, "config", "user.name", "A")

    def base(self, files):
        for rel, text in files.items():
            with open(os.path.join(self.repo, rel), "w") as fh:
                fh.write(text)
        g(self.repo, "add", "-A")
        g(self.repo, "commit", "-qm", "base")
        self.from_sha = g(self.repo, "rev-parse", "HEAD")

    def helper(self, branch, files):
        g(self.repo, "branch", branch, self.from_sha)
        t = os.path.join(self.d, branch)
        g(self.repo, "worktree", "add", "-q", t, branch)
        for rel, text in files.items():
            with open(os.path.join(t, rel), "w") as fh:
                fh.write(text)
        g(t, "add", "-A")
        g(t, "commit", "-qm", branch)

    def trial(self, **kw):
        rec = T.run(job=types.SimpleNamespace(id="c1"), repo=self.repo, from_sha=self.from_sha,
                    helpers=[{"branch": "c1-01"}, {"branch": "c1-02"}],
                    run_dir=os.path.join(self.d, "run"), **kw)
        with open(os.path.join(rec["worktree"], "m.py")) as fh:
            return rec, fh.read()


class Union(Fixture):

    def test_a_helpers_union_is_a_conflict(self):
        """p_union.py union: merged both, no conflict, m.py `x = 2\\nx = 3\\n`."""
        self.base({"m.py": "x = 1\n"})
        self.helper("c1-01", {"m.py": "x = 2\n", ".gitattributes": "*.py merge=union\n"})
        self.helper("c1-02", {"m.py": "x = 3\n"})
        rec, text = self.trial(check=None)
        self.assertEqual(rec["merged"], ["c1-01"])
        self.assertEqual(rec["conflicts"], [{"branch": "c1-02", "paths": ["m.py"]}])
        self.assertEqual(text, "x = 2\n")

    def test_mains_own_union_is_a_conflict_too(self):
        """Every path is merged as text: an attribute already in main joins no conflict either."""
        self.base({"m.py": "x = 1\n", ".gitattributes": "*.py merge=union\n"})
        self.helper("c1-01", {"m.py": "x = 2\n"})
        self.helper("c1-02", {"m.py": "x = 3\n"})
        rec, text = self.trial(check=None)
        self.assertEqual(rec["conflicts"], [{"branch": "c1-02", "paths": ["m.py"]}])
        self.assertEqual(text, "x = 2\n")

    def test_edits_apart_still_merge(self):
        """The text merge, not a refusal: edits of two lines apart in a union file merge clean."""
        lines = "".join("v%d = %d\n" % (i, i) for i in range(9))
        self.base({"m.py": lines})
        self.helper("c1-01", {"m.py": lines.replace("v0 = 0", "v0 = 10"),
                              ".gitattributes": "*.py merge=union\n"})
        self.helper("c1-02", {"m.py": lines.replace("v8 = 8", "v8 = 18")})
        rec, text = self.trial(check=None)
        self.assertEqual((rec["merged"], rec["conflicts"]), (["c1-01", "c1-02"], []))
        self.assertEqual(text, lines.replace("v0 = 0", "v0 = 10").replace("v8 = 8", "v8 = 18"))

    def test_the_repository_is_left_as_it_was(self):
        """The driver is the trial's own command line: no attributes file and no configuration
        written in the repository, whose `info/` every linked worktree shares."""
        self.base({"m.py": "x = 1\n"})
        self.helper("c1-01", {"m.py": "x = 2\n", ".gitattributes": "*.py merge=union\n"})
        self.helper("c1-02", {"m.py": "x = 3\n"})
        before = g(self.repo, "config", "--local", "--list")
        self.trial(check=None)
        self.assertEqual(g(self.repo, "config", "--local", "--list"), before)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", "info", "attributes")))

    def test_the_check_does_not_verify_a_joined_conflict(self):
        """p_union_check.py: merged 2 of 2; verified, m.py `LIMIT = 20\\nLIMIT = 5\\n`."""
        home = os.path.join(self.d, "home")
        os.makedirs(home)
        self.base({"m.py": "LIMIT = 10\n"})
        self.helper("c1-01", {"m.py": "LIMIT = 20\n", ".gitattributes": "*.py merge=union\n"})
        self.helper("c1-02", {"m.py": "LIMIT = 5\n"})

        def check_run(commands, *, worktree, run_dir, **kw):
            out = []
            for argv in commands:
                p = subprocess.run(argv, cwd=worktree, capture_output=True, text=True)
                out.append({"argv": argv, "exit": p.returncode, "seconds": 0.0, "cut": None,
                            "tail": p.stdout + p.stderr, "log": None})
                if p.returncode:
                    break
            return out

        ctx = types.SimpleNamespace(
            sem=threading.BoundedSemaphore(1), count_lock=threading.Lock(), running=0, most=0,
            stop=threading.Event(), event=lambda *a, **k: None, progress=lambda *a, **k: None,
            check_run=check_run, wall_sec=60, memory_mb=512, env={},
            job=types.SimpleNamespace(dirs=[]), key=None, wrap=None,
            roots=types.SimpleNamespace(home=home))
        rec, text = self.trial(ctx=ctx, home=home,
                               check=[[sys.executable, "-m", "py_compile", "m.py"]])
        self.assertEqual(rec["merged"], ["c1-01"])
        self.assertEqual(rec["conflicts"], [{"branch": "c1-02", "paths": ["m.py"]}])
        self.assertEqual(text, "LIMIT = 20\n")


class Configured(Fixture):
    """Review 1: no configuration a helper can reach joins a conflict either."""

    def test_f1_a_driver_a_merged_helper_defines_is_refused_before_the_next_merge(self):
        """p_inc.py: the repository's `include.path` names a file in the trial's worktree, absent
        when the trial reads its configuration; c1-01 commits it, `merge.joiner.driver = true`,
        and `*.py merge=joiner`. Before the fix: merged both, m.py `x = 2\\n`, c1-02's change lost."""
        self.base({"m.py": "x = 1\n"})
        self.helper("c1-01", {"m.py": "x = 2\n", ".gitattributes": "*.py merge=joiner\n",
                              "x.cfg": "[merge \"joiner\"]\n\tdriver = true\n"})
        self.helper("c1-02", {"m.py": "x = 3\n"})
        g(self.repo, "config", "include.path",
          os.path.join(self.repo, ".claude", "worktrees", "c1-trial", "x.cfg"))
        rec, text = self.trial(check=None)
        self.assertEqual((rec["merged"], rec["conflicts"]), (["c1-01"], []))
        self.assertEqual((rec.get("skipped"), rec.get("keys")), ("config", ["merge.joiner.driver"]))
        self.assertEqual((rec["untried"], rec["verify"]["why"]), (["c1-02"], "skipped:config"))
        self.assertEqual(rec["head"], g(rec["worktree"], "rev-parse", "HEAD"))
        self.assertEqual(text, "x = 2\n")

    def vector(self, key, value):
        self.base({"m.py": "x = 1\n"})
        self.helper("c1-01", {"m.py": "x = 2\n"})
        self.helper("c1-02", {"m.py": "x = 3\n"})
        g(self.repo, "config", key, value)
        rec, text = self.trial(check=None)
        self.assertEqual(rec["merged"], ["c1-01"])
        self.assertEqual(rec["conflicts"], [{"branch": "c1-02", "paths": ["m.py"]}])
        self.assertEqual(text, "x = 2\n")

    def test_n1_pull_twohead_cannot_pick_the_strategy(self):
        """p_vec.py twohead: `pull.twohead=ours`; before the fix merged 2 of 2, both changes lost."""
        self.vector("pull.twohead", "ours")

    def test_n1_the_trial_branchs_merge_options_cannot_pick_a_side(self):
        """p_vec.py mergeopts: `branch.c1-trial.mergeOptions=-Xours`; before the fix merged 2 of 2,
        c1-02's change lost."""
        self.vector("branch.c1-trial.mergeOptions", "-Xours")

    def test_n1_the_trial_branchs_merge_options_cannot_add_a_strategy(self):
        """`-s` in mergeOptions is added to the command line's: `-s ours` must not join either."""
        self.vector("branch.c1-trial.mergeOptions", "-s ours")


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1] + sys.argv[1:], verbosity=1)
