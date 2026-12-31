"""agentik_runner.land: one landing, driven through `land.main` with its default seam object,
`PlainChecks`, in a made-up repo in a temp folder (its own HOME and git identity).

The process cases run in a child interpreter, as a gate job runs. The cut test signals
the child's group. Sequential calls also exercise the in-process interface.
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


class DerivedRows(unittest.TestCase):
    def test_id_must_be_in_first_cell(self):
        self.assertEqual(land.row_id("| n17 | n23 |"), "n17")
        self.assertIsNone(land.row_id("| change | n17 |"))

    def test_references_rewritten_once_on_word_boundaries(self):
        self.assertEqual(land.swap_ids("n1, n2; in1 n1_x n12", {"n1": "n2", "n2": "n3"}),
                         "n2, n3; in1 n1_x n12")

    def test_clash_above_overflow_file(self):
        first, overflow = land.NICE_FILES
        files = {("head", first): "| n2 | branch |\n", ("main", first): "| n2 | main |\n",
                 ("main", overflow): "| n40 | old |\n"}
        with mock.patch.object(land, "blob_at", lambda cwd, rev, path: files.get((rev, path), "")):
            renum, added = land.renumbering("tree", "head", "main", "base")
        self.assertEqual(renum, {"n2": "n41"})
        self.assertEqual(land.merge_rows(list(added.values()), [], [files["main", first]], renum),
                         ["| n2 | main |\n", "| n41 | branch |\n"])

    def test_conflicting_changes_to_existing_row_are_refused(self):
        with self.assertRaisesRegex(land.Behind, "n2 changed on both sides"):
            land.merge_rows(["| n2 | left |"], ["| n2 | old |"], ["| n2 | right |"], {})

    def test_plan_refuses_conflict_outside_derived_files(self):
        fields = ["tree"] + ["100644 blob %d\tcode.py" % i for i in (1, 2, 3)]
        with mock.patch.object(land, "read", return_value=(1, "")), \
                mock.patch.object(land, "read_z", return_value=(1, fields)), \
                self.assertRaises(land.Red) as refused:
            land.plan_merge("repo", "head", "main")
        self.assertIn("code.py: a conflict outside", refused.exception.note)


class LandingRules(unittest.TestCase):
    def test_semver_release_follows_numeric_prereleases_and_ignores_build(self):
        keys = [land.precedence(v) for v in ("1.0.0-rc.2", "1.0.0-rc.10", "1.0.0")]
        self.assertLess(keys[0], keys[1])
        self.assertLess(keys[1], keys[2])
        self.assertEqual(keys[2], land.precedence("1.0.0+local"))
        self.assertIsNone(land.precedence("1.0.0-01"))
        self.assertEqual(land.next_version("1.0.0-rc"), "")

    def test_floor_keeps_higher_version_only_when_plan_replaces_manifest(self):
        def blob(cwd, rev, path):
            return '"version": "%s"\n' % rev
        with mock.patch.object(land, "blob_at", blob):
            self.assertEqual(land.branch_floor(".", "2.0.0", "1.2.3", None), "")
            plan = {"files": {land.MANIFEST: ""}}
            self.assertEqual(land.branch_floor(".", "2.0.0", "1.2.3", plan), "2.0.0")
            self.assertEqual(land.branch_floor(".", "1.0.0", "1.2.3", None), "1.2.4")

    def test_only_matching_make_error_proves_refusal(self):
        with tempfile.TemporaryDirectory() as top:
            path = os.path.join(top, "job")
            for code, want in ((2, ""), (124, "wall")):
                with open(path, "w") as log:
                    log.write("bounded: stop: wall\nmake[1]: *** [check] Error %d\n" % code)
                self.assertEqual(land.refused(path, 0), want)

    def test_job_steps_require_the_reviewed_trailer(self):
        for trailer, expected in (("base", [("commit", None)]), ("other", None)):
            replies = [(0, ""), (0, "commit"), (0, "commit base"), (0, "Gate-Land: " + trailer)]
            with mock.patch.object(land, "read", side_effect=replies):
                self.assertEqual(land.job_steps(".", "base", "commit", "base", say=False), expected)

    def test_cut_preserves_staged_paths_outside_the_merge(self):
        with land.job_state(land.LandState()) as state, mock.patch.object(signal, "signal"), \
                mock.patch.object(land, "merge_head", return_value=""), \
                mock.patch.object(land, "staged", return_value=(0, ["mine"])), \
                mock.patch.object(land, "read", return_value=(0, "before")), \
                mock.patch.object(land, "only_the_merge_staged", return_value=False), \
                mock.patch.object(land, "note"), mock.patch.object(land, "run") as run:
            land.abort_merge(".", "full", "before", True)
            run.assert_not_called()
            self.assertEqual(state.left, "staged paths left on main")


class Replay(unittest.TestCase):
    def test_failed_add_cleans_private_replay(self):
        folders = []

        def read(repo, *args):
            if args[:2] == ("worktree", "add"):
                folders.append(args[-2])
                self.assertEqual(os.stat(args[-2]).st_mode & 0o777, 0o700)
            return 1, ""

        with mock.patch.object(land, "read", read), mock.patch.object(land, "note"):
            self.assertFalse(land.rerun("repo", "tree", "branch", "sha", []))
        self.assertEqual(len(folders), 1)
        self.assertFalse(os.path.lexists(folders[0]))


class Landing(unittest.TestCase):
    def setUp(self):
        self.s = Scratch()
        self.addCleanup(self.s.close)

    def test_nested_dry_run_cannot_change_the_outer_failure_step(self):
        s = self.s
        sha = s.work()
        args = [s.repo, s.branch, sha, s.message]
        before = s.main_head()
        checks = land.PlainChecks()

        def nested(*unused):
            land.land(*args, dry=True)
            raise OSError("check interrupted")

        with mock.patch.dict(os.environ, s.env, clear=True), \
                mock.patch.object(checks, "run", nested), \
                mock.patch.object(sys, "stdout", io.StringIO()) as out, \
                tempfile.TemporaryFile(mode="w+") as err, mock.patch.object(sys, "stderr", err):
            self.assertEqual(land.main(args, checks=checks), 1)
            self.assertEqual(out.getvalue().splitlines()[-1], "land repo: red check exit 1")
            err.seek(0)
            self.assertIn("check interrupted", err.read())
        self.assertEqual(s.main_head(), before)

    def test_second_landing_inherits_no_kept_check_or_merge(self):
        s = self.s
        sha = s.work()
        args = [s.repo, s.branch, sha, s.message]
        checks = mock.Mock(spec=land.PlainChecks)
        checks.place.return_value = None
        checks.kept.return_value = ("proof-one", "")
        previous = signal.getsignal(signal.SIGTERM)
        with mock.patch.dict(os.environ, dict(s.env, MAKEFLAGS="sentinel"), clear=True), \
                mock.patch.object(sys, "stdout", io.StringIO()) as out, \
                tempfile.TemporaryFile(mode="w+") as err, mock.patch.object(sys, "stderr", err):
            self.assertEqual(land.main(args, root=s.top, checks=checks), 0)
            self.assertIn(", check proof-one", out.getvalue())
            checks.run.assert_not_called()
            self.assertEqual(os.environ["MAKEFLAGS"], "sentinel")
            self.assertEqual(signal.getsignal(signal.SIGTERM), previous)
            err.seek(0)
            err.truncate()
            self.assertEqual(land.main([], checks=land.PlainChecks()), 2)
            self.assertEqual(out.getvalue().splitlines()[-1], "land ?: red usage exit 2")
            err.seek(0)
            self.assertNotIn("merge stands", err.read())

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
