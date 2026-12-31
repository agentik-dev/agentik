#!/usr/bin/python3
"""Fill row tw29-screen-trial: the commit screen's and the trial's S4 rows.

n306, `lost()` with neither `head` nor `from_sha` reads the attributes at the worktree's
`HEAD`, and where no base can be read it runs no plain `git status` while a filter is
configured (a git before 2.40, whose fallback the tests stand in for); n307, the trial's
swap check refuses two names of the merged tree that fold alike as `fold`, and passes a CRLF
blob under `core.autocrlf=true`; n308, where `merge --abort` failed the last route read runs; n309, an explicit `rounds: 0` is read
as no round made only where `why` is `state:timeout`, else the checkpoint's round is; n311, the resumed section lists the paths the tip changed since
it met `since` (a three-dot diff); n264, a real SIGKILL inside the trial's check, and the owner's smudge at
the lane's `worktree add`.

Run as `python3 tests/test_tw29_screen_trial.py [Class]`. Every repo a throwaway in a temp
folder, every key made up; no turn runs and no check but a stand-in. Stdlib, 3.9.
"""
import os
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)
import test_tw15_trial_union as U  # noqa: E402  (its throwaway repo and helpers' branches)
import test_tw20_write_screen as V  # noqa: E402  (its configured filter)
import test_tw11_trial_write as TW11  # noqa: E402  (al23's world, `trial.run` on its own)
import test_tw16_resume_next as tw16  # noqa: E402  (al25's world, a job's records)
from _timing import scaled  # noqa: E402

W, T = S.W, U.T


# -- n306: `lost()` with no base in its record ----------------------------------------------------

class LostNoBaseTest(V.Filter):
    def dirty(self):
        later = S.time.time() + 100      # stat-dirty: a status hashes n.txt again
        os.utime(os.path.join(self.tree, "n.txt"), (later, later))
        self.put(".gitattributes", "*.txt filter=mark\n")

    def rec(self, **kw):
        rec = dict(self.w, state="running", **kw)
        rec.pop("from_sha", None)
        return rec

    def test_n306_lost_with_no_head_and_no_from_sha_reads_the_trees_head(self):
        self.configure()
        self.dirty()
        found = W.lost(self.rec(), home=self.home)
        self.assertFalse(os.path.exists(self.mark), "the clean filter ran")
        self.assertEqual((found["paths"], found["refused"]), ([".gitattributes"], False))

    def old_git(self):
        """`listing` as a git before 2.40 runs it: `--attr-source` is an unknown option."""
        real = W.listing

        def listing(tree, attrs=None):
            if attrs:
                raise W.WriteError("write.list", path=tree, why="unknown option: --attr-source")
            return real(tree)
        return mock.patch.object(W, "listing", listing)

    def test_n306_on_an_old_git_with_a_filter_the_plain_status_is_not_run(self):
        self.configure()
        self.dirty()
        with self.old_git():
            found = W.lost(self.rec(), home=self.home)
        self.assertFalse(os.path.exists(self.mark), "the clean filter ran")
        self.assertEqual((found["paths"], found["refused"]), ([], True))
        self.assertEqual(len(found["lines"]), 1)
        self.assertIn("worktree remove --force", found["lines"][0])

    def test_n306_on_an_old_git_with_no_filter_the_plain_status_lists(self):
        self.put("new.txt", "x\n")
        with self.old_git():
            found = W.lost(self.rec(head=self.base), home=self.home)
        self.assertEqual((found["paths"], found["refused"]), (["new.txt"], False))


# -- n307: the swap check on a volume that folds case, and under `core.autocrlf` ------------------

class FoldTest(U.Fixture):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.d, "home")
        os.makedirs(self.home)

    def add_blob(self, rel, data):
        """`rel` committed beside the tree's own names by its index entry alone, as a merge of a
        helper's branch made on a volume that does not fold case leaves it."""
        p = U.subprocess.run(["git", "-C", self.repo, "hash-object", "-w", "--stdin"],
                             input=data, check=True, capture_output=True)
        blob = p.stdout.decode().strip()
        # git on a Mac precomposes an NFD name it is handed (core.precomposeunicode), which would
        # fold `café.txt` into the tree's `café.txt` before the screen saw two names
        U.g(self.repo, "-c", "core.precomposeunicode=false", "update-index", "--add",
            "--cacheinfo", "100644,%s,%s" % (blob, rel))
        U.g(self.repo, "commit", "-qm", "add " + rel)

    def screen(self, changed):
        return T.screen(self.repo, self.repo, self.home, None, changed, [], swap="HEAD")

    def test_n307_two_names_that_fold_alike_are_refused_as_fold(self):
        self.base({"Foo.txt": "a\n", "m.py": "x = 1\n"})
        if not W.folds_case(self.repo):
            self.skipTest("the volume does not fold case")
        self.add_blob("foo.txt", b"b\n")
        self.assertEqual(self.screen(["Foo.txt", "foo.txt"]), ("fold", ["Foo.txt", "foo.txt"]))
        self.assertEqual(self.screen(["foo.txt"]), ("fold", ["Foo.txt", "foo.txt"]))
        self.assertEqual(self.screen(["m.py"]), (None, []))
        self.assertEqual(T.screen(self.repo, self.repo, self.home, None, ["m.py"], []),
                         (None, []))

    def test_n307_names_apfs_opens_as_one_are_refused_as_fold(self):     # review 1 B1
        for a, b in (("s.txt", "\u017f.txt"), ("caf\u00e9.txt", "cafe\u0301.txt")):
            with self.subTest(a=a):
                self.setUp()
                self.base({a: "a\n", "m.py": "x = 1\n"})
                if not W.folds_case(self.repo):
                    self.skipTest("the volume does not fold case")
                self.add_blob(b, b"b\n")
                want = ("fold", sorted([a, b]))
                self.assertEqual(self.screen([a]), want)
                self.assertEqual(self.screen([b]), want)

    def test_n307_a_crlf_blob_under_autocrlf_true_is_not_refused(self):
        self.base({"m.py": "x = 1\n"})
        self.add_blob("w.txt", b"a\r\nb\r\n")
        U.g(self.repo, "config", "core.autocrlf", "true")
        U.g(self.repo, "checkout", "--", "w.txt")      # the blob's bytes, as they are
        with open(os.path.join(self.repo, "w.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"a\r\nb\r\n")
        self.assertEqual(self.screen(["w.txt", "m.py"]), (None, []))


# -- n308: the last route read where `merge --abort` failed ---------------------------------------

class AbortTest(U.Fixture):
    reads = V.Count.reads

    def test_n308_a_last_conflict_whose_abort_failed_is_read_after_the_loop(self):
        real = W.git

        def git(cwd, *a, **k):
            if a[-2:] == ("merge", "--abort"):
                return 128, b"", b"fatal: an abort that failed\n"
            return real(cwd, *a, **k)
        with mock.patch.object(W, "git", git):
            rec, n = self.reads({"m.py": "x = 3\n"})
        self.assertEqual((rec["merged"], [c["branch"] for c in rec["conflicts"]]),
                         (["c1-01"], ["c1-02"]))
        self.assertEqual(n, 5)      # the repo, the trial, one before each merge, the last read

    def test_n308_a_last_conflict_whose_abort_held_is_not_read_again(self):
        rec, n = self.reads({"m.py": "x = 3\n"})
        self.assertEqual(n, 4)


# -- n309: an explicit `rounds: 0` read as a count only for a timed-out turn ----------------------

class RoundsTest(unittest.TestCase):
    CP = {"round": 3, "phase": "commit"}

    def rounds(self, v, cp=None):
        from apilane import resume as RES
        return RES._rounds(v, self.CP if cp is None else cp)

    def test_n309_an_error_records_rounds_0_reads_the_checkpoint(self):
        """fanout's `failed()` and its `state:failed` records carry the lane's `rounds: 0`."""
        for why in ("state:failed", "error:RuntimeError", "error:record"):
            self.assertEqual(self.rounds({"why": why, "rounds": 0}), 3, why)
        self.assertEqual(self.rounds({"why": "state:failed", "rounds": 0},
                                     {"round": 3, "phase": "turn"}), 2)

    def test_n309_a_timed_out_turns_rounds_0_is_no_round_made(self):
        self.assertEqual(self.rounds({"why": "state:timeout", "rounds": 0}), 0)

    def test_n309_a_count_or_no_count_reads_as_before(self):
        self.assertEqual(self.rounds({"why": "failed", "rounds": 2}), 2)
        self.assertEqual(self.rounds({"proof": "verified", "rounds": 1}), 1)
        self.assertEqual(self.rounds({}), 3)
        self.assertEqual(self.rounds({}, {"round": 1, "phase": "screen"}), 0)


# -- n311: the resumed section's paths, the tip's own since it met `since` ------------------------

class SinceTest(tw16.Base):
    def test_n311_a_tip_off_the_base_lists_its_own_paths_alone(self):
        """`since` as `first_since` gives it (n333): from the first job's records, feat's head,
        where its helper s2 named its own `from`; a tip off the base, which does not hold it (a
        restart at the base), lists its own paths alone."""
        from apilane import job as J, resume as RES
        put = tw16.al25.put
        self.git("checkout", "-q", "-b", "feat")
        put(self.repo, "feat-only.txt")
        self.git("add", "feat-only.txt")
        self.git("commit", "-q", "-m", "feat")
        feat, base = self.sha("feat"), self.sha("main")
        self.git("checkout", "-q", "main")
        o = tw16.obj({"commands": [tw16.sh("test -f fixed.txt")], "rounds": 1}, shards=2,
                     repo=self.repo)
        o["shards"][1]["from"] = "feat"
        job = J.from_obj(o)
        self.started(job)
        self.fan(job, writes=lambda t, n, k: put(t, "fixed.txt" if n == 1 else "b.txt"))
        since = RES.first_since(self.roots, "c1", "s2", base)
        self.assertEqual(since, feat)
        self.git("checkout", "-q", "-b", "off", base)
        put(self.repo, "c.txt")
        self.git("add", "c.txt")
        self.git("commit", "-q", "-m", "c")
        tip = self.sha("off")
        text = RES.section("c1", self.repo, since, tip, [], 0, None)
        self.assertIn("c.txt", text)
        self.assertNotIn("feat-only.txt", text)
        self.assertEqual(RES.first_since(self.roots, "c1", "s1", base), base)  # no own `from`
        on = RES.section("c1", self.repo, base, tip, [], 0, None)  # a tip on `since`
        self.assertIn("c.txt", on)


# -- n264: tw11's cases not run, those that run on this Mac ---------------------------------------

KILLED = """import os, subprocess, sys, threading, types
sys.path.insert(0, sys.argv[1])
from apilane import trial as T
lib, repo, sha, marker, run_dir = sys.argv[1:6]
def check_run(commands, **kw):
    q = subprocess.Popen(["sleep", "60"])
    with open(marker + ".tmp", "w") as fh:
        fh.write(str(q.pid))
    os.rename(marker + ".tmp", marker)
    q.wait()
ctx = types.SimpleNamespace(
    sem=threading.BoundedSemaphore(1), count_lock=threading.Lock(), running=0, most=0,
    stop=threading.Event(), event=lambda *a, **k: None, progress=lambda *a, **k: None,
    check_run=check_run, wall_sec=60, memory_mb=512, env={}, job=types.SimpleNamespace(dirs=[]),
    reads=[], key=None, wrap=None, roots=types.SimpleNamespace(home=os.path.join(run_dir, "home")))
T.run(job=types.SimpleNamespace(id="c1"), repo=repo, from_sha=sha, ctx=ctx, run_dir=run_dir,
      helpers=[{"branch": "h1"}, {"branch": "h2"}], check=[["true"]])
"""


class KillInCheckTest(TW11.Direct):
    def test_n264_a_kill_inside_the_trials_check_leaves_what_a_rerun_skips(self):
        self.two()
        sha = self.git("rev-parse", "main")
        marker = os.path.join(self.root, "in-check")
        child = TW11.al9b.put(os.path.join(self.root, "killed.py"), KILLED)
        p = subprocess.Popen([sys.executable, "-B", child, TW11.al9b.LIB, self.repo, sha, marker,
                              os.path.join(self.root, "run")], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        end = time.monotonic() + scaled(30)
        while not os.path.exists(marker) and time.monotonic() < end and p.poll() is None:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(marker), "the child never reached the check")
        with open(marker) as fh:
            sleeper = int(fh.read())
        self.addCleanup(subprocess.run, ["kill", "-9", str(sleeper)], capture_output=True)
        os.kill(p.pid, signal.SIGKILL)      # a real kill, inside the trial's check
        p.wait(scaled(10))
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")),
                         (sha, ""))         # the caller's checkout is as it was
        gitdir = os.path.join(self.repo, ".git")
        self.assertEqual([f for _d, _s, fs in os.walk(gitdir) for f in fs
                          if f.endswith(".lock")], [])
        self.assertEqual(self.git("rev-list", "--merges", "--count", "main..c1-trial"), "2")
        again = self.trial()
        self.assertEqual((again["skipped"], again["merged"]), ("taken", []), again)
        self.git("worktree", "remove", "--force", self.tree())      # the record's two lines
        self.git("branch", "-D", "c1-trial")
        third = self.trial()
        self.assertEqual((third.get("skipped"), third["merged"]), (None, ["h1", "h2"]), third)


class SmudgeAtAddTest(TW11.Direct):
    def test_n264_the_owners_smudge_runs_at_the_lanes_add_and_never_in_the_trial(self):
        """The lane's `worktree add` checks out the base as any checkout of the owner's does, so
        a smudge its committed attributes route runs there (tw11's Left: the lane cannot tell
        their writer); the trial reads the route first and checks nothing out."""
        TW11.al9b.put(os.path.join(self.repo, ".gitattributes"), "*.txt filter=mark\n")
        self.git("add", ".gitattributes")
        self.git("commit", "-q", "-m", "attributes")
        self.two()
        self.git("config", "filter.mark.smudge", "touch %s/smudge; cat" % self.marks)
        rec = self.trial()
        self.assertEqual((rec["skipped"], rec["keys"]), ("config", ["filter.mark.smudge"]), rec)
        self.assertEqual(self.marked(), [])
        tree = os.path.join(self.repo, ".claude", "worktrees", "c2")
        self.assertIsNone(W.make({"repo": self.repo, "worktree": tree, "branch": "c2",
                                  "from": "main", "from_sha": self.git("rev-parse", "main")}))
        self.assertEqual(self.marked(), ["smudge"])


if __name__ == "__main__":
    unittest.main()
