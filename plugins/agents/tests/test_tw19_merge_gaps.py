#!/usr/bin/python3
"""Fill row tw19-merge-gaps: two gaps a merge of helpers' branches left open.

n275, the write side: a prose `HEAD` could become a git folder's head by a clean three-way merge
of two line edits (`ref:` on line 1 on one branch, `refs/heads/main` on line 3 on another). A
changed `HEAD` (by name, as a folding volume reads it) is now refused where its new bytes or its
base's bytes hold `ref:` or a run of 40 hex characters anywhere.

n279, the trial side: a driver or filter that the last merged helper's included file defines was
never refused, since `routed` ran only before each merge; the check then ran in a tree whose
configuration held it. `routed` now runs once more after the last merge.

Run as `python3 tests/test_tw19_merge_gaps.py [Class]`. Every repo a throwaway in a temp folder,
every key made up; no turn runs and no check but a stand-in. Stdlib, 3.9.
"""
import os
import subprocess
import sys
import threading
import types
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)
import test_tw15_trial_union as U  # noqa: E402  (its throwaway repo and helpers' branches)

W = S.W


class HeadMerge(S.Screen):
    """n275: the review's `probe_lines3.py`, each branch settled as a helper's."""

    def wt(self, name):
        tree = os.path.join(self.repo, ".claude", "worktrees", name)
        w = dict(self.w, worktree=tree, branch=name, from_sha=self.git("rev-parse", "main"))
        self.assertIsNone(W.make(w))
        return w

    def go(self, name, files, split=True):
        w = self.wt(name)
        for rel, text in files.items():
            S.put(os.path.join(w["worktree"], rel), text)
        return W.settle(w, state="ok", label="t", run=name, home=self.home, split=split)

    def test_n275_two_line_edits_cannot_merge_into_a_head(self):
        mark = os.path.join(self.d, "marked")
        store = self.go("store", {"fx/u/objects/info/keep": "", "fx/u/refs/heads/keep": ""})
        self.assertEqual(store["commit"], "ok", store)
        self.assertEqual(self.go("doc", {"fx/u/HEAD": "doc\n\nfoo\n"})["commit"], "ok")
        self.git("merge", "-q", "--no-edit", "doc")
        for split in (True, False):
            a = self.go("a%d" % split, {"fx/u/HEAD": "ref:\n\nfoo\n"}, split)
            self.assertEqual((a["commit"], a["refused"]), ("refused:nested", ["fx/u/HEAD"]),
                             (split, a))
        b = self.go("b", {"fx/u/HEAD": "doc\n\nrefs/heads/main\n",
                          "fx/u/config": S.FSMONITOR % mark})
        self.assertEqual(b["commit"], "ok", b)
        for br in ("store", "a1", "b"):
            subprocess.run(["git", "-C", self.repo, "merge", "-q", "--no-edit", br],
                           capture_output=True)
        inner = os.path.join(self.repo, "fx", "u")
        subprocess.run(["git", "status", "--short"], cwd=inner, capture_output=True)
        self.assertFalse(os.path.exists(mark), "the planted command ran")

    def test_n275_a_ref_or_an_object_id_anywhere_is_refused(self):
        oid = "0123456789abcdef" * 4
        for i, text in enumerate(["note\nref:\n", "a line\n  " + oid[:40] + " in prose\n",
                                  "x" * 300 + "ref:", "see " + oid.upper() + ".\n"]):
            rec = self.go("h%d" % i, {"d%d/HEAD" % i: text})
            self.assertEqual((rec["commit"], rec["refused"]),
                             ("refused:nested", ["d%d/HEAD" % i]), (i, rec))

    def test_n275_a_change_to_a_head_whose_base_holds_a_ref_is_refused(self):
        S.put(os.path.join(self.repo, "fx/HEAD"), "ref: see the note\n")
        self.git("add", "fx/HEAD")
        self.git("commit", "-qm", "a prose head")
        rec = self.go("e", {"fx/HEAD": "plain words\n"})
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:nested", ["fx/HEAD"]), rec)

    def test_n275_a_prose_head_holding_neither_commits(self):
        rec = self.go("p", {"docs/HEAD": "doc\n\nrefs/heads/main is the branch; abc123 short\n"})
        self.assertEqual(rec["commit"], "ok", rec)


class LastInclude(U.Fixture):
    """n279: the review's `p_plain.py` `three` case, the driver on the last helper."""

    def setUp(self):
        super().setUp()
        self.base({"m.py": "x = 1\n", "n.py": "y = 1\n"})
        self.helper("c1-01", {"m.py": "x = 2\n"})
        self.helper("c1-02", {"n.py": "y = 2\n"})
        self.helper("c1-03", {"o.py": "z = 1\n", ".gitattributes": "*.py merge=joiner\n",
                              "x.cfg": "[merge \"joiner\"]\n\tdriver = true\n"})
        U.g(self.repo, "config", "include.path",
          os.path.join(self.repo, ".claude", "worktrees", "c1-trial", "x.cfg"))
        self.ran = []

    def three(self, **kw):
        return U.T.run(job=types.SimpleNamespace(id="c1"), repo=self.repo,
                       from_sha=self.from_sha, run_dir=os.path.join(self.d, "run"),
                       helpers=[{"branch": b} for b in ("c1-01", "c1-02", "c1-03")], **kw)

    def ctx(self, home):
        def check_run(commands, **kw):
            self.ran.append(commands)
            return [{"argv": a, "exit": 0, "seconds": 0.0, "cut": None, "tail": "", "log": None}
                    for a in commands]

        return types.SimpleNamespace(
            sem=threading.BoundedSemaphore(1), count_lock=threading.Lock(), running=0, most=0,
            stop=threading.Event(), event=lambda *a, **k: None, progress=lambda *a, **k: None,
            check_run=check_run, wall_sec=60, memory_mb=512, env={},
            job=types.SimpleNamespace(dirs=[]), reads=[], key=None, wrap=None,
            roots=types.SimpleNamespace(home=home))   # reads: verify's Context, check.read

    def assert_config(self, rec):
        self.assertEqual(rec["merged"], ["c1-01", "c1-02", "c1-03"])
        self.assertEqual((rec.get("skipped"), rec.get("keys")), ("config", ["merge.joiner.driver"]))
        self.assertEqual((rec["untried"], rec["verify"]["why"]), ([], "skipped:config"))
        self.assertEqual(rec["head"], U.g(rec["worktree"], "rev-parse", "HEAD"))

    def test_n279_a_driver_the_last_helper_defines_skips_the_check(self):
        home = os.path.join(self.d, "home")
        os.makedirs(home)
        rec = self.three(ctx=self.ctx(home), home=home,
                         check=[[sys.executable, "-m", "py_compile", "m.py"]])
        self.assert_config(rec)
        self.assertEqual(self.ran, [], "the check ran in a tree whose configuration routes")

    def test_n279_with_no_check_the_record_is_the_same_skip(self):
        self.assert_config(self.three(check=None))

    def test_n279_three_helpers_with_no_route_still_reach_the_check(self):
        home = os.path.join(self.d, "home")
        os.makedirs(home)
        U.g(self.repo, "config", "--unset", "include.path")
        rec = self.three(ctx=self.ctx(home), home=home,
                         check=[[sys.executable, "-m", "py_compile", "m.py"]])
        self.assertEqual((rec["merged"], rec.get("skipped")), (["c1-01", "c1-02", "c1-03"], None))
        self.assertEqual(len(self.ran), 1, rec)


if __name__ == "__main__":
    unittest.main()
