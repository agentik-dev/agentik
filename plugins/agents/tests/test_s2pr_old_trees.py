#!/usr/bin/python3
"""Row s2-sandbox-parent-rename, brief 6: no git in an old or a merged worktree that is no longer
the lane's.

Run as `python3 tests/test_s2pr_old_trees.py [Class]`. A worker's code may have had a worktree, and
three places started git in one with no comparison: `fanout resume` in the old run's, `runs.left`
and a lost job's `fanout status` (`write.lost`) in one a run left, and the trial in its own once
the merged code's check has run. Each test puts a planted repository at the worktree's path, whose
configuration names a filter that writes a marker file here, and makes the product's own call.
KeptTest holds the record that outlives the run, and WallTest who may write it.

No test starts claude, a relay or sops; every name is made up and every program is written here.
"""

import io
import json
import os
import shlex
import shutil
import stat
import sys
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al21_check_runner as al21  # noqa: E402  (the check runner's own folders)
import test_al23_overlap_trial as al23  # noqa: E402  (a job of two helpers and its trial)
import test_al25_checkpoint_resume as al25  # noqa: E402  (a job on record, and its resume)
import test_s2pr_wall_rename as s2pr  # noqa: E402  (the real wall)
from apilane import cli as CLI  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import write as W  # noqa: E402

put, edit = al25.put, al23.edit


class Planted:
    """A repository that names a program for git to start, and its marker."""

    def planted(self):
        self.mark = os.path.join(self.root, "mark-planted")
        plant = os.path.join(self.root, "plant")
        self.git("clone", "-q", "--no-hardlinks", self.repo, plant)
        self.git("config", "filter.mark.clean", "touch %s; cat" % shlex.quote(self.mark),
                 cwd=plant)
        put(plant, os.path.join(".git", "info", "attributes"), "* filter=mark\n")
        put(plant, "planted.txt")
        return plant

    def swap(self, tree):
        """The worktree moved away and the planted repository copied to its path."""
        shutil.move(tree, tree + ".old")
        shutil.copytree(self.planted(), tree, symlinks=True)

    def unmarked(self, tree, control=True):
        """No program of the planted repository ran; git started there does run it."""
        self.assertFalse(os.path.exists(self.mark), "git started the planted program")
        if control:
            W.listing(tree)
            self.assertTrue(os.path.exists(self.mark), "the plant starts no program: no case")


# -- item 3: `fanout resume` ----------------------------------------------------------------------

class ResumeTest(Planted, al25.Resume):
    def test_shown_no_program_of_a_planted_repository_is_started(self):
        self.first()
        self.cut()
        self.swap(self.trees[2])
        self.plan()
        self.unmarked(self.trees[2])


# -- item 4: what a run left ------------------------------------------------------------------------

class LeftTest(Planted, al25.Resume):
    """Job c1, lost; its second helper's `run.json` names no commit."""

    def lost_run(self):
        self.first()
        self.cut()
        path = os.path.join(self.roots.state, "runs", "c1-02", "run.json")
        rec = self.run_json("c1-02")
        rec.pop("commit")
        al25.al21b.RUN.write_json(path, rec)
        return self.trees[2]

    def test_shown_no_program_of_a_planted_repository_is_started(self):
        tree = self.lost_run()
        self.swap(tree)
        for call in (self.left, self.status):       # `runs.left`, and a lost job's row
            call()
            self.unmarked(tree, control=False)
        self.unmarked(tree)

    def left(self):
        return RUNS.left(self.roots, home=self.home, alive=al25.dead)

    def status(self, *words):
        out, err = io.StringIO(), io.StringIO()
        CLI.main(["fanout", "status", "c1", *words], roots=self.roots, stdout=out, stderr=err)
        return out.getvalue() + err.getvalue()


# -- item 5: the trial --------------------------------------------------------------------------------

class TrialTest(Planted, al23.Several):
    def two(self, script):
        """Two helpers that merge, and a check that runs `script` in the trial's worktree."""
        cmd = 'case "$(pwd)" in *-trial) %s;; esac' % script
        job = self.wjob(check={"commands": [al23.sh(cmd)]})
        _res, obj = self.run_job({1: lambda t: edit(t, "n.txt", 2, "one"),
                                  2: lambda t: edit(t, "n.txt", 9, "two")}, job=job)
        return obj

    def test_shown_no_program_of_a_planted_repository_is_started(self):
        plant = self.planted()
        tree = self.two('t=$(pwd) && mv "$t" "$t.old" && cp -R %s "$t"' % shlex.quote(plant))[
            "trial"]["worktree"]
        self.assertTrue(os.path.exists(os.path.join(tree, "planted.txt")), "no swap: no case")
        self.unmarked(tree)


if __name__ == "__main__":
    unittest.main()
