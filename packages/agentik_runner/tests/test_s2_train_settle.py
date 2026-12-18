"""Row s2-live-wiring-settle-landing, R5 and R6 at the batch-merge: `train` screens each car
`T..C` with settle (T, the scratch head, its base by commit id) before the car's merge, red
`settle` naming the car; after the fast-forward main's tree is the last car's verdict tree, else
red `settle-tree` with main back at M0; a symbolic link at `refs`, `refs/heads` or
`refs/heads/main` is red `refs` before settle. In a child interpreter, in a made-up repo in a
temp folder with its own HOME (test_land's Scratch)."""

import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_land import Scratch  # noqa: E402
from test_s2_land_settle import gate  # noqa: E402

DRIVE = ("import sys\n"
         "from agentik_runner import land, train\n"
         "mode = sys.argv[1]\n"
         "real = getattr(land, 'screen_verdict', None)\n"
         "if mode == 'fake-tree':\n"
         "    def fake(repo, tip, base):\n"
         "        code, tree, lines = real(repo, tip, base)\n"
         "        return code, '4b825dc642cb6eb9a060e54bf8d69288fbee4904', lines\n"
         "    land.screen_verdict = fake\n"
         "if mode == 'fake-first':\n"
         "    calls = []\n"
         "    def fake(repo, tip, base):\n"
         "        code, tree, lines = real(repo, tip, base)\n"
         "        calls.append(tip)\n"
         "        if len(calls) == 1:\n"
         "            return code, '4b825dc642cb6eb9a060e54bf8d69288fbee4904', lines\n"
         "        return code, tree, lines\n"
         "    land.screen_verdict = fake\n"
         "if mode == 'unchecked-tree':\n"
         "    def fake(repo, tip, base):\n"
         "        code, tree, lines = real(repo, tip, base)\n"
         "        return code, '4b825dc642cb6eb9a060e54bf8d69288fbee4904', lines\n"
         "    land.screen_verdict = fake\n"
         "    train.merged_tree = lambda *args: None\n"
         "if mode == 'move-after-forward':\n"
         "    import os, subprocess\n"
         "    forward = train.forward\n"
         "    def moved(repo, s):\n"
         "        forward(repo, s)\n"
         "        with open(os.path.join(repo, 'moved.txt'), 'w') as fh:\n"
         "            fh.write('moved\\n')\n"
         "        subprocess.run(('git', 'add', 'moved.txt'), cwd=repo, check=True)\n"
         "        subprocess.run(('git', 'commit', '-qm', 'main moves on'), cwd=repo, check=True)\n"
         "    train.forward = moved\n"
         "sys.exit(train.main(sys.argv[2:]))\n")
CHECK_RAN = "land-step: check: make check in "


class TrainSettle(unittest.TestCase):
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

    def run_train(self, one, two, mode="real"):
        s = self.s
        return subprocess.run([sys.executable, "-c", DRIVE, mode, s.repo, "one", one, s.message,
                               "two", two, self.message2], cwd=s.top, env=s.env,
                              capture_output=True, text=True, timeout=90)

    def tree_of(self, rev):
        return self.s.git(self.s.repo, "rev-parse", rev + "^{tree}")

    def assert_none_landed(self, m0):
        s = self.s
        self.assertEqual(s.main_head(), m0)
        self.assertTrue(os.path.isdir(s.tree) and os.path.isdir(self.two))
        self.assertEqual(s.git(s.repo, "rev-parse", "refs/heads/one", "refs/heads/two").split(),
                         [s.git(s.tree, "rev-parse", "HEAD"), s.git(self.two, "rev-parse", "HEAD")])
        self.assertEqual(s.git(s.repo, "status", "--porcelain", "--untracked-files=no"), "")
        self.assertEqual(os.listdir(os.path.join(s.repo, ".claude", "worktrees")), [])

    def test_second_car_gated_change_red_main_at_m0(self):
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"CLAUDE.md": "# a changed rule\n"})
        m0 = s.main_head()
        p = self.run_train(one, two)
        self.assertEqual(p.stdout.splitlines()[-1:],
                         ["train repo: red settle exit 1, at two, none landed"], p.stderr)
        self.assertEqual(p.returncode, 1)
        self.assertIn("settle: refused: ", p.stderr)
        self.assertIn("CLAUDE.md", p.stderr)
        self.assertNotIn(CHECK_RAN, p.stderr)
        self.assertEqual(len(re.findall(r"settle: tree [0-9a-f]{40}", p.stderr)), 1)
        self.assert_none_landed(m0)

    def test_main_tree_is_last_cars_tree(self):
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        p = self.run_train(one, two)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        trees = re.findall(r"settle: tree ([0-9a-f]{40})", p.stderr)
        self.assertEqual(len(trees), 2, p.stderr)
        self.assertEqual(self.tree_of("main"), trees[-1])
        self.assertNotEqual(trees[0], trees[1])

    def test_main_tree_differs_red_main_at_m0(self):
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        m0 = s.main_head()
        p = self.run_train(one, two, "fake-tree")
        # every car's verdict tree is the seam's: since review 1 (B2) the first car's merge is
        # compared at once, so the red names car one and no check runs
        self.assertEqual(p.stdout.splitlines()[-1:],
                         ["train repo: red settle-tree exit 1, at one, none landed"], p.stderr)
        self.assertNotIn(CHECK_RAN, p.stderr)
        self.assertEqual(p.returncode, 1)
        self.assertIn("4b825dc642cb6eb9a060e54bf8d69288fbee4904", p.stderr)
        self.assert_none_landed(m0)
        with open(os.path.join(s.repo, "f.txt")) as fh:
            self.assertEqual(fh.read(), "one\n")

    # -- review 1, B2

    def test_first_car_tree_differs_red_at_that_car(self):
        """Each car's merged tree is the tree settle screened for it, not the last car's alone:
        car one's verdict tree replaced by a seam, car two's real; red at car one, no check."""
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        m0 = s.main_head()
        p = self.run_train(one, two, "fake-first")
        self.assertEqual(p.stdout.splitlines()[-1:],
                         ["train repo: red settle-tree exit 1, at one, none landed"], p.stderr)
        self.assertIn("4b825dc642cb6eb9a060e54bf8d69288fbee4904", p.stderr)
        self.assertNotIn(CHECK_RAN, p.stderr)
        self.assert_none_landed(m0)

    def test_grafts_entry_cannot_revert_mains_rule(self):
        """A grafts entry making car one's tip a child of M1 (main after a person's change to
        the gated rules file): the train never lands main with that change undone. Green on the
        real merges, or red with main at M1."""
        s = self.s
        rules = "CLAUDE" + ".md"
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        m1 = s.commit(s.repo, "a person's rule on main", {rules: "# rules v2\n"})
        with open(os.path.join(s.repo, ".git", "info", "grafts"), "w") as fh:
            fh.write("%s %s\n" % (one, m1))
        p = self.run_train(one, two)
        rule = subprocess.run(("git", "show", "main:" + rules), cwd=s.repo, env=s.env,
                              capture_output=True, text=True).stdout
        self.assertEqual(rule, "# rules v2\n", p.stdout + p.stderr)
        if p.returncode != 0:
            self.assertEqual(s.main_head(), m1)

    # -- build 3's owed test: R5's compare after the fast-forward, reached

    def test_tree_after_forward_differs_red_main_at_m0(self):
        """The per-car compare left out by a seam, every verdict tree the seam's: the check runs,
        main is fast-forwarded, and the compare after it is red `settle-tree` at the last car,
        main back at M0 (still the scratch head), none landed."""
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        m0 = s.main_head()
        p = self.run_train(one, two, "unchecked-tree")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(CHECK_RAN, p.stderr)
        self.assertIn("merge: main fast-forwarded to ", p.stderr)
        self.assertIn("main's new tree ", p.stderr)
        self.assertIn("the tree settle screened for two", p.stderr)
        self.assertEqual(p.stdout.splitlines()[-1:],
                         ["train repo: red settle-tree exit 1, at two, none landed"], p.stderr)
        self.assert_none_landed(m0)

    def test_main_moved_past_the_forward_red_and_main_stands(self):
        """main moves on past the scratch head after the fast-forward and before the compare:
        red `settle-tree` at the last car, and main is left where it moved, never reset."""
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        m0 = s.main_head()
        p = self.run_train(one, two, "move-after-forward")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(CHECK_RAN, p.stderr)
        self.assertIn("main's new tree ", p.stderr)
        moved = s.main_head()
        self.assertNotEqual(moved, m0)
        self.assertEqual(s.git(s.repo, "log", "-1", "--format=%s", moved), "main moves on")
        self.assertIn("red settle-tree exit 1", p.stdout)

    def test_refs_heads_link_red(self):
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        m0 = s.main_head()
        common = os.path.join(s.repo, ".git")
        moved = os.path.join(s.top, "moved")
        os.mkdir(moved)
        for rel in ("refs", "refs/heads", "refs/heads/main"):
            with self.subTest(link=rel):
                place = os.path.join(common, rel)
                away = os.path.join(moved, rel.replace("/", "-"))
                os.rename(place, away)
                os.symlink(away, place)
                try:
                    p = self.run_train(one, two)
                finally:
                    os.unlink(place)
                    os.rename(away, place)
                self.assertEqual(p.stdout.splitlines()[-1:],
                                 ["train repo: red refs exit 1, none landed"], p.stderr)
                self.assertIn(rel, p.stderr)
                self.assertNotIn("settle: tree", p.stderr)
                self.assertNotIn(CHECK_RAN, p.stderr)
                self.assertEqual(s.main_head(), m0)


if __name__ == "__main__":
    unittest.main()
