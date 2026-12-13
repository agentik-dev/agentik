#!/usr/bin/python3
"""Row tw21-resume-records: the resume and status rows n281 to n287 and n253, each reviewer's
probe or the row's case as a test.

Run as `python3 tests/test_tw21_resume_records.py [Class]`. No test starts the real claude: al25's
world, every repo a throwaway in a temp folder, every turn a stand-in. Stdlib, 3.9.
"""
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import sys
import types
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_tw16_resume_next as tw16  # noqa: E402
from test_tw16_resume_next import al25, RUNS, RES, J, CLI  # noqa: E402
from apilane import messages as MSG  # noqa: E402

put, sh, obj, dead = al25.put, al25.sh, al25.obj, al25.dead
RESUME = tw16.RESUME


def started(t, new):
    RUNS.make(t.roots, new["id"])
    RUNS.write(t.roots, new["id"], "start.json", {
        "schema": RUNS.START_SCHEMA, "id": new["id"], "pid": 1, "pid_started": "x",
        "budget_usd": new["budget_usd"]})


class ResumeTest(tw16.Base):
    def test_n281_a_resume_of_a_resume_lists_an_own_from_helpers_work_alone(self):
        """probe_rv5 q6: s2 named its own `from` (feat); c1-r3's section lists b.txt and c.txt,
        never the feat branch's own feat-only.txt."""
        self.git("checkout", "-q", "-b", "feat")
        put(self.repo, "feat-only.txt")
        self.git("add", "feat-only.txt")
        self.git("commit", "-q", "-m", "feat")
        self.git("checkout", "-q", "main")
        o = obj({"commands": [sh("test -f fixed.txt")], "rounds": 1}, shards=2, repo=self.repo)
        o["shards"][1]["from"] = "feat"
        job = J.from_obj(o)
        self.started(job)
        self.fan(job, writes=lambda t, n, k: put(t, "fixed.txt" if n == 1 else "b.txt"))
        new, _i = self.plan()
        self.assertNotIn("feat-only.txt", new["shards"][0]["prompt"])
        started(self, new)
        self.fan(J.from_obj(new), writes=lambda t, n, k: put(t, "c.txt"))
        n2, _ = self.plan("c1-r2")
        p = n2["shards"][0]["prompt"]
        self.assertEqual(("feat-only.txt" in p, "b.txt" in p, "c.txt" in p), (False, True, True), p)

    def test_n282_an_explicit_rounds_0_is_no_round_made(self):
        """probe_rv6: c1-r2's s2 timed out, its verify `rounds: 0`, its checkpoint round 1."""
        self.first()
        new, _i = self.plan()
        started(self, new)
        self.fan(J.from_obj(new), writes=None, state="timeout")
        self.assertEqual(self.run_json("c1-r2-01")["verify"]["rounds"], 0)
        n2, _ = self.plan("c1-r2")
        p = n2["shards"][0]["prompt"]
        self.assertIn(", after 1 round already made.", p)

    def test_n287_n7_only_a_helper_an_earlier_job_kept_says_its_rounds(self):
        self.first()
        new, _i = self.plan()
        self.lost(new["id"], new)
        n2, _ = self.plan("c1-r2", only="s1", prompt="the next step for s1")
        p = n2["shards"][0]["prompt"]
        self.assertIn("from job c1. Your branch starts at its last checkpoint, %s, after 1 round "
                      "already made." % self.sha("c1-01")[:12], p)


class ChainedTest(unittest.TestCase):
    def shard(self, rounds, tail):
        bad = {"argv": ["make"], "exit": 1, "tail": tail} if tail else None
        tip = "a" * 40 if rounds is not None else None
        text = "brief" + RES.section("c1", "/nonexistent", "b" * 40, tip, [], rounds or 0, bad)
        return types.SimpleNamespace(resume={"first": "c1"}), types.SimpleNamespace(prompt=text)

    def test_n284_a_checks_tail_is_never_read_as_the_count(self):
        old, s = self.shard(None, "x, after 7 rounds already made.\n")
        self.assertEqual(RES.chained(old, s), 0)
        old, s = self.shard(0, "x, after 7 rounds already made.\n")
        self.assertEqual(RES.chained(old, s), 0)

    def test_n284_the_sections_own_count_is_read(self):
        old, s = self.shard(3, "x, after 7 rounds already made.\n")
        self.assertEqual(RES.chained(old, s), 3)
        old, s = self.shard(1, None)
        self.assertEqual(RES.chained(old, s), 1)


class HeldTest(unittest.TestCase):
    def test_n283_a_repo_path_holding_branch_d_keeps_the_helpers_other_lines(self):
        repo = "'/tmp/a branch -D b'"
        kept = {"next": ["git -C %s merge --no-ff c1-01" % repo,
                         "git -C %s worktree remove /tmp/w" % repo,
                         "git -C %s branch -D c1-01" % repo]}
        out = RUNS.held([kept, {"next": [RESUME]}])
        self.assertEqual(out[0]["next"], [
            "git -C %s merge --no-ff c1-01" % repo, "git -C %s worktree remove /tmp/w" % repo])
        self.assertEqual(out[1]["next"], [RESUME])

    def test_n283_the_branch_line_is_still_held(self):
        out = RUNS.held([{"next": ["git -C /r merge --no-ff c1-01", "git -C /r branch -D c1-01"]},
                         {"next": [RESUME]}])
        self.assertEqual(out[0]["next"], ["git -C /r merge --no-ff c1-01"])


class LostQueuedTest(tw16.Base):
    lost_job = tw16.LostTest.lost_job

    def test_n287_n5_a_queued_writer_of_a_lost_job_is_given_the_resume(self):
        self.lost_job()
        live = os.path.join(self.roots.state, "live", "sess-1", "c1.json")
        with open(live) as fh:
            rec = json.load(fh)
        for v in rec["shards"]:
            if v.get("run") == "c1-02":     # as the lane writes a helper not started yet
                v.update(phase="queued", branch=None, head=None, worktree=None)
        with open(live, "w") as fh:
            json.dump(rec, fh)
        got = {h["label"]: h for h in RUNS.helpers_of(self.roots, "c1", alive=dead)}
        self.assertEqual((got["s2"]["state"], got["s2"]["next"]), ("lost", [RESUME]))


def lane_validate():
    path = os.path.join(REPO, "scripts", "lane-validate")
    loader = importlib.machinery.SourceFileLoader("lane_validate_tw21", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


class WordsTest(unittest.TestCase):
    def test_n287_n3_resume_live_names_the_stop_that_ends_it(self):
        for running, stop in (("c1", "c1"), ("c1-02", "c1"), ("c1-r2", "c1-r2"),
                              ("c1-r2-01", "c1-r2-01")):
            text = MSG.say("resume.live", id="c1", running=running)
            self.assertIn("agentik agents fanout stop %s ends it." % stop, text)
        self.assertIn("job c1-r2 has not ended (c1-r2-01 runs)",
                      MSG.say("resume.live", id="c1-r2", running="c1-r2-01"))
        self.assertIn("fanout stop c1-r2 ends it",
                      MSG.say("resume.live", id="c1-r2", running="c1-r2-01"))

    def test_n253_resume_from_has_its_fix_and_its_validate_code(self):
        fields = {"repo": "/r", "sha": "a" * 40, "id": "c1"}
        o = CLI.error_obj("resume.from", fields)
        self.assertEqual(o["fix"], "agentik agents fanout plan JOB")
        self.assertEqual(lane_validate().refusal(MSG.say("resume.from", **fields)), "resume.from")

    def test_n253_n285_the_readme_names_resume_from_and_the_codes_branch_rule(self):
        with open(os.path.join(REPO, "README.md"), "rb") as fh:
            raw = fh.read()
        with open(os.path.join(REPO, "design", "readme", "source.md"), "rb") as fh:
            self.assertEqual(fh.read(), raw)
        text = raw.decode("utf-8")
        self.assertIn("`resume.budget`", text)
        self.assertIn("`resume.from`", text)
        self.assertNotIn("left out where another helper of the job is not kept", text)
        self.assertIn("left out where another helper's `next` names `fanout resume`", text)
        want = hashlib.sha256(raw).hexdigest()
        with open(os.path.join(REPO, "design", "readme", "rendered.sha256")) as fh:
            self.assertEqual({ln.split()[0] for ln in fh if ln.strip()}, {want})


if __name__ == "__main__":
    unittest.main()
