"""Row s2aa-gate-checkout, packet 3: where the seam places a commit in a checkout, the scans and the
check of a landing and of a batch-merge all run there, with main pinned, and it is gone at the end.

Each run is a child interpreter in a made-up repository with its own home, cache and state root.
`KEY=on` makes the seam's `place` answer with a checkout; without it, it answers "in place"."""

import os
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_land import Scratch  # noqa: E402

from agentik_runner import checkout, land  # noqa: E402

DRIVE = """
import os, sys
from agentik_runner import checkout, land, train

class Placing(land.PlainChecks):
    def place(self, repo, sha, main, root=None, gid=None, log=None):
        if os.environ.get("KEY") != "on":
            return None
        return checkout.make(repo, sha, main, os.environ["STATE"], gid, note=land.note)

core = {"land": land, "train": train}[sys.argv[1]]
sys.exit(core.main(sys.argv[2:], checks=Placing()))
"""
# Each step writes a line of where it ran and what it saw; `$SEEN.hook-<n>` runs at line n, and
# `$SEEN.red` holds the line at which a step is red. Each make writes what git attributes it has.
MAKEFILE = """SAID := $(shell echo "$$GIT_ATTR_SOURCE|$$GIT_CONFIG_GLOBAL" >> "$$SEEN.make")
.PHONY: check hygiene hygiene-range
check:
\t@sh ./say.sh check
hygiene:
\t@sh ./say.sh hygiene
hygiene-range:
\t@sh ./say.sh range $(RANGE)
"""
SAY = """echo "$1|$(pwd -P)|$(git rev-parse refs/heads/main)|$(git rev-parse HEAD)|$PWD|$2" >> "$SEEN"
n=$(($(wc -l < "$SEEN")))
[ ! -e "$SEEN.hook-$n" ] || . "$SEEN.hook-$n"
[ "$(cat "$SEEN.red" 2>/dev/null)" != "$n" ] || exit 3
"""
# A range scan that reads its input as git's attributes say, with nothing that turns them off.
UNGUARDED = """.PHONY: check hygiene-range
check:
\t@true
hygiene-range:
\t@git diff --check $(RANGE)
"""
BARE_SCAN = """#!/bin/sh
echo "$1|$(pwd -P)|$GIT_ATTR_SOURCE" >> "$SEEN"
[ "$1" != --help ] || echo "--commits"
"""
HIDES = "*.txt -whitespace\n"     # settle refuses `-diff`, and not this one
MOVE = "git -c user.name=t -c user.email=runner-test -C '%s' commit -q --allow-empty -m moved\n"


class Case(unittest.TestCase):
    makefile = MAKEFILE

    def setUp(self):
        s = self.s = Scratch(makefile=self.makefile, branch="one")
        self.addCleanup(s.close)
        self.seen = os.path.join(s.top, "seen")
        self.cache = os.path.join(s.top, "cache")
        s.env.update(SEEN=self.seen, KEY="on", XDG_CACHE_HOME=self.cache,
                     STATE=os.path.join(s.top, "state"),
                     XDG_CONFIG_HOME=os.path.join(s.env["HOME"], ".config"))
        os.mkdir(s.env["STATE"])
        s.commit(s.repo, "the steps", {"say.sh": SAY})
        s.git(s.tree, "merge", "-q", "--ff-only", "main")
        self.m0 = s.main_head()

    def second(self):
        s = self.s
        self.two = os.path.join(s.top, "tree-two")
        s.git(s.repo, "worktree", "add", "-q", "-b", "two", self.two)
        self.message2 = os.path.join(s.top, "merge-two")
        self.put(self.message2, "Merge two: the second change\n")

    @staticmethod
    def put(path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def hook(self, n, text):
        self.put("%s.hook-%d" % (self.seen, n), text)

    def red_at(self, n):
        self.put(self.seen + ".red", "%d\n" % n)

    def again(self):
        """Nothing seen yet, and no step red."""
        for end in ("", ".red", ".make"):
            if os.path.exists(self.seen + end):
                os.unlink(self.seen + end)

    def argv(self, *words):
        return [sys.executable, "-c", DRIVE] + list(words)

    def land(self, sha, **env):
        s = self.s
        return subprocess.run(self.argv("land", s.repo, "one", sha, s.message), cwd=s.top,
                              env=dict(s.env, **env), capture_output=True, text=True, timeout=90)

    def train(self, one, two, **env):
        s = self.s
        return subprocess.run(self.argv("train", s.repo, "one", one, s.message, "two", two,
                                        self.message2), cwd=s.top, env=dict(s.env, **env),
                              capture_output=True, text=True, timeout=90)

    def steps(self):
        if not os.path.exists(self.seen):
            return []
        with open(self.seen) as fh:
            return [ln.rstrip("\n").split("|") for ln in fh]

    def folders(self):
        """Every checkout that stands."""
        top = checkout.root_for(self.s.env["STATE"], self.s.env)
        return os.listdir(top) if os.path.isdir(top) else []

    def in_one_checkout(self, kinds, sha, main):
        """Each step of `kinds`, in order, in the one checkout of `sha` with main pinned."""
        steps = self.steps()
        self.assertEqual([x[0] for x in steps], kinds)
        where = {x[1] for x in steps}
        self.assertEqual(len(where), 1, where)
        tree = where.pop()
        self.assertTrue(tree.startswith(os.path.join(self.cache, "agentik", "gate-checkouts")
                                        + os.sep) and tree.endswith("/tree"), tree)
        self.assertEqual({(x[2], x[3], x[4]) for x in steps}, {(main, sha, tree)})
        return steps


LANDING = ["range", "check", "hygiene", "range", "range"]
RED = ["merge-file", "check", "hygiene", "hygiene", "merge-file"]      # the step each is red at


class Landing(Case):
    def test_every_step_is_in_one_checkout_with_main_pinned(self):
        sha = self.s.work()
        p = self.land(sha)
        self.assertEqual((p.returncode, p.stdout), (0, "land repo: ok %s, main readied\n" % sha),
                         p.stderr)
        steps = self.in_one_checkout(LANDING, sha, self.m0)
        self.assertEqual(steps[3][5], "%s..%s" % (self.m0, sha))    # by its id, no ref
        for x in (steps[0], steps[4]):
            self.assertTrue(x[5].startswith(sha + ".."), x)
        self.assertEqual(self.s.git(self.s.repo, "rev-parse", "main^2"), sha)
        self.assertEqual(self.folders(), [])
        self.assertFalse(os.path.exists(self.s.tree))
        self.assertEqual(len(self.s.git(self.s.repo, "worktree", "list").splitlines()), 1)

    def test_a_main_that_moved_meanwhile_is_still_the_pinned_one(self):
        sha = self.s.work()
        self.hook(2, MOVE % self.s.repo)
        p = self.land(sha)
        self.assertEqual(p.returncode, 0, p.stderr)
        steps = self.in_one_checkout(LANDING, sha, self.m0)
        moved = self.s.git(self.s.repo, "rev-parse", "main^1")
        self.assertNotEqual(moved, self.m0)
        # The message's second scan reads a merge commit made on the main that is there now.
        last = steps[4][5].partition("..")[2]
        self.assertEqual(self.s.git(self.s.repo, "rev-parse", last + "^1"), moved)
        self.assertEqual(self.folders(), [])

    def test_a_red_of_each_step_leaves_main_and_no_checkout(self):
        sha = self.s.work()
        for n, step in enumerate(RED, 1):
            with self.subTest(step=step, line=n):
                self.again()
                self.red_at(n)
                p = self.land(sha)
                self.assertEqual((p.returncode, p.stdout),
                                 (2, "land repo: red %s exit 2\n" % step), p.stderr)
                self.in_one_checkout(LANDING[:n], sha, self.m0)
                self.assertEqual((self.s.main_head(), self.folders()), (self.m0, []))
                self.assertTrue(os.path.isdir(self.s.tree))

    def test_a_cut_leaves_no_checkout(self):
        sha = self.s.work()
        self.hook(2, "touch '%s.started'\nsleep 60\n" % self.seen)
        s = self.s
        child = subprocess.Popen(self.argv("land", s.repo, "one", sha, s.message), cwd=s.top,
                                 env=s.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, start_new_session=True)
        try:
            end = time.monotonic() + 60
            while not os.path.exists(self.seen + ".started") and time.monotonic() < end:
                time.sleep(0.02)
            stood = self.folders()
            os.killpg(child.pid, signal.SIGTERM)
            out, err = child.communicate(timeout=60)
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.communicate()
        self.assertEqual((child.returncode, out), (124, "land repo: red cut exit 124\n"), err)
        self.assertEqual((stood, self.folders()), (["pid-%d" % child.pid], []))
        self.assertEqual(s.main_head(), self.m0)

    def test_in_place_nothing_is_made(self):
        sha = self.s.work()
        p = self.land(sha, KEY="off")
        self.assertEqual(p.returncode, 0, p.stderr)
        steps = self.steps()
        self.assertEqual([x[0] for x in steps], LANDING)
        self.assertEqual({x[1] for x in steps}, {self.s.tree})
        self.assertEqual(steps[3][5], "refs/heads/main..%s" % sha)
        self.assertFalse(os.path.exists(self.cache))

    def test_a_checkout_that_cannot_be_made(self):
        sha = self.s.work()
        inside = os.path.join(self.s.repo, ".git", "..", "cache")
        p = self.land(sha, XDG_CACHE_HOME=os.path.normpath(inside))
        self.assertEqual((p.returncode, p.stdout), (2, "land repo: red checkout exit 2\n"),
                         p.stderr)
        self.assertIn("set XDG_CACHE_HOME outside it", p.stderr)
        self.assertEqual((self.steps(), self.s.main_head()), ([], self.m0))


# What a step can do to the checkout it runs in: the shell line, and what the log then says.
EDIT = ("echo '# more' >> Makefile", "Makefile")
MAIN = ("git update-ref refs/heads/main HEAD", "refs/heads/main is ")
CHANGES = {
    "a tracked file edited": EDIT,
    "main moved": MAIN,
    "main gone": ("git update-ref -d refs/heads/main", "refs/heads/main is "),
    "HEAD moved": ("git -c user.name=t -c user.email=runner-test commit -q --allow-empty -m z",
                   "HEAD is "),
    "an entry of the index alone": ("echo x > left; git add left; rm left", "AD left"),
    "an untracked file": ("echo x > left", "left"),
    "an edit the index hides": ("git update-index --assume-unchanged g.txt; echo x > g.txt",
                                "g.txt"),
    "nothing left to read": ("rm .git", "HEAD is "),
}
SHALLOW = "git rev-parse HEAD > \"$(git rev-parse --git-common-dir)/shallow\""      # review 6's
UNSHALLOW = "rm \"$(git rev-parse --git-common-dir)/shallow\""


class Changed(Case):
    """P3-10: what is judged stays what was made, after each step that runs the commit's code."""

    def red(self, p, n, why, sha):
        self.assertEqual((p.returncode, p.stdout), (1, "land repo: red checkout exit 1\n"),
                         p.stderr)
        self.assertIn(why, p.stderr)
        self.assertEqual([x[0] for x in self.steps()], LANDING[:n])       # no later step ran
        self.assertEqual((self.s.main_head(), self.folders()), (self.m0, []))
        self.assertEqual(self.s.git(self.s.tree, "rev-parse", "HEAD"), sha)

    def test_by_each_step(self):
        sha = self.s.work()
        for n, step in enumerate(LANDING, 1):
            for line, why in (EDIT, MAIN):
                with self.subTest(step=step, line=n, by=line):
                    self.again()
                    self.hook(n, line + "\n")
                    self.red(self.land(sha), n, why, sha)
            os.unlink("%s.hook-%d" % (self.seen, n))

    def test_each_kind_of_it(self):
        sha = self.s.work()
        for kind, (line, why) in CHANGES.items():
            with self.subTest(kind):
                self.again()
                self.hook(2, line + "\n")
                self.red(self.land(sha), 2, why, sha)

    def test_by_a_script_that_only_says_its_help(self):
        """It names no --commits, so nothing is scanned; its code has run all the same."""
        s = self.s
        os.mkdir(os.path.join(s.tree, "scripts"))
        path = os.path.join(s.tree, "scripts", "hygiene")
        self.put(path, "#!/bin/sh\n[ \"$1\" != --help ] || echo x > left\n")
        os.chmod(path, 0o755)
        sha = s.work({"Makefile": "check:\n\t@echo check >> \"$$SEEN\"\n"})
        self.red(self.land(sha), 0, "left", sha)

    def test_a_red_of_the_step_itself_is_said_first(self):
        sha = self.s.work()
        self.hook(2, EDIT[0] + "\n")
        self.red_at(2)
        p = self.land(sha)
        self.assertEqual((p.returncode, p.stdout), (2, "land repo: red check exit 2\n"), p.stderr)

    def test_what_a_tracked_gitignore_names_changes_nothing(self):
        sha = self.s.work({".gitignore": "made/\n"})
        for n in range(1, 6):
            self.hook(n, "mkdir -p made; echo %d > made/out\n" % n)
        p = self.land(sha)
        self.assertEqual((p.returncode, p.stdout), (0, "land repo: ok %s, main readied\n" % sha),
                         p.stderr)
        self.in_one_checkout(LANDING, sha, self.m0)

    def test_what_the_users_own_rules_hide_is_a_change(self):
        """`.git/info/exclude` and a global excludes file are in no commit."""
        sha = self.s.work()
        self.put(os.path.join(self.s.env["XDG_CONFIG_HOME"], "git", "ignore"), "left\n")
        self.hook(2, "echo left >> \"$(git rev-parse --git-common-dir)/info/exclude\"\n"
                     "echo x > left\n")
        os.makedirs(os.path.join(self.s.repo, ".git", "info"), exist_ok=True)
        self.red(self.land(sha), 2, "left", sha)

    def test_a_repository_made_shallow(self):
        """P3-13: a shallow file narrows what the range's scan reads, and git's own `status`
        says nothing of it."""
        sha = self.s.work()
        for n, step in enumerate(LANDING, 1):
            with self.subTest(step=step, line=n):
                self.again()
                self.hook(n, SHALLOW + "\n")
                self.red(self.land(sha), n, "shallow", sha)
            os.unlink("%s.hook-%d" % (self.seen, n))

    def test_a_repository_made_shallow_and_whole_again_is_no_change(self):
        sha = self.s.work()
        self.hook(2, SHALLOW + "\n" + UNSHALLOW + "\n")
        p = self.land(sha)
        self.assertEqual((p.returncode, p.stdout), (0, "land repo: ok %s, main readied\n" % sha),
                         p.stderr)

    def test_a_read_that_fails_is_a_change(self):
        """P3-14, mutant K2c: HEAD and main read, and the index cannot be."""
        sha = self.s.work()
        self.hook(2, "echo broken > \"$(git rev-parse --git-dir)/index\"\n")
        self.red(self.land(sha), 2, "cannot be read: git diff exit 128", sha)


class ScanEnvironment(Case):
    """P3-6: every process a scan starts has the scans' environment."""

    def test_make_and_its_question_first(self):
        sha = self.s.work()
        p = self.land(sha)
        self.assertEqual(p.returncode, 0, p.stderr)
        empty = self.s.git(self.s.repo, "hash-object", "-t", "tree", "/dev/null")
        with open(self.seen + ".make") as fh:
            made = fh.read().splitlines()
        # Four scans, each make asked with -q and then run, and the check once, which reads
        # tracked attributes.
        self.assertEqual(sorted(made), ["%s|/dev/null" % empty] * 8 + ["|/dev/null"])

    def test_a_batch_merges_scans(self):
        self.second()
        one = self.s.work()
        p = self.train(one, self.s.commit(self.two, "the second", {"g.txt": "two\n"}))
        self.assertEqual(p.returncode, 0, p.stderr)
        empty = self.s.git(self.s.repo, "hash-object", "-t", "tree", "/dev/null")
        with open(self.seen + ".make") as fh:
            made = fh.read().splitlines()
        # The tree's scan and the range's, each asked with -q and then run, and the check.
        self.assertEqual(sorted(made), ["%s|/dev/null" % empty] * 4 + ["|/dev/null"])

    def test_the_script_and_its_help(self):
        s = self.s
        os.mkdir(os.path.join(s.tree, "scripts"))
        self.put(os.path.join(s.tree, "scripts", "hygiene"), BARE_SCAN)
        os.chmod(os.path.join(s.tree, "scripts", "hygiene"), 0o755)
        sha = s.work({"Makefile": "check:\n\t@true\n"})
        p = self.land(sha)
        self.assertEqual(p.returncode, 0, p.stderr)
        empty = s.git(s.repo, "hash-object", "-t", "tree", "/dev/null")
        steps = self.steps()
        self.assertEqual([x[0] for x in steps], [
            "--help", "--require-private", "", "--help", "--require-private", "--help",
            "--require-private"])
        self.assertEqual({x[2] for x in steps}, {empty})
        self.assertEqual(len({x[1] for x in steps}), 1)


class TwoBranches(Case):
    STEPS = ["hygiene", "range", "check"]

    def setUp(self):
        super().setUp()
        self.second()
        self.one = self.s.work({"f.txt": "two\n"})
        self.other = self.s.commit(self.two, "the second", {"g.txt": "two\n"})

    def state(self):
        s = self.s
        return (s.git(s.repo, "for-each-ref", "--format=%(refname) %(objectname)"),
                s.git(s.repo, "worktree", "list", "--porcelain"))

    def test_every_step_is_in_one_checkout_of_the_last_merge(self):
        self.hook(3, "git rev-parse --git-common-dir > '%s.common'\n" % self.seen)
        p = self.train(self.one, self.other)
        s = self.s
        head = s.main_head()
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1:]),
                         (0, ["train repo: ok %s, 2 cars, check None" % head]), p.stderr)
        steps = self.in_one_checkout(self.STEPS, head, self.m0)
        self.assertEqual(steps[1][5], "%s..%s" % (self.m0, head))
        # The merges are made in the linked worktree, by the user.
        self.assertIn("in %s/.claude/worktrees/train-pid-" % s.repo, p.stderr)
        self.assertEqual(s.git(s.repo, "log", "-2", "--first-parent", "--format=%cn", "main"),
                         "runner-test\nrunner-test")
        self.assertEqual([s.git(s.repo, "rev-parse", "main^2"),
                          s.git(s.repo, "rev-parse", "main^1^2")], [self.other, self.one])
        self.assertEqual(self.folders(), [])

    def test_a_red_of_each_step_leaves_everything_where_it_was(self):
        before = self.state()
        for n, step in enumerate(["hygiene", "hygiene", "check"], 1):
            with self.subTest(step=step, line=n):
                self.again()
                self.red_at(n)
                p = self.train(self.one, self.other)
                self.assertEqual((p.returncode, p.stdout),
                                 (2, "train repo: red %s exit 2, none landed\n" % step), p.stderr)
                steps = self.steps()
                self.in_one_checkout(self.STEPS[:n], steps[0][3], self.m0)
                self.assertEqual((self.state(), self.folders()), (before, []))

    def test_a_change_by_each_step(self):
        """P3-11: after its scans and after its check, the checkout's commit is S."""
        before = self.state()
        for n, step in enumerate(self.STEPS, 1):
            for line, why in (EDIT, MAIN):
                with self.subTest(step=step, by=line):
                    self.again()
                    self.hook(n, line + "\n")
                    p = self.train(self.one, self.other)
                    self.assertEqual((p.returncode, p.stdout),
                                     (1, "train repo: red checkout exit 1, none landed\n"),
                                     p.stderr)
                    self.assertIn(why, p.stderr)
                    self.assertEqual([x[0] for x in self.steps()], self.STEPS[:n])
                    self.assertEqual((self.state(), self.folders()), (before, []))
            os.unlink("%s.hook-%d" % (self.seen, n))

    def test_a_repository_made_shallow(self):
        """P3-13, for a batch-merge."""
        before = self.state()
        for n, step in enumerate(self.STEPS, 1):
            with self.subTest(step=step):
                self.again()
                self.hook(n, SHALLOW + "\n")
                p = self.train(self.one, self.other)
                self.assertEqual((p.returncode, p.stdout),
                                 (1, "train repo: red checkout exit 1, none landed\n"), p.stderr)
                self.assertIn("shallow", p.stderr)
                self.assertEqual([x[0] for x in self.steps()], self.STEPS[:n])
                self.assertEqual((self.state(), self.folders()), (before, []))
            os.unlink("%s.hook-%d" % (self.seen, n))

    def test_in_place_a_change_is_not_looked_for(self):
        """With no checkout its lines and its exit stay as they were (n267)."""
        self.hook(1, EDIT[0] + "\n")
        p = self.train(self.one, self.other, KEY="off")
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1:]),
                         (0, ["train repo: ok %s, 2 cars, check None" % self.s.main_head()]),
                         p.stderr)

    def test_a_main_that_moved_meanwhile(self):
        """Every step has the pinned one; the batch-merge is red sha, as in place."""
        self.hook(1, MOVE % self.s.repo)
        p = self.train(self.one, self.other)
        self.assertEqual((p.returncode, p.stdout),
                         (1, "train repo: red sha exit 1, none landed\n"), p.stderr)
        steps = self.steps()
        self.in_one_checkout(self.STEPS, steps[0][3], self.m0)
        self.assertEqual(self.folders(), [])

    def test_in_place_nothing_is_made(self):
        p = self.train(self.one, self.other, KEY="off")
        self.assertEqual(p.returncode, 0, p.stderr)
        steps = self.steps()
        self.assertEqual([x[0] for x in steps], self.STEPS)
        where = {x[1] for x in steps}
        self.assertEqual(len(where), 1)
        self.assertTrue(where.pop().startswith(os.path.join(self.s.repo, ".claude")))
        self.assertFalse(os.path.exists(self.cache))

    def test_a_checkout_that_cannot_be_made(self):
        before = self.state()
        p = self.train(self.one, self.other, XDG_CACHE_HOME=os.path.join(self.s.repo, "cache"))
        self.assertEqual((p.returncode, p.stdout),
                         (2, "train repo: red checkout exit 2, none landed\n"), p.stderr)
        self.assertIn("set XDG_CACHE_HOME outside it", p.stderr)
        self.assertEqual((self.steps(), self.state()), ([], before))


class Splits(Case):
    """P3-6: what no commit holds changes an unguarded range scan's answer in place, and not in a
    checkout."""
    makefile = UNGUARDED

    def info(self):
        self.put(os.path.join(self.s.repo, ".git", "info", "attributes"), HIDES)

    def hidden(self):
        home = self.s.env["HOME"]
        self.put(os.path.join(home, "ignore"), ".gitattributes\n")
        self.put(os.path.join(home, ".gitconfig"), "[core]\n\texcludesFile = %s/ignore\n" % home)
        self.put(os.path.join(self.s.tree, ".gitattributes"), HIDES)

    def everywhere(self):
        home = self.s.env["HOME"]
        self.put(os.path.join(home, "attributes"), HIDES)
        self.put(os.path.join(home, ".gitconfig"),
                 "[core]\n\tattributesFile = %s/attributes\n" % home)

    def test_with_none_of_them_the_scan_is_red(self):
        sha = self.s.work({"f.txt": "a space at the end \n"})
        for key in ("on", "off"):
            p = self.land(sha, KEY=key)
            self.assertEqual(p.stdout, "land repo: red hygiene exit 2\n", (key, p.stderr))

    def test_a_landing(self):
        for split in (self.info, self.hidden, self.everywhere):
            with self.subTest(split=split.__name__):
                self.s.close()
                self.setUp()
                sha = self.s.work({"f.txt": "a space at the end \n"})
                split()
                self.assertEqual(self.s.git(self.s.tree, "status", "--porcelain"), "")
                p = self.land(sha)
                self.assertEqual(p.stdout, "land repo: red hygiene exit 2\n", p.stderr)
                self.assertEqual((self.s.main_head(), self.folders()), (self.m0, []))
                p = self.land(sha, KEY="off")
                self.assertEqual(p.stdout, "land repo: ok %s, main readied\n" % sha, p.stderr)

    def test_a_batch_merge(self):
        for split in (self.info, self.everywhere):
            with self.subTest(split=split.__name__):
                self.s.close()
                self.setUp()
                self.second()
                one = self.s.work({"f.txt": "a space at the end \n"})
                two = self.s.commit(self.two, "the second", {"g.txt": "two\n"})
                split()
                p = self.train(one, two)
                self.assertEqual(p.stdout, "train repo: red hygiene exit 2, none landed\n",
                                 p.stderr)
                self.assertEqual((self.s.main_head(), self.folders()), (self.m0, []))
                p = self.train(one, two, KEY="off")
                self.assertEqual(p.returncode, 0, p.stderr)


class Removal(unittest.TestCase):
    """The removal runs out under a cut, and the cut is raised after it."""

    def setUp(self):
        held = signal.signal(signal.SIGTERM, land.on_cut)
        self.addCleanup(signal.signal, signal.SIGTERM, held)
        self.said = []

    def made(self, cut):
        def remove():
            self.said.append("begun")
            if cut:
                os.kill(os.getpid(), signal.SIGTERM)
            self.said.append("done")
        return mock.Mock(remove=remove)

    def test_a_cut_waits_for_the_removal(self):
        with self.assertRaises(land.Red) as red:
            land.unplace(self.made(True))
        self.assertEqual((red.exception.step, self.said), ("cut", ["begun", "done"]))

    def test_no_cut_and_no_checkout(self):
        land.unplace(self.made(False))
        land.unplace(None)
        self.assertEqual(self.said, ["begun", "done"])
        self.assertNotIn(signal.SIGTERM, signal.pthread_sigmask(signal.SIG_BLOCK, ()))


if __name__ == "__main__":
    unittest.main()
