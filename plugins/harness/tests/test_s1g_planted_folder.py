"""Row s1-git-embedded-bare-repository, brief 17 items 3 and 4: way W1 at Harness's git starts
in a session's folder. A folder of a bare repository's shape whose config names a program:
git refuses it, the program does not run, and the top is None as for a folder outside a work
tree. An honest checkout answers as before. A rewritten `.git` file (W2) is slice 3's."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentik_harness import exec_run, yaml_lite

ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def git(*a):
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t", *a],
                   env=dict(os.environ, **ENV), capture_output=True, check=True, timeout=20)


class PlantedFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ, ENV)
        patch.start()
        self.addCleanup(patch.stop)
        self.top = root / "top"
        git("init", "-q", "--template=", str(self.top))
        git("-C", str(self.top), "commit", "-q", "--allow-empty", "-m", "outer")
        p = self.top / "p"
        git("init", "-q", "--template=", "--bare", str(p))
        self.folder = p / "tree"
        self.folder.mkdir()
        self.marker = root / "marker"
        run = root / "plant"
        run.write_text('#!/bin/sh\n: > "%s"\n' % self.marker)
        run.chmod(0o755)
        for key, value in (("core.bare", "false"), ("core.worktree", "tree"),
                           ("core.fsmonitor", str(run)), ("hook.x.command", str(run)),
                           ("hook.x.event", "post-index-change")):
            git("config", "-f", str(p / "config"), key, value)
        subprocess.run(["git", "-C", str(self.folder), "status"], capture_output=True)
        self.assertTrue(self.marker.exists(), "the control: the plant did not run")
        self.marker.unlink()

    def test_yaml_lite_finds_no_top(self):
        self.assertIsNone(yaml_lite._git_work_top(str(self.folder)))
        self.assertFalse(self.marker.exists())

    def test_exec_run_finds_no_repo(self):
        self.assertIsNone(exec_run.resolve_repo(str(self.folder)))
        self.assertFalse(self.marker.exists())

    def test_an_inherited_git_dir_is_dropped(self):
        with mock.patch.dict(os.environ, {"GIT_DIR": str(self.folder.parent),
                                          "GIT_WORK_TREE": str(self.folder)}):
            self.assertIsNone(yaml_lite._git_work_top(str(self.folder)))
            self.assertIsNone(exec_run.resolve_repo(str(self.folder)))

    def test_an_honest_checkout_and_its_linked_worktree_answer_as_before(self):
        below = self.top / "x"
        below.mkdir()
        linked = self.top.parent / "linked"
        git("-C", str(self.top), "worktree", "add", "-q", "--detach", str(linked))
        for folder, want in ((self.top, self.top), (below, self.top), (linked, linked)):
            self.assertEqual(yaml_lite._git_work_top(str(folder)), str(want))
            self.assertEqual(exec_run.resolve_repo(str(folder)), str(want))


if __name__ == "__main__":
    unittest.main()
