"""Row s1-git-embedded-bare-repository, follow-up of build 21 item 1: the store's identity read
on a git older than 2.44, which refuses `--no-lazy-fetch` (129). A `git` first on the path
answers 129, as git 2.38 does, to a global option newer than 2.38, logs the value of
`GIT_NO_LAZY_FETCH` it was started with, and hands the rest to the real git. An ordinary
checkout, a linked worktree and a bare source each give the identity the real git gives."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agentik_core import gitguard, state_db  # noqa: E402

# Global options newer than git 2.38: `--attr-source` (2.40), `--no-lazy-fetch` (2.44),
# `--no-advice` (2.46).
SHIM = """#!/bin/sh
# git 2.38's answer to a global option it does not know: usage, exit 129.
printf '%%s\\n' "${GIT_NO_LAZY_FETCH-unset}" >> %(log)s
skip=0
for a in "$@"; do
  if [ "$skip" = 1 ]; then skip=0; continue; fi
  case "$a" in
    -C|-c) skip=1 ;;
    --no-lazy-fetch|--no-advice|--attr-source|--attr-source=*)
      echo "unknown option: $a" >&2; echo "usage: git [-v | --version] ..." >&2; exit 129 ;;
    -*) ;;
    *) break ;;
  esac
done
exec %(git)s "$@"
"""
REAL = shutil.which("git")


def git(d, *a):
    subprocess.run([REAL, "-C", str(d), "-c", "user.name=T", "-c", "user.email=t", *a],
                   capture_output=True, check=True)


@unittest.skipIf(REAL is None, "no git on the path")
class OlderGit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(os.path.realpath(self._tmp.name))
        self.addCleanup(self._tmp.cleanup)
        bin_ = self.tmp / "old-bin"
        bin_.mkdir()
        self.log = self.tmp / "env.log"
        (bin_ / "git").write_text(SHIM % {"log": self.log, "git": REAL})
        (bin_ / "git").chmod(0o755)
        self.real_env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.tmp),
                         "GIT_CONFIG_NOSYSTEM": "1"}
        self.old_env = dict(self.real_env,
                            PATH=os.pathsep.join([str(bin_), self.real_env["PATH"]]))
        self.main = self.tmp / "main"
        git(self.tmp, "init", "-q", str(self.main))
        (self.main / "a.txt").write_text("one\n")
        git(self.main, "add", "a.txt")
        git(self.main, "commit", "-q", "-m", "init")
        self.linked = self.tmp / "linked"
        git(self.main, "worktree", "add", "-q", str(self.linked))
        self.bare = self.tmp / "src.git"
        git(self.tmp, "clone", "-q", "--bare", str(self.main), str(self.bare))

    def both(self, root, env=None):
        real = state_db.repo_identity(root, env=dict(self.real_env, **(env or {})))
        old = state_db.repo_identity(root, env=dict(self.old_env, **(env or {})))
        return real, old

    def test_an_ordinary_checkout(self):
        real, old = self.both(self.main)
        self.assertEqual(old, real)
        self.assertEqual(real.kind, "git")

    def test_a_linked_worktree(self):
        real, old = self.both(self.linked)
        self.assertEqual(old, real)
        self.assertEqual(real, state_db.repo_identity(self.main, env=self.real_env))

    def test_a_bare_source(self):
        real, old = self.both(self.bare)
        self.assertEqual(old, real)
        self.assertEqual(real.identity, str(self.bare))

    def test_the_read_asks_no_remote_whatever_the_caller_held(self):
        for held in ({}, {"GIT_NO_LAZY_FETCH": "0"}, {"GIT_NO_LAZY_FETCH": "1"}):
            self.log.write_text("")
            state_db.repo_identity(self.main, env=dict(self.old_env, **held))
            self.assertEqual(self.log.read_text().splitlines(), ["1"], held)

    def test_the_start_passes_no_global_option_newer_than_git_2_38(self):
        proc, _, _ = gitguard.identity_read(str(self.main), self.old_env, 10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("--no-lazy-fetch", proc.args)


if __name__ == "__main__":
    unittest.main()
