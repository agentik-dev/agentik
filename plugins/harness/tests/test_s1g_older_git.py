"""Row s1-git-embedded-bare-repository, fix brief of build 20 item 2: a git older than 2.44
refuses `--no-lazy-fetch` (129). A `git` first on the path answers 129, as git 2.38 does, to a
global option newer than 2.38 and hands the rest to the real git; Harness's session-folder
callers find an honest checkout's top as they do with the real git."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentik_harness import exec_run, yaml_lite

ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
# Global options newer than git 2.38: `--attr-source` (2.40), `--no-lazy-fetch` (2.44),
# `--no-advice` (2.46).
SHIM = """#!/bin/sh
skip=0
for a in "$@"; do
  if [ "$skip" = 1 ]; then skip=0; continue; fi
  case "$a" in
    -C|-c) skip=1 ;;
    --no-lazy-fetch|--no-advice|--attr-source|--attr-source=*)
      echo "unknown option: $a" >&2; exit 129 ;;
    -*) ;;
    *) break ;;
  esac
done
exec %s "$@"
"""


def git(*a):
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t", *a],
                   env=dict(os.environ, **ENV), capture_output=True, check=True, timeout=20)


class OlderGit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ, ENV)
        patch.start()
        self.addCleanup(patch.stop)
        self.top = root / "top"
        git("init", "-q", str(self.top))
        git("-C", str(self.top), "commit", "-q", "--allow-empty", "-m", "one")
        (self.top / "x").mkdir()
        self.bin = root / "old-bin"
        self.bin.mkdir()
        shim = self.bin / "git"
        shim.write_text(SHIM % shutil.which("git"))
        shim.chmod(0o755)

    def answers(self):
        return [(yaml_lite._git_work_top(str(f)), exec_run.resolve_repo(str(f)))
                for f in (self.top, self.top / "x")]

    def test_the_stand_in_refuses_the_option(self):
        p = subprocess.run([str(self.bin / "git"), "-C", str(self.top), "--no-lazy-fetch",
                            "status"], capture_output=True)
        self.assertEqual(p.returncode, 129)

    def test_the_callers_answer_as_with_the_real_git(self):
        real = self.answers()
        self.assertEqual(real, [(str(self.top), str(self.top))] * 2)
        with mock.patch.dict(os.environ, {"PATH": str(self.bin) + os.pathsep
                                          + os.environ["PATH"]}):
            self.assertEqual(shutil.which("git"), str(self.bin / "git"))
            self.assertEqual(self.answers(), real)


if __name__ == "__main__":
    unittest.main()
