#!/usr/bin/python3
"""Packet n114-exclude-info-test: the lane's `exclude_worktree` where the clone has no `info/` folder.

Run as `python3 tests/test_n114_exclude_info.py`. The repo is a throwaway this file makes under
its temp root, with a git identity of its own in a temp global config; `.git/info` is removed
before `exclude_worktree` runs, so the call must make the folder (al9e, NICE n114).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
from apilane import write as W  # noqa: E402

GIT = shutil.which("git")


def put(path, text="made-up\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)
    return path


class ExcludeInfoTest(unittest.TestCase):
    def setUp(self):
        if GIT is None:
            self.skipTest("no git here: no throwaway repo can be made")
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="n114-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        gitconfig = put(os.path.join(self.root, "gitconfig"),
                        "[user]\n\tname = made-up\n\temail = made-up@localhost\n"
                        "[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n")
        env = mock.patch.dict(os.environ, {"HOME": os.path.join(self.root, "home"),
                                           "GIT_CONFIG_GLOBAL": gitconfig,
                                           "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.repo = os.path.join(self.root, "proj")
        os.makedirs(self.repo)
        put(os.path.join(self.repo, "README.md"))
        self.git("init", "-q")
        self.git("config", "maintenance.auto", "false")
        self.git("config", "gc.auto", "0")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "made-up")

    def git(self, *args):
        return subprocess.run([GIT, "-C", self.repo] + list(args), check=True,
                              capture_output=True, text=True).stdout

    def test_info_made(self):
        info = os.path.join(self.repo, ".git", "info")
        shutil.rmtree(info, True)
        self.assertFalse(os.path.lexists(info))
        put(os.path.join(self.repo, ".claude", "worktrees", "w1", "a.txt"))
        self.assertNotEqual(self.git("status", "--porcelain"), "")
        rel = os.path.join(".claude", "worktrees", "w1")
        self.assertEqual(W.exclude_worktree(self.repo, rel), "added")
        with open(os.path.join(info, "exclude"), "rb") as fh:
            self.assertEqual(fh.read(), b".claude/worktrees/\n")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertIsNone(W.exclude_worktree(self.repo, rel))
        with open(os.path.join(info, "exclude"), "rb") as fh:
            self.assertEqual(fh.read(), b".claude/worktrees/\n")


if __name__ == "__main__":
    unittest.main()
