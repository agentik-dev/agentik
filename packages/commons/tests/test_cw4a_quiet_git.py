"""Row cw4a, wish-list row n336: `test_records_cut`'s RefusalTest compares a snapshot of every
file under its fixture, `.git` included, before and after a refused run. Under a loaded gate a
repack git started on its own (a commit's `maintenance run --auto --detach`, a push's
`gc --auto`) ended between the two and turned `[a detached worktree]` red. The fixture's git
starts no housekeeping, in its own calls and in those of the scripts it runs, so the snapshot
depends on no process the test does not wait for."""
import os
import subprocess
import unittest
from unittest import mock

import test_records_cut as rc


def setUpModule():
    rc.setUpModule()


def tearDownModule():
    rc.tearDownModule()


class QuietGitTest(rc.Fixture):
    def traced(self, folder, *args):
        env = dict(rc.QUIET, GIT_TRACE="1")
        p = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return [line for line in p.stderr.splitlines() if "run_command" in line]

    def test_a_commit_and_a_push_start_no_housekeeping(self):
        rc.write(self.clone, {"README.md": "# widget, changed\n"})
        rc.git(self.clone, "add", "--", "README.md")
        started = self.traced(self.clone, "commit", "-q", "-m", "change")
        started += self.traced(self.clone, "push", "-q")
        self.assertEqual([line for line in started if "maintenance" in line or " gc " in line],
                         [])

    def test_the_scripts_git_sees_the_switches(self):
        """records-cut and the scanner drop GIT_CONFIG_COUNT and its keys (the resolver's
        `_env`); the switches hold for their git calls too."""
        module = rc.load("agentik_records_cw4a", rc.RESOLVER)
        with mock.patch.dict(os.environ, rc.QUIET, clear=True):
            env = module._env()
        for key, want in (("maintenance.auto", "false"), ("gc.auto", "0"),
                          ("receive.autogc", "false")):
            p = subprocess.run(["git", "-C", self.clone, "config", "--get", key],
                               capture_output=True, text=True, env=env)
            self.assertEqual(p.stdout.strip(), want, key)


if __name__ == "__main__":
    unittest.main()
