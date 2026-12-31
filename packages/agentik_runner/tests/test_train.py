"""agentik_runner.train: two cars landed as one job, driven through `train.main` with the
default seam object, `land.PlainChecks`, in a child interpreter, in a made-up repo in a temp
folder (its own HOME and git identity)."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from agentik_runner import land, train

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_land import Scratch  # noqa: E402

DRIVE = ("import sys\n"
         "from agentik_runner import train\n"
         "sys.exit(train.main(sys.argv[1:]))\n")


class TrainRules(unittest.TestCase):
    def test_window_cannot_turn_part_of_a_line_into_a_verdict(self):
        with tempfile.TemporaryDirectory() as top:
            path = os.path.join(top, "log")
            tail = b"land repo: partial\ntrain repo: ok\n"
            with open(path, "wb") as log:
                log.write(b"prefix" + tail.ljust(65536, b"x"))
            self.assertEqual(train.log_lines(path, "g", "repo"), ["train repo: ok"])

    def test_post_forward_error_reports_the_head_without_missing_id(self):
        with mock.patch.object(sys, "stdout", io.StringIO()) as out:
            train.red_after("repo", land.Red("remove", 3), "b", "head", None)
        self.assertEqual(out.getvalue(), "train repo: red remove exit 3, at b, main at head\n")

    def test_after_check_stops_at_moved_main(self):
        car = train.Car("branch", "sha", "msg")
        with mock.patch.object(land, "require_main"), \
                mock.patch.object(land, "require_main_unmoved", side_effect=land.Red("sha")) as guard, \
                mock.patch.object(land, "worktrees") as trees, self.assertRaises(land.Red):
            train.after_check("repo", [car], "base", "head")
        guard.assert_called_once_with("repo", "base", "head", "branch")
        trees.assert_not_called()


class ScratchCleanup(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.repo = home.name
        self.path = train.scratch_path(self.repo, "job")
        self.owned = os.lstat(self.path)

    def test_existing_folder_cannot_be_claimed(self):
        with self.assertRaises(land.Red):
            train.scratch_path(self.repo, "job")
        self.assertTrue(os.path.isdir(self.path))

    def test_replacement_is_left_in_place(self):
        os.rename(self.path, self.path + "-moved")
        os.mkdir(self.path)
        with mock.patch.object(land, "read", return_value=(0, "")) as read, \
                mock.patch.object(train, "note"):
            train.scratch_remove(self.repo, self.path, [], self.owned)
        self.assertTrue(os.path.isdir(self.path))
        self.assertNotIn("remove", [c.args[2] for c in read.call_args_list])

    def test_cut_during_remove_still_prunes_and_returns_cut(self):
        cut = land.Red("cut", land.CUT)
        with mock.patch.object(land, "read", side_effect=[cut, (0, ""), (0, "")]) as read, \
                mock.patch.object(train, "note"):
            self.assertIs(train.scratch_remove(self.repo, self.path, [], self.owned), cut)
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual([c.args[2] for c in read.call_args_list], ["remove", "prune", "list"])

    def test_remove_error_is_reported_before_fallback(self):
        with mock.patch.object(land, "read", side_effect=[OSError("failed"), (0, ""), (0, "")]), \
                mock.patch.object(train, "note") as note:
            self.assertIsNone(train.scratch_remove(self.repo, self.path, [], self.owned))
        self.assertFalse(os.path.exists(self.path))
        note.assert_called_once_with("scratch: failed")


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
            "train repo: ok %s, 2 cars\n") % (one, two, main)))
        self.assertIn("land-step: check: make check in %s" % s.repo, p.stderr)
        self.assertEqual([s.git(s.repo, "rev-parse", "main^2"),
                          s.git(s.repo, "rev-parse", "main^1^2")], [two, one])
        self.assertFalse(os.path.exists(s.tree) or os.path.exists(self.two))

    def test_next_train_failure_has_no_previous_fast_forward(self):
        s = self.s
        one = s.work()
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        args = [s.repo, "one", one, s.message, "two", two, self.message2]
        checks = mock.Mock(spec=land.PlainChecks)
        checks.links.return_value = []
        checks.place.return_value = None
        checks.run.return_value = (0, None)
        with mock.patch.dict(os.environ, s.env, clear=True), \
                mock.patch.object(sys, "stdout", io.StringIO()) as out, \
                tempfile.TemporaryFile(mode="w+") as err, mock.patch.object(sys, "stderr", err):
            self.assertEqual(train.main(args, checks=checks, gid="first"), 0)
            checks.run.assert_called_once()
            self.assertIn("2 cars, check first", out.getvalue())
            with mock.patch.object(train, "land_cars") as cleanup:
                self.assertEqual(train.main([], checks=land.PlainChecks()), 2)
            cleanup.assert_not_called()
            self.assertEqual(out.getvalue().splitlines()[-1], "train ?: red usage exit 2, none landed")

    def test_cut_while_checking_a_link_cannot_land_the_train(self):
        s = self.s
        one = s.work()
        two = s.commit(self.two, "the second", {"g.txt": "two\n"})
        before = s.main_head()
        os.mkdir(os.path.join(s.repo, ".venv"))
        driver = """
import signal
import sys
from agentik_runner import land, train

class Links(land.PlainChecks):
    def links(self, tree=None):
        return [".venv"]

read = land.read
def interrupt(cwd, *words, **kwargs):
    if words[:1] == ("check-ignore",):
        signal.raise_signal(signal.SIGTERM)
    return read(cwd, *words, **kwargs)

land.read = interrupt
sys.exit(train.main(sys.argv[1:], checks=Links()))
"""
        result = subprocess.run([sys.executable, "-c", driver, s.repo, "one", one, s.message,
                                 "two", two, self.message2], cwd=s.top, env=s.env,
                                capture_output=True, text=True, timeout=90)
        self.assertEqual(s.main_head(), before, result.stdout)
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn("red cut exit 124, none landed", result.stdout)
        self.assertNotIn("check: make check", result.stderr)
        self.assertEqual(s.git(s.repo, "rev-parse", "one"), one)
        self.assertEqual(s.git(s.repo, "rev-parse", "two"), two)
        self.assertTrue(os.path.isdir(s.tree) and os.path.isdir(self.two))
        self.assertEqual(os.listdir(os.path.join(s.repo, ".claude", "worktrees")), [])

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


DRIVE_ADD = ("import json, sys\n"
             "from agentik_runner import train\n"
             "class Names:\n"
             "    def links(self, tree=None):\n"
             "        return json.loads(sys.argv[4])\n"
             "linked = []\n"
             "train.scratch_add(sys.argv[1], sys.argv[2], sys.argv[3], linked, Names())\n"
             "print(json.dumps(linked))\n")


class ScratchLinks(unittest.TestCase):
    """ss1-gate-links-reuse-noqueue-2 R4 (M35, M37, M39): `scratch_add` links no name whose
    parent in the scratch is a link, none with an empty, `.` or `..` part, and never over a
    path the scratch holds."""

    def setUp(self):
        self.s = Scratch()
        self.addCleanup(self.s.close)
        s = self.s
        s.env["GIT_CONFIG_GLOBAL"] = os.devnull
        os.makedirs(os.path.join(s.repo, "sub"))
        s.write(s.repo, {".gitignore": ".claude/worktrees/\n.venv\npinned.txt\n",
                         "sub/keep.txt": "keep\n", "pinned.txt": "tracked\n"})
        os.symlink("sub", os.path.join(s.repo, "lnk"))
        s.git(s.repo, "add", ".gitignore", "sub/keep.txt", "lnk")
        s.git(s.repo, "add", "-f", "pinned.txt")
        s.git(s.repo, "commit", "-q", "-m", "links")
        for d in (".venv", "sub/.venv"):
            os.makedirs(os.path.join(s.repo, d))
        self.m0 = s.git(s.repo, "rev-parse", "main")
        self.path = os.path.join(s.repo, ".claude", "worktrees", "train-links")

    def add(self, names):
        """(the names linked, the notes): `scratch_add` driven in a child interpreter, with the
        user-set names given as `gate.check_links`."""
        p = subprocess.run([sys.executable, "-c", DRIVE_ADD, self.s.repo, self.path, self.m0,
                            json.dumps(names)], cwd=self.s.top, env=self.s.env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout), p.stderr

    def why(self, name, reason):
        return "links: %s not linked (%s" % (name, reason)

    def test_m35_a_parent_that_is_a_link_in_the_scratch(self):
        self.assertTrue(os.path.islink(os.path.join(self.s.repo, "lnk")))
        linked, err = self.add(["lnk/.venv"])
        self.assertEqual(linked, [], err)
        self.assertIn(self.why("lnk/.venv", "parent folder absent"), err)
        self.assertFalse(os.path.lexists(os.path.join(self.path, "sub", ".venv")))

    def test_m37_a_name_with_an_empty_dot_or_dot_dot_part(self):
        odd = ["./.venv", "sub/../.venv", "sub//.venv", ".venv/."]
        linked, err = self.add(odd + [".venv"])
        self.assertEqual(linked, [".venv"], err)                # the plain name is linked
        for name in odd:
            self.assertIn(self.why(name, "parent folder absent"), err)
        self.assertFalse(os.path.lexists(os.path.join(self.path, "sub", ".venv")))

    def test_m39_a_name_the_scratch_holds_is_never_linked_over(self):
        linked, err = self.add(["pinned.txt"])
        self.assertEqual(linked, [], err)
        self.assertIn(self.why("pinned.txt", "already present"), err)
        dst = os.path.join(self.path, "pinned.txt")
        self.assertFalse(os.path.islink(dst))
        with open(dst) as fh:
            self.assertEqual(fh.read(), "tracked\n")


if __name__ == "__main__":
    unittest.main()
