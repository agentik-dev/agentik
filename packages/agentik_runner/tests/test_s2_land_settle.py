"""Row s2-live-wiring-settle-landing, R3, R4 and R6 at the landing: `land` screens `main..<sha>`
with settle (the commit read as main its base) after the last read of main and before `check`;
after the merge, main's tree is the tree settle screened, or the merge is taken back and the
landing is red `settle-tree`; a symbolic link at `refs`, `refs/heads` or `refs/heads/main` is
red `refs` before settle. Each landing runs in a child interpreter, in a made-up repo in a temp
folder with its own HOME (test_land's Scratch)."""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_land import HYGIENE_MAKEFILE, Scratch  # noqa: E402

# The seam: argv[1] is a mode, the rest land.main's words. `fake-tree` replaces the verdict's
# tree with the empty tree's id; `error-script` points settle at a script that exits 2.
DRIVE = ("import sys\n"
         "from agentik_runner import land\n"
         "mode = sys.argv[1]\n"
         "real = getattr(land, 'screen_verdict', None)\n"
         "EMPTY = '4b825dc642cb6eb9a060e54bf8d69288fbee4904'\n"
         "if mode == 'fake-tree':\n"
         "    def fake(repo, tip, base):\n"
         "        code, tree, lines = real(repo, tip, base)\n"
         "        return code, EMPTY, lines\n"
         "    land.screen_verdict = fake\n"
         "elif mode.startswith('script='):\n"
         "    land.settle_script = lambda: mode[7:] or None\n"
         "sys.exit(land.main(sys.argv[2:]))\n")
EMPTY = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
CHECK_RAN = "land-step: check: make check in "
GATES = {".claude/edit-gates": "CLAUDE.md\n", "CLAUDE.md": "# rules\n"}


def gate(s, *trees):
    """A list on main gating CLAUDE.md, each branch's worktree reset to that main."""
    os.makedirs(os.path.join(s.repo, ".claude"), exist_ok=True)
    s.commit(s.repo, "a gate list", GATES)
    for tree in trees:
        s.git(tree, "reset", "-q", "--hard", "main")


class SettleScratch(Scratch):
    def __init__(self, **kw):
        super().__init__(**kw)
        gate(self, self.tree)

    def run_land(self, sha, mode="real"):
        return subprocess.run([sys.executable, "-c", DRIVE, mode, self.repo, self.branch, sha,
                               self.message], cwd=self.top, env=self.env, capture_output=True,
                              text=True, timeout=90)

    def tree_of(self, rev):
        """The tree of `rev`, read past any replacement ref."""
        return subprocess.run(("git", "--no-replace-objects", "rev-parse", rev + "^{tree}"),
                              cwd=self.repo, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def common(self):
        return os.path.join(self.repo, ".git")


class LandSettle(unittest.TestCase):
    def setUp(self):
        self.s = SettleScratch()
        self.addCleanup(self.s.close)

    def assert_untouched(self, before):
        s = self.s
        self.assertEqual(s.main_head(), before)
        self.assertTrue(os.path.isdir(s.tree))
        self.assertEqual(s.git(s.repo, "rev-parse", "refs/heads/feat"),
                         s.git(s.tree, "rev-parse", "HEAD"))
        self.assertEqual(s.git(s.repo, "status", "--porcelain", "--untracked-files=no"), "")
        self.assertFalse(os.path.exists(os.path.join(self.s.common(), "MERGE_HEAD")))

    # -- R3

    def test_gated_change_red_before_check(self):
        s = self.s
        sha = s.work({"CLAUDE.md": "# a changed rule\n"})
        before = s.main_head()
        p = s.run_land(sha)
        self.assertEqual((p.returncode, p.stdout), (1, "land repo: red settle exit 1\n"), p.stderr)
        self.assertIn("settle: refused: ", p.stderr)
        self.assertIn("CLAUDE.md", p.stderr)
        self.assertNotIn(CHECK_RAN, p.stderr)
        self.assert_untouched(before)

    def test_settle_error_red_and_no_check(self):
        s = self.s
        sha = s.work()
        before = s.main_head()
        failing = os.path.join(s.top, "failing-settle.py")
        with open(failing, "w") as fh:
            fh.write("import sys\nprint('settle: error: a made-up failure')\nsys.exit(2)\n")
        crashing = os.path.join(s.top, "crashing-settle.py")
        with open(crashing, "w") as fh:
            fh.write("import os\nos.kill(os.getpid(), 9)\n")
        accepting = os.path.join(s.top, "treeless-settle.py")
        with open(accepting, "w") as fh:
            fh.write("print('settle: accepted, and no tree named')\n")
        for script, why in ((failing, "a made-up failure"), (crashing, "settle exit"),
                            (accepting, "named no tree"), ("", "no settle")):
            with self.subTest(script=os.path.basename(script) or "none"):
                p = s.run_land(sha, "script=" + script)
                self.assertEqual((p.returncode, p.stdout), (2, "land repo: red settle exit 2\n"),
                                 p.stderr)
                self.assertIn(why, p.stderr)
                self.assertNotIn(CHECK_RAN, p.stderr)
                self.assert_untouched(before)

    def test_clean_branch_lands_and_names_tree(self):
        s = self.s
        sha = s.work()
        p = s.run_land(sha)
        self.assertEqual((p.returncode, p.stdout), (0, "land repo: ok %s, main readied\n" % sha),
                         p.stderr)
        tree = s.tree_of(sha)
        self.assertIn("settle: tree %s" % tree, p.stderr)
        self.assertLess(p.stderr.index("settle: tree"), p.stderr.index(CHECK_RAN))
        self.assertEqual(s.tree_of("main"), tree)
        self.assertEqual(s.git(s.repo, "rev-parse", "main^2"), sha)

    # -- R4

    def test_tree_differs_red_and_main_restored(self):
        s = self.s
        sha = s.work()
        before = s.main_head()
        p = s.run_land(sha, "fake-tree")
        self.assertEqual((p.returncode, p.stdout), (1, "land repo: red settle-tree exit 1\n"),
                         p.stderr)
        self.assertIn(EMPTY, p.stderr)
        self.assertIn(s.tree_of(sha), p.stderr)
        self.assertIn(CHECK_RAN, p.stderr)
        self.assert_untouched(before)
        with open(os.path.join(s.repo, "f.txt")) as fh:
            self.assertEqual(fh.read(), "one\n")

    def test_tree_differs_with_a_sittings_dirt_left(self):
        """An unstaged edit the merge does not touch survives the take-back."""
        s = self.s
        sha = s.work()
        before = s.main_head()
        s.write(s.repo, {"g.txt": "a sitting's edit\n"})
        p = s.run_land(sha, "fake-tree")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(s.main_head(), before)
        with open(os.path.join(s.repo, "g.txt")) as fh:
            self.assertEqual(fh.read(), "a sitting's edit\n")

    def test_replace_ref_cannot_swap_tree(self):
        """A `refs/replace` entry for the tip, a commit of another tree that adds a gated file:
        the landing is green on the real tree or red, main as it was, never main at the
        replacement's tree. Two worktrees: one whose index is the real commit's, and one reset
        to the replacement (at the pin that one lands the replacement's tree, green)."""
        for reset in (False, True):
            with self.subTest(worktree_at_replacement=reset):
                s = SettleScratch()
                self.addCleanup(s.close)
                sha = s.work()
                real = s.tree_of(sha)
                s.write(s.tree, {"CLAUDE.md": "# swapped in\n"})
                s.git(s.tree, "add", "CLAUDE.md")
                swapped = s.git(s.tree, "write-tree")
                s.git(s.tree, "reset", "-q", "--", "CLAUDE.md")
                os.unlink(os.path.join(s.tree, "CLAUDE.md"))
                fake = s.git(s.tree, "commit-tree", swapped, "-p", sha + "^", "-m", "the change")
                s.git(s.repo, "replace", sha, fake)
                if reset:
                    s.git(s.tree, "reset", "-q", "--hard")
                before = s.main_head()
                p = s.run_land(sha)
                main_tree = s.tree_of("main")
                self.assertNotEqual(main_tree, swapped, p.stdout + p.stderr)
                if p.returncode == 0:
                    self.assertEqual(main_tree, real)
                else:
                    self.assertRegex(p.stdout, r"^land repo: red (settle-tree|worktree) exit 1\n$",
                                     p.stderr)
                    self.assertEqual(s.main_head(), before)

    # -- review 1, B1

    def test_decoy_branch_named_by_the_sha_red(self):
        """A branch `refs/heads/<sha>` naming a decoy of the same tree on main: settle still
        screens the commit merged, so the gated edit in the range is refused and main stays."""
        s = self.s
        s.commit(s.tree, "a gated edit", {"CLAUDE.md": "# changed in passing\n"})
        sha = s.commit(s.tree, "the edit undone, and the change", {"CLAUDE.md": "# rules\n",
                                                                     "f.txt": "two\n"})
        before = s.main_head()
        decoy = s.git(s.repo, "commit-tree", sha + "^{tree}", "-p", before, "-m", "decoy")
        s.git(s.repo, "update-ref", "refs/heads/" + sha, decoy)
        p = s.run_land(sha)
        self.assertEqual(p.stdout, "land repo: red settle exit 1\n", p.stderr)
        self.assertIn("CLAUDE.md", p.stderr)
        self.assertEqual(s.main_head(), before)

    # -- review 1, B2 and note 1

    def test_started_scripts_read_objects_as_they_are(self):
        """The scripts a landing starts (here the hygiene scan) run with replacement refs and
        grafts off, as its own git calls do: the scan reads the real commit's subject, never a
        `refs/replace` entry's."""
        s = SettleScratch(makefile=HYGIENE_MAKEFILE)
        self.addCleanup(s.close)
        s.write(s.tree, {"hygiene.sh": "echo \"PROBE NRO=${GIT_NO_REPLACE_OBJECTS-unset} "
                                       "GRAFTS=${GIT_GRAFT_FILE-unset} "
                                       "subject=$(git log -1 --format=%s HEAD)\" >&2\n"})
        sha = s.commit(s.tree, "the real subject")
        fake = s.git(s.tree, "commit-tree", sha + "^{tree}", "-p", sha + "^", "-m",
                     "the replacement's subject")
        s.git(s.repo, "replace", sha, fake)
        p = s.run_land(sha)
        probes = [ln for ln in p.stderr.splitlines() if ln.startswith("PROBE ")]
        self.assertTrue(probes, p.stdout + p.stderr)
        for line in probes:
            self.assertIn("NRO=1 ", line)
            self.assertNotIn("GRAFTS=unset", line)
            self.assertNotIn("replacement", line)
        self.assertRegex(p.stdout, r"^land repo: ok ", p.stderr)

    # -- R6

    def test_refs_heads_link_red(self):
        s = self.s
        sha = s.work()
        before = s.main_head()
        common = s.common()
        moved = os.path.join(s.top, "moved")
        os.mkdir(moved)
        for rel in ("refs", "refs/heads", "refs/heads/main"):
            with self.subTest(link=rel):
                place = os.path.join(common, rel)
                away = os.path.join(moved, rel.replace("/", "-"))
                os.rename(place, away)
                os.symlink(away, place)
                try:
                    p = s.run_land(sha)
                finally:
                    os.unlink(place)
                    os.rename(away, place)
                self.assertEqual((p.returncode, p.stdout), (1, "land repo: red refs exit 1\n"),
                                 p.stderr)
                self.assertIn(rel, p.stderr)
                self.assertNotIn(CHECK_RAN, p.stderr)
                self.assertNotIn("settle: tree", p.stderr)
                self.assert_untouched(before)

    def test_packed_main_lands(self):
        s = self.s
        sha = s.work()
        s.git(s.repo, "pack-refs", "--all", "--prune")
        self.assertFalse(os.path.lexists(os.path.join(s.common(), "refs", "heads", "main")))
        p = s.run_land(sha)
        self.assertEqual((p.returncode, p.stdout), (0, "land repo: ok %s, main readied\n" % sha),
                         p.stderr)


if __name__ == "__main__":
    unittest.main()
