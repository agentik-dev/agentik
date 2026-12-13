"""hq R23 (the stage 1c review's F3): a symbolic link is refused before the generator writes.

A tracked `120000` entry at `.claude`, `.claude/edit-gates` or any path a line of the list it
would write gates (a structural path of a folder with no own list, a file inside a gated `spec/`
folder) makes scripts/root-gates exit non-zero and write nothing, and --check agrees; `.claude`
and the output file are read `not is_symlink()` on disk before the write, so a link is never
followed out of the repository. A tracked link no line gates (as the tree's own
`plugins/session/scripts/record`) stays green."""

import os
import shutil
import subprocess
import unittest

from test_import import ENV, PY, git
from test_root_gates import GATES, LEDGER, GatesBase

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

    def index_link_at_the_ledger_folder(self, on_disk):
        """hq R32 (review 5's F1): plugins/alpha/decisions, a folder the ledger set's lines go
        through, becomes a 120000 entry of the index, built with --cacheinfo; on_disk adds a
        dangling link there too, else nothing is on disk. The list is written and committed
        first, so its bytes can be compared."""
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        before = (self.repo / LIST).read_bytes()
        folder = "plugins/alpha/" + LEDGER
        git(self.repo, "rm", "-r", "-q", "--cached", "--", folder)
        shutil.rmtree(str(self.repo / folder))
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(self.repo),
                              env=ENV, input="../../elsewhere", stdout=subprocess.PIPE,
                              text=True, check=True).stdout.strip()
        git(self.repo, "update-index", "--add", "--cacheinfo", "120000,%s,%s" % (blob, folder))
        if on_disk:
            os.symlink("../../elsewhere", str(self.repo / folder))
        return folder, before

    def assert_index_link_refused(self, cwd, folder, before):
        for args in ((), ("--check",)):
            out = subprocess.run([PY, str(GATES), *args], cwd=str(cwd), env=ENV,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(out.returncode, 2, (args, out.stdout + out.stderr))
            self.assertIn("names a symbolic link, %r" % folder, out.stdout + out.stderr, args)
            self.assertEqual((cwd / LIST).read_bytes(), before, args)
        self.assertEqual(self.outside.read_text(), "OUTSIDE, never written\n")

    def test_an_index_link_at_a_folder_with_nothing_on_disk(self):
        """The worktree case exits 0 before R32: the folder test read the disk alone."""
        folder, before = self.index_link_at_the_ledger_folder(on_disk=False)
        self.assertFalse(os.path.lexists(str(self.repo / folder)))
        self.assert_index_link_refused(self.repo, folder, before)
        self.assert_a_commit_and_its_clone_agree(folder, before)

    def test_an_index_link_at_a_folder_that_dangles_on_disk(self):
        folder, before = self.index_link_at_the_ledger_folder(on_disk=True)
        self.assertTrue(os.path.islink(str(self.repo / folder)))
        self.assertFalse(os.path.exists(str(self.repo / folder)))
        self.assert_index_link_refused(self.repo, folder, before)
        self.assert_a_commit_and_its_clone_agree(folder, before)

    def assert_a_commit_and_its_clone_agree(self, folder, before):
        """hq R11, R32: after a commit of that index, --check gives one exit in the worktree and
        in a clean clone of the commit."""
        git(self.repo, "commit", "-q", "-m", "the ledger folder as a link")
        clone = self.repo.parent / "clone"
        git(self.repo.parent, "clone", "-q", "--", str(self.repo), str(clone))
        self.assertTrue(os.path.islink(str(clone / folder)))
        codes = []
        for cwd in (self.repo, clone):
            out = subprocess.run([PY, str(GATES), "--check"], cwd=str(cwd), env=ENV,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            codes.append(out.returncode)
            self.assertIn("names a symbolic link, %r" % folder, out.stdout + out.stderr, cwd)
            self.assertEqual((cwd / LIST).read_bytes(), before, cwd)
        self.assertEqual(codes, [2, 2])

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
