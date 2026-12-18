"""Row s2-live-wiring-settle-landing, the hardening round (F2 to F5, F7): the paths of the
landing's and the batch-merge's guard no earlier test reached. Main moving during the check is
screened again (F2); a `refs/heads` linked during the check is red `refs` before the merge, at
the landing (F3) and at the batch-merge (F4); a branch whose settle prints a build-trigger line
before its tree line lands on that tree (F5); and the reads that list the paths a merge touches
read main's head as it is, never a `refs/replace` entry's (F7). Each case runs in a child
interpreter, in a made-up repo in a temp folder with its own HOME (test_land's Scratch)."""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_s2_train_settle as train_settle  # noqa: E402
from test_land import Scratch  # noqa: E402
from test_s2_land_settle import SettleScratch, gate  # noqa: E402


def link_heads_script(s):
    """A check.sh that moves `refs/heads` out of the repo and links it back."""
    common = os.path.join(s.repo, ".git")
    away = os.path.join(s.top, "made-up-away-heads")
    return ("mv '%s/refs/heads' '%s' && ln -s '%s' '%s/refs/heads'\n"
            % (common, away, away, common))


class LandHardening(unittest.TestCase):
    def setUp(self):
        self.s = SettleScratch()
        self.addCleanup(self.s.close)

    def test_main_moved_during_the_check_is_screened_again(self):
        """F2: main gains a commit that keeps the tip's tree while the check runs; the landing
        screens the new main..tip before the merge, and lands."""
        s = self.s
        script = ("cd '%s' && git -c user.name=made-up -c user.email=made-up "
                  "commit -q --allow-empty -m 'main moves during the check'\n" % s.repo)
        sha = s.work({"check.sh": script})
        p = s.run_land(sha)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("settle: main moved during the check; ", p.stderr)
        self.assertEqual(s.tree_of("main"), s.tree_of(sha))

    def test_unmoved_main_is_screened_once(self):
        """F2's control: main as it was, no second screen."""
        s = self.s
        sha = s.work()
        p = s.run_land(sha)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("settle: main moved during the check", p.stderr)

    def test_refs_heads_linked_during_the_check_is_red_refs(self):
        """F3: the refs read after the check, before the merge."""
        s = self.s
        sha = s.work({"check.sh": link_heads_script(s)})
        before = s.main_head()
        p = s.run_land(sha)
        self.assertEqual((p.returncode, p.stdout), (1, "land repo: red refs exit 1\n"),
                         p.stderr[-800:])
        self.assertTrue(os.path.islink(os.path.join(s.repo, ".git", "refs", "heads")))
        self.assertEqual(s.main_head(), before)

    def test_a_build_trigger_branch_lands_on_its_screened_tree(self):
        """F5: settle prints `settle: build-trigger: <path>` before `settle: tree <id>`; the tree
        is read from the tree line."""
        s = self.s
        os.makedirs(os.path.join(s.tree, "scripts"), exist_ok=True)
        sha = s.work({"scripts/made-up.sh": "echo made-up\n"})
        p = s.run_land(sha)
        self.assertIn("settle: build-trigger: scripts/made-up.sh", p.stderr)
        self.assertRegex(p.stdout, r"^land repo: ok ", p.stderr[-800:])
        self.assertEqual(s.tree_of("main"), s.tree_of(sha))

    def test_a_replace_ref_on_main_hides_no_dirty_path_the_merge_writes(self):
        """F7: main's head replaced by a commit whose tree already holds the tip's `f.txt`; the
        main checkout's `f.txt` dirty. The paths the merge touches are read from main's own
        tree, so the landing is red `main`, naming `f.txt`, with main as it was."""
        s = self.s
        sha = s.work()
        ours = s.main_head()
        fake = s.git(s.repo, "commit-tree", sha + "^{tree}", "-p", ours + "^", "-m", "made-up")
        s.git(s.repo, "replace", ours, fake)
        s.write(s.repo, {"f.txt": "dirty on main\n"})
        p = s.run_land(sha)
        self.assertEqual((p.returncode, p.stdout), (1, "land repo: red main exit 1\n"),
                         p.stderr[-800:])
        self.assertIn("dirty on main and touched by the merge:\nf.txt", p.stderr)
        self.assertEqual(s.main_head(), ours)

    def test_a_replace_ref_on_main_with_a_clean_checkout_lands(self):
        """F7's control: the same replacement, the main checkout clean: the landing lands the
        tip's own tree."""
        s = self.s
        sha = s.work()
        ours = s.main_head()
        fake = s.git(s.repo, "commit-tree", sha + "^{tree}", "-p", ours + "^", "-m", "made-up")
        s.git(s.repo, "replace", ours, fake)
        p = s.run_land(sha)
        self.assertRegex(p.stdout, r"^land repo: ok ", p.stderr[-800:])
        self.assertEqual(s.tree_of("main"), s.tree_of(sha))


class TrainHardening(unittest.TestCase):
    def setUp(self):
        self.s = Scratch(branch="one")
        self.addCleanup(self.s.close)
        s = self.s
        self.two = os.path.join(s.top, "tree-two")
        s.git(s.repo, "worktree", "add", "-q", "-b", "two", self.two)
        self.message2 = os.path.join(s.top, "merge-two")
        with open(self.message2, "w") as fh:
            fh.write("Merge two: the second change\n")
        gate(s, s.tree, self.two)

    def run_train(self, one, two):
        s = self.s
        return subprocess.run([sys.executable, "-c", train_settle.DRIVE, "real", s.repo, "one",
                               one, s.message, "two", two, self.message2], cwd=s.top, env=s.env,
                              capture_output=True, text=True, timeout=90)

    def test_refs_heads_linked_during_the_check_is_red_refs(self):
        """F4: the train's refs read after the check, before any merge."""
        s = self.s
        one = s.work({"check.sh": link_heads_script(s)})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        m0 = s.main_head()
        p = self.run_train(one, two)
        self.assertEqual(p.stdout.splitlines()[-1:],
                         ["train repo: red refs exit 1, none landed"], p.stderr[-800:])
        self.assertTrue(os.path.islink(os.path.join(s.repo, ".git", "refs", "heads")))
        self.assertEqual(s.main_head(), m0)

    def test_an_unlinked_train_lands(self):
        """F4's control: the same two cars, no link, both land."""
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        p = self.run_train(one, two)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr[-800:])
        self.assertNotIn("red", p.stdout)


if __name__ == "__main__":
    unittest.main()
