"""Row sp1 R3: `agentik spec lint` of a frozen snapshot reads the log beside it.

Intake freezes revision N of `requirements/<key>.md` as `requirements/<key>/<N>.md`, in the
folder that also holds the key's `proposals.jsonl`. With no `--proposals`, the verb's lint of
such a snapshot (a file named `[1-9][0-9]*.md` in a folder whose name, as spelled or as
resolved, is the file's key) reads `<folder>/proposals.jsonl`, an absent one as an empty log;
any other file reads `<folder>/<key>/proposals.jsonl`, as the live file does. Each case runs
in a temp git checkout with a temp home and git's user configuration switched off.
"""

import os
import subprocess
import sys

from tests.test_s2_intake import REQLINT, desk
from tests.test_sp1_answered import FAULT, Answered, desk_log
from tests._timing import scaled

SNAP = "requirements/loans/2.md"
BESIDE = "requirements/loans/proposals.jsonl"


class FrozenSnapshot(Answered):
    def setUp(self):
        Answered.setUp(self)
        self.write(os.path.join(self.repo, SNAP), desk(2))

    def reqlint_in(self, cwd, *words):
        """reqlint.py run from `cwd`, so a path it prints is spelled as the verb's run."""
        p = subprocess.run([sys.executable, REQLINT] + list(words), cwd=cwd or self.repo,
                           env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(60))
        return p.returncode, p.stdout, p.stderr

    def passes(self, path, log, cwd=None):
        p = self.run_tool("lint", path, cwd=cwd)
        got = (p.returncode, p.stdout, p.stderr)
        want = self.reqlint_in(cwd, path, "--proposals", os.path.join(self.repo, log))
        self.assertEqual(got, want)
        self.assertEqual((got[0], got[2]), (0, b""), got[1])

    def refused(self, path, cwd=None):
        p = self.run_tool("lint", path, cwd=cwd)
        got = (p.returncode, p.stdout, p.stderr)
        want = self.reqlint_in(cwd, path, "--proposals", self.empty_log())
        self.assertEqual(got, want)
        self.assertEqual(got[0], 1)
        self.assertIn(FAULT, got[1])

    def test_a_snapshot_reads_the_log_in_its_own_folder(self):
        self.write(os.path.join(self.repo, BESIDE), desk_log("P1", "P2"))
        log = os.path.join(self.repo, BESIDE)
        self.passes(SNAP, log)
        self.passes(os.path.join(self.repo, SNAP), log)
        self.passes("./requirements/loans/../loans/2.md", log)
        # the spelling of the folder named by the working folder alone
        self.passes("2.md", log, cwd=self.keydir)
        self.passes("loans/2.md", log, cwd=self.req)
        for more in (("--json",), ("--history", "requirements/loans/intake.jsonl")):
            with self.subTest(more=more):
                if more[0] == "--history":
                    self.write(os.path.join(self.repo, more[1]), b"")
                p = self.run_tool("lint", SNAP, *more)
                self.assertEqual((p.returncode, p.stdout, p.stderr),
                                 self.reqlint(SNAP, "--proposals", BESIDE, *more))
                self.assertEqual(p.returncode, 0, p.stdout)

    def test_a_folder_spelled_or_resolved_as_the_key_counts(self):
        self.write(os.path.join(self.repo, BESIDE), desk_log("P1", "P2"))
        # a link of another name to the key's folder: its resolved name is the key
        os.symlink("loans", os.path.join(self.req, "alias"))
        self.passes("requirements/alias/2.md", "requirements/alias/proposals.jsonl")
        self.passes("2.md", BESIDE, cwd=os.path.join(self.req, "alias"))
        # a link named as the key to a folder of another name: its spelled name is the key
        other = os.path.join(self.repo, "elsewhere", "kept")
        self.write(os.path.join(other, "2.md"), desk(2))
        self.write(os.path.join(other, "proposals.jsonl"), desk_log("P1", "P2"))
        os.makedirs(os.path.join(self.repo, "linked"))
        os.symlink(other, os.path.join(self.repo, "linked", "loans"))
        self.passes("linked/loans/2.md", "linked/loans/proposals.jsonl")

    def test_a_snapshot_with_no_log_beside_it_reads_an_empty_log(self):
        self.refused(SNAP)
        self.refused("2.md", cwd=self.keydir)
        # the doubled folder is not a snapshot's log
        self.write(os.path.join(self.keydir, "loans", "proposals.jsonl"),
                   desk_log("P1", "P2"))
        self.refused(SNAP)
        # a log beside it that lacks a number refuses that number
        self.write(os.path.join(self.repo, BESIDE), desk_log("P2"))
        p = self.run_tool("lint", SNAP)
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         self.reqlint(SNAP, "--proposals", BESIDE))
        self.assertEqual(p.returncode, 1)
        self.assertIn(FAULT, p.stdout)
        self.assertNotIn(b"P2 is not", p.stdout)


class NotASnapshot(Answered):
    """A file not named `[1-9][0-9]*.md`, or in a folder not named as its key, reads
    `<folder>/<key>/proposals.jsonl` alone, else the empty log."""

    def test_a_name_of_another_form_reads_the_key_folder_below(self):
        self.write(os.path.join(self.repo, BESIDE), desk_log("P1", "P2"))
        for name in ("0.md", "02.md", "2a.md", "draft.md", "loans.md", "2.MD", "2.md.md"):
            with self.subTest(name=name):
                path = "requirements/loans/" + name
                self.write(os.path.join(self.repo, path), desk(2))
                p = self.run_tool("lint", path)
                self.assertEqual((p.returncode, p.stdout, p.stderr),
                                 self.reqlint(path, "--proposals", self.empty_log()))
                self.assertIn(FAULT, p.stdout)
                below = os.path.join(self.keydir, "loans", "proposals.jsonl")
                self.write(below, desk_log("P1", "P2"))
                p = self.run_tool("lint", path)
                self.assertEqual((p.returncode, p.stdout, p.stderr),
                                 self.reqlint(path, "--proposals", below))
                self.assertEqual(p.returncode, 0, p.stdout)
                os.unlink(below)

    def test_a_numbered_file_in_a_folder_of_another_name_reads_the_key_folder_below(self):
        path = "requirements/other/2.md"
        self.write(os.path.join(self.repo, path), desk(2))
        self.write(os.path.join(self.req, "other", "proposals.jsonl"), desk_log("P1", "P2"))
        p = self.run_tool("lint", path)
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         self.reqlint(path, "--proposals", self.empty_log()))
        self.assertIn(FAULT, p.stdout)
        p = self.run_tool("lint", "2.md", cwd=os.path.join(self.req, "other"))
        self.assertEqual(p.returncode, 1)
        self.assertIn(FAULT, p.stdout)
        below = os.path.join(self.req, "other", "loans", "proposals.jsonl")
        self.write(below, desk_log("P1", "P2"))
        p = self.run_tool("lint", path)
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         self.reqlint(path, "--proposals", below))
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_the_live_file_still_reads_its_key_folder(self):
        self.write(self.live, desk(2))
        self.write(os.path.join(self.repo, BESIDE), desk_log("P1", "P2"))
        p = self.run_tool("lint", "requirements/loans.md")
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         self.reqlint("requirements/loans.md", "--proposals", BESIDE))
        self.assertEqual(p.returncode, 0, p.stdout)
        # a file whose name is a number, in a folder of another name, is no snapshot: it
        # reads the key's folder below its own, as the live file does
        self.write(os.path.join(self.req, "7.md"), desk(2))
        p = self.run_tool("lint", "requirements/7.md")
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         self.reqlint("requirements/7.md", "--proposals", BESIDE))
        self.assertEqual(p.returncode, 0, p.stdout)
        os.unlink(os.path.join(self.repo, BESIDE))
        p = self.run_tool("lint", "requirements/7.md")
        self.assertEqual(p.returncode, 1)
        self.assertIn(FAULT, p.stdout)
