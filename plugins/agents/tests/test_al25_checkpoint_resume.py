#!/usr/bin/python3
"""Packet al25-checkpoint-resume: the job's own file (ruling 3), a shard-level `from` (5), a
checkpoint commit a round and `run.json` at each phase (2), and `fanout resume` with its money,
refusals and ids (4, 7, 9), and a resumed job's base (6).

Run as `python3 tests/test_al25_checkpoint_resume.py [Class]`. No test starts the real claude:
every repo is a throwaway in a temp folder, every turn a stand-in, every key made up, the wall a
list's copy and the probe's verdict injected. Stdlib, 3.9.
"""
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al21b_check_step as al21b  # noqa: E402  (its checks' world and stand-ins)
from apilane import argv as A  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import env as ENV  # noqa: E402
from apilane import probe as P  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import stubapi  # noqa: E402
from apilane import types as T  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import resume as RES  # noqa: E402
from apilane import write as W  # noqa: E402
from _timing import scaled  # noqa: E402

sh, put, obj = al21b.sh, al21b.put, al21b.obj
FAIL_ONCE = "test -f fixed.txt"


def mend(tree, n, turn):
    put(tree, "a.txt" if turn == 1 else "fixed.txt")


class World(al21b.Checks):
    def fan(self, job, writes=None, state="ok", cost=0.01, **kw):
        """al21b's stand-in turns, each writing `run.json` with the keys `keep` hands it, as the
        real turn does."""
        if "run_shard" in kw:
            return al21b.Checks.fan(self, job, writes=writes, state=state, cost=cost, **kw)
        self.calls, self.trees, self.prompts, self.keeps = [], {}, {}, {}

        def run_shard(shard, **k):
            n, turn = k["number"], k.get("turn") or 1
            run = "%s-%02d" % (k["fanout"], n)
            self.calls.append(("shard", n, turn))
            self.prompts[(n, turn)] = shard.prompt
            self.keeps[(n, turn)] = dict(k.get("keep") or {})
            run_dir = os.path.join(self.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            al21b.RUN.write_json(os.path.join(run_dir, "run.json"), dict(
                {"id": run, "type": shard.type, "state": "running"},
                **{x: y for x, y in (k.get("keep") or {}).items() if x in al21b.RUN.KEEP}))
            self.trees[n] = k["write"]["worktree"]
            if writes:
                writes(k["write"]["worktree"], n, turn)
            st = state(n, turn) if callable(state) else state
            c = cost(n, turn) if callable(cost) else cost
            return al21b.al9b.ShardResult(shard.label, shard.type, st, c, False, None, None, "m")
        return al21b.Checks.fan(self, job, run_shard=run_shard, **kw)

    def sha(self, ref):
        return self.git("rev-parse", ref).strip()

    def body(self, branch="c1"):
        return self.git("log", "--format=%B%x00", "main.." + branch).split("\x00")

    def side(self, name="side", rel="side.txt"):
        """A branch `name` one commit past main."""
        self.git("checkout", "-q", "-b", name)
        put(self.repo, rel)
        self.git("add", rel)
        self.git("commit", "-q", "-m", "side")
        self.git("checkout", "-q", "main")
        return self.sha(name)

    def run_json(self, run="c1-01"):
        with open(os.path.join(self.roots.state, "runs", run, "run.json")) as fh:
            return json.load(fh)


# -- ruling 3: the job's own file ---------------------------------------------------------------

class JobFileTest(World):
    def test_a_run_writes_the_job_as_read_before_the_reservation(self):
        job = self.cjob({"commands": [["true"]]}, shards=2)
        RUNS.make(self.roots, job.id)
        path = os.path.join(RUNS.folder(self.roots, job.id), "job.json")
        seen = []
        real = F.ledger.reserve

        def reserve(*a, **k):
            seen.append(os.path.exists(path))
            return real(*a, **k)
        with mock.patch.object(F.ledger, "reserve", reserve):
            self.fan(job, writes=lambda t, n, k: put(t, "f%d.txt" % n))
        self.assertEqual(seen, [True])
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path) as fh:
            got = json.load(fh)
        self.assertEqual(got, J.to_obj(job))
        self.assertEqual(J.from_obj(got), job)
        self.assertEqual(got["shards"][0]["prompt"], "do it")     # whole, before the check's words

    def test_the_detached_childs_job_is_the_same_object(self):
        job = self.cjob({"commands": [["true"]]})
        self.assertEqual(CLI.job_obj(job), J.to_obj(job))

    def test_no_folder_no_file(self):
        self.fan(self.cjob({"commands": [["true"]]}), writes=lambda t, n, k: put(t, "x.txt"))
        self.assertFalse(os.path.exists(os.path.join(RUNS.folder(self.roots, "c1"), "job.json")))


# -- ruling 5: a shard-level `from` -------------------------------------------------------------

class FromTest(World):
    def job_from(self, *refs):
        o = obj(None, shards=len(refs), repo=self.repo)
        for s, ref in zip(o["shards"], refs):
            if ref is not None:
                s["from"] = ref
        return J.from_obj(o)

    def test_a_branch_and_a_commit_each_start_their_helper(self):
        side = self.side()
        base = self.sha("main")
        res = self.fan(self.job_from("side", side[:12], None),
                       writes=lambda t, n, k: put(t, "n%d.txt" % n))
        ws = self.writes_of(res)
        self.assertEqual([w["from_sha"] for w in ws], [side, side, base])
        self.assertEqual([w["base_sha"] for w in ws], [base] * 3)
        self.assertEqual([w["from"] for w in ws], ["side", side[:12], "main"])
        self.assertEqual(self.sha("c1-01~1"), side)
        self.assertEqual([w["commit"] for w in ws], ["ok"] * 3)

    def test_a_from_that_is_no_commit_is_refused(self):
        for ref in ("nope", "0" * 40, "main~1", "-x"):
            with self.assertRaises(W.WriteError) as e:
                W.plan(self.job_from(ref), self.lane(), self.roots)
            self.assertEqual(e.exception.code, "write.from", ref)
            self.assertEqual(e.exception.fields.get("from"), ref)

    def test_a_reading_shard_holds_no_from(self):
        o = {"schema": J.SCHEMA, "budget_usd": 1.0,
             "shards": [{"type": "review", "prompt": "p", "from": "main"}]}
        with self.assertRaises(J.JobError) as e:
            J.from_obj(o)
        self.assertEqual((e.exception.code, e.exception.fields.get("field")),
                         ("job.shape", "shards[0].from"))

    def test_a_shard_from_rides_in_the_job_file(self):
        job = self.job_from("side")
        self.assertEqual(J.to_obj(job)["shards"][0]["from"], "side")
        self.assertEqual(J.from_obj(J.to_obj(job)), job)


# -- ruling 2: a checkpoint is a commit ---------------------------------------------------------

class CheckpointTest(World):
    def test_each_round_is_a_commit_that_names_it(self):
        w, v, _r = self.one({"commands": [sh(FAIL_ONCE)]}, mend)
        self.assertEqual((v["proof"], v["rounds"]), ("verified", 2), w)
        self.assertEqual(self.log(), ["c1: s1, round 2", "c1: s1, round 1"])
        bodies = [b.strip().splitlines()[-1] for b in self.body() if b.strip()]
        self.assertEqual(bodies, ["api lane implement, run c1-01, state ok, check failed",
                                  "api lane implement, run c1-01, state ok, check not run"])

    def test_a_check_runs_own_commit_names_its_round_and_run(self):
        def writes(tree, n, turn):
            put(tree, "a.txt")
        w, v, _r = self.one({"commands": [sh("test -f g.txt || echo y > g.txt")]}, writes)
        self.assertEqual(self.log(), ["c1: s1, round 1, check 1", "c1: s1, round 1"], w)
        self.assertIn("check passed", self.body()[0])

    def test_run_json_names_the_round_the_head_and_the_money(self):
        w, _v, _r = self.one({"commands": [sh(FAIL_ONCE)]}, mend)
        cp = self.run_json()["checkpoint"]
        self.assertEqual((cp["round"], cp["head"]), (2, w["head"]), cp)
        self.assertEqual(cp["cost_usd"], 0.02)
        self.assertIn("phase", cp)
        self.assertIn("at", cp)

    def test_a_kill_between_rounds_leaves_the_branch_at_round_one_and_says_so(self):
        seen = {}

        def writes(tree, n, turn):
            if turn == 2:
                seen["cp"] = self.run_json()["checkpoint"]
                seen["log"] = self.log()
            mend(tree, n, turn)
        w, _v, _r = self.one({"commands": [sh(FAIL_ONCE)]}, writes)
        self.assertEqual(seen["log"], ["c1: s1, round 1"])
        self.assertEqual((seen["cp"]["round"], seen["cp"]["head"]),
                         (2, self.sha("c1~1")), seen["cp"])

    def test_a_job_of_one_round_with_no_check_keeps_mains_message(self):
        res = self.fan(self.cjob(None), writes=lambda t, n, k: put(t, "x.txt"))
        self.assertEqual(self.writes_of(res)[0]["commit"], "ok")
        self.assertEqual(self.git("log", "--format=%B", "main..c1").strip(),
                         "c1: s1\n\napi lane implement, run c1-01, state ok")


# -- rulings 4, 7, 9: `fanout resume` -----------------------------------------------------------

def dead(*_a):
    return False


class Resume(World):
    """Job c1 of two helpers and a check of one round: s1 writes what the check needs and is
    verified, s2 does not and fails; its start.json names a process gone, so it reads lost."""

    def keyed(self):
        os.makedirs(os.path.dirname(self.roots.store), exist_ok=True)
        open(self.roots.store, "w").close()

    def first(self, ended=False, **kw):
        job = J.from_obj(obj({"commands": [sh("test -f fixed.txt")], "rounds": 1}, shards=2,
                             repo=self.repo, **kw))
        RUNS.make(self.roots, job.id)
        RUNS.write(self.roots, job.id, "start.json", {"schema": RUNS.START_SCHEMA, "id": job.id,
                                                      "pid": 1, "pid_started": "x",
                                                      "budget_usd": 3.0})
        self.res = self.fan(job, writes=lambda t, n, k: put(t, "fixed.txt" if n == 1 else
                                                            "b.txt"))
        if ended:
            RUNS.write(self.roots, job.id, "fanout.json", {"id": job.id, "rc": 1})
        return job

    def lost(self, fid, job=None):
        """A folder whose start.json names a process gone, with `job` as its job.json."""
        RUNS.make(self.roots, fid)
        RUNS.write(self.roots, fid, "start.json", {"id": fid, "pid": 1, "pid_started": "x"})
        if job is not None:
            RUNS.write(self.roots, fid, "job.json", job)

    def plan(self, fid="c1", **kw):
        return RES.plan(self.roots, fid, alive=kw.pop("alive", dead), **kw)

    def cut(self, run="c1-02", grant=1.0):
        """The records a kill in the helper's turn leaves: `run.json` reads `running` at its
        grant, and the job's events hold no `shard.end` for it."""
        path = os.path.join(self.roots.state, "runs", run, "run.json")
        rec = self.run_json(run)
        rec.update(state="running", grant_usd=grant)
        rec.pop("cost_usd", None)
        al21b.RUN.write_json(path, rec)
        self.events_edit(lambda e: None if (e["event"], e.get("run")) == ("shard.end", run)
                         else e)

    def events_edit(self, fn, fid="c1"):
        """The job's events.jsonl, each event through `fn` (None drops it)."""
        path = os.path.join(RUNS.folder(self.roots, fid), "events.jsonl")
        with open(path) as fh:
            evs = [fn(json.loads(x)) for x in fh if x.strip()]
        with open(path, "w") as fh:
            fh.write("".join(json.dumps(e) + "\n" for e in evs if e is not None))

    def verified(self, *runs):
        """The job's own `shard.end` of each run reads verified."""
        def go(e):
            if e["event"] == "shard.end" and e.get("run") in runs:
                e["record"]["write"]["verify"] = dict(e["record"]["write"]["verify"],
                                                      proof="verified")
            return e
        self.events_edit(go)


class ResumeTest(Resume):
    def test_a_job_killed_between_rounds_resumes_from_its_checkpoint(self):
        self.first()
        tip = self.sha("c1-02")
        new, info = self.plan()
        self.assertEqual(new["id"], "c1-r2")
        self.assertEqual([s["label"] for s in new["shards"]], ["s2"])
        s = new["shards"][0]
        self.assertEqual((s["from"], s["type"]), (tip, "implement"))
        self.assertTrue(s["prompt"].startswith("do it\n\n---\nThe lane resumes"), s["prompt"])
        self.assertIn("b.txt", s["prompt"])
        self.assertIn("The last check failed", s["prompt"])
        self.assertIn(json.dumps(sh("test -f fixed.txt")), s["prompt"])
        self.assertEqual(new["budget_usd"], 2.98)
        self.assertEqual([k["label"] for k in info["kept"]], ["s1"])
        self.assertEqual(new["resume"], {"from": "c1", "first": "c1", "base": self.sha("main"),
                                         "kept": ["c1-01"], "labels": ["s1"],
                                         "order": ["s1", "s2"]})
        self.assertEqual(new["check"]["commands"], [sh("test -f fixed.txt")])
        job = J.from_obj(new)
        self.assertEqual(J.to_obj(job), new)

    def test_the_resumed_job_runs_from_the_old_branch_against_the_first_base(self):
        self.first()
        tip, base = self.sha("c1-02"), self.sha("main")
        new, _i = self.plan()
        res = self.fan(J.from_obj(new), writes=lambda t, n, k: put(t, "fixed.txt"))
        w = self.writes_of(res)[0]
        self.assertEqual((w["branch"], w["from_sha"], w["base_sha"]), ("c1-r2", tip, base))
        self.assertEqual(w["verify"]["proof"], "verified", w)
        self.assertEqual(self.sha("c1-r2~1"), tip)

    def test_a_job_killed_in_a_turn_names_the_cut_paths_and_commits_nothing_there(self):
        self.first()
        self.cut()
        old = self.trees[2]
        put(old, "cut.txt")
        tip = self.sha("c1-02")
        new, info = self.plan()
        self.assertEqual(info["notes"][0]["cut"], ["cut.txt"])
        self.assertIn("cut.txt", new["shards"][0]["prompt"])
        self.assertEqual(new["budget_usd"], round(3.0 - 0.01 - 1.0, 6))     # the cut turn's grant
        self.assertEqual(self.sha("c1-02"), tip)
        self.assertIn("cut.txt", self.git("-C", old, "status", "--porcelain"))

    def test_a_verified_helper_is_kept_and_every_helper_kept_is_done(self):
        self.first()
        self.verified("c1-01", "c1-02")
        with self.assertRaises(RES.ResumeError) as e:
            self.plan()
        self.assertEqual(e.exception.code, "resume.done")

    def test_a_running_job_and_one_whose_resume_runs_are_live(self):
        self.first()
        with self.assertRaises(RES.ResumeError) as e:
            self.plan(alive=lambda *a: True)
        self.assertEqual(e.exception.code, "resume.live")
        RUNS.make(self.roots, "c1-r2")
        RUNS.write(self.roots, "c1-r2", "start.json", {"id": "c1-r2", "pid": 2,
                                                       "pid_started": "y"})
        RES.mark(self.roots, "c1", "c1-r2")
        self.assertEqual(RUNS.read(self.roots, "c1")["start"]["resumed_as"], "c1-r2")
        with self.assertRaises(RES.ResumeError) as e:
            self.plan(alive=lambda pid, st: pid == 2)
        self.assertEqual(e.exception.fields["running"], "c1-r2")
        self.assertEqual(self.plan()[0]["id"], "c1-r3")     # ended, and -r2 is held

    def test_a_lane_killed_outright_reads_lost_and_resumes_from_the_last_round(self):
        """Ruling 10: no fanout.json, a start.json whose process is gone; with
        test_a_job_killed_between_rounds_resumes_from_its_checkpoint and CheckpointTest's
        test_a_kill_between_rounds_leaves_the_branch_at_round_one_and_says_so."""
        self.first()
        run = RUNS.read(self.roots, "c1")
        self.assertEqual((run.get("end"), RUNS.state(run, dead)), (None, "lost"))
        cp = self.run_json("c1-02")["checkpoint"]
        self.assertEqual((cp["round"], cp["head"]), (1, self.sha("c1-02")))
        new, _i = self.plan()
        self.assertEqual(new["shards"][0]["from"], cp["head"])

    def test_an_ended_job_keeps_its_end_when_marked(self):
        self.first(ended=True)
        RES.mark(self.roots, "c1", "c1-r2")
        run = RUNS.read(self.roots, "c1")
        self.assertEqual((run["end"]["resumed_as"], RUNS.state(run, dead)), ("c1-r2", "ended"))

    def test_a_resume_of_a_resume_names_from_the_first_id(self):
        self.first()
        new, _i = self.plan()
        self.lost(new["id"], new)
        self.assertEqual(self.plan(new["id"])[0]["id"], "c1-r3")
        self.assertEqual(self.plan(new["id"])[0]["resume"]["first"], "c1")

    def test_a_deleted_branch_starts_from_the_base(self):
        self.first()
        self.git("worktree", "remove", "--force", self.trees[2])
        self.git("branch", "-D", "c1-02")
        new, info = self.plan()
        self.assertNotIn("from", new["shards"][0])
        self.assertIn("is gone", info["notes"][0]["note"])
        self.assertIn("starts at the job's base", new["shards"][0]["prompt"])

    def test_a_merged_branch_starts_from_the_base(self):
        self.first()
        self.git("merge", "-q", "--no-edit", "c1-02")
        new, info = self.plan()
        self.assertNotIn("from", new["shards"][0])
        self.assertIn("is merged", info["notes"][0]["note"])

    def test_only_with_a_prompt_file_is_that_helper_alone(self):
        self.first()
        new, _i = self.plan(only="s1", prompt="the next step")
        self.assertEqual([s["label"] for s in new["shards"]], ["s1"])
        self.assertTrue(new["shards"][0]["prompt"].startswith("the next step\n\n---\n"))
        self.assertEqual(new["shards"][0]["from"], self.sha("c1-01"))

    def test_paths_left_uncommitted_are_named_whatever_the_records_state(self):
        """Review 1 note 2: a kill after the turn and before its commit leaves `run.json` past
        `running`; the paths in the old worktree are named all the same, by name only."""
        self.first()
        self.assertNotEqual(self.run_json("c1-02").get("state"), "running")
        put(self.trees[2], "left.txt")
        new, info = self.plan()
        self.assertEqual(info["notes"][0]["cut"], ["left.txt"])
        self.assertIn("uncommitted in its old worktree; none of that is here.\nThe paths it left "
                      "uncommitted are in the block below", new["shards"][0]["prompt"])
        self.assertIn("\n```\nleft.txt\n```", new["shards"][0]["prompt"])    # tw7: fenced (n212)

    def test_only_of_a_label_two_helpers_share_is_refused(self):
        """Review 1 note 4: `--only` names one helper (ruling 4's "that helper alone")."""
        self.first()
        path = os.path.join(RUNS.folder(self.roots, "c1"), "job.json")
        with open(path) as fh:
            o = json.load(fh)
        o["shards"][1]["label"] = "s1"
        RUNS.write(self.roots, "c1", "job.json", o)
        with self.assertRaises(RES.ResumeError) as e:
            self.plan(only="s1", prompt="the next step")
        self.assertEqual(e.exception.code, "resume.only")
        from apilane import messages
        self.assertIn("2 helpers of job c1 share the label s1", messages.say(
            e.exception.code, **e.exception.fields))

    def test_a_budget_replaces_the_default(self):
        self.first()
        self.assertEqual(self.plan(budget_usd=1.5)[0]["budget_usd"], 1.5)

    def test_an_id_with_no_job_file_reads_run_path(self):
        self.lost("c9")
        with self.assertRaises(RUNS.RunError) as e:
            self.plan("c9")
        self.assertEqual(e.exception.code, "run.path")


# -- ruling 10: a full disk, a lane killed outright ---------------------------------------------

class DiskTest(World):
    """Two writers; helper 1's turn writes `run.json` as `running`, then one of its records cannot
    be written. The record writes are the turn's own (`run._write`) against a folder where a file
    goes, as NICE n196 and n205 reproduced them; helper 2 goes on."""

    def go(self, fault, check=None):
        job = J.from_obj(obj(check, shards=2, repo=self.repo))

        def run_shard(shard, **k):
            n = k["number"]
            run = "%s-%02d" % (k["fanout"], n)
            run_dir = os.path.join(self.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            al21b.RUN.write_json(os.path.join(run_dir, "run.json"),
                                  {"id": run, "type": shard.type, "state": "running"})
            put(k["write"]["worktree"], "f%d.txt" % n)
            if n == 1:
                fault(run_dir)
            return al21b.al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None,
                                          None, "m")
        return self.fan(job, run_shard=run_shard)

    def check_helper_one(self, res):
        states = [(r.state, r.reason) for r in res.shards]
        self.assertEqual(states[0], ("failed", "error:OSError"))
        self.assertEqual(states[1][0], "ok")
        self.assertEqual(res.write[1]["commit"], "ok")
        rec = self.run_json("c1-01")
        self.assertNotEqual(rec.get("state"), "running", rec)
        self.assertEqual(self.ledger_day(), round(res.spent_usd, 6))

    def ledger_day(self):
        from apilane import ledger
        return round(ledger.day(self.roots)["sum_usd"], 6)

    def test_a_folder_at_a_records_path_fails_that_helper_alone(self):
        def fault(run_dir):
            os.mkdir(os.path.join(run_dir, "stderr.txt"))
            al21b.RUN._write(os.path.join(run_dir, "stderr.txt"), b"x")
        self.check_helper_one(self.go(fault))

    def test_a_folder_at_the_tmp_name_fails_it_and_run_json_still_ends(self):
        from apilane import fs
        stage = fs.staging_path

        def fault(run_dir):
            path = os.path.join(run_dir, "run.json")
            blocked = stage(path)
            os.mkdir(blocked)
            with mock.patch.object(fs, "staging_path", lambda p: blocked if p == path else stage(p)):
                al21b.RUN.write_json(path, {"state": "running", "id": "c1-01"})
        self.check_helper_one(self.go(fault))

    def test_a_fault_of_the_events_write_fails_it(self):
        def fault(run_dir):     # the turn's own events write (`run._append`) on a descriptor
            fd = os.open(os.path.join(run_dir, "events-1.jsonl"), os.O_RDONLY | os.O_CREAT,
                         0o600)    # that takes no write
            try:
                al21b.RUN._append(fd, b"{}\n")
            finally:
                os.close(fd)
        self.check_helper_one(self.go(fault, {"commands": [sh("true")], "rounds": 1}))

    def test_any_other_fault_of_a_turn_keeps_its_types_name_as_at_main(self):
        """Review 1 B7: `error:OSError` is a record's write alone."""
        def fault(run_dir):
            open(os.path.join(run_dir, "nowhere", "claude"))
        res = self.go(fault)
        self.assertEqual((res.shards[0].state, res.shards[0].reason),
                         ("failed", "error:FileNotFoundError"))
        self.assertEqual(res.shards[1].state, "ok")

    def test_a_reader_whose_turn_raises_keeps_the_faults_name(self):
        """probe_main's fifth case: a reading job whose turn raises FileNotFoundError."""
        o = obj(None, kind="review")
        o.pop("repo")

        def run_shard(shard, **k):
            raise FileNotFoundError(2, "no such file", "/nowhere/claude")
        res = self.fan(J.from_obj(o), run_shard=run_shard)
        self.assertEqual([(r.state, r.reason) for r in res.shards],
                         [("failed", "error:FileNotFoundError")])

    def test_a_settle_that_cannot_run_leaves_the_day_counting_the_job_whole(self):
        from apilane import ledger
        with mock.patch.object(ledger, "settle", side_effect=OSError(28, "full")):
            with self.assertRaises(OSError):
                self.go(lambda run_dir: None)
        self.assertEqual(self.ledger_day(), 3.0)


# -- ruling 6: a resumed job's base, overlap and trial ------------------------------------------

TRIAL_CHECK = ('case "$(pwd)" in *-trial) test -f f1.txt -a -f f2.txt -a -f f3.txt;; '
               '*) ls g*.txt;; esac')


class BaseTest(Resume):
    def test_the_overlap_and_trial_are_against_the_first_base_with_the_kept_merged(self):
        """Three writers and a job-level check: s1 verified, s2 and s3 not; the resumed job's
        overlap and trial are taken against the first base, its trial merges c1-01 between
        nothing and the new helpers in the first job's order, and its check sees all three."""
        job = J.from_obj(obj({"commands": [sh(TRIAL_CHECK)], "rounds": 1}, shards=3,
                             repo=self.repo))
        RUNS.make(self.roots, job.id)
        RUNS.write(self.roots, job.id, "start.json", {"id": job.id, "pid": 1,
                                                      "pid_started": "x", "budget_usd": 3.0})

        def first(t, n, k):
            put(t, "f%d.txt" % n)
            if n == 1:
                put(t, "g1.txt")
        self.fan(job, writes=first)
        base = self.sha("main")
        self.git("commit", "-q", "--allow-empty", "-m", "main moves on")
        new, _i = self.plan()
        self.assertEqual([s["label"] for s in new["shards"]], ["s2", "s3"])
        rjob = J.from_obj(new)
        res = self.fan(rjob, writes=lambda t, n, k: put(t, "g%d.txt" % (n + 1)))
        self.assertEqual([w["verify"]["proof"] for w in res.write], ["verified"] * 2)
        self.assertEqual(res.overlap["helpers"], ["c1-r2-01", "c1-r2-02"])
        self.assertEqual(self.git("merge-base", "c1-r2-01", "c1-01").strip(), base)
        t = res.trial
        self.assertEqual((t["branch"], t["from_sha"]), ("c1-r2-trial", base), t)
        self.assertEqual(t["merged"], ["c1-01", "c1-r2-01", "c1-r2-02"], t)
        self.assertEqual((t["conflicts"], t["untried"]), ([], []))
        self.assertEqual(t["verify"]["proof"], "verified", t)
        for f in ("f1.txt", "f2.txt", "f3.txt"):
            self.git("cat-file", "-e", "c1-r2-trial:" + f)
        self.assertEqual(F._merges(rjob, []), [{"branch": "c1-01"}])

    def test_the_trial_order_is_the_first_jobs(self):
        res = {"from": "c1", "first": "c1", "base": "0" * 40, "kept": ["c1-02"],
               "labels": ["s2"], "order": ["s1", "s2", "s3"]}
        job = J.from_obj(obj(None, shards=2, repo=self.repo, id="c1-r2", resume=res))

        class S:
            def __init__(self, label):
                self.shard = J.Shard(label, "implement", "p")
        done = [(S("s1"), {"branch": "c1-r2-01"}), (S("s3"), {"branch": "c1-r2-02"})]
        self.assertEqual([h["branch"] for h in F._merges(job, done)],
                         ["c1-r2-01", "c1-02", "c1-r2-02"])


class JsonTest(Resume):
    def main(self, *argv, alive=False, lane=None, child=None):
        out, err = io.StringIO(), io.StringIO()
        parts = CLI.Parts()     # the lane's own parts, but whether a process is alive
        parts.alive, parts.wall_backend = (lambda pid, started: alive), (lambda: "test")
        with mock.patch.object(CLI, "agents_cli", None), \
                mock.patch("apilane.config.lane", lambda *a, **k: lane or self.lane()):
            rc = CLI.main(["fanout", "resume"] + list(argv), roots=self.roots, parts=parts,
                          stdout=out, stderr=err, **({"child": child} if child else {}))
        return rc, out.getvalue().splitlines(), err.getvalue()

    def unmarked(self):
        run = RUNS.read(self.roots, "c1")
        return "resumed_as" not in (run.get("start") or {}) and \
            "resumed_as" not in (run.get("end") or {})

    def test_the_days_ceiling_refuses_a_resume_and_the_old_record_is_unmarked(self):
        self.first()
        rc, lines, _e = self.main("c1", "--yes", "--json", lane=self.lane(max_day_usd=1.0))
        self.assertEqual((rc, len(lines), json.loads(lines[0])["code"]), (2, 1, "budget.day"))
        self.assertTrue(self.unmarked())
        self.assertFalse(os.path.isdir(RUNS.folder(self.roots, "c1-r2")))

    def test_a_budget_left_under_the_need_is_its_own_refusal(self):
        self.first()
        self.cut(grant=2.99)
        rc, lines, err = self.main("c1", "--yes", "--json")
        got = json.loads(lines[0])
        self.assertEqual((rc, len(lines), got["code"]), (2, 1, "resume.budget"))
        self.assertIn("--budget-usd", err)
        self.assertIn("$0.00", err)
        self.assertTrue(self.unmarked())
        rc, _l, err = self.main("c1", "--dry-run", "--budget-usd", "2")
        self.assertEqual(rc, 0, err)

    def test_a_dry_run_prints_the_plan_and_reserves_nothing(self):
        self.first()
        rc, lines, err = self.main("c1", "--dry-run")
        self.assertEqual(rc, 0, err)
        self.assertTrue(any(x.startswith("resume: from job c1 (first c1)") for x in lines), lines)
        self.assertIn("  kept: s1 (c1-01)", lines)
        self.keyed()      # al26 build 2: with no key the plan refuses
        rc, lines, err = self.main("c1", "--dry-run", "--json")
        self.assertEqual((rc, len(lines)), (0, 1), err)
        got = json.loads(lines[0])
        self.assertEqual((got["plan"]["id"], got["plan"]["resume"]["from"]), ("c1-r2", "c1"))
        self.assertTrue(self.unmarked())
        self.assertFalse(os.path.isdir(RUNS.folder(self.roots, "c1-r2")))
        from apilane import write as W2
        self.assertNotIn("c1-r2", {h.lower() for h in W2.held_ids(self.roots)})

    def test_a_detached_resume_hands_the_resumed_job_to_its_child(self):
        self.first()
        took = os.path.join(self.root, "child-stdin.json")
        child = ["/bin/sh", "-c", 'cat > "$0"; exit 0', took]
        rc, _l, err = self.main("c1", "--yes", "--detach", child=child)
        with open(took) as fh:
            got = json.load(fh)
        self.assertEqual((got["id"], got["resume"]["from"], got["resume"]["kept"]),
                         ("c1-r2", "c1", ["c1-01"]), err)
        # review 1 B2 (`probe_detach.py`): a child that ends before its start.json marks nothing
        self.assertEqual(rc, 2, err)
        self.assertTrue(self.unmarked())
        self.assertFalse(os.path.isdir(RUNS.folder(self.roots, "c1-r2")))
        self.assertEqual(self.plan()[0]["id"], "c1-r2")

    def test_done_live_and_usage_each_answer_one_object(self):
        self.first()
        self.verified("c1-01", "c1-02")
        rc, lines, _e = self.main("c1", "--json")
        self.assertEqual((rc, len(lines), json.loads(lines[0])["code"]), (0, 1, "resume.done"))
        self.assertEqual(json.loads(lines[0])["schema"], CLI.ERROR_SCHEMA)
        rc, lines, _e = self.main("c1", "--json", alive=True)
        self.assertEqual((rc, len(lines), json.loads(lines[0])["code"]), (2, 1, "resume.live"))
        rc, lines, _e = self.main("c1", "--only", "s1", "--json")
        self.assertEqual((rc, json.loads(lines[0])["code"]), (2, "lane.usage"))

    def test_only_of_a_shared_label_answers_one_object(self):
        """Review 1 note 4, under `--json`."""
        self.first()
        o = RUNS.read_own(os.path.join(RUNS.folder(self.roots, "c1"), "job.json"))
        o["shards"][1]["label"] = "s1"
        RUNS.write(self.roots, "c1", "job.json", o)
        brief = os.path.join(self.roots.home, "brief.txt")
        with open(brief, "w") as fh:
            fh.write("the next step\n")
        rc, lines, _e = self.main("c1", "--only", "s1", "--prompt-file", brief, "--json")
        self.assertEqual((rc, len(lines), json.loads(lines[0])["code"]), (2, 1, "resume.only"))


def bounded(test, fn, unblock, sec=1.0):
    """fn()'s answer, or the test failed where it waits past `sec` (the FIFO is then opened for
    writing, so no thread is left behind)."""
    import threading
    box = {}

    def go():
        try:
            box["got"] = fn()
        except Exception as e:  # noqa: BLE001
            box["got"] = e
    th = threading.Thread(target=go, daemon=True)
    th.start()
    th.join(sec)
    if th.is_alive():
        unblock()
        th.join(scaled(5))
        test.fail("waited past %s s on a FIFO" % sec)
    return box.get("got")


def poke(path):
    def go():
        try:
            os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
    return go


class OwnRecordsTest(Resume):
    """Review 1 B3 (`probe_resume.py attack`, `only`): the old job's files are read as
    `runs.read_own` reads, kept is the job's own word, and repo, worktree and branch the job's."""
    main = JsonTest.main

    def fifo(self, path):
        if os.path.lexists(path):
            os.unlink(path)
        os.mkfifo(path)
        return path

    def test_a_fifo_at_any_file_of_the_old_job_is_answered_at_once(self):
        self.first()
        folder = RUNS.folder(self.roots, "c1")
        for name in ("run.json", "start.json", "fanout.json", "events.jsonl"):
            path = os.path.join(self.roots.state, "runs", "c1-02", name) \
                if name == "run.json" else os.path.join(folder, name)
            was = None
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    was = fh.read()
            self.fifo(path)
            got = bounded(self, lambda: self.plan()[0], poke(path))
            self.assertIsInstance(got, (dict, Exception), name)
            os.unlink(path)
            if was is not None:
                with open(path, "wb") as fh:
                    fh.write(was)
        path = self.fifo(os.path.join(folder, "job.json"))
        got = bounded(self, self.plan, poke(path))
        self.assertEqual(getattr(got, "code", got), "run.path")

    def test_a_prompt_file_that_is_a_fifo_or_a_folder_is_refused_at_once(self):
        self.first()
        self.keyed()      # al26 build 2: with no key the plan refuses
        fifo = self.fifo(os.path.join(self.root, "brief.fifo"))
        for pf in (fifo, self.root):
            rc, lines, _e = bounded(self, lambda: self.main(
                "c1", "--only", "s2", "--prompt-file", pf, "--dry-run", "--json"), poke(fifo))
            self.assertEqual((rc, json.loads(lines[0])["code"]), (2, "job.shape"), pf)
        real = os.path.join(self.root, "brief.txt")
        put(self.root, "brief.txt")
        os.symlink(real, real + ".link")
        rc, lines, err = self.main("c1", "--only", "s2", "--prompt-file", real + ".link",
                                   "--dry-run", "--json")
        self.assertEqual(rc, 0, err)

    def test_a_run_json_alone_keeps_no_one_a_link_to_one_outside_neither(self):
        self.first()
        path = os.path.join(self.roots.state, "runs", "c1-02", "run.json")
        rec = dict(self.run_json("c1-02"), state="ok")
        rec["verify"] = dict(rec["verify"], proof="verified")
        al21b.RUN.write_json(path, rec)
        self.assertEqual([k["label"] for k in self.plan()[1]["kept"]], ["s1"])
        outside = os.path.join(self.root, "outside.json")
        al21b.RUN.write_json(outside, rec)
        os.unlink(path)
        os.symlink(outside, path)
        new, info = self.plan()
        self.assertEqual(([k["label"] for k in info["kept"]], [s["label"] for s in new["shards"]]),
                         (["s1"], ["s2"]))

    def test_a_record_naming_a_repo_worktree_or_branch_outside_moves_nothing(self):
        self.first()
        other = os.path.join(self.root, "other")
        os.mkdir(other)
        self.git("-C", other, "init", "-q")
        put(other, "OTHERREPO-NAME.txt")
        path = os.path.join(self.roots.state, "runs", "c1-02", "run.json")
        al21b.RUN.write_json(path, dict(self.run_json("c1-02"), state="running", repo=other,
                                         worktree=other, branch="c1-01"))
        new, info = self.plan()
        s = new["shards"][0]
        self.assertNotIn("OTHERREPO-NAME", s["prompt"])
        self.assertEqual(info["notes"][0]["cut"], [])
        self.assertEqual(s["from"], self.sha("c1-02"))
        self.assertNotEqual(s["from"], self.sha("c1-01"))

    def test_a_job_json_that_is_a_link_is_not_followed(self):
        self.first()
        jp = os.path.join(RUNS.folder(self.roots, "c1"), "job.json")
        outside = os.path.join(self.root, "job.json")
        os.rename(jp, outside)
        os.symlink(outside, jp)
        with self.assertRaises(RUNS.RunError) as e:
            self.plan()
        self.assertEqual(e.exception.code, "run.path")


class MarkTest(Resume):
    """Review 1 B2 and note 9 (`probe_resume.py mark`, `race`): the old record is marked at the
    new job's reservation, never before, and a folder `<first>-rN` starting blocks a second."""
    unmarked = JsonTest.unmarked

    def main(self, *argv, run=None, **parts_kw):
        out, err = io.StringIO(), io.StringIO()
        parts = CLI.Parts()
        parts.alive, parts.wall_backend = (lambda pid, started: False), (lambda: "test")
        parts.find_claude = lambda: "/bin/false"
        parts.probe_ensure = lambda **k: {"ok": True, "restricted": None}
        if run is not None:
            parts.run = run
        with mock.patch.object(CLI, "agents_cli", None), \
                mock.patch("apilane.config.lane", lambda *a, **k: self.lane()):
            rc = CLI.main(["fanout", "resume"] + list(argv), roots=self.roots, parts=parts,
                          stdout=out, stderr=err)
        return rc, out.getvalue().splitlines(), err.getvalue()

    def test_a_refusal_after_the_new_folder_leaves_the_old_record_unmarked(self):
        self.first()
        os.unlink(self.roots.store) if os.path.exists(self.roots.store) else None
        rc, lines, err = self.main("c1", "--yes", "--json")
        self.assertEqual(rc, 2, err)
        self.assertIn(json.loads(lines[0])["code"], ("key.none", "check.unproved"))
        self.assertTrue(self.unmarked())
        self.assertFalse(os.path.isdir(RUNS.folder(self.roots, "c1-r2")))
        self.assertEqual(Resume.plan(self)[0]["id"], "c1-r2")

    def test_the_reservation_marks_the_old_record_where_start_json_is_written(self):
        self.first()
        seen = []

        def run(job, emit=None, **k):
            seen.append(self.unmarked())
            emit("plan", plan={})
            emit("reserved", fanout=job.id, budget_usd=job.budget_usd, day_sum_usd=0.0)
            seen.append(RUNS.read(self.roots, "c1")["start"].get("resumed_as"))
            seen.append(RUNS.read(self.roots, job.id)["start"]["resumed_from"])
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.main("c1", "--yes", "--json", run=run)
        self.assertEqual(seen, [True, "c1-r2", "c1"])

    def test_a_second_resume_while_the_first_holds_its_folder_is_live(self):
        self.first()
        RUNS.make(self.roots, "c1-r2")      # made, not reserved, not marked
        with self.assertRaises(RES.ResumeError) as e:
            Resume.plan(self)
        self.assertEqual((e.exception.code, e.exception.fields["running"]), ("resume.live", "c1-r2"))
        rc, lines, _e = self.main("c1", "--dry-run", "--json")
        self.assertEqual((rc, json.loads(lines[0])["code"]), (2, "resume.live"))


class KillTest(Resume):
    """Review 1 B5 and B4 (`probe_kill.py turn2`): a lane killed in helper 2's second turn, its
    records as the kill leaves them: no `shard.end` for it and none of its events after round
    1's check, `run.json` still `running` with its checkpoint at round 2's turn, round 1 alone on
    its branch, the check's log as round 1 wrote it."""

    def killed(self):
        job = J.from_obj(obj({"commands": [sh("printf NO-%s-SAID CHECK; test -f fixed.txt")],
                              "rounds": 2}, shards=2, repo=self.repo))
        RUNS.make(self.roots, job.id)
        RUNS.write(self.roots, job.id, "start.json", {"schema": RUNS.START_SCHEMA, "id": job.id,
                                                      "pid": 1, "pid_started": "x",
                                                      "budget_usd": 3.0})
        self.fan(job, writes=lambda t, n, k: put(t, "fixed.txt" if n == 1 else "a.txt")
                 if k == 1 else None)
        cut = {}

        def go(e):
            if e.get("run") == "c1-02" and "n" in cut or e["event"] in ("trial", "done"):
                return None
            if (e["event"], e.get("run")) == ("check.end", "c1-02"):
                cut["n"] = e["n"]
            return e
        self.events_edit(go)
        path = os.path.join(self.roots.state, "runs", "c1-02", "run.json")
        rec = self.run_json("c1-02")
        for k in ("verify", "cost_usd"):
            rec.pop(k, None)
        rec.update(state="running", grant_usd=1.0, checkpoint=dict(
            rec["checkpoint"], phase="turn", round=2, head=self.sha("c1-02")))
        al21b.RUN.write_json(path, rec)
        return self.plan()

    def test_a_kill_between_rounds_puts_the_last_failing_check_in_the_prompt(self):
        new, _i = self.killed()
        p = new["shards"][0]["prompt"]
        self.assertEqual(new["shards"][0]["from"], self.sha("c1-02"))
        self.assertIn("The last check failed: %s exited 1." % json.dumps(
            sh("printf NO-%s-SAID CHECK; test -f fixed.txt")), p)
        self.assertIn("NO-CHECK-SAID", p.split("The last check failed")[1])
        self.assertNotIn("tail", self.run_json("c1-02").get("checkpoint") or {})

    def test_a_cut_turns_round_is_no_round_made(self):
        new, _i = self.killed()
        self.assertIn("after 1 round already made", new["shards"][0]["prompt"])


class TellTest(Resume):
    """Ruling 11: `next` names the resume where a helper is not kept; `--help` names the verb."""

    def test_next_names_the_resume_of_a_helper_not_verified_alone(self):
        self.first()
        hs = [RUNS.helper(self.roots, {"run": r, "write": self.run_json(r)})
              for r in ("c1-01", "c1-02")]
        self.assertNotIn("agentik agents fanout resume c1", hs[0]["next"])
        self.assertEqual(hs[1]["next"][-1], "agentik agents fanout resume c1", hs[1]["next"])

    def test_the_help_names_the_verb_its_flags_and_what_is_kept(self):
        from apilane import messages as M
        h = M.say("fanout.help")
        for word in ("fanout resume ID [--budget-usd N] [--only LABEL --prompt-file FILE]",
                     "[--detach] [--dry-run]", "is kept", "last whole round", "--budget-usd"):
            self.assertIn(word, h)


class IdTest(Resume):
    def test_an_id_past_55_characters_is_not_resumed(self):
        jid = "j" * 56
        self.lost(jid, dict(obj(None, repo=self.repo), id=jid))
        with self.assertRaises(RES.ResumeError) as e:
            self.plan(jid)
        self.assertEqual(e.exception.code, "job.id")

    def test_a_first_id_of_55_resumes_as_r2_then_r3_and_56_is_job_id(self):
        """Review 1 B6: the bound reads the first job's id (`job.named`), as ruling 4's `-r3`."""
        jid = "k" * 55
        self.first(id=jid)
        new, _i = self.plan(jid)
        self.assertEqual(new["id"], jid + "-r2")
        self.lost(new["id"], new)
        nxt, _i = self.plan(new["id"])
        self.assertEqual((nxt["id"], nxt["resume"]["first"]), (jid + "-r3", jid))
        far = "j" * 56
        res = {"from": far, "first": far, "base": "0" * 40, "kept": []}
        self.lost(far + "-r2", dict(obj(None, repo=self.repo, id=far + "-r2", resume=res)))
        with self.assertRaises(RES.ResumeError) as e:
            self.plan(far + "-r2")
        self.assertEqual(e.exception.code, "job.id")

    def test_an_id_ending_rN_of_another_job_is_refused_but_its_own_resume(self):
        self.first()
        mine = J.from_obj(obj(None, repo=self.repo, id="c1-r2"))
        self.assertIn("resume of job c1", W.helper_clash(mine, self.roots))
        res = {"from": "c1", "first": "c1", "base": self.sha("main"), "kept": []}
        self.assertIsNone(W.helper_clash(J.from_obj(obj(None, repo=self.repo, id="c1-r2",
                                                        resume=res)), self.roots))

    def test_a_resumed_job_of_several_writers_may_take_the_suffix_past_55(self):
        first = "k" * 55
        res = {"from": first, "first": first, "base": "0" * 40, "kept": []}
        job = J.from_obj(obj(None, shards=2, repo=self.repo, id=first + "-r2", resume=res))
        self.assertEqual(job.resume["first"], first)
        with self.assertRaises(J.JobError):
            J.from_obj(obj(None, shards=2, repo=self.repo, id="x" * 56))

    def test_a_resume_base_that_is_no_commit_is_resume_from(self):
        """tw10 n211: the refusal names the old job's base, no longer the job's `from`."""
        res = {"from": "c0", "first": "c0", "base": "0" * 40, "kept": []}
        with self.assertRaises(W.WriteError) as e:
            W.plan(J.from_obj(obj(None, repo=self.repo, id="c0-r2", resume=res)), self.lane(),
                   self.roots)
        self.assertEqual(e.exception.code, "resume.from")


# -- ruling 8: a mend turn continues the helper's session, where the probe proved it -------------

# A stand-in CLI that keeps a session as probe 5 measured the real one: its messages in
# `<CLAUDE_CONFIG_DIR>/projects/<cwd, each / as ->/<id>.jsonl` unless `--no-session-persistence`,
# read again by `--resume <id>`, an unknown id exit 1 with the measured `result` line; an empty
# `system` message second in each request. It speaks to the stub at ANTHROPIC_BASE_URL, else at
# the URL in the file `url` beside it, logs each argv to `argv.jsonl` there, and with a file
# `writes` there writes `a.txt` on a first turn and `fixed.txt` on a mend turn.
RESUMER = r'''#!/usr/bin/python3
import json, os, sys, urllib.request, uuid
here = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[1:]
def val(flag):
    return argv[argv.index(flag) + 1] if flag in argv[:-1] else None
def out(o):
    sys.stdout.write(json.dumps(o) + "\n")
    sys.stdout.flush()
prompt = sys.stdin.read()
with open(os.path.join(here, "argv.jsonl"), "a") as f:
    f.write(json.dumps(argv) + "\n")
base = os.environ.get("ANTHROPIC_BASE_URL")
if not base:
    with open(os.path.join(here, "url")) as f:
        base = f.read().strip()
folder = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "projects", os.getcwd().replace("/", "-"))
sid = val("--resume")
if sid is not None and os.path.exists(os.path.join(here, "cut")):
    with open(os.path.join(here, "cut")) as f:
        how = f.read().strip()
    with open("half.txt", "w") as f:
        f.write("half\n")
    if how == "exit1":
        sys.exit(1)
    out({"type": "system", "subtype": "init", "session_id": sid})
    if how == "wall":
        import time
        time.sleep(30)
    sys.exit(0)
if sid is not None:
    path = os.path.join(folder, sid + ".jsonl")
    if os.path.exists(os.path.join(here, "gone")) or not os.path.isfile(path):
        sys.stderr.write("No conversation found with session ID: %s\\n" % sid)
        out({"type": "result", "subtype": "error_during_execution", "is_error": True,
             "num_turns": 0, "session_id": sid, "total_cost_usd": 0,
             "startup_failure_reason": "resume_target_not_found"})
        sys.exit(1)
    with open(path) as f:
        messages = [json.loads(x) for x in f if x.strip()]
else:
    sid, messages = str(uuid.uuid4()), []
out({"type": "system", "subtype": "init", "session_id": sid})
messages.append({"role": "user", "content": [{"type": "text", "text": prompt}]})
if len(messages) == 1:
    messages.append({"role": "system", "content": []})
tools = [t for t in (val("--tools") or "").split(",") if t]
text = ""
for _ in range(10):
    body = {"model": val("--model") or "m", "max_tokens": 64, "messages": messages,
            "tools": [{"name": t, "input_schema": {"type": "object"}} for t in tools]}
    req = urllib.request.Request(base.rstrip("/") + "/v1/messages",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json",
                                          "x-api-key": "made-up"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        reply = json.loads(resp.read().decode())
    messages.append({"role": "assistant", "content": reply["content"]})
    out({"type": "assistant", "message": {"id": reply.get("id"), "content": reply["content"]}})
    results = []
    for b in reply["content"]:
        if b.get("type") == "text":
            text = b["text"]
        if b.get("type") == "tool_use":
            try:
                with open(b["input"].get("file_path", "")) as f:
                    got, err = f.read(), False
            except OSError as e:
                got, err = str(e), True
            results.append({"type": "tool_result", "tool_use_id": b["id"], "content": got,
                            "is_error": err})
    if reply.get("stop_reason") != "tool_use":
        break
    messages.append({"role": "user", "content": results})
    out({"type": "user", "message": {"role": "user", "content": results}})
if os.path.exists(os.path.join(here, "writes")):
    with open("fixed.txt" if "The lane's check" in prompt else "a.txt", "w") as f:
        f.write(sid + "\n")
if "--no-session-persistence" not in argv:
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, sid + ".jsonl"), "w") as f:
        f.write("".join(json.dumps(m) + "\n" for m in messages))
out({"type": "result", "subtype": "success", "is_error": False, "terminal_reason": "completed",
     "result": text, "session_id": sid, "total_cost_usd": 0.01, "num_turns": 1})
'''


def resumer(folder):
    """The stand-in CLI in `folder/bin/claude`; its folder."""
    bin_dir = os.path.join(folder, "bin")
    os.makedirs(bin_dir)
    path = os.path.join(bin_dir, "claude")
    with open(path, "w") as fh:
        fh.write(RESUMER)
    os.chmod(path, 0o755)
    return bin_dir


def argvs(bin_dir):
    with open(os.path.join(bin_dir, "argv.jsonl")) as fh:
        return [json.loads(x) for x in fh if x.strip()]


def writer_rec(*extra):
    t = T.TYPES["implement"]
    return {"writer": {"version": "9", "ok": True, "type": t.name, "tools": sorted(t.tools),
                       "format": "stream-json", "checks": [
                           {"name": n, "ok": True} for n in P.WRITER_CHECKS] + list(extra)}}


class ProbeResumeTest(unittest.TestCase):
    def test_the_resume_check_is_outside_the_writers_pass(self):
        t = T.TYPES["implement"]
        rec = writer_rec()          # a record made at 1.24.0: no `resume` check
        self.assertIs(P.writer_verdict(rec, "9", t), True)
        self.assertFalse(P.resume_verdict(rec))
        rec = writer_rec({"name": "resume", "ok": False, "detail": "made up"})
        self.assertIs(P.writer_verdict(rec, "9", t), True)
        self.assertFalse(P.resume_verdict(rec))
        rec = writer_rec({"name": "checktool", "ok": True}, {"name": "resume", "ok": True})
        self.assertIs(P.writer_verdict(rec, "9", t), True)
        self.assertTrue(P.resume_verdict(rec))
        self.assertTrue(P.checktool_verdict(rec))
        self.assertNotIn("resume", P.WRITER_CHECKS)

    def go(self, gone=False):
        root = os.path.realpath(tempfile.mkdtemp(prefix="al25-probe-"))
        self.addCleanup(shutil.rmtree, root, True)
        bin_dir = resumer(root)
        for d in ("job", "base", "tree", "home"):
            os.makedirs(os.path.join(root, d))
        put(os.path.join(root, "tree"), "README")
        if gone:
            put(bin_dir, "gone")
        roots = type("R", (), {"home": os.path.join(root, "home"),
                               "state": os.path.join(root, "base")})()
        step = dict(claude=os.path.join(bin_dir, "claude"), roots=roots, build_argv=A.build,
                    build_env=ENV.build, wrap=lambda a, **k: list(a),
                    job=os.path.join(root, "job"), run_dir=os.path.join(root, "base"),
                    stub_dir=None, reads=[])
        got = P._resume(step, T.TYPES["implement"], os.path.join(root, "tree"),
                        os.path.join(root, "base"))
        return got, argvs(bin_dir), root

    def test_the_probes_resume_check_under_the_stub(self):
        (ok, detail), seen, root = self.go()
        self.assertTrue(ok, detail)
        self.assertIn("3 messages in order", detail)
        first, second = seen
        self.assertNotIn("--no-session-persistence", first + second)
        self.assertNotIn("--resume", first)
        at = second.index("--resume")
        self.assertTrue(A.session_id(second[at + 1]))
        self.assertEqual(second[at + 2], "--print")
        self.assertEqual(second[:at] + second[at + 2:], first)
        self.assertFalse(os.path.exists(os.path.join(root, "base", "resume-run")))

    def test_a_resume_that_finds_no_session_is_the_checks_false(self):
        (ok, detail), seen, _root = self.go(gone=True)
        self.assertFalse(ok)
        self.assertIn("the resumed turn sent no request (rc 1)", detail)

    def test_a_fault_of_the_attempt_is_the_checks_false_and_never_the_pass(self):
        with open(P.__file__) as fh:
            src = fh.read()
        self.assertIn("check(RESUME_CHECK, False, \"the resume attempt failed", src)
        self.assertLess(src.index("ok = all(c[\"ok\"] is True for c in checks"),
                        src.index("check(RESUME_CHECK, *_resume("))


RESUME_REC = {"ok": True, "restricted": None, "format": "stream-json",
              "writer": {"checks": [{"name": "resume", "ok": True, "detail": "made up"}],
                         "format": "stream-json"}}
FRESH_REC = {"ok": True, "restricted": None, "format": "stream-json",
             "writer": {"checks": [{"name": "resume", "ok": False, "detail": "made up"}],
                        "format": "stream-json"}}
SID = "18ae1fde-9f04-413e-838e-9b0c8a11cab8"


def masked(argv):
    """An argv with its ceiling's value masked: a mend turn's grant is what is left."""
    argv = list(argv)
    at = argv.index("--max-budget-usd")
    argv[at + 1] = "<ceiling>"
    return argv


class MendResumeTest(World):
    """The real turn (`run.run_shard`) under the stand-in CLI and the stub."""

    def setUp(self):
        super().setUp()
        top = os.path.realpath(tempfile.mkdtemp(prefix="al25-mend-"))
        self.addCleanup(shutil.rmtree, top, True)
        self.bin = resumer(top)
        put(self.bin, "writes")

    def go(self, rec, gone=False, check=True, **kw):
        if gone:
            put(self.bin, "gone")
        self.stub = stubapi.Stub(reads=[])
        url = self.stub.start()
        self.addCleanup(self.stub.stop)
        with open(os.path.join(self.bin, "url"), "w") as fh:
            fh.write(url)
        job = self.cjob({"commands": [sh(FAIL_ONCE)]} if check else None, **kw)
        os.makedirs(os.path.join(self.roots.state, RUNS.FOLDER, job.id), 0o700)   # its events
        self.events = []
        res = F.run(job, lane=self.lane(), roots=self.roots, session="sess-1",
                    claude=os.path.join(self.bin, "claude"), run_shard=RUN.run_shard,
                    wrap=lambda a, **k: list(a), key=lambda: al21b.al9b.KEY,
                    ensure_probe=lambda c: rec, started=lambda pid: "s",
                    emit=lambda e, **f: self.events.append((e, f)),
                    check_dirs=lambda d, home: [os.path.realpath(x) for x in d],
                    check_probe=lambda roots, wrap: [])
        w = self.writes_of(res)[0]
        return w, w.get("verify"), res

    def bodies(self):
        return [json.loads(r["body"])["messages"] for r in self.stub.requests]

    def test_a_resumed_mend_turn_under_the_stub_sends_the_first_runs_messages(self):
        w, v, _res = self.go(RESUME_REC)
        self.assertEqual((v["proof"], v["rounds"], v["resumed"], v["fresh"]),
                         ("verified", 2, 1, []), w)
        first, second = argvs(self.bin)
        self.assertNotIn("--no-session-persistence", first)
        at = second.index("--resume")
        self.assertEqual(second[at + 2], "--print")
        self.assertEqual(masked(second[:at] + second[at + 2:]), masked(first))
        one, two = self.bodies()
        self.assertEqual(two[:len(one)], one)       # the empty `system` message comes again
        self.assertEqual(two[len(one)]["role"], "assistant")
        said = two[-1]["content"][0]["text"]
        self.assertTrue(said.startswith("---\nThe lane's check after your last turn failed."))
        self.assertNotIn("do it", said)             # the lane's section alone
        sid = second[at + 1]
        found = [os.path.join(d, f) for d, _s, fs in os.walk(os.path.join(
            self.roots.state, "runs", "c1-01", "config", "projects")) for f in fs]
        self.assertEqual([os.path.basename(f) for f in found], [sid + ".jsonl"])

    def test_a_resume_that_fails_to_start_runs_fresh_in_the_same_round(self):
        w, v, res = self.go(RESUME_REC, gone=True)
        self.assertEqual((v["proof"], v["rounds"], v["resumed"], v["fresh"]),
                         ("verified", 2, 1, [2]), w)
        first, second, third = argvs(self.bin)
        self.assertIn("--resume", second)
        self.assertEqual(third, first[:first.index("--max-budget-usd") + 1] + [
            third[first.index("--max-budget-usd") + 1]] + first[
            first.index("--max-budget-usd") + 2:])
        self.assertNotIn("--resume", third)
        self.assertEqual(len(self.stub.requests), 2)    # the failed resume sent none
        said = self.bodies()[1][0]["content"][0]["text"]
        self.assertTrue(said.startswith("do it"), said)   # the whole mend prompt
        self.assertIn("The lane's check after your last turn failed.", said)
        run_dir = os.path.join(self.roots.state, "runs", "c1-01")
        with open(os.path.join(run_dir, "events-2.jsonl")) as fh:
            self.assertNotIn("resume_target_not_found", fh.read())
        with open(os.path.join(run_dir, "stderr-2.txt")) as fh:
            self.assertNotIn("No conversation found", fh.read())
        self.assertAlmostEqual(res.spent_usd, 0.02)     # 0.01, 0 for the resume, 0.01
        starts = [f for e, f in self.events if e == "shard.mend"]
        self.assertEqual(len(starts), 1)
        with open(os.path.join(self.roots.state, "fanouts", "c1", "events.jsonl")) as fh:
            ev = [json.loads(x) for x in fh if x.strip()]
        turns = [(e["event"], e.get("round"), e.get("resume")) for e in ev
                 if e["event"] in ("turn.start", "turn.end")]
        self.assertEqual(turns, [("turn.start", 1, None), ("turn.end", 1, None),
                                 ("turn.start", 2, True), ("turn.end", 2, None),
                                 ("turn.start", 2, None), ("turn.end", 2, None)])

    # review 2 B1: a resumed turn that reads no result line, or is cut at its timeout, is booked
    # at its whole grant; where nothing is left the round ends as main's does for that turn

    def cut(self, how, floor=1.0):
        with open(os.path.join(self.bin, "cut"), "w") as fh:
            fh.write(how)
        with mock.patch.dict(T.FLOORS, {"implement": floor}):
            return self.go(RESUME_REC, **({"timeout_sec": 3} if how == "wall" else {}))

    def booked_whole(self, how, state):
        w, v, res = self.cut(how)
        first, second = argvs(self.bin)                 # two turns, no fresh one
        self.assertIn("--resume", second)
        self.assertNotIn("--resume", first)
        self.assertEqual((v["proof"], v["why"], v["resumed"]),
                         ("unverified", "state:%s" % state, 1), v)
        self.assertFalse(v.get("fresh"), v)
        rj = self.run_json()
        self.assertEqual(rj["state"], state, rj)
        self.assertAlmostEqual(rj["grant_usd"], 3.0)
        self.assertAlmostEqual(rj["cost_usd"], rj["grant_usd"])
        self.assertAlmostEqual(res.spent_usd, 3.0)
        subject, *names = [x for x in self.git(
            "show", "--name-only", "--format=%s", "c1").split("\n") if x]
        self.assertIn("round 2", subject)
        self.assertIn("half.txt", names)
        self.assertEqual(self.git("-C", w["worktree"], "status", "--short").strip(), "")
        from apilane import ledger
        settles = [x["spent_usd"] for x in ledger._read(self.roots)
                   if x["kind"] == "settle" and x["fanout"] == "c1"]
        self.assertEqual(settles, [3.0])
        with open(os.path.join(self.roots.state, "fanouts", "c1", "events.jsonl")) as fh:
            ev = [json.loads(x) for x in fh if x.strip()]
        self.assertEqual([(e.get("round"), e.get("resume")) for e in ev
                          if e["event"] == "turn.start"], [(1, None), (2, True)])

    def test_a_resumed_turn_that_exits_1_with_nothing_on_stdout_ends_its_round(self):
        self.booked_whole("exit1", "failed")

    def test_a_resumed_turn_with_no_result_line_commits_its_file_and_ends_failed(self):
        self.booked_whole("noresult", "failed")

    def test_a_resumed_turn_cut_at_its_timeout_commits_its_file_and_ends_timeout(self):
        self.booked_whole("wall", "timeout")

    def test_at_a_floor_a_resume_that_finds_no_session_still_runs_fresh(self):
        with mock.patch.dict(T.FLOORS, {"implement": 1.0}):
            w, v, res = self.go(RESUME_REC, gone=True)
        self.assertEqual((v["proof"], v["rounds"], v["resumed"], v["fresh"]),
                         ("verified", 2, 1, [2]), w)
        self.assertEqual(len(argvs(self.bin)), 3)
        self.assertAlmostEqual(res.spent_usd, 0.02)

    def test_at_floor_0_a_turn_booked_whole_starts_no_fresh_turn_at_a_ceiling_of_0(self):
        _w, v, res = self.cut("noresult", floor=0.0)
        self.assertEqual(len(argvs(self.bin)), 2)
        self.assertFalse(v.get("fresh"), v)
        self.assertLessEqual(round(res.spent_usd, 6), 3.0)
        self.assertLessEqual(round(self.run_json()["cost_usd"], 6), 3.0)

    def test_with_the_check_false_every_turn_is_mains_byte_for_byte(self):
        w, v, _res = self.go(FRESH_REC)
        self.assertEqual((v["proof"], v["rounds"]), ("verified", 2), w)
        self.assertNotIn("resumed", v)
        first, second = argvs(self.bin)
        self.assertEqual(masked(first), masked(second))
        self.assertIn("--no-session-persistence", first)
        sh_ = type("S", (), {"type": "implement", "fable": False})()
        dirs = [first[i + 1] for i, a in enumerate(first[:-1]) if a == "--add-dir"]
        main = A.build(sh_, claude=os.path.join(self.bin, "claude"), dirs=dirs, ceiling_usd=1.0,
                       run_dir=self.roots.state, restricted="--restricted" in first)
        self.assertEqual(masked(first), masked(main[1:]))     # the log holds argv[1:]

    def test_a_job_with_no_check_keeps_mains_argv(self):
        _w, _v, _res = self.go(RESUME_REC, check=False)
        (only,) = argvs(self.bin)
        self.assertIn("--no-session-persistence", only)
        self.assertNotIn("--resume", only)


class MendArgvTest(World):
    """The turn's keyword arguments under a stand-in turn."""

    def kw(self, rec, check=True, sid=SID, kind="implement", fid="c1"):
        seen = {}

        def run_shard(shard, **k):
            turn = k.get("turn") or 1
            seen[turn] = (shard.prompt, {x: k[x] for x in ("keep_session", "resume") if x in k})
            run_dir = os.path.join(self.roots.state, "runs", "%s-01" % k["fanout"])
            os.makedirs(run_dir, exist_ok=True)
            RUN.write_json(os.path.join(run_dir, "run.json"), {"id": "%s-01" % k["fanout"]})
            if k.get("write"):
                mend(k["write"]["worktree"], 1, turn)
            return RUN.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None, "m",
                                   sid if k.get("keep_session") or k.get("resume") else None,
                                   True if k.get("resume") else None)
        job = self.cjob({"commands": [sh(FAIL_ONCE)]} if check else None, kind=kind, id=fid)
        self.fan(job, run_shard=run_shard, ensure_probe=lambda c: rec)
        return seen

    def test_a_mend_turns_argv_holds_the_resume_the_stream_and_the_tool(self):
        sh_ = type("S", (), {"type": "implement", "fable": False})()
        base = A.build(sh_, claude="/bin/claude", dirs=["/w"], ceiling_usd=1.0, run_dir="/r")
        got = A.with_session(A.with_tool(base, "/r/tool.json"), resume=SID)
        self.assertEqual(got[got.index("--resume") + 1], SID)
        self.assertEqual(got[got.index("--resume") + 2], "--print")
        self.assertEqual(got[got.index("--output-format") + 1], "stream-json")
        self.assertEqual(got[got.index("--mcp-config") + 1], "/r/tool.json")
        self.assertNotIn("--no-session-persistence", got)
        self.assertEqual(A.with_session(base), [a for a in base
                                                if a != "--no-session-persistence"])

    def test_only_a_plain_id_is_an_id(self):
        self.assertEqual(A.session_id(SID), SID)
        for bad in ("-" + SID[1:], "a/" + SID[2:], "../" + SID[3:], "fake-session", SID.upper(),
                    SID + "\n", None, 7, ""):
            self.assertIsNone(A.session_id(bad), bad)
            if isinstance(bad, str):
                with self.assertRaises(ValueError):
                    A.with_session(["c", "--print"], resume=bad)

    def test_where_the_check_holds_the_first_turn_keeps_its_session_and_the_mend_resumes(self):
        seen = self.kw(RESUME_REC)
        self.assertEqual(seen[1][1], {"keep_session": True})
        self.assertEqual(seen[2][1], {"keep_session": True, "resume": SID})
        self.assertTrue(seen[2][0].startswith("---\n"))

    def test_an_id_that_is_not_plain_mends_fresh(self):
        seen = self.kw(RESUME_REC, sid="--" + SID[2:])
        self.assertEqual(seen[2][1], {"keep_session": True})
        self.assertTrue(seen[2][0].startswith("do it"))

    def test_with_the_check_false_or_no_check_no_turn_gets_either_key(self):
        for n, (rec, check) in enumerate(((FRESH_REC, True), ({"ok": True, "restricted": None},
                                                               True), (RESUME_REC, False))):
            seen = self.kw(rec, check=check, fid="c%d" % (n + 1))
            self.assertTrue(all(kw == {} for _p, kw in seen.values()), (rec, check, seen))


class SweepTest(World):
    def test_the_run_folders_sweep_removes_its_sessions(self):
        run_dir = os.path.join(self.roots.state, "runs", "c9-01")
        folder = os.path.join(run_dir, "config", "projects", "-w-c9")
        os.makedirs(folder)
        put(folder, SID + ".jsonl")
        al21b.RUN.write_json(os.path.join(run_dir, "run.json"), {"id": "c9-01", "pid": 1})
        RUNS.sweep(self.roots, alive=lambda *a: False, now=time.time() + 30 * 86400)
        self.assertFalse(os.path.exists(run_dir))


if __name__ == "__main__":
    unittest.main()
