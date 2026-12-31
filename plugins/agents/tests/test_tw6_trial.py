#!/usr/bin/python3
"""Row tw6-trial: six wish-list rows of the trial merge (al23) and its events (al24).

n170 a later id `<id>-trial-NN` is no helper clash; n173 the overlap counts the patch sections it
could not read; n174 a raise that is no `Exception` in the trial keeps the record and its `left`;
n175 a failed `worktree add` that made the branch is no `taken`; n197 a raise in the check that
is no `CheckError` ends the command it started, and a fault of the view keeps the order; n202 a
raise in `fanout._trial_of` still ends the job.

Run as `python3 tests/test_tw6_trial.py [Class]`. Every repo is a throwaway in a temp folder,
every turn a stand-in, every raise a mock; no test starts the real claude. Stdlib, 3.9.
"""
import os
import sys
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al20_writers_job as al20  # noqa: E402
import test_al21b_check_step as al21b  # noqa: E402
import test_al23_overlap_trial as al23  # noqa: E402
import test_al9b_implement as al9b  # noqa: E402
from apilane import check as CHECK  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import progress as PROG  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import trial as T  # noqa: E402
from apilane import verify as V  # noqa: E402
from apilane import write as W  # noqa: E402

edit = al23.edit


def two():
    return {1: lambda t: edit(t, "n.txt", 2, "one"), 2: lambda t: edit(t, "n.txt", 9, "two")}


class World(al23.Several):
    """al23's world with the job's folder made as the verb makes it, so its events are kept."""

    def setUp(self):
        super().setUp()
        os.makedirs(RUNS.folder(self.roots, "c1"), mode=0o700)

    def job_events(self):
        got, _ = PROG.read(os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME))
        return got

    def names(self):
        return [e["event"] for e in self.job_events()]

    def live(self):
        import json
        with open(os.path.join(self.roots.state, "live", "sess-1", "c1.json")) as fh:
            return json.load(fh)


class HeldTest(World):
    """n170: the trial's run folder is no job, so `<id>-trial-NN` meets no helper rule."""

    def test_an_id_of_the_trials_name_and_a_helpers_suffix_is_not_refused(self):
        _r, obj = self.run_job(two())
        self.assertEqual(obj["trial"]["merged"], ["c1-01", "c1-02"], obj["trial"])
        self.assertNotIn("c1-trial", W.held_ids(self.roots))
        code, _f = al20.code_of(F.plan, self.wjob(1, id="c1-trial-01"), lane=self.lane(),
                                roots=self.roots, check_dirs=lambda d, home: list(d))
        self.assertIsNone(code)


class UnreadTest(World):
    """n173: a patch section whose header cannot be read is counted in the record."""

    def test_an_unread_header_is_counted_by_helper(self):
        real = T._header_path

        def header(line):
            return None if b"n.txt" in line else real(line)
        with mock.patch.object(T, "_header_path", header):
            _r, obj = self.run_job(two())
        o = obj["overlap"]
        self.assertEqual(o.get("unread"), {"c1-01": 1, "c1-02": 1}, o)
        self.assertEqual(self.file_of(obj, "n.txt")["unpaired"], ["c1-01", "c1-02"])

    def test_a_record_with_every_header_read_has_no_unread_key(self):
        _r, obj = self.run_job(two())
        self.assertNotIn("unread", obj["overlap"])


class InterruptTest(World):
    """n174: a `BaseException` in the trial keeps the record, with `left` and its lines, in the
    `trial` event, and still goes up."""

    def test_a_keyboard_interrupt_in_a_merge(self):
        def merge(rec, tree, branch, lock):
            raise KeyboardInterrupt()
        with mock.patch.object(T, "_merge_one", merge):
            with self.assertRaises(KeyboardInterrupt):
                self.run_job(two())
        ev = self.job_events()
        self.assertEqual(ev[-1]["event"], "trial", [e["event"] for e in ev])
        t = ev[-1]["trial"]
        self.assertEqual((t["error"], t["verify"]["why"], t["left"]),
                         ("error:KeyboardInterrupt", "error:KeyboardInterrupt",
                          ["worktree", "branch"]), t)
        lines = M.trial_lines({"trial": t})
        self.assertEqual(sum(1 for x in lines if x.startswith("trial left: ")), 2, lines)


class AddTest(World):
    """n175: `worktree add` that fails after git made the branch reads `worktree`, not `taken`."""

    def test_a_failed_add_that_made_the_branch(self):
        real = W.git

        def git(path, *args):
            if args[:2] == ("worktree", "add") and "c1-trial" in args:
                real(path, "branch", args[args.index("-b") + 1], args[-1])
                return 128, b"", "fatal: could not create directory: Permission denied\n"
            return real(path, *args)
        with mock.patch.object(W, "git", git):
            _r, obj = self.run_job(two())
        t = obj["trial"]
        self.assertEqual((t.get("skipped"), t["verify"]["why"], t.get("left")),
                         ("worktree", "skipped:worktree", ["branch"]), t)
        self.assertIn("Permission denied", t["error"])
        self.assertNotIn("taken", t)
        lines = M.trial_lines(obj)
        # as the lane's other `worktree` skips print: the git's refusal as the trial's error
        self.assertTrue(lines[1].startswith("trial: ended on an error:"), lines)
        self.assertTrue(lines[1].endswith("Permission denied"), lines)
        self.assertNotIn("taken", " ".join(lines))
        self.assertTrue(lines[-1].endswith("branch -D c1-trial"), lines)

    def test_a_branch_made_between_the_look_and_the_add_is_still_taken(self):
        real = W.git    # review 1 note 4: git's own "already exists" keeps the label `taken`

        def git(path, *args):
            if args[:2] == ("worktree", "add") and "c1-trial" in args:
                real(path, "branch", "c1-trial", args[-1])
            return real(path, *args)
        with mock.patch.object(W, "git", git):
            _r, obj = self.run_job(two())
        t = obj["trial"]
        self.assertEqual((t.get("skipped"), t["verify"]["why"]), ("taken", "skipped:taken"), t)
        self.assertIn("already exists", t["taken"])
        self.assertNotIn("error", t)


def raising(where, kind=RuntimeError):
    """`check.run` that starts its first command and then raises `kind`, for the after-turn
    check (`where` "turn") or for the trial's (`where` "trial") alone."""
    real = CHECK.run

    def run(commands, **kw):
        trial = os.path.basename(kw["run_dir"]).endswith(T.SUFFIX)
        if (where == "trial") != trial:
            return real(commands, **kw)
        kw["started"](1, list(commands[0]))
        raise kind("made-up")
    return run


class CheckRaiseTest(World):
    """n197: each `check.start` has its `check.end` when the check raises no `CheckError`."""

    def pairs(self, key):
        got = [(e["event"], e.get("command")) for e in self.job_events()
               if e["event"] in ("check.start", "check.end") and key(e)]
        return got

    def test_the_after_turn_check(self):
        job = self.cjob({"commands": [al21b.sh("true")]}, id="c1")
        with mock.patch.object(CHECK, "run", raising("turn")):
            self.fan(job, writes=lambda t, n, k: al9b.put(os.path.join(t, "a.txt"), "x\n"))
        got = self.pairs(lambda e: e.get("run"))
        self.assertEqual(got, [("check.start", 1), ("check.end", 1)], self.job_events())

    def test_the_trials_check(self):
        job = self.wjob(check={"commands": [al21b.sh("true")]})
        with mock.patch.object(CHECK, "run", raising("trial")):
            _r, obj = self.run_job(two(), job=job)
        self.assertEqual(obj["trial"]["verify"]["why"], "error:RuntimeError", obj["trial"])
        got = self.pairs(lambda e: e.get("trial"))
        self.assertEqual(got, [("check.start", 1), ("check.end", 1)], self.job_events())
        self.assertEqual(self.names()[-2:], ["trial", "done"])

    def test_an_interrupt_in_the_trials_check_ends_its_command_and_goes_up(self):
        job = self.wjob(check={"commands": [al21b.sh("true")]})    # review 1 F1
        with mock.patch.object(CHECK, "run", raising("trial", KeyboardInterrupt)):
            with self.assertRaises(KeyboardInterrupt):
                self.run_job(two(), job=job)
        got = self.pairs(lambda e: e.get("trial"))
        self.assertEqual(got, [("check.start", 1), ("check.end", 1)], self.job_events())
        self.assertEqual(self.names()[-1], "trial")
        self.assertEqual(self.job_events()[-1]["trial"]["error"], "error:KeyboardInterrupt")


class ViewFaultTest(unittest.TestCase):
    """n197, review 2 note 5: a fault of the view in `started(1)` keeps start 1 before end 1."""

    def test_a_fault_of_the_first_view(self):
        evs, seen = [], []
        ctx = types.SimpleNamespace(event=lambda name, **f: evs.append((name, f["command"])))

        def view(argv):
            seen.append(argv)
            if len(seen) == 1:
                raise OSError("made-up")
        started, told, raised = V.teller(ctx, "/nowhere", 1, view, trial=True)
        try:
            started(1, ["a"])
        except OSError:
            pass    # the runner swallows a fault of its callback
        started(2, ["b"])
        told([{"argv": ["a"], "exit": 0}, {"argv": ["b"], "exit": 0}])
        self.assertEqual(evs, [("check.start", 1), ("check.end", 1), ("check.start", 2),
                               ("check.end", 2)])


class TrialOfRaiseTest(World):
    """n202: a raise in `fanout._trial_of` reads as the trial's error, and the job ends."""

    def test_a_raise_before_trial_run(self):
        def merges(job, done):
            raise RuntimeError("made-up")
        with mock.patch.object(F, "_merges", merges):
            _r, obj = self.run_job(two())
        t = obj["trial"]
        self.assertEqual((t["error"], t["branch"], t["merged"]),
                         ("error:RuntimeError", "c1-trial", []), t)
        names = self.names()
        self.assertEqual(names[names.index("overlap"):], ["overlap", "trial", "done"], names)
        self.assertIsNotNone(self.live()["ended"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
