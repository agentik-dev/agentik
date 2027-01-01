#!/usr/bin/python3
"""Fill row tw11-trial-write: the rows of the trial merge and the lane's commit that no review
ran. n171, the trial under a real kill and a real stop signal, and a stop that names a `-trial`
folder; n172, the configuration the trial reads (a submodule's own filter, a planted
`config.worktree`, a case-folded folder, `xfuncname`, a repo path with a newline, non-UTF-8
names); n208, the second phase's `overlap` event with a shared heading and a stop during the
trial; n176, a helper-written attributes file that routes its files to a configured filter at
the lane's `add`; n189, `write.settle`'s call before its commit and the job's `commit`
phase it sets; n183, the screen's `git status` that takes no optional lock.

Run as `python3 tests/test_tw11_trial_write.py [Class]`. al23's world: every repo a throwaway
in a temp folder, every turn a stand-in, every key made up; the check's commands and the killed
job are real child processes. Stdlib, 3.9.
"""
import os
import signal
import subprocess
import sys
import time
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al9b_implement as al9b  # noqa: E402
import test_al23_overlap_trial as al23  # noqa: E402
from apilane import progress as P  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import trial as T  # noqa: E402
from apilane import write as W  # noqa: E402

edit, sh = al23.edit, al23.sh

CHILD = """import sys, time, types
sys.path.insert(0, sys.argv[1])
from apilane import trial as T
lib, repo, sha, marker = sys.argv[1:5]
def slow(tree):
    open(marker, "w").close()
    time.sleep(60)
T._unmerged = slow
T.run(job=types.SimpleNamespace(id="c1"), repo=repo, from_sha=sha,
      helpers=[{"branch": "h1"}, {"branch": "h2"}])
"""


class Direct(al23.Several):
    """`trial.run` called on its own, its helper branches made by hand from main."""

    def branch(self, name, fn, repo=None):
        repo = repo or self.repo
        tree = os.path.join(self.root, "b-" + name)
        self.git("worktree", "add", "-q", "-b", name, tree, "main", cwd=repo)
        fn(tree)
        self.git("add", "-A", cwd=tree)
        self.git("commit", "-q", "-m", name, cwd=tree)
        self.git("worktree", "remove", "--force", tree, cwd=repo)

    def two(self, repo=None, same=False):
        self.branch("h1", lambda t: edit(t, "n.txt", 2, "one"), repo)
        self.branch("h2", lambda t: edit(t, "n.txt", 2 if same else 9, "two"), repo)

    def trial(self, repo=None, **kw):
        repo = repo or self.repo
        return T.run(job=types.SimpleNamespace(id="c1"), repo=repo,
                     from_sha=self.git("rev-parse", "main", cwd=repo),
                     helpers=[{"branch": "h1"}, {"branch": "h2"}], **kw)

    def tree(self, repo=None):
        return os.path.join(repo or self.repo, ".claude", "worktrees", "c1-trial")


# -- n171: the trial under a kill ----------------------------------------------------------------

class KillTest(Direct):
    def test_n171_a_kill_during_a_merge_leaves_what_a_rerun_skips_and_its_lines_remove(self):
        self.two(same=True)
        sha = self.git("rev-parse", "main")
        marker = os.path.join(self.root, "in-merge")
        child = al9b.put(os.path.join(self.root, "child.py"), CHILD)
        p = subprocess.Popen([sys.executable, "-B", child, al9b.LIB, self.repo, sha, marker],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        end = time.monotonic() + scaled(30)
        while not os.path.exists(marker) and time.monotonic() < end and p.poll() is None:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(marker), "the child never reached the conflict")
        os.kill(p.pid, signal.SIGKILL)      # a real kill, between the conflict and its abort
        p.wait(scaled(10))
        gitdir = os.path.join(self.repo, ".git")
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")),
                         (sha, ""))         # the caller's checkout is as it was
        locks = [os.path.join(d, f) for d, _s, fs in os.walk(gitdir) for f in fs
                 if f.endswith(".lock")]
        self.assertEqual(locks, [])         # git's own calls ended; no lock is left
        self.assertTrue(os.path.exists(os.path.join(
            self.git("rev-parse", "--git-dir", cwd=self.tree()), "MERGE_HEAD")))
        again = self.trial()                # a rerun reads what the kill left as taken
        self.assertEqual((again["skipped"], again["merged"]), ("taken", []), again)
        self.git("worktree", "remove", "--force", self.tree())      # the record's two lines
        self.git("branch", "-D", "c1-trial")
        third = self.trial()
        self.assertEqual((third.get("skipped"), third["merged"],
                          [c["branch"] for c in third["conflicts"]]),
                         (None, ["h1"], ["h2"]), third)
        self.assertEqual(self.marked(), [])

    def test_n171_n208_a_real_stop_signal_during_the_trials_check_cuts_it(self):
        cmd = 'case "$(pwd)" in *-trial) kill -TERM %d; sleep 120;; esac' % os.getpid()
        job = self.wjob(check={"commands": [sh(cmd)]})
        files = {n: (lambda n: lambda t: al9b.put(os.path.join(t, "f%d.txt" % n), "x\n"))(n)
                 for n in (1, 2)}
        t0 = time.monotonic()
        _r, obj = self.run_job(files, job=job)
        t = obj["trial"]
        self.assertLess(time.monotonic() - t0, scaled(20), "the check's sleep was not cut")
        self.assertEqual((t["merged"], t["untried"], t["verify"]["why"]),
                         (["c1-01", "c1-02"], [], "stopped"), t)
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)  # put back

    def test_n171_a_stop_that_names_the_trial_folder_signals_no_run(self):
        self.run_job({1: lambda t: edit(t, "n.txt", 2, "one"),
                      2: lambda t: edit(t, "n.txt", 9, "two")})
        self.assertTrue(os.path.isdir(self.tree()))
        sent = []
        for word in ("c1-trial", self.tree()):
            with self.assertRaises(Exception) as cm:
                RUNS.stop(self.roots, word, session="s",
                          kill=lambda *a: sent.append(a), killpg=lambda *a: sent.append(a))
            self.assertIn(getattr(cm.exception, "code", ""), ("run.unknown", "run.path"))
        self.assertEqual(sent, [])


# -- n172: the configuration the trial reads -----------------------------------------------------

class ConfigTest(Direct):
    def mark_filter(self):
        return ('[filter "mark"]\n\tclean = touch %s/clean; cat\n\tsmudge = touch %s/smudge; '
                'cat\n[merge "mine"]\n\tdriver = touch %s/driver; false\n'
                % (self.marks, self.marks, self.marks))

    def test_n172_submodule_recurse_with_a_submodules_own_filter_runs_no_command(self):
        sub = os.path.join(self.root, "subsrc")
        os.makedirs(sub)
        al9b.put(os.path.join(sub, "s.txt"), "s\n")
        al9b.put(os.path.join(sub, ".gitattributes"), "* filter=mark merge=mine\n")
        self.git("init", "-q", "-b", "main", cwd=sub)
        self.quiet(sub)
        self.git("add", "s.txt", ".gitattributes", cwd=sub)
        self.git("commit", "-q", "-m", "sub", cwd=sub)
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", sub, "sub")
        self.git("commit", "-q", "-m", "with sub")
        self.two()
        with open(os.path.join(self.repo, ".git", "modules", "sub", "config"), "a") as fh:
            fh.write(self.mark_filter())
        self.git("config", "submodule.recurse", "true")
        rec = self.trial()
        self.assertEqual((rec.get("skipped"), rec["merged"]), (None, ["h1", "h2"]), rec)
        self.assertEqual(self.marked(), [])

    def test_n172_a_planted_config_worktree_in_a_stale_admin_dir_runs_no_command(self):
        self.two()
        self.git("config", "extensions.worktreeConfig", "true")
        al9b.put(os.path.join(self.repo, ".git", "info", "attributes"),
                 "*.txt filter=mark merge=mine\n")
        admin = os.path.join(self.repo, ".git", "worktrees", "c1-trial")
        al9b.put(os.path.join(admin, "config.worktree"), self.mark_filter())
        rec = self.trial()
        self.assertEqual(self.marked(), [])
        self.assertIn((rec.get("skipped"), rec["merged"]),
                      (("taken", []), (None, ["h1", "h2"])), rec)

    def test_n172_a_case_folded_trial_folder_skips_taken(self):
        folded = os.path.join(self.repo, ".claude", "worktrees", "C1-TRIAL")
        os.makedirs(folded)
        if not os.path.exists(self.tree()):
            self.skipTest("this volume does not fold case")
        self.two()
        rec = self.trial()
        self.assertEqual(rec["skipped"], "taken", rec)
        self.assertTrue(rec["taken"].endswith("/C1-TRIAL"), rec)
        self.assertNotIn("c1-trial", self.branches())

    def test_n172_xfuncname_by_a_helpers_attributes_does_not_steer_the_headings(self):
        self.git("config", "diff.mark.xfuncname", "^NOTHING-MATCHES$")

        def w(line, text):
            def f(tree):
                al9b.put(os.path.join(tree, ".gitattributes"), "m.py diff=mark\n")
                edit(tree, "m.py", line, text)
            return f
        _r, obj = self.run_job({1: w(2, "    a = 10"), 2: w(4, "    c = 30")})
        f = self.file_of(obj, "m.py")
        self.assertEqual((f["headings"], f["flagged"]), (["def f():"], True), f)
        self.assertEqual(self.marked(), [])

    def test_n172_a_repo_path_with_a_newline_reads_its_stale_registration(self):
        repo = os.path.join(self.root, "a\nb")
        os.makedirs(repo)
        al9b.put(os.path.join(repo, "n.txt"), al23.TEN)
        self.git("init", "-q", "-b", "main", cwd=repo)
        self.quiet(repo)
        self.git("add", "n.txt", cwd=repo)
        self.git("commit", "-q", "-m", "base", cwd=repo)
        self.two(repo)
        tree = self.tree(repo)
        self.git("worktree", "add", "-q", "-b", "c1-trial", tree, "main", cwd=repo)
        import shutil
        shutil.rmtree(tree)
        self.git("update-ref", "-d", "refs/heads/c1-trial", cwd=repo)
        self.assertTrue(T._registered(repo, tree))
        rec = self.trial(repo)
        self.assertEqual(rec["skipped"], "taken", rec)
        self.assertNotIn("c1-trial", self.git("branch", "--format=%(refname:short)", cwd=repo))

    @unittest.skipUnless(sys.platform.startswith("linux"), "APFS refuses non-UTF-8 names")
    def test_n172_non_utf8_names_merge_and_read(self):
        name = os.fsdecode(b"\xff.txt")
        self.branch("h1", lambda t: al9b.put(os.path.join(t, name), "one\n"))
        self.branch("h2", lambda t: al9b.put(os.path.join(t, name), "two\n"))
        rec = self.trial()
        self.assertEqual((rec["merged"], rec["conflicts"]),
                         (["h1"], [{"branch": "h2", "paths": [name]}]), rec)


# -- n208: the second phase's overlap event ------------------------------------------------------

class EventTest(Direct):
    def test_n208_an_overlap_event_with_a_shared_heading_carries_it(self):
        folder = RUNS.folder(self.roots, "c1")
        os.makedirs(folder)                 # the job's folder, as the CLI's start makes it
        self.run_job({1: lambda t: edit(t, "m.py", 2, "    a = 10"),
                      2: lambda t: edit(t, "m.py", 4, "    c = 30")})
        got, _n = P.read(os.path.join(folder, P.NAME))
        over = [e for e in got if e.get("event") == "overlap"]
        self.assertEqual(len(over), 1, got)
        f = [x for x in over[0]["overlap"]["files"] if x["path"] == "m.py"][0]
        self.assertEqual((f["helpers"], f["headings"], f["flagged"]),
                         (["c1-01", "c1-02"], ["def f():"], True), over[0])


# -- n176: a helper-written attributes file at the lane's `add` ----------------------------------

class AttributesTest(Direct):
    def one(self, attrs, filt=True, ignore=False, name="new.txt"):
        if filt:
            self.git("config", "filter.mark.clean", "touch %s/clean; cat" % self.marks)

        def w(tree):
            if ignore:      # review 1 F1: the helper's own .gitignore hides its attributes file
                al9b.put(os.path.join(tree, "docs", ".gitignore"), ".gitattributes\n")
            if attrs is not None:
                al9b.put(os.path.join(tree, "docs", ".gitattributes"), attrs)
            al9b.put(os.path.join(tree, "docs", name), "new\n")
        res, _o = self.run_job({1: w}, shards=1, job=self.wjob(1))
        return res.write[0]

    def test_n176_an_attributes_file_routed_to_a_configured_filter_is_refused(self):
        rec = self.one("*.txt filter=mark\n")
        self.assertEqual((rec["commit"], rec["refused"]),
                         ("refused:gated", ["docs/new.txt"]), rec)
        self.assertEqual(self.marked(), [])
        self.assertNotIn("c1-01", [b for b in self.branches() if self.git(
            "rev-parse", b) != self.git("rev-parse", "main")])

    def test_n176_an_ignored_attributes_file_routed_to_a_configured_filter_is_refused(self):
        rec = self.one("*.txt filter=mark\n", ignore=True)
        self.assertEqual((rec["commit"], rec["refused"]),
                         ("refused:gated", ["docs/new.txt"]), rec)
        self.assertEqual(self.marked(), [])

    def test_n176_an_ordinary_attributes_file_in_a_repo_with_lfs_keys_commits(self):
        for k in ("clean", "smudge"):
            self.git("config", "filter.lfs.%s" % k, "touch %s/lfs; cat" % self.marks)
        self.git("config", "filter.lfs.process", "touch %s/lfs-process" % self.marks)
        rec = self.one("*.sh text eol=lf\n", filt=False, name="new.sh")
        self.assertEqual(rec["commit"], "ok", rec)
        self.assertEqual(self.marked(), [])

    def test_n176_a_route_the_base_already_holds_is_not_refused(self):
        al9b.put(os.path.join(self.repo, ".git", "info", "attributes"), "*.txt filter=mark\n")
        rec = self.one("*.txt filter=mark\n")
        self.assertEqual(rec["commit"], "ok", rec)

    def test_n176_a_configured_filter_with_no_helper_attributes_commits(self):
        self.assertEqual(self.one(None)["commit"], "ok")

    def test_n176_an_attributes_file_with_no_configured_command_commits(self):
        self.assertEqual(self.one("*.txt text\n", filt=False)["commit"], "ok")


# -- n189: the call before the commit ------------------------------------------------------------

class BeforeCommitTest(Direct):
    def w(self):
        tree = os.path.join(self.root, "h1-tree")
        self.git("worktree", "add", "-q", "-b", "h1", tree, "main")
        return {"repo": self.repo, "worktree": tree, "branch": "h1",
                "from_sha": self.git("rev-parse", "main")}

    def test_n189_before_commit_is_called_once_before_the_commit_is_made(self):
        w = self.w()
        al9b.put(os.path.join(w["worktree"], "new.txt"), "x\n")
        seen = []
        rec = W.settle(w, state="ok", label="x", run="r1",
                       before_commit=lambda paths: seen.append(
                           (paths, self.git("rev-parse", "h1"))))
        self.assertEqual(rec["commit"], "ok", rec)
        self.assertEqual(seen, [(["new.txt"], w["from_sha"])])
        self.assertNotEqual(rec["head"], w["from_sha"])

    def test_n189_no_call_where_nothing_is_committed(self):
        w = self.w()
        seen = []
        rec = W.settle(w, state="ok", label="x", run="r1", before_commit=seen.append)
        self.assertEqual((rec["state"], seen), ("empty", []), rec)


# -- build 2: n189's caller, n183's status ------------------------------------------------------

class WiredTest(Direct):
    def test_n189_a_writer_with_no_check_shows_commit_before_the_commit_is_made(self):
        from apilane import fanout as F
        order, real_phase, real_cp = [], F._Run.phase, W.commit_paths

        def phase(run_self, slot, **f):
            if slot is not None and "phase" in f:
                order.append(f["phase"])
            return real_phase(run_self, slot, **f)

        def cp(*a, **k):
            order.append("(the commit)")
            return real_cp(*a, **k)
        with mock.patch.object(F._Run, "phase", phase), mock.patch.object(W, "commit_paths", cp):
            res, _o = self.run_job({1: lambda t: al9b.put(os.path.join(t, "f.txt"), "x\n")},
                                   shards=1, job=self.wjob(1))
        self.assertEqual(res.write[0]["commit"], "ok", res.write[0])
        at = order.index("(the commit)")
        self.assertEqual(order[at - 1:], ["commit", "(the commit)", "commit", "done"], order)

    def test_n183_the_screens_status_takes_no_optional_lock(self):
        self.assertEqual(W.STATUS[0], "--no-optional-locks")
        seen, real = [], W.git

        def git(path, *args):
            if "status" in args:
                seen.append(args)
            return real(path, *args)
        al9b.put(os.path.join(self.repo, "new.txt"), "x\n")
        os.utime(os.path.join(self.repo, "n.txt"), (1, 1))     # stat-dirty: a refresh would write
        index = os.path.join(self.repo, ".git", "index")
        before = os.stat(index).st_mtime_ns
        with mock.patch.object(W, "git", git):
            changed, _i, _d = W.listing(self.repo)
        self.assertIn("new.txt", changed)
        self.assertEqual(os.stat(index).st_mtime_ns, before)    # the index was not rewritten
        self.assertEqual([a[:2] for a in seen], [("--no-optional-locks", "status")])


if __name__ == "__main__":
    unittest.main()
