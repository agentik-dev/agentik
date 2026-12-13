"""agentik_runner.train: two cars landed as one job, driven through `train.main` with the
default seam object, `land.PlainChecks`, in a child interpreter, in a made-up repo in a temp
folder (its own HOME and git identity)."""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_land import Scratch  # noqa: E402

DRIVE = ("import sys\n"
         "from agentik_runner import train\n"
         "sys.exit(train.main(sys.argv[1:]))\n")


class TwoCars(unittest.TestCase):
    def setUp(self):
        self.s = Scratch(branch="one")
        self.addCleanup(self.s.close)
        s = self.s
        self.two = os.path.join(s.top, "tree-two")
        s.git(s.repo, "worktree", "add", "-q", "-b", "two", self.two)
        self.message2 = os.path.join(s.top, "merge-two")
        with open(self.message2, "w") as fh:
            fh.write("Merge two: the second change\n")

    def run_train(self, one, two):
        s = self.s
        return subprocess.run([sys.executable, "-c", DRIVE, s.repo, "one", one, s.message,
                               "two", two, self.message2], cwd=s.top, env=s.env,
                              capture_output=True, text=True, timeout=90)

    def test_a_two_car_train_is_green(self):
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        p = self.run_train(one, two)
        main = s.main_head()
        self.assertEqual((p.returncode, p.stdout), (0, (
            "land repo: ok %s, main readied\n"     # M5f-R4 (F7): no id, no `, check None`
            "land repo: ok %s, main readied\n"
            "train repo: ok %s, 2 cars, check None\n") % (one, two, main)))
        self.assertIn("land-step: check: make check in %s" % s.repo, p.stderr)
        self.assertEqual([s.git(s.repo, "rev-parse", "main^2"),
                          s.git(s.repo, "rev-parse", "main^1^2")], [two, one])
        self.assertFalse(os.path.exists(s.tree) or os.path.exists(self.two))

    def test_red_at_the_second_car(self):
        s = self.s
        one = s.work({"f.txt": "two\n"})
        two = s.commit(self.two, "the second", {"f.txt": "three\n"})
        before = s.main_head()
        p = self.run_train(one, two)
        self.assertEqual(p.stdout.splitlines()[-1:],
                         ["train repo: red merge exit 1, at two, none landed"])
        self.assertEqual(p.returncode, 1)
        self.assertEqual(s.main_head(), before)
        self.assertTrue(os.path.isdir(s.tree) and os.path.isdir(self.two))
        self.assertEqual(os.listdir(os.path.join(s.repo, ".claude", "worktrees")), [])


if __name__ == "__main__":
    unittest.main()
