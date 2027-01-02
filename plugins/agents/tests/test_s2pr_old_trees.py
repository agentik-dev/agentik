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

    def resumed(self):
        new, info = self.plan()
        (note,) = info["notes"]
        text = [x for x in CLI._resume_lines(info) if x.startswith("  s2: ")]
        self.assertEqual(len(text), 1, text)
        return new, note, text[0]

    def unread(self, tree, why):
        new, note, line = self.resumed()
        self.assertEqual(note["cut"], [])
        self.assertIn("; its old worktree %s was not read: %s" % (tree, why), note["note"])
        self.assertNotIn("\n", line)
        self.assertIn(tree, line)
        self.assertEqual(new["shards"][0]["from"], self.sha("c1-02"))    # goes on from the branch
        self.assertNotIn("old worktree", new["shards"][0]["prompt"])
        return new

    def test_a_planted_repository_at_the_old_worktrees_path_starts_nothing(self):
        self.first()
        self.cut()
        tree = self.trees[2]
        self.swap(tree)
        self.unread(tree, "the worktree's top folder")
        self.unmarked(tree)

    def test_a_link_at_the_old_worktrees_path_is_not_read(self):
        self.first()
        tree = self.trees[2]
        shutil.move(tree, tree + ".old")
        os.symlink(self.planted(), tree)
        self.unread(tree, "the worktree's top folder")
        self.unmarked(tree)

    def test_a_run_of_an_older_lane_has_no_record_and_goes_on(self):
        self.first()
        tree = self.trees[2]
        put(tree, "cut.txt")
        read = self.plan()
        os.remove(RUNS.tree_at(self.roots, "c1-02"))
        new = self.unread(tree, W.NO_RECORD)
        for key in set(new) - {"shards"}:       # nothing but the line and the paths changes
            self.assertEqual(new[key], read[0][key], key)
        self.assertEqual(new["shards"][0]["from"], read[0]["shards"][0]["from"])

    def test_the_lanes_own_worktree_is_read_as_before(self):
        self.first()
        put(self.trees[2], "left.txt")
        _new, note, _line = self.resumed()
        self.assertEqual(note["cut"], ["left.txt"])
        self.assertNotIn("not read", note["note"])

    def test_a_removed_worktree_says_nothing(self):
        self.first()
        self.git("worktree", "remove", "--force", self.trees[2])
        _new, note, _line = self.resumed()
        self.assertEqual(note["cut"], [])
        self.assertNotIn("not read", note["note"])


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

    def unread(self, tree, why):
        (found,) = self.left()
        self.assertEqual((found["run"], found["worktree"], found["paths"], found["refused"]),
                         ("c1-02", tree, [], True))
        self.assertIn(why, found["unread"])
        self.assertIn("Run no git in that folder", found["unread"])
        self.assertEqual(len(found["lines"]), 1)
        self.assertIn("worktree remove --force", found["lines"][0])
        for text in (self.status(), "\n".join(CLI.write_check(self.roots, self.lane()))):
            self.assertIn("worktree left: %s; not read: " % tree, text)
            self.assertNotIn("worktree left: %s; changed: " % tree, text)
        rows = json.loads(self.status("--json"))
        self.assertIn(why, json.dumps(rows))
        self.assertNotIn("registration_id", json.dumps(rows))
        return found

    def test_a_planted_repository_at_a_left_worktrees_path_starts_nothing(self):
        tree = self.lost_run()
        self.swap(tree)
        self.unread(tree, "the worktree's top folder")
        self.unmarked(tree)

    def test_a_run_of_an_older_lane_is_named_as_not_read_even_where_clean(self):
        tree = self.lost_run()
        self.assertEqual(self.left(), [])       # compared, read and clean
        os.remove(RUNS.tree_at(self.roots, "c1-02"))
        self.unread(tree, W.NO_RECORD)

    def test_the_lanes_own_worktree_is_read_as_before(self):
        tree = self.lost_run()
        put(tree, "half.txt")
        (found,) = self.left()
        self.assertEqual((found["worktree"], found["paths"], found["refused"]),
                         (tree, ["half.txt"], False))
        self.assertNotIn("unread", found)
        self.assertIn("worktree left: %s; changed: half.txt" % tree, self.status())

    def test_a_run_json_that_names_another_folder_or_a_record_of_its_own(self):
        """A helper's turn writes its own `run.json`: neither a worktree nor an identity it names
        there is taken for the lane's."""
        self.lost_run()
        plant = self.planted()
        path = os.path.join(self.roots.state, "runs", "c1-02", "run.json")
        rec = dict(self.run_json("c1-02"), worktree=plant)
        with open(RUNS.tree_at(self.roots, "c1-02")) as fh:
            own = json.load(fh)["ident"]
        for more in ({}, {W.IDENT: own}, {W.IDENT: dict(own, top=plant)}):
            al25.al21b.RUN.write_json(path, dict(rec, **more))
            (found,) = self.left()
            self.assertIn(W.NO_RECORD, found["unread"])
            self.unmarked(plant, control=False)
        self.unmarked(plant)


# -- review 7, F1: a folder above the worktree moved and linked -------------------------------------

class MovedTest(Planted, al25.Resume):
    """The repository's folder, or the home above it, moved and a link left at its old path, with
    no worker's code in between: the worktree is still the lane's and is read; a worktree that is
    itself replaced, by a link or otherwise, still is not."""

    lost_run, left, status = LeftTest.lost_run, LeftTest.left, LeftTest.status

    def moved(self, path):
        os.rename(path, path + "-moved")
        os.symlink(path + "-moved", path)

    def read_by_both(self, tree):
        put(tree, "cut.txt")
        new, info = self.plan()
        (note,) = info["notes"]
        self.assertEqual(note["cut"], ["cut.txt"], note["note"])
        self.assertNotIn("not read", note["note"])
        self.assertEqual(new["shards"][0]["from"], self.sha("c1-02"))
        (found,) = self.left()
        self.assertEqual((found["worktree"], found["paths"], found["refused"]),
                         (tree, ["cut.txt"], False))
        self.assertNotIn("unread", found)
        self.assertEqual(len(found["lines"]), 2)
        self.assertIn("worktree left: %s; changed: cut.txt" % tree, self.status())

    def refused_by_both(self, tree):
        """Refused, for whichever reason: these read so before the fix and after it."""
        _new, info = self.plan()
        (note,) = info["notes"]
        self.assertEqual(note["cut"], [])
        self.assertIn("; its old worktree ", note["note"])
        self.assertIn(" was not read: ", note["note"])
        (found,) = self.left()
        self.assertEqual((found["paths"], found["refused"]), ([], True))
        self.assertIn("Run no git in that folder", found["unread"])
        self.unmarked(tree, control=False)

    def test_the_repositorys_folder_moved_and_linked_is_read(self):
        tree = self.lost_run()
        self.moved(self.repo)
        self.read_by_both(tree)

    def test_the_home_moved_and_linked_is_read(self):
        tree = self.lost_run()
        self.moved(self.home)
        self.read_by_both(tree)

    def test_a_worktree_replaced_by_a_link_after_the_move_is_not_read(self):
        tree = self.lost_run()
        self.moved(self.repo)
        shutil.move(tree, tree + ".old")
        os.symlink(self.planted(), tree)
        self.refused_by_both(tree)
        self.unmarked(tree)

    def test_another_repository_at_the_old_path_is_not_read(self):
        tree = self.lost_run()
        os.rename(self.repo, self.repo + "-moved")
        shutil.copytree(self.repo + "-moved", self.repo, symlinks=True)
        self.mark = os.path.join(self.root, "mark-planted")     # the copy names the program
        self.git("config", "filter.mark.clean", "touch %s; cat" % shlex.quote(self.mark))
        put(self.repo, os.path.join(".git", "info", "attributes"), "* filter=mark\n")
        put(tree, "planted.txt")
        self.refused_by_both(tree)
        self.unmarked(tree)

    def test_a_planted_git_file_after_the_move_is_not_read(self):
        tree = self.lost_run()
        self.moved(self.repo)
        plant = self.planted()
        os.remove(os.path.join(tree, ".git"))
        put(tree, ".git", "gitdir: %s\n" % os.path.join(plant, ".git"))
        self.refused_by_both(tree)
        self.unmarked(tree)


# -- the fix of review 7, 3: `fanout diff` ----------------------------------------------------------

class DiffTest(Planted, al25.Resume):
    """Job c1, lost, both helpers committed: `fanout diff` reads each one's worktree."""

    def diff(self, *words):
        out, err = io.StringIO(), io.StringIO()
        rc = CLI.main(["fanout", "diff", "c1", *words], roots=self.roots, stdout=out, stderr=err)
        return rc, out.getvalue(), err.getvalue()

    def test_an_honest_worktree_is_diffed_byte_for_byte_as_before(self):
        self.first()
        for words in ((), ("--json",)):
            got = self.diff(*words)
            with mock.patch.object(W, "same", return_value=None):
                self.assertEqual(got, self.diff(*words))
            self.assertEqual(got[0], 0, got)
            self.assertNotIn("not read", got[1])
            self.assertIn("b.txt", got[1])

    def refused(self, tree, why):
        rc, out, err = self.diff()
        self.assertEqual((rc, err), (1, ""))
        self.assertIn("fixed.txt", out)                             # the next shard goes on
        self.assertIn("gate: agentik session gate run %s --check\n" % self.trees[1], out)
        self.assertIn("worktree left: %s; not read: %s" % (tree, why), out)
        self.assertIn("Run no git in that folder", out)
        self.assertEqual(out.count("gate: agentik session gate run"), 1)
        self.assertNotIn("b.txt", out)
        rc, out, err = self.diff("--json")
        self.assertEqual((rc, err), (1, ""))
        s1, s2 = json.loads(out)["shards"]
        self.assertNotIn("unread", s1)
        self.assertEqual((s1["files"], s1["ready"]), (["fixed.txt"], True))
        self.assertEqual((s2["files"], s2["stat"], s2["ready"], s2["gate"]), ([], [], False, None))
        self.assertIn(why, s2["unread"])
        self.assertNotIn("registration_id", out)
        if hasattr(self, "mark"):
            self.unmarked(tree, control=False)
        return s2

    def test_a_planted_repository_at_a_worktrees_path_is_not_diffed(self):
        self.first()
        self.swap(self.trees[2])
        self.refused(self.trees[2], "the worktree's top folder")
        self.unmarked(self.trees[2])

    def test_a_run_of_an_older_lane_is_not_diffed(self):
        self.first()
        os.remove(RUNS.tree_at(self.roots, "c1-02"))
        self.refused(self.trees[2], W.NO_RECORD)


# -- the fix of review 7, 4: the repository's own git folder replaced --------------------------------

class OtherGitTest(Planted, al25.Resume):
    lost_run, left, status = LeftTest.lost_run, LeftTest.left, LeftTest.status
    diff = DiffTest.diff

    def replaced(self):
        git = os.path.join(self.repo, ".git")
        os.rename(git, git + "-old")
        shutil.copytree(git + "-old", git, symlinks=True)

    def test_left_and_status_put_no_removal_line_under_it(self):
        tree = self.lost_run()
        put(tree, "half.txt")
        self.replaced()
        (found,) = self.left()
        self.assertEqual((found["paths"], found["refused"], found["lines"]), ([], True, []))
        self.assertIn("Run no git in that folder, nor in the repository before you have read its "
                      "git folder", found["unread"])
        text = self.status()
        self.assertIn("worktree left: %s; not read: " % tree, text)
        self.assertNotIn("\n  git -C", text)
        self.assertNotIn("\n  git -C", "\n".join(CLI.write_check(self.roots, self.lane())))
        rc, out, _err = self.diff()
        self.assertEqual(rc, 1)
        self.assertIn("nor in the repository before you have read its git folder", out)

    def test_the_lanes_own_git_folder_keeps_its_removal_line(self):
        tree = self.lost_run()
        self.swap(tree)
        (found,) = self.left()
        self.assertEqual(len(found["lines"]), 1)
        self.assertIn("worktree remove --force", found["lines"][0])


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

    def test_a_planted_repository_the_merged_code_left_starts_nothing(self):
        plant = self.planted()
        seen, real = [], W.git

        def git(path, *args, **k):
            if os.path.exists(os.path.join(path, "planted.txt")) and path != plant:
                seen.append((path, args[:2]))
            return real(path, *args, **k)
        with mock.patch.object(W, "git", git):
            obj = self.two('t=$(pwd) && mv "$t" "$t.old" && cp -R %s "$t"' % shlex.quote(plant))
        t = obj["trial"]
        tree = t["worktree"]
        self.assertEqual(t["merged"], ["c1-01", "c1-02"], t)
        self.assertTrue(os.path.exists(os.path.join(tree, "planted.txt")), "no swap: no case")
        self.assertEqual((t["verify"]["proof"], t["verify"]["why"]),
                         ("unverified", "refused:worktree"), t)
        self.assertEqual(t["head"], self.git("rev-parse", "c1-trial"))
        self.assertIn("the worktree's top folder %s was moved, replaced or removed" % tree,
                      t["error"])
        self.assertIn("its last commit is %s, 1 path," % t["head"][:7], t["error"])
        self.assertIn("Run no git in that folder", t["error"])
        self.assertNotIn("registration_id", json.dumps(obj))
        text = "\n".join(M.trial_lines(obj))
        self.assertIn("the worktree's top folder %s was moved" % tree, text)
        self.assertIn("git reads the configuration", text)
        self.assertEqual(seen, [], "git was started in the planted repository")
        self.unmarked(tree)

    def test_the_trials_own_worktree_is_read_as_before(self):
        obj = self.two("echo made > made.txt")
        self.assertEqual(obj["trial"]["verify"]["proof"], "verified", obj["trial"])
        self.assertNotIn("error", obj["trial"])

    def test_a_worktree_that_cannot_be_recorded_is_skipped(self):
        real = W.record

        def record(w):
            return "made-up" if w["worktree"].endswith("-trial") else real(w)
        with mock.patch.object(W, "record", record):
            t = self.two("true")["trial"]
        self.assertEqual((t["skipped"], t["error"], t["merged"]), ("worktree", "made-up", []))


# -- item 2: the record -------------------------------------------------------------------------------

class KeptTest(al25.Resume):
    def test_each_worktrees_record_is_there_before_its_turn(self):
        job = al25.J.from_obj(al25.obj({"commands": [al25.sh("true")]}, shards=2, repo=self.repo))
        RUNS.make(self.roots, job.id)
        seen = {}

        def writes(tree, n, _turn):
            path = RUNS.tree_at(self.roots, "c1-%02d" % n)
            with open(path) as fh:
                seen[n] = (json.load(fh), stat.S_IMODE(os.stat(path).st_mode),
                           os.path.dirname(path), os.path.realpath(tree))
            put(tree, "f%d.txt" % n)
        self.fan(job, writes=writes)
        self.assertEqual(sorted(seen), [1, 2])
        for got, mode, folder, tree in seen.values():
            self.assertEqual((mode, folder), (0o600, RUNS.folder(self.roots, "c1")))
            self.assertEqual((got["ident"]["top"], got["repo"]), (tree, self.repo))

    def test_it_is_in_no_other_file_and_no_output(self):
        self.first(ended=True)
        out = io.StringIO()
        for words in ([], ["--json"]):
            CLI.main(["fanout", "status", "c1"] + words, roots=self.roots, stdout=out, stderr=out)
        for text in (out.getvalue(), json.dumps(self.plan()), json.dumps(self.events),
                     repr(self.res)):
            self.assertNotIn("registration_id", text)
        held = []
        for folder, _dirs, files in os.walk(self.roots.state):
            for name in files:
                with open(os.path.join(folder, name), "rb") as fh:
                    if b"registration_id" in fh.read():
                        held.append(os.path.join(folder, name))
        self.assertEqual(sorted(held), [RUNS.tree_at(self.roots, "c1-%02d" % n) for n in (1, 2)])

    def known(self):
        w = self.run_json("c1-02")
        w.update(worktree=self.trees[2], repo=self.repo)
        return RUNS.known(self.roots, "c1-02", w)

    def edited(self, fn):
        path = RUNS.tree_at(self.roots, "c1-02")
        with open(path) as fh:
            got = json.load(fh)
        fn(got)
        os.remove(path)
        with open(path, "w") as fh:
            json.dump(got, fh)
        return self.known()

    def test_a_device_number_another_start_of_the_machine_gave_is_no_change(self):
        """A volume's device number is not kept over a restart; the folder's inode is."""
        self.first()

        def renumber(got):
            for key, _what in W.IDENT_FOLDERS:
                got["ident"][key + "_id"][0] += 7
        self.assertIsNone(W.same(self.edited(renumber)))

        def other(got):
            got["ident"]["top_id"][1] += 1
        self.assertIn("top folder", W.same(self.edited(other)))

    def test_a_record_that_is_not_this_worktrees_or_not_whole_is_none(self):
        self.first()
        self.assertIsNone(W.same(self.known()))
        for fn in (lambda g: g.update(repo="/made/up"), lambda g: g["ident"].update(top="/made/up"),
                   lambda g: g.update(ident=None), lambda g: g["ident"].update(top_id=None),
                   lambda g: g["ident"].update(common_id=[1]), lambda g: g["ident"].clear()):
            with open(RUNS.tree_at(self.roots, "c1-02"), "rb") as fh:
                whole = fh.read()
            self.assertEqual(W.same(self.edited(fn)), W.NO_RECORD)
            with open(RUNS.tree_at(self.roots, "c1-02"), "wb") as fh:
                fh.write(whole)
        path = RUNS.tree_at(self.roots, "c1-02")
        os.rename(path, path + ".real")
        os.symlink(path + ".real", path)        # a link is no file of the lane's
        self.assertEqual(W.same(self.known()), W.NO_RECORD)


class WallTest(al21.Case):
    """Who may write the record: neither the check step nor a helper's turn. The check step runs
    as the product runs it, behind the real wall; the turn's profile is `run.shard`'s."""

    def setUp(self):
        super().setUp()
        if s2pr.wall.backend() != "sandbox-exec" or not s2pr.al2.wall_starts():
            self.skipTest("sandbox-exec cannot start a wall here: the measurement stays unrun")
        # the lane's own shape: the record in the job's folder, the run's folder beside it
        self.job = self.home.mkdir("state", "fanouts", "c1")
        self.run_dir = self.home.mkdir("state", "runs", "c1-01")
        self.kept = os.path.join(self.job, os.path.basename(
            RUNS.tree_at(types.SimpleNamespace(state=self.home.path("state")), "c1-01")))
        with open(self.kept, "w") as fh:
            fh.write("the lane's\n")

    def script(self):
        k, j, r = (shlex.quote(x) for x in (self.kept, self.job, self.run_dir))
        tries = ["echo no > %s" % k, "rm -f %s" % k, "mv %s %s.old" % (k, k),
                 "mv %s %s.old" % (j, j), "echo no > %s/new" % j, "ln -f %s %s/new" % (k, j)]
        return tries, r

    def held(self, text):
        self.assertNotIn("DID", text)
        self.assertIn("control", text)
        with open(self.kept) as fh:
            self.assertEqual(fh.read(), "the lane's\n")
        self.assertEqual(os.listdir(self.job), [os.path.basename(self.kept)])

    def test_the_check_step_writes_neither_the_jobs_folder_nor_the_runs(self):
        tries, r = self.script()
        tries += ["echo no > %s/new" % r, "mv %s %s.old" % (r, r)]
        cmd = "echo x > \"$TMPDIR/c\" && echo control; " + "; ".join(
            "(%s) 2>/dev/null && echo DID-%d" % (t, i) for i, t in enumerate(tries)) + "; true"
        (rec,) = self.check_run([["/bin/sh", "-c", cmd]], wrap=s2pr.wall.wrap)
        self.assertEqual(rec["exit"], 0, rec)
        self.held(rec["tail"])
        self.assertFalse(os.path.lexists(os.path.join(self.run_dir, "new")))

    def test_a_helpers_turn_writes_its_runs_folder_and_never_the_jobs(self):
        tries, r = self.script()
        cmd = "echo x > %s/c && echo control; " % r + "; ".join(
            "(%s) 2>/dev/null && echo DID-%d" % (t, i) for i, t in enumerate(tries)) + "; true"
        argv = s2pr.wall.wrap(["/bin/sh", "-c", cmd], read=[], write=[self.run_dir, self.wt],
                              net="none", home=self.home.root)
        got = s2pr.subprocess.run(argv, capture_output=True, text=True, cwd="/", timeout=20,
                                  stdin=s2pr.subprocess.DEVNULL,
                                  env={"PATH": "/usr/bin:/bin", "HOME": self.home.root})
        self.assertEqual(got.returncode, 0, got.stderr)
        self.held(got.stdout)


if __name__ == "__main__":
    unittest.main()
