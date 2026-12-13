#!/usr/bin/python3
"""Fill row tw20-write-screen: the commit screen's and the trial screen's S4 rows.

n262, an attributes file a check tool's call made (al22's `skip`) still routes the turn's own
files at the lane's `add`; n269, a folder is a git folder by git's own test (a `HEAD` beside
`objects` and `refs`, or beside `commondir`); n270, a file made executable between the screen
and the add is not committed; n274, `lost()`'s listing reads the attributes the base holds, and
`trial.screen` checks that what it read is the merged tree's (tw14's B4); n298, the cost of a
changed `HEAD`, measured; n299, no `routed` read after the loop where the last merge landed
nothing.

Run as `python3 tests/test_tw20_write_screen.py [Class]`. Every repo a throwaway in a temp
folder, every key made up; no turn runs and no check but a stand-in. Stdlib, 3.9.
"""
import os
import stat
import sys
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)
import test_tw15_trial_union as U  # noqa: E402  (its throwaway repo and helpers' branches)

W, T = S.W, U.T


class Filter(S.Screen):
    def configure(self):
        self.mark = os.path.join(self.d, "marked")
        self.git("config", "filter.mark.clean", "touch %s; cat" % self.mark)

    def wt(self, name):
        tree = os.path.join(self.repo, ".claude", "worktrees", name)
        w = dict(self.w, worktree=tree, branch=name, from_sha=self.git("rev-parse", "main"))
        self.assertIsNone(W.make(w))
        return w


# -- n262: an attributes file the check made routes the turn's file ------------------------------

class SkipTest(Filter):
    def test_n262_a_skipped_attributes_file_still_routes_the_turns_file(self):
        self.configure()
        self.put(".gitattributes", "*.md filter=mark\n")    # no tracked path is routed
        self.put("docs/new.md", "x\n")
        for split in (True, False):
            rec = self.settle(split=split, skip=[".gitattributes"])
            self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["docs/new.md"]),
                             (split, rec))
        self.assertFalse(os.path.exists(self.mark), "the clean filter ran")
        self.assertEqual(self.branch_head(), self.base)


# -- n269: git's own test of a git folder ---------------------------------------------------------

class GitdirTest(Filter):
    def test_n269_a_head_beside_refs_alone_commits(self):
        self.put("docs/HEAD", "x\n")
        self.put("docs/refs/a.md", "x\n")
        self.assertEqual(self.settle()["commit"], "ok")

    def test_n269_a_head_beside_objects_alone_commits(self):
        self.put("docs/HEAD", "x\n")
        self.put("docs/objects/a.md", "x\n")
        self.assertEqual(self.settle()["commit"], "ok")

    def test_n269_a_plain_head_beside_objects_and_refs_is_still_refused(self):
        self.put("fx/HEAD", "x\n")
        self.put("fx/objects/a.md", "x\n")
        self.put("fx/refs/a.md", "x\n")
        for split in (True, False):
            rec = self.settle(split=split)
            self.assertEqual((rec["commit"], rec["refused"]), ("refused:nested", ["fx"]),
                             (split, rec))

    def test_n269_gitdir_reads_git_layouts_only(self):
        for i, (names, want) in enumerate([(["HEAD", "objects/", "refs/"], True),
                                           (["head", "OBJECTS/", "Refs/"], True),
                                           (["HEAD", "commondir"], True),
                                           (["HEAD", "refs/"], False),
                                           (["HEAD", "objects/"], False),
                                           (["objects/", "refs/", "commondir"], False)]):
            d = os.path.join(self.d, "g%d" % i)
            for n in names:
                S.put(os.path.join(d, n, "k") if n.endswith("/") else os.path.join(d, n), "x\n")
            self.assertEqual(W._gitdir(d), want, names)


# -- n270: a mode change between the screen and the add ------------------------------------------

class ModeTest(Filter):
    def chmod_x(self, paths):
        for p in paths:
            q = os.path.join(self.tree, p)
            os.chmod(q, os.stat(q).st_mode | 0o111)

    def mode(self, rel, ref="c1"):
        return self.git("ls-tree", ref, "--", rel).split(" ")[0]

    def test_n270_a_file_made_executable_after_the_screen_is_not_committed(self):
        self.put("m.py", "x = 2\n")
        for split in (True, False):
            rec = self.settle(split=split, before_commit=self.chmod_x)
            self.assertEqual((rec["commit"], rec.get("error")),
                             ("refused:git", "m.py changed after the screen"), (split, rec))
            os.chmod(os.path.join(self.tree, "m.py"), 0o644)
        self.assertEqual(self.branch_head(), self.base)

    def test_n270_an_executable_the_screen_read_commits(self):
        self.put("run.sh", "#!/bin/sh\n")
        self.chmod_x(["run.sh"])
        self.assertEqual(self.settle()["commit"], "ok")
        self.assertEqual(self.mode("run.sh"), "100755")

    def test_n270_a_base_executable_kept_by_a_filemode_off_repo_commits(self):
        S.put(os.path.join(self.repo, "run.sh"), "#!/bin/sh\n")
        os.chmod(os.path.join(self.repo, "run.sh"), 0o755)
        self.git("add", "run.sh")
        self.git("commit", "-qm", "an executable")
        self.git("config", "core.filemode", "false")
        w = self.wt("c2")
        q = os.path.join(w["worktree"], "run.sh")
        S.put(q, "#!/bin/sh\necho\n")
        os.chmod(q, 0o644)
        rec = W.settle(w, state="ok", label="t", run="c2", home=self.home, split=True)
        self.assertEqual(rec["commit"], "ok", rec)
        self.assertEqual(self.mode("run.sh", "c2"), "100755")


# -- n274: `lost()`'s listing and `trial.screen`'s swap check -------------------------------------

class LostTest(Filter):
    def test_n274_lost_runs_no_filter_a_helpers_attributes_file_routes(self):
        self.configure()
        later = S.time.time() + 100      # stat-dirty: a status hashes n.txt again
        os.utime(os.path.join(self.tree, "n.txt"), (later, later))
        self.put(".gitattributes", "*.txt filter=mark\n")
        found = W.lost(dict(self.w, head=self.base, state="running"), home=self.home)
        self.assertFalse(os.path.exists(self.mark), "the clean filter ran")
        self.assertEqual(found["paths"], [".gitattributes"])

    def test_n274_lost_with_an_unreadable_base_still_lists_on_a_git_that_reads_attr_source(self):
        self.put("new.txt", "x\n")
        found = W.lost(dict(self.w, head="0" * 40, state="running"), home=self.home)
        self.assertEqual((found["paths"], found["refused"]), (["new.txt"], False))


class TrialScreenTest(U.Fixture):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.d, "home")
        os.makedirs(self.home)

    def test_n274_a_file_that_is_not_the_merged_trees_is_refused(self):
        self.base({"m.py": "x = 1\n", "n.py": "y = 1\n"})
        with open(os.path.join(self.repo, "m.py"), "w") as fh:
            fh.write("x = 9\n")
        got = T.screen(self.repo, self.repo, self.home, None, ["m.py", "n.py"], [], swap="HEAD")
        self.assertEqual(got, ("kind", ["m.py"]))
        self.assertEqual(T.screen(self.repo, self.repo, self.home, None, ["m.py", "n.py"], []),
                         (None, []))

    def test_n274_an_end_of_line_rule_the_base_sets_passes(self):
        self.base({"m.txt": "a\nb\n", ".gitattributes": "*.txt text eol=crlf\n"})
        os.remove(os.path.join(self.repo, "m.txt"))
        U.g(self.repo, "checkout", "--", "m.txt")
        with open(os.path.join(self.repo, "m.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"a\r\nb\r\n")
        self.assertEqual(T.screen(self.repo, self.repo, self.home, None, ["m.txt"], [],
                                  swap="HEAD"), (None, []))

    def test_n274_a_trial_whose_file_changed_after_the_merge_is_refused(self):
        self.base({"m.py": "x = 1\n", "n.py": "y = 1\n"})
        self.helper("c1-01", {"m.py": "x = 2\n"})
        self.helper("c1-02", {"n.py": "y = 2\n"})
        real = W.branch_paths

        def swap(tree, *a, **k):
            with open(os.path.join(tree, "m.py"), "w") as fh:
                fh.write("x = 'swapped'\n")
            return real(tree, *a, **k)
        ran = []
        ctx = Count.ctx(self, ran)
        with mock.patch.object(W, "branch_paths", swap):
            rec = T.run(job=types.SimpleNamespace(id="c1"), repo=self.repo,
                        from_sha=self.from_sha, run_dir=os.path.join(self.d, "run"),
                        helpers=[{"branch": "c1-01"}, {"branch": "c1-02"}], ctx=ctx,
                        home=self.home, check=[[sys.executable, "-c", "pass"]])
        self.assertEqual((rec["verify"].get("why"), rec.get("refused")), ("refused", ["m.py"]), rec)
        self.assertEqual(ran, [])


# -- n298 (the measure) and n299 ------------------------------------------------------------------

class HeadCostTest(Filter):
    def test_n298_a_prose_head_costs_one_git_call(self):
        self.put("docs/HEAD", "plain words\n")
        with mock.patch.object(W, "git", wraps=W.git) as g:
            self.assertFalse(W._headlike(self.tree, "docs/HEAD"))
        self.assertEqual([c.args[1] for c in g.call_args_list], ["cat-file"])


class Count(U.Fixture):
    def ctx(self, ran):
        return types.SimpleNamespace(
            sem=U.threading.BoundedSemaphore(1), count_lock=U.threading.Lock(), running=0,
            most=0, stop=U.threading.Event(), event=lambda *a, **k: None,
            progress=lambda *a, **k: None,
            check_run=lambda commands, **kw: ran.append(commands) or [
                {"argv": a, "exit": 0, "seconds": 0.0, "cut": None, "tail": "", "log": None}
                for a in commands],
            wall_sec=60, memory_mb=512, env={}, job=types.SimpleNamespace(dirs=[]), key=None,
            wrap=None, roots=types.SimpleNamespace(home=os.path.join(self.d, "home")))

    def reads(self, second):
        self.base({"m.py": "x = 1\n", "n.py": "y = 1\n"})
        self.helper("c1-01", {"m.py": "x = 2\n"})
        self.helper("c1-02", second)
        with mock.patch.object(T, "routed", wraps=T.routed) as r:
            rec = T.run(job=types.SimpleNamespace(id="c1"), repo=self.repo,
                        from_sha=self.from_sha, run_dir=os.path.join(self.d, "run"),
                        helpers=[{"branch": "c1-01"}, {"branch": "c1-02"}], check=None)
        return rec, r.call_count

    def test_n299_a_last_conflict_reads_the_configuration_once_less(self):
        rec, n = self.reads({"m.py": "x = 3\n"})
        self.assertEqual((rec["merged"], [c["branch"] for c in rec["conflicts"]]),
                         (["c1-01"], ["c1-02"]))
        self.assertEqual(n, 4)      # the repo, the trial, one before each merge; 5 at the pin

    def test_n299_a_last_merge_is_still_read_after_the_loop(self):
        rec, n = self.reads({"n.py": "y = 2\n"})
        self.assertEqual(rec["merged"], ["c1-01", "c1-02"])
        self.assertEqual(n, 5)


if __name__ == "__main__":
    unittest.main()
