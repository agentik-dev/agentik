"""agentik_runner.land: one landing, driven through `land.main` with its default seam object,
`PlainChecks`, in a made-up repo in a temp folder (its own HOME and git identity).

Each landing runs in a child interpreter, as a gate job runs it: `main` sets SIGTERM's
handler and rebinds the module's globals, and the cut test signals the child's group.
"""

import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from agentik_runner import land

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVE = ("import sys\n"
         "from agentik_runner import land\n"
         "dry = sys.argv[1] == '--dry'\n"
         "sys.exit(land.main(sys.argv[2:], dry=dry))\n")
EIGHT = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS",
         "MAKEFILES", "MAKELEVEL")
PLAIN_MAKEFILE = "check:\n\t@sh ./check.sh\n"
HYGIENE_MAKEFILE = PLAIN_MAKEFILE + "hygiene:\n\t@sh ./hygiene.sh\n"


class Scratch:
    """A repo `repo` with main checked out, a branch's worktree `tree`, a merge file."""

    def __init__(self, makefile=PLAIN_MAKEFILE, branch="feat"):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="m5-land-"))
        home = os.path.join(self.top, "home")
        os.mkdir(home)
        self.env = {k: v for k, v in os.environ.items()
                    if k not in EIGHT and k != land.FRESH and not k.startswith("GIT_")}
        self.env.update(HOME=home, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="runner-test",
                        GIT_AUTHOR_EMAIL="runner-test", GIT_COMMITTER_NAME="runner-test",
                        GIT_COMMITTER_EMAIL="runner-test", PYTHONPATH=ROOT)
        self.repo = os.path.join(self.top, "repo")
        self.git(self.top, "init", "-q", "-b", "main", "repo")
        self.write(self.repo, {"Makefile": makefile, "check.sh": "exit 0\n",
                               "hygiene.sh": "exit 0\n", "f.txt": "one\n", "g.txt": "one\n"})
        self.commit(self.repo, "base")
        self.branch = branch
        self.tree = os.path.join(self.top, "tree-" + branch)
        self.git(self.repo, "worktree", "add", "-q", "-b", branch, self.tree)
        self.message = os.path.join(self.top, "merge-" + branch)
        with open(self.message, "w") as fh:
            fh.write("Merge %s: the change\n" % branch)

    def close(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def git(self, cwd, *args):
        return subprocess.run(("git",) + args, cwd=cwd, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, where, files):
        for name, text in files.items():
            with open(os.path.join(where, name), "w") as fh:
                fh.write(text)

    def commit(self, where, subject, files=None):
        if files:
            self.write(where, files)
        self.git(where, "add", "-A")
        self.git(where, "commit", "-q", "-m", subject)
        return self.git(where, "rev-parse", "HEAD")

    def work(self, files=None):
        return self.commit(self.tree, "the change", files or {"f.txt": "two\n"})

    def main_head(self):
        return self.git(self.repo, "rev-parse", "refs/heads/main")

    def land(self, sha, dry=False, env=None, **kw):
        return subprocess.run([sys.executable, "-c", DRIVE, "--dry" if dry else "--",
                               self.repo, self.branch, sha, self.message],
                              cwd=self.top, env={**self.env, **(env or {})},
                              capture_output=True, text=True, timeout=60, **kw)


class Landing(unittest.TestCase):
    def setUp(self):
        self.s = Scratch()
        self.addCleanup(self.s.close)

    def test_a_green_landing(self):
        sha = self.s.work()
        p = self.s.land(sha)
        self.assertEqual((p.returncode, p.stdout), (0, "land repo: ok %s, main readied\n" % sha))
        self.assertIn("land-step: check: make check in %s\n" % self.s.tree, p.stderr)
        self.assertEqual(self.s.git(self.s.repo, "rev-parse", "main^2"), sha)
        self.assertFalse(os.path.exists(self.s.tree))
        self.assertEqual(self.s.git(self.s.repo, "branch", "--list", "feat"), "")

    def test_a_red_check(self):
        sha = self.s.work({"check.sh": "exit 3\n"})
        before = self.s.main_head()
        p = self.s.land(sha)
        self.assertEqual((p.returncode, p.stdout), (2, "land repo: red check exit 2\n"))
        self.assertEqual(self.s.main_head(), before)
        self.assertTrue(os.path.isdir(self.s.tree))

    def test_a_branch_behind_main_is_red_sha(self):
        sha = self.s.work()
        self.s.commit(self.s.repo, "main moves", {"g.txt": "main\n"})
        before = self.s.main_head()
        p = self.s.land(sha)
        self.assertEqual((p.returncode, p.stdout), (1, "land repo: red sha exit 1\n"))
        self.assertEqual(self.s.main_head(), before)

    def test_a_dirty_main_the_merge_touches(self):
        sha = self.s.work()
        self.s.write(self.s.repo, {"f.txt": "dirt\n"})
        p = self.s.land(sha)
        self.assertEqual((p.returncode, p.stdout), (1, "land repo: red main exit 1\n"))
        self.assertIn("f.txt", p.stderr)
        with open(os.path.join(self.s.repo, "f.txt")) as fh:
            self.assertEqual(fh.read(), "dirt\n")

    def test_a_dry_run_says_what_it_would_do(self):
        sha = self.s.work()
        before = self.s.main_head()
        p = self.s.land(sha, dry=True)
        self.assertEqual((p.returncode, p.stdout), (0, (
            "ready: no stamp target; a branch behind main is red sha\n"
            "check: would run its own (no kept record)\n"
            "land repo: dry run, nothing queued\n")))
        p = self.s.land(sha, dry=True, env={land.FRESH: "1"})
        self.assertEqual(p.stdout.splitlines()[1], "check: would run its own (--fresh)")
        self.assertEqual(self.s.main_head(), before)
        self.assertTrue(os.path.isdir(self.s.tree))

    def test_a_cut_during_the_check(self):
        mark = os.path.join(self.s.top, "started")
        sha = self.s.work({"check.sh": "touch '%s'\nsleep 20\n" % mark})
        before = self.s.main_head()
        child = subprocess.Popen([sys.executable, "-c", DRIVE, "--", self.s.repo, "feat", sha,
                                  self.s.message], cwd=self.s.top, env=self.s.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 start_new_session=True)
        try:
            deadline = time.monotonic() + 30
            while not os.path.exists(mark) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(os.path.exists(mark))
            os.killpg(child.pid, signal.SIGTERM)
            out, _ = child.communicate(timeout=30)
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        self.assertEqual((child.returncode, out), (124, "land repo: red cut exit 124\n"))
        self.assertEqual(self.s.main_head(), before)


class Hygiene(unittest.TestCase):
    def test_a_red_hygiene(self):
        s = Scratch(HYGIENE_MAKEFILE)
        self.addCleanup(s.close)
        sha = s.work({"hygiene.sh": "exit 4\n"})
        before = s.main_head()
        p = s.land(sha)
        self.assertEqual((p.returncode, p.stdout), (2, "land repo: red hygiene exit 2\n"))
        self.assertIn("land-step: hygiene: make hygiene in %s\n" % s.tree, p.stderr)
        self.assertEqual(s.main_head(), before)


class Plain(unittest.TestCase):
    def test_no_links_and_no_kept_record(self):
        c = land.PlainChecks()
        self.assertEqual(c.links(), [])
        self.assertEqual(c.kept("r", "p", "t", "b", "g", "h", "o"), (None, "no kept record"))

    def test_the_dry_line(self):
        c = land.PlainChecks()
        self.assertEqual(c.dry("r", "p", "t", "b", "g", "h", True, False),
                         "check: would run its own (--fresh)")
        for stamp in (True, False):
            self.assertEqual(c.dry(None, "p", "t", "b", "g", "h", False, stamp),
                             "check: would run its own (no kept record)")

    def run_in(self, recipe):
        tree = os.path.realpath(tempfile.mkdtemp(prefix="m5-plain-"))
        self.addCleanup(shutil.rmtree, tree, True)
        with open(os.path.join(tree, "Makefile"), "w") as fh:
            fh.write("check:\n\t%s\n" % recipe)
        err = tempfile.TemporaryFile(mode="w+")
        self.addCleanup(err.close)
        names = {n: "x" for n in EIGHT + (land.FRESH,)}
        names.update(MAKEFLAGS="", MAKELEVEL="", MFLAGS="", GNUMAKEFLAGS="", MAKEFILES="",
                     KEEP_ME="kept", PWD="/elsewhere")
        with mock.patch.dict(os.environ, names), mock.patch.object(sys, "stderr", err):
            got = land.PlainChecks().run(tree)
        err.seek(0)
        return tree, got, err.read()

    def test_run_is_make_check_without_the_eight_names_and_the_fresh_mark(self):
        tree, got, err = self.run_in("@env > env.txt")
        self.assertEqual(got, (0, None))
        self.assertTrue(err.startswith("land-step: check: make check in %s\n" % tree))
        with open(os.path.join(tree, "env.txt")) as fh:
            env = dict(ln.split("=", 1) for ln in fh.read().splitlines() if "=" in ln)
        for name in EIGHT + (land.FRESH,):
            if name not in ("MAKEFLAGS", "MAKELEVEL", "MFLAGS"):    # make sets its own
                self.assertNotIn(name, env)
        self.assertEqual(env.get("MAKELEVEL"), "1")
        self.assertEqual((env.get("KEEP_ME"), env.get("PWD")), ("kept", tree))
        self.assertEqual(set(land.DROPPED), set(EIGHT))

    def test_run_gives_make_check_s_exit(self):
        _, got, _ = self.run_in("@exit 3")
        self.assertEqual(got, (2, None))

    def test_run_reads_the_log_s_size_where_it_is_this_run_s_stderr(self):
        tree = os.path.realpath(tempfile.mkdtemp(prefix="m5-plain-"))
        self.addCleanup(shutil.rmtree, tree, True)
        with open(os.path.join(tree, "Makefile"), "w") as fh:
            fh.write("check:\n\t@true\n")
        log = os.path.join(tree, "log")
        with open(log, "w+") as err, mock.patch.object(sys, "stderr", err):
            err.write("before\n")
            got = land.PlainChecks().run(tree, None, None, log)
        # the note comes first, so the size read is the log's after it (session's run_check)
        self.assertEqual(got, (0, len("before\nland-step: check: make check in %s\n" % tree)))

    def test_the_default_seam_object_is_plain(self):
        seen = []

        class Spy(land.PlainChecks):
            def __init__(self):
                seen.append(self)

        def stop(repo):
            raise land.Red("repo")

        with mock.patch.object(land, "PlainChecks", Spy), \
                mock.patch.object(land, "worktrees", stop), self.assertRaises(land.Red):
            land.land("/nowhere", "b", "s", "/nowhere/msg")
        self.assertEqual(len(seen), 1)


if __name__ == "__main__":
    unittest.main()
