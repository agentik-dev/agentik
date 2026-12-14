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
import tempfile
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


class IndexDiskAgreementTest(GatesBase):
    """hq R34 (review 6's F1 and N4): before any line is read, the generator and --check refuse,
    at exit 2 and naming it, each 120000 entry of the index, at any stage, whose path on disk is
    not a symbolic link with the entry's own target, so a worktree and a clean clone of its
    commit give one exit for every link, a glob part's and a component's `.claude` folder's as a
    literal part's. Each scenario: the list written and committed first; then the change; the
    generator in the worktree; a commit; --check in the worktree; a clean clone of the commit;
    --check and the generator there. Every link entry is built with update-index --cacheinfo."""

    def blob(self, text):
        return subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(self.repo),
                              env=ENV, input=text, stdout=subprocess.PIPE, text=True,
                              check=True).stdout.strip()

    def remove(self, path):
        """A tracked path or folder out of the index and off the disk."""
        git(self.repo, "rm", "-q", "-r", "--cached", "--", path)
        full = self.repo / path
        if full.is_dir() and not full.is_symlink():
            shutil.rmtree(str(full))
        elif os.path.lexists(str(full)):
            full.unlink()

    def index_link(self, path, target, remove=None, disk=None):
        """A 120000 entry at path with target as its blob; disk, where given, a link on disk
        there with that target (the same as the index's or another), else nothing on disk."""
        if remove:
            self.remove(remove)
        git(self.repo, "update-index", "--add", "--cacheinfo",
            "120000,%s,%s" % (self.blob(target), path))
        if disk is not None:
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(disk, str(self.repo / path))

    def gates_in(self, cwd, *args):
        return subprocess.run([PY, str(GATES), *args], cwd=str(cwd), env=ENV,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def four(self, change, own_extra=""):
        """The four runs of a scenario: [(where, CompletedProcess)], and the list's bytes
        committed before the change."""
        if own_extra:
            own = self.repo / "plugins/alpha/.claude/edit-gates"
            own.write_text(own.read_text() + own_extra)
            self.stage()
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        before = (self.repo / LIST).read_bytes()
        change()
        runs = [("worktree, the generator", self.run_gates())]
        if os.path.isfile(str(self.repo / LIST)):
            git(self.repo, "add", "-f", "--", LIST)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "the scenario")
        runs.append(("worktree, --check", self.run_gates("--check")))
        clone = self.repo.parent / "clone"
        git(self.repo.parent, "clone", "-q", "--", str(self.repo), str(clone))
        runs.append(("clone, --check", self.gates_in(clone, "--check")))
        runs.append(("clone, the generator", self.gates_in(clone)))
        return runs, before

    def assert_refused_in_all_four(self, change, name, own_extra="", clone_names=None):
        """clone_names: what the clone's refusal names where its words, older than R34, name
        another thing than the link: an own list's line (hq R1) or the `.claude` folder (R10)."""
        runs, before = self.four(change, own_extra)
        for i, (where, out) in enumerate(runs):
            self.assertEqual(out.returncode, 2, (where, out.stdout + out.stderr))
            self.assertIn("symbolic link", out.stdout + out.stderr, where)
            named = clone_names if clone_names and i >= 2 else repr(name)
            self.assertIn(named, out.stdout + out.stderr, where)
        self.assertEqual((self.repo / LIST).read_bytes(), before)
        self.assertEqual((self.repo.parent / "clone" / LIST).read_bytes(), before)
        return runs

    def assert_accepted_in_all_four(self, change, own_extra=""):
        runs, _ = self.four(change, own_extra)
        for where, out in runs:
            self.assertEqual(out.returncode, 0, (where, out.stdout + out.stderr))
        return runs

    def test_an_index_only_folder_link_a_star_part_reaches_at_the_top(self):
        """`lnk`, which `*/.claude/edit-gates` and `*/*/.claude/edit-gates` go through; the
        worktree's two runs exit 0 before R34."""
        self.assert_refused_in_all_four(lambda: self.index_link("lnk", "plugins"), "lnk")

    def test_an_index_only_folder_link_a_star_part_reaches_at_depth_2(self):
        """`tools/lnk`, which `*/*/.claude/edit-gates` goes through."""
        self.assert_refused_in_all_four(lambda: self.index_link("tools/lnk", "../plugins"),
                                        "tools/lnk")

    def test_an_index_only_folder_link_a_components_own_glob_line_reaches(self):
        """`plugins/alpha/dec`, which alpha's own line `*/one.md` goes through."""
        self.assert_refused_in_all_four(
            lambda: self.index_link("plugins/alpha/dec", "../../packages"),
            "plugins/alpha/dec", own_extra="*/one.md\n",
            clone_names="the line '*/one.md' names a symbolic link")

    def test_an_index_only_link_at_a_components_claude_folder(self):
        """`plugins/alpha/.claude`, the own list's folder, out of the index and off the disk
        first; the worktree's generator dropped alpha's own list without a word before R34."""
        self.assert_refused_in_all_four(
            lambda: self.index_link("plugins/alpha/.claude", "../../packages",
                                    remove="plugins/alpha/.claude"),
            "plugins/alpha/.claude",
            clone_names="plugins/alpha/.claude is a symbolic link, and an own list is read "
                        "through none (hq R10)")

    def test_a_disk_link_with_another_target_than_the_index_entrys(self):
        runs = self.assert_refused_in_all_four(
            lambda: self.index_link("lnk", "plugins", disk="packages"), "lnk")
        for where, out in runs[:2]:
            self.assertIn("hq R34", out.stdout + out.stderr, where)

    def test_the_control_the_same_link_on_disk_and_in_the_index(self):
        """Refused by the lines' own rule, as before R34."""
        runs = self.assert_refused_in_all_four(
            lambda: self.index_link("lnk", "plugins", disk="plugins"), "lnk")
        for where, out in runs:
            self.assertIn("names a symbolic link, 'lnk'", out.stdout + out.stderr, where)
            self.assertNotIn("hq R34", out.stdout + out.stderr, where)

    def test_a_link_no_line_gates_on_disk_with_its_target_is_accepted(self):
        def change():
            (self.repo / "plugins/alpha/scripts").mkdir()
            (self.repo / "plugins/alpha/scripts/run.sh").write_text("echo\n")
            git(self.repo, "add", "--", "plugins/alpha/scripts/run.sh")
            self.index_link("plugins/alpha/scripts/record", "run.sh", disk="run.sh")
            # hq R37: at tools/readme-link, which `*/*/.claude/edit-gates` reaches, it is now
            # refused (the next test); one part deeper no line reaches it
            self.index_link("tools/a/readme-link", "../../plugins/alpha/CLAUDE.md",
                            disk="../../plugins/alpha/CLAUDE.md")
        self.assert_accepted_in_all_four(change)

    def test_a_link_to_a_file_a_glob_part_reaches_is_refused(self):
        """hq R37: `tools/readme-link`, a link to a tracked file that `*/*/.claude/edit-gates`
        reaches by its two `*` parts, accepted before R37 and refused now, its target unread."""
        self.assert_refused_in_all_four(
            lambda: self.index_link("tools/readme-link", "../plugins/alpha/CLAUDE.md",
                                    disk="../plugins/alpha/CLAUDE.md"), "tools/readme-link")

    def test_a_prefix_beside_the_ledger_folder_no_glob_line_reaches_is_accepted(self):
        """`plugins/alpha/dec` beside `plugins/alpha/decisions`: `dec` is no part of a line."""
        self.assert_accepted_in_all_four(
            lambda: self.index_link("plugins/alpha/dec", "../../packages", disk="../../packages"))

    def test_the_property_a_worktree_and_its_clone_never_split(self):
        """hq R34's claim, over every placement above and more, each index-only, on disk with
        the index's target, on disk with another, and dangling: where the clone refuses, so do
        both worktree runs; where the worktree's runs are not refused by R34 itself, their
        exits are the clone's."""
        places = [("lnk", "plugins"), ("tools/lnk", "../plugins"),
                  ("plugins/alpha/dec", "../../packages"),
                  ("plugins/alpha/" + LEDGER, "../../packages"),
                  ("plugins/alpha/spec", "../../packages"),
                  ("plugins/alpha/" + LEDGER + "/archive", "../../../packages"),
                  ("x/y/.gitattributes", "../../README.md"),
                  ("tools/readme-link", "../README.md"),
                  ("packages/beta/AGENTS.md", "CLAUDE.md"), ("tools/gone", "../nowhere")]
        tracked = {"plugins/alpha/" + LEDGER, "plugins/alpha/spec"}
        for path, target in places:
            for disk in (None, target, "packages", "../../../nowhere"):
                with self.subTest(path=path, disk=disk):
                    self.tearDown()
                    self.setUp()
                    (self.repo / "README.md").write_text("readme\n")
                    self.stage()
                    remove = path if path in tracked else None
                    runs, _ = self.four(lambda: self.index_link(path, target, remove, disk))
                    codes = [out.returncode for _, out in runs]
                    r34 = ["hq R34" in out.stdout + out.stderr for _, out in runs]
                    self.assertEqual(r34[2:], [False, False])
                    if 2 in codes[2:]:
                        self.assertEqual(codes[:2], [2, 2], runs)
                    if not any(r34[:2]):
                        self.assertEqual(codes[:2], codes[2:], runs)
                    if disk == target:
                        self.assertEqual(r34[:2], [False, False], runs)
                    else:
                        self.assertEqual(r34[:2], [True, True], runs)
                        self.assertIn(repr(path), runs[0][1].stderr)

    def test_only_a_link_entrys_blob_is_read_and_a_gitlink_is_exit_1_first(self):
        """hq R34 with R24: the agreement test reads each 120000 entry's blob by cat-file and
        no other blob but the index's components.tsv (R43); with a 160000 entry in the index the exit is 1, as before, and no blob is
        read."""
        from test_root_gitlinks import SHA3, blob_reads, gitlink, logged_argv
        (self.repo / "plugins/alpha/scripts").mkdir()
        (self.repo / "plugins/alpha/scripts/run.sh").write_text("echo\n")
        os.symlink("run.sh", str(self.repo / "plugins/alpha/scripts/record"))
        self.stage()
        oid = git(self.repo, "rev-parse", ":plugins/alpha/scripts/record")
        out, calls = logged_argv(tempfile.mkdtemp(dir=self._tmp.name), lambda extra: (
            subprocess.run([PY, str(GATES)], cwd=str(self.repo), env=dict(ENV, **extra),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)))
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        reads = blob_reads(calls)
        self.assertTrue(reads, calls)
        # hq R43 (D3): a generator run reads only the blobs of links and the index's
        # components.tsv, named exactly as `:components.tsv`; any other `:<path>` read, or any
        # other object, fails.
        names = [c.split()[-1] for c in reads]
        self.assertIn(oid, names, calls)
        self.assertEqual([n for n in names if n not in (oid, ":components.tsv")], [], calls)
        self.assertEqual([c for c in calls if "cat-file" in c.split()], reads)
        gitlink(self.repo, "plugins/submod", SHA3)
        for args in ((), ("--check",)):
            out, calls = logged_argv(tempfile.mkdtemp(dir=self._tmp.name), lambda extra: (
                subprocess.run([PY, str(GATES), *args], cwd=str(self.repo),
                               env=dict(ENV, **extra), stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)))
            self.assertEqual(out.returncode, 1, (args, out.stdout + out.stderr))
            self.assertIn("'plugins/submod' is a gitlink", out.stdout, args)
            self.assertTrue(calls, args)
            self.assertEqual(blob_reads(calls), [], args)


if __name__ == "__main__":
    unittest.main()
