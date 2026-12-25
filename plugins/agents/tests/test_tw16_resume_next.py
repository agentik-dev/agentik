#!/usr/bin/python3
"""Packet tw16-resume-next: `next` and `fanout resume` after a failed, lost or resumed job
(adv-cli review B1 to B7, adv-life review B1), each finding's probe as a test.

Run as `python3 tests/test_tw16_resume_next.py [Class]`. No test starts the real claude: al25's
world, every repo a throwaway in a temp folder, every turn a stand-in. Stdlib, 3.9.
"""
import io
import json
import os
import shutil
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al25_checkpoint_resume as al25  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import resume as RES  # noqa: E402
from apilane import runs as RUNS  # noqa: E402

sh, put, obj, dead = al25.sh, al25.put, al25.obj, al25.dead
RESUME = "agentik agents fanout resume c1"


class Base(al25.Resume):
    def helper(self, run):
        return RUNS.helper(self.roots, {"run": run, "state": "ok", "write": self.run_json(run)})

    def started(self, job, pid=1):
        RUNS.make(self.roots, job.id)
        RUNS.write(self.roots, job.id, "start.json", {"schema": RUNS.START_SCHEMA, "id": job.id,
                                                      "pid": pid, "pid_started": "x",
                                                      "session": "sess-1", "budget_usd": 3.0})

    def no_check(self):
        """c1 of two helpers, no check, each `ok` and committed."""
        job = J.from_obj(obj(None, shards=2, repo=self.repo))
        self.started(job)
        self.fan(job, writes=lambda t, n, k: put(t, "f%d.txt" % n))
        return job


class NextTest(Base):
    def test_b1_a_helper_not_kept_gets_the_resume_alone(self):
        self.first()
        nxt = self.helper("c1-02")["next"]
        self.assertEqual(nxt, [RESUME])
        self.assertFalse(any("merge" in x or "branch -D" in x for x in nxt), nxt)

    def test_b1_a_kept_helper_gets_the_merge_and_no_resume(self):
        self.first()
        nxt = self.helper("c1-01")["next"]
        self.assertIn("merge --no-ff", nxt[0])
        self.assertNotIn(RESUME, nxt)

    def test_b6_a_no_check_helper_ok_and_committed_gets_no_resume(self):
        self.no_check()
        for run in ("c1-01", "c1-02"):
            nxt = self.helper(run)["next"]
            self.assertIn("merge --no-ff", nxt[0])
            self.assertNotIn(RESUME, nxt)
        with self.assertRaises(RES.ResumeError) as cm:
            self.plan()
        self.assertEqual(cm.exception.code, "resume.done")


class LostTest(Base):
    def lost_job(self, pid=1):
        """c1 killed mid-run: its live record as it was while s2 worked, s2 with no end."""
        job = J.from_obj(obj({"commands": [sh("test -f fixed.txt")], "rounds": 1}, shards=2,
                             repo=self.repo))
        self.started(job, pid)
        live = os.path.join(self.roots.state, "live", "sess-1", "c1.json")
        snap = live + ".snap"

        def writes(t, n, k):
            put(t, "fixed.txt" if n == 1 else "b.txt")
            if n == 2 and os.path.exists(live):
                shutil.copy(live, snap)
        self.fan(job, writes=writes)
        self.assertTrue(os.path.exists(snap), "no live record seen mid-run")
        shutil.copy(snap, live)     # the kill: the live record stays as it was mid-run
        self.cut("c1-02")           # and s2 has no end

    def test_b5_a_lost_jobs_helper_with_no_end_reads_lost_and_next_resumes(self):
        self.lost_job()
        self.assertEqual(RUNS.state(RUNS.read(self.roots, "c1"), dead), "lost")
        got = {h["label"]: h for h in RUNS.helpers_of(self.roots, "c1", alive=dead)}
        self.assertEqual(got["s2"]["state"], "lost")
        self.assertEqual(got["s2"]["next"], [RESUME])
        self.assertNotIn("agentik agents fanout wait c1", got["s1"]["next"])

    def test_b5_status_and_wait_json_judge_the_lane_as_the_job_row_does(self):
        """Build 2: the lane's pid now held by another process (this one, another start time):
        the job row reads lost by the caller's `alive`, and so does each helper with no end."""
        self.lost_job(pid=os.getpid())
        parts = mock.Mock()
        parts.alive = dead
        for verb in ("status", "wait"):
            out, errs = io.StringIO(), []
            with mock.patch.object(CLI, "session_id", lambda *a: "sess-1"):
                CLI.run_verbs((verb, ["c1"], True), self.roots, parts, out, errs.append)
            o = json.loads(out.getvalue())
            row = o["runs"][0] if verb == "status" else o
            self.assertEqual(row["state"], "lost", (verb, errs))
            got = {h["label"]: h for h in row["helpers"]}
            self.assertEqual((got["s2"]["state"], got["s2"]["next"]), ("lost", [RESUME]), verb)


class ResumeChainTest(Base):
    def test_b2_a_resume_of_a_resume_keeps_the_checkpoint_and_one_section(self):
        self.first()
        tip = self.sha("c1-02")
        new, _i = self.plan()
        RUNS.make(self.roots, new["id"])
        RUNS.write(self.roots, new["id"], "start.json", {
            "schema": RUNS.START_SCHEMA, "id": new["id"], "pid": 1, "pid_started": "x",
            "budget_usd": new["budget_usd"]})
        self.fan(J.from_obj(new), writes=None, state="timeout")
        self.assertEqual(self.sha("c1-r2"), tip)
        new2, info = self.plan("c1-r2")
        s = new2["shards"][0]
        self.assertEqual(s.get("from"), tip, info["notes"])
        self.assertEqual(s["prompt"].count("The lane resumes this helper"), 1, s["prompt"])
        self.assertIn("from job c1-r2.", s["prompt"])
        self.assertTrue(s["prompt"].startswith("do it\n\n---\n"), s["prompt"])

    def test_b3_a_no_check_shard_beside_a_checked_one_is_kept(self):
        o = obj(None, shards=2, repo=self.repo)
        o["shards"][1]["check"] = {"commands": [sh("test -f fixed.txt")]}
        job = J.from_obj(o)
        self.started(job)
        res = self.fan(job, writes=lambda t, n, k: put(t, "a.txt" if n == 1 else "fixed.txt"))
        RUNS.write(self.roots, job.id, "fanout.json", {"id": job.id, "rc": 0, "shards": [
            {"label": s.label, "type": s.type, "state": "ok", "write": w}
            for s, w in zip(job.shards, self.writes_of(res))]})
        with self.assertRaises(RES.ResumeError) as cm:
            self.plan()
        self.assertEqual(cm.exception.code, "resume.done")
        self.assertNotIn(RESUME, self.helper("c1-01")["next"])

    def test_b4_a_lost_job_with_a_helper_still_running_is_refused_live(self):
        self.first()
        self.cut(run="c1-02")
        path = os.path.join(self.roots.state, "runs", "c1-02", "run.json")
        rec = self.run_json("c1-02")
        rec.update(fanout="c1", pid=4242, pid_started="z", state="running")
        al25.al21b.RUN._write_json(path, rec)
        # R41: the lane's own record of the turn's process, which a resume reads, never run.json
        al25.al21b.RUN._write_json(RUNS.turn_at(os.path.dirname(path)),
                                   {"pid": 4242, "pid_started": "z"})

        def alive(pid, at=None):
            return pid == 4242 and at == "z"
        self.assertEqual(RUNS.state(RUNS.read(self.roots, "c1"), alive), "lost")
        with self.assertRaises(RES.ResumeError) as cm:
            RES.plan(self.roots, "c1", alive=alive)
        self.assertEqual((cm.exception.code, cm.exception.fields.get("running")),
                         ("resume.live", "c1-02"))

    def test_b7_only_names_a_helper_an_earlier_job_kept(self):
        self.first()
        new, _i = self.plan()
        self.lost(new["id"], new)
        n2, _ = self.plan("c1-r2", only="s1", prompt="the next step for s1")
        self.assertEqual([s["label"] for s in n2["shards"]], ["s1"])
        s = n2["shards"][0]
        self.assertEqual(s["from"], self.sha("c1-01"))
        self.assertTrue(s["prompt"].startswith("the next step for s1"), s["prompt"])
        self.assertNotIn("c1-01", n2["resume"]["kept"])
        self.assertEqual(n2["resume"]["order"], ["s1", "s2"])
        J.from_obj(n2)


class ReviewOneTest(Base):
    """Review 1 of tw16: F1, F2 and N2, each from the reviewer's probe."""
    def test_f1_a_resume_of_a_resume_names_the_whole_chains_paths_and_rounds(self):
        self.first()                        # c1: s2 wrote b.txt in its round, its check failed
        new, _i = self.plan()
        RUNS.make(self.roots, new["id"])
        RUNS.write(self.roots, new["id"], "start.json", {
            "schema": RUNS.START_SCHEMA, "id": new["id"], "pid": 1, "pid_started": "x",
            "budget_usd": new["budget_usd"]})
        self.fan(J.from_obj(new), writes=lambda t, n, k: put(t, "c.txt"))   # c1-r2: c.txt
        n2, _info = self.plan("c1-r2")
        p = n2["shards"][0]["prompt"]
        self.assertEqual(p.count("The lane resumes this helper"), 1, p)
        self.assertEqual(("b.txt" in p, "c.txt" in p), (True, True), p)
        self.assertIn("after 2 rounds already made", p)

    def test_f2_status_text_of_a_lost_job_never_prints_round_none(self):
        self.lost_job_of()
        parts = mock.Mock()
        parts.alive = dead
        out, errs = io.StringIO(), []
        with mock.patch.object(CLI, "session_id", lambda *a: "sess-1"):
            CLI.run_verbs(("status", ["c1"], False), self.roots, parts, out, errs.append)
        text = out.getvalue()
        self.assertIn("s1 (implement): ok", text)
        self.assertNotIn("None", text)

    def test_n2_a_kept_helpers_next_keeps_its_branch_where_another_is_resumed(self):
        job = self.first()                  # s1 verified and kept, s2 failed its check
        RUNS.write(self.roots, job.id, "fanout.json", {"id": job.id, "rc": 1, "shards": [
            {"label": s.label, "type": s.type, "state": "ok", "write": w}
            for s, w in zip(job.shards, self.writes_of(self.res))]})
        got = {h["label"]: h for h in RUNS.helpers_of(self.roots, "c1", alive=dead)}
        self.assertEqual(got["s2"]["next"], [RESUME])
        nxt = got["s1"]["next"]
        self.assertIn("merge --no-ff", nxt[0])
        self.assertFalse(any("branch -D" in x for x in nxt), nxt)
        for line in nxt:                    # the caller runs s1's lines, then the resume
            self.git(*__import__("shlex").split(line)[3:])
        tip = self.sha("c1-01")
        new, _i = self.plan()
        self.assertEqual(new["resume"]["kept"], ["c1-01"])
        self.lost(new["id"], new)
        n2, _ = self.plan("c1-r2", only="s1", prompt="p")
        self.assertEqual(n2["shards"][0].get("from"), tip)

    lost_job_of = LostTest.lost_job


class BookedTest(Base):
    def test_life_b1_a_kill_in_a_later_rounds_check_counts_the_checkpoints_cost(self):
        self.first()
        path = os.path.join(self.roots.state, "runs", "c1-02", "run.json")
        rec = self.run_json("c1-02")
        rec.update(state="ok", cost_usd=1.0,
                   checkpoint=dict(rec.get("checkpoint") or {}, cost_usd=2.0))
        al25.al21b.RUN._write_json(path, rec)
        self.events_edit(lambda e: None if (e["event"], e.get("run")) == ("shard.end", "c1-02")
                         else e)
        _new, info = self.plan(budget_usd=5.0)
        self.assertAlmostEqual(info["spent_usd"], 2.01)
        self.assertEqual(RES.booked({"state": "ok", "cost_usd": 3.0,
                                     "checkpoint": {"cost_usd": 2.0}}), 3.0)


if __name__ == "__main__":
    unittest.main()
