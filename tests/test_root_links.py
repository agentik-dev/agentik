"""hq R23 (the stage 1c review's F3): a symbolic link is refused before the generator writes.

A tracked `120000` entry at `.claude`, `.claude/edit-gates` or any path a line of the list it
would write gates (a structural path of a folder with no own list, a file inside a gated `spec/`
folder) makes scripts/root-gates exit non-zero and write nothing, and --check agrees; `.claude`
and the output file are read `not is_symlink()` on disk before the write, so a link is never
followed out of the repository. A tracked link no line gates (as the tree's own
`plugins/session/scripts/record`) stays green."""

import os
import subprocess
import unittest

from test_import import ENV, git
from test_root_gates import GatesBase

LIST = ".claude/edit-gates"


class LinkOutputTest(GatesBase):
    def setUp(self):
        super().setUp()
        self.outside = self.repo.parent / "outside.txt"
        self.outside.write_text("OUTSIDE, never written\n")

    def assert_refused(self, name, list_absent=True):
        for args in ((), ("--check",)):
            out = self.run_gates(*args)
            self.assertNotEqual(out.returncode, 0, (args, out.stdout + out.stderr))
            self.assertIn(name, out.stdout + out.stderr, args)
        if list_absent:
            self.assertFalse(os.path.lexists(str(self.repo / LIST)))
        self.assertEqual(self.outside.read_text(), "OUTSIDE, never written\n")

    def test_the_reviews_probe_b5_a_structural_path_with_no_own_list(self):
        link = self.repo / "packages/beta/AGENTS.md"
        os.symlink(str(self.outside), str(link))
        self.stage()
        self.assert_refused("packages/beta/AGENTS.md")

    def test_the_reviews_probe_b4_a_link_inside_a_gated_spec_folder(self):
        link = self.repo / "plugins/alpha/spec/escape"
        os.symlink(str(self.outside), str(link))
        self.stage()
        self.assert_refused("plugins/alpha/spec/*")

    def test_the_reviews_probe_b6_the_list_a_tracked_link_outside(self):
        (self.repo / ".claude").mkdir()
        os.symlink(str(self.outside), str(self.repo / LIST))
        self.stage()
        self.assert_refused(LIST, list_absent=False)
        self.assertTrue(os.path.islink(str(self.repo / LIST)))

    def test_the_list_an_untracked_link_outside(self):
        (self.repo / ".claude").mkdir()
        os.symlink(str(self.outside), str(self.repo / LIST))
        self.assert_refused(LIST, list_absent=False)

    def test_a_linked_claude_folder(self):
        away = self.repo.parent / "away"
        away.mkdir()
        os.symlink(str(away), str(self.repo / ".claude"))
        self.assert_refused(".claude", list_absent=False)
        self.assertEqual(os.listdir(str(away)), [])

    def test_a_link_the_index_alone_holds(self):
        """A 120000 entry staged by --cacheinfo over a regular file on disk."""
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(self.repo),
                              env=ENV, input=str(self.outside), stdout=subprocess.PIPE,
                              text=True, check=True).stdout.strip()
        git(self.repo, "update-index", "--cacheinfo", "120000,%s,packages/beta/CLAUDE.md" % blob)
        self.assert_refused("packages/beta/CLAUDE.md")

    def test_a_tracked_link_no_line_gates_is_green(self):
        (self.repo / "plugins/alpha/scripts").mkdir()
        (self.repo / "plugins/alpha/scripts/run.sh").write_text("echo\n")
        os.symlink("run.sh", str(self.repo / "plugins/alpha/scripts/record"))
        self.stage()
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.commit_all()
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
