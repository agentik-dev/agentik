#!/usr/bin/python3
"""Row tw37-kill-resume: NICE n210 (a check's process after the lane's kill) and n330
(`resume.earlier` reads the rounds with the checkpoint fallback), each as a test.
Run as `python3 tests/test_tw37_kill_resume.py [Class]`. No test starts the real claude: al25's
world, every repo a throwaway in a temp folder, every turn a stand-in. Stdlib, 3.9.
"""
import calendar
import json
import os
import signal
import subprocess
import sys
import time
import traceback
import unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_tw16_resume_next as tw16  # noqa: E402
from test_tw16_resume_next import al25, RUNS, RES, J, CLI  # noqa: E402
from apilane import proc as PROC  # noqa: E402
from apilane import progress as PROG  # noqa: E402
from apilane import messages as MSG  # noqa: E402
from apilane import check as CHECK  # noqa: E402

al21b = al25.al21b
RUN, sh, put, obj = al21b.RUN, al21b.sh, al21b.put, al21b.obj
PARTS = CLI.Parts()


def at_(folder):
    """tw40 n361: the record is kept beside the run's folder, which its helper writes."""
    return CHECK.group_at(folder)


def began(pid):
    """`pid`'s start as `ps` dates it, in seconds since the epoch."""
    return calendar.timegm(time.strptime(PROC.started(pid), "%a %b %d %H:%M:%S %Y"))


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


class KillTest(tw16.Base):
    """al25 review 1 note 3 (`probe_kill.py check`): the lane SIGKILLed by its own check."""

    def turn(self, cut):
        def run_shard(shard, **k):
            n, turn = k["number"], k.get("turn") or 1
            run = "%s-%02d" % (k["fanout"], n)
            run_dir = os.path.join(self.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            rec = {"id": run, "type": shard.type, "label": shard.label, "fanout": k["fanout"],
                   "grant_usd": k["grant_usd"], "started": "t", "state": "running"}
            rec.update({x: y for x, y in (k.get("keep") or {}).items() if x in RUN.KEEP})
            rec.update({x: k["write"].get(x) for x in ("repo", "worktree", "branch", "from",
                                                       "from_sha")})
            RUN.write_json(os.path.join(run_dir, "run.json"), rec)
            put(k["write"]["worktree"], "a.txt" if cut and n == 2 else "fixed.txt")
            rec.update(state="ok", cost_usd=0.01, ended="t")
            RUN.write_json(os.path.join(run_dir, "run.json"), rec)
            return al21b.al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None,
                                          "m")
        return run_shard

    def killed_lane(self, files):
        """The child: the real `fanout.run`, start.json as the CLI writes it; s2's check writes
        its pid, kills the lane, then sleeps."""
        with open(files["lane"], "w") as fh:
            fh.write(str(os.getpid()))

        def emit(event, **fields):
            if event == "reserved":
                RUNS.write(self.roots, "c1", "start.json", {
                    "schema": RUNS.START_SCHEMA, "id": "c1", "pid": os.getpid(),
                    "pid_started": PARTS.started(os.getpid()), "session": "sess-1",
                    "tag": None, "budget_usd": 3.0, "at": "t", "writing": True})
        cmd = sh("test -f fixed.txt && exit 0; echo $$ > %s; kill -9 $(cat %s); exec sleep 60"
                 % (files["sleeper"], files["lane"]))
        job = J.from_obj(obj({"commands": [cmd], "rounds": 2}, shards=2, repo=self.repo))
        RUNS.make(self.roots, job.id)
        self.fan(job, run_shard=self.turn(True), emit=emit, started=PARTS.started)

    def test_n210_the_resume_names_and_the_lanes_start_ends_a_check_a_killed_lane_left(self):
        files = {"lane": os.path.join(self.root, "lane.pid"),
                 "sleeper": os.path.join(self.root, "sleeper.pid")}
        pid = os.fork()
        if pid == 0:
            try:
                self.killed_lane(files)
            except BaseException:   # noqa: BLE001
                traceback.print_exc()
            finally:
                os._exit(0)
        t0, status = time.monotonic(), None
        while time.monotonic() - t0 < 60:
            got, status = os.waitpid(pid, os.WNOHANG)
            if got:
                break
            time.sleep(0.05)
        else:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
        self.assertTrue(os.WIFSIGNALED(status) and os.WTERMSIG(status) == 9, status)
        with open(files["sleeper"]) as fh:
            sleeper = int(fh.read().strip())
        self.addCleanup(lambda: gone(sleeper) or os.kill(sleeper, signal.SIGKILL))
        self.assertFalse(gone(sleeper), "the finding: the check's process runs on")
        path = at_(os.path.join(self.roots.state, "runs", "c1-02"))
        self.assertTrue(os.path.isfile(path), "no record of the check's group")
        with open(path) as fh:
            rec = json.load(fh)
        self.assertEqual(rec["pid"], os.getpgid(sleeper))
        new, info = RES.plan(self.roots, "c1", alive=PARTS.alive)
        note = [n["note"] for n in info["notes"] if n["label"] == "s2"][0]
        self.assertIn("c1-02's check left process group %d running" % rec["pid"], note)
        self.assertFalse(gone(sleeper), "the plan signals nothing")
        RUNS.make(self.roots, new["id"])
        self.fan(J.from_obj(new), run_shard=self.turn(False))
        t0 = time.monotonic()
        while not gone(sleeper) and time.monotonic() - t0 < 5:
            time.sleep(0.05)
        self.assertTrue(gone(sleeper), "the resumed lane's start ended the group")
        with open(os.path.join(RUNS.folder(self.roots, new["id"]), PROG.NAME)) as fh:
            evs = [json.loads(x) for x in fh]
        res = [e for e in evs if e["event"] == "reserved"]
        self.assertEqual(res[0].get("checks_left"),
                         [{"run": "c1-02", "pid": rec["pid"], "state": "ended"}])
        for run in ("c1-r2-01",):
            self.assertFalse(os.path.lexists(at_(os.path.join(self.roots.state, "runs", run))),
                             "kept past its end")


class LeftTest(tw16.Base):
    def record(self, fid, run, rec, pid=1, at="x"):
        RUNS.make(self.roots, fid)
        RUNS.write(self.roots, fid, "start.json", {"schema": RUNS.START_SCHEMA, "id": fid,
                                                   "pid": pid, "pid_started": at})
        folder = os.path.join(self.roots.state, "runs", run)
        os.makedirs(folder, exist_ok=True)
        with open(at_(folder), "w") as fh:
            json.dump(rec, fh)

    def test_n210_a_changed_start_time_is_named_and_never_signalled(self):
        me = os.getpid()
        self.record("c9", "c9-01", {"pid": me, "at": began(me) - 60})
        sent = []
        got = RUNS.left_checks(self.roots, "c9", PROC.alive,
                               killpg=lambda p, s: sent.append((p, s)))
        self.assertEqual(got, [{"run": "c9-01", "pid": me, "state": "gone"}])
        self.assertEqual(sent, [])

    def test_n210_a_lane_that_lives_has_its_checks_left_alone(self):
        me = os.getpid()
        self.record("c9", "c9-01", {"pid": me, "at": began(me)}, pid=me, at=PROC.started(me))
        sent = []
        self.assertEqual(RUNS.left_checks(self.roots, "c9", PROC.alive,
                                          killpg=lambda p, s: sent.append((p, s))), [])
        self.assertEqual(sent, [])

    def test_n210_a_pid_that_leads_no_group_is_never_signalled(self):
        me = os.getpid()
        self.record("c9", "c9-01", {"pid": me, "at": began(me)})
        sent = []
        got = RUNS.left_checks(self.roots, "c9", PROC.alive, getpgid=lambda p: p + 1,
                               killpg=lambda p, s: sent.append((p, s)))
        self.assertEqual(got, [{"run": "c9-01", "pid": me, "state": "gone"}])
        self.assertEqual(sent, [])

    def test_n210_a_group_deaf_to_term_is_killed_after_the_bound(self):
        at = time.time()    # read before the start, as `check._one` reads it (F2)
        trapped = os.path.join(self.root, "trapped")
        kid = subprocess.Popen(["/bin/sh", "-c", "trap '' TERM; : > \"$1\"; sleep 120 & "
                                "sleep 120; wait", "sh", trapped], start_new_session=True)
        self.addCleanup(kid.wait)
        self.addCleanup(lambda: kid.poll() is not None or os.killpg(kid.pid, signal.SIGKILL))
        end = time.time() + scaled(10)
        while not os.path.exists(trapped) and time.time() < end:
            time.sleep(0.02)
        self.assertTrue(os.path.exists(trapped), "the shell never set its trap")
        self.record("c9", "c9-trial", {"pid": kid.pid, "at": at})
        sent = []

        def killpg(p, sig):
            sent.append(sig)
            os.killpg(p, sig)
        got = RUNS.left_checks(self.roots, "c9", PROC.alive, killpg=killpg)
        self.assertEqual(got, [{"run": "c9-trial", "pid": kid.pid, "state": "ended"}])
        self.assertEqual((sent[0], sent[-1]), (signal.SIGTERM, signal.SIGKILL), sent)
        kid.wait(scaled(5))
        # The leader may be reaped while the rest of its group is still exiting.
        end = time.monotonic() + scaled(5)
        while True:
            try:
                os.killpg(kid.pid, 0)
            except ProcessLookupError:
                break
            except PermissionError:
                pass  # Still present. Only ESRCH proves the group has gone.
            self.assertLess(time.monotonic(), end, "killed process group still present")
            time.sleep(0.02)

    def test_f2_only_a_start_in_ats_second_or_the_next_is_the_checks(self):
        """Review 1 F2: `ps` dates a start to the second, and the check's process starts after
        `at` is read and within a second of it: a start at `at`'s second or the next is the
        check's; two seconds after, or a second before, is another process and is not ended."""
        me = os.getpid()
        self.record("c8", "c8-01", {})

        def state(at, off):
            with open(at_(os.path.join(self.roots.state, "runs", "c8-01")), "w") as fh:
                json.dump({"pid": me, "at": at}, fh)
            sent = []
            got = RUNS.left_checks(
                self.roots, "c8", PROC.alive, end=False, getpgid=lambda p: p,
                killpg=lambda p, s: sent.append((p, s)),
                started=lambda p: time.strftime("%a %b %d %H:%M:%S %Y",
                                                time.gmtime(int(at) + off)))
            self.assertEqual(sent, [])
            return got[0]["state"]
        for at in (1765400000.1, 1765400000.9):
            self.assertEqual([state(at, off) for off in (0, 1, 2, -1)],
                             ["running", "running", "gone", "gone"], at)


class DoneTest(tw16.Base):
    """Review 1 F1 (`probe_tw37.py` P1): every helper kept, the lane SIGKILLed in the trial's
    check; no lane starts, so `resume.done` names the group and the CLI ends it."""
    main = al25.JsonTest.main

    def trial(self):
        job = self.no_check()
        at = time.time()
        kid = subprocess.Popen(["/bin/sh", "-c", "exec sleep 30"], start_new_session=True)
        self.addCleanup(kid.wait)
        self.addCleanup(lambda: kid.poll() is not None or os.killpg(kid.pid, signal.SIGKILL))
        folder = os.path.join(self.roots.state, "runs", job.id + "-trial")
        os.makedirs(folder, exist_ok=True)
        with open(at_(folder), "w") as fh:
            json.dump({"pid": kid.pid, "at": at, "wall_sec": 5}, fh)
        return job, kid

    def test_f1_the_plans_refusal_names_a_live_trial_group(self):
        job, kid = self.trial()
        with self.assertRaises(RES.ResumeError) as cm:
            RES.plan(self.roots, job.id, alive=PROC.alive)
        e = cm.exception
        self.assertEqual((e.code, e.fields["checks_left"]), ("resume.done", [
            {"run": job.id + "-trial", "pid": kid.pid, "state": "running"}]))
        self.assertIn("; %s-trial's check left process group %d running: a resume that is not a "
                      "dry run ends it." % (job.id, kid.pid), MSG.say(e.code, **e.fields))
        self.assertIsNone(kid.poll())

    def test_f1_the_clis_resume_done_ends_the_group_and_a_dry_run_leaves_it(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, "--dry-run", "--json")
        got = json.loads(lines[0])
        self.assertEqual((rc, got["code"], got["fields"]["checks_left"]), (0, "resume.done", str([
            {"run": job.id + "-trial", "pid": kid.pid, "state": "running"}])), err)  # tw40 n366
        self.assertIn("running: a resume that is not a dry run ends it.", got["text"])
        time.sleep(0.3)
        self.assertIsNone(kid.poll(), "a dry run signals nothing")
        rc, lines, err = self.main(job.id, "--yes")     # tw55 n368: else it asks first
        self.assertEqual(rc, 0, err)
        self.assertIn("; %s-trial's check left process group %d: ended." % (job.id, kid.pid), err)
        self.assertIsNotNone(kid.wait(scaled(5)))

    def test_f1_with_no_group_left_the_text_is_as_before(self):
        self.no_check()
        rc, _lines, err = self.main("c1")
        self.assertEqual((rc, err.strip()), (0, MSG.say("resume.done", id="c1", kept="s1, s2")))
        self.assertEqual(MSG.say("resume.done", id="c1", kept="s1, s2"), (
            "agentik agents fanout resume: every helper of job c1 is kept (s1, s2). Nothing to "
            "resume."))


class EarlierTest(tw16.Base):
    def test_n330_earlier_reads_the_rounds_from_the_checkpoint_where_verify_has_none(self):
        """c1's s1 kept, its end's `verify` without `rounds`, its checkpoint at round 2: the
        `--only s1` resume of c1-r2 says the 2 rounds, as `plan` reads them (n309)."""
        self.first()
        new, _i = self.plan()
        self.lost(new["id"], new)
        path = os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME)
        with open(path) as fh:
            evs = [json.loads(x) for x in fh]
        for e in evs:
            if e.get("event") == "shard.end" and e.get("run") == "c1-01":
                self.assertEqual(e["record"]["write"]["verify"].pop("rounds"), 1)
        with open(path, "w") as fh:
            fh.write("".join(json.dumps(e) + "\n" for e in evs))
        rec = self.run_json("c1-01")
        rec["checkpoint"] = dict(rec.get("checkpoint") or {}, round=2, phase="check")
        RUN.write_json(os.path.join(self.roots.state, "runs", "c1-01", "run.json"), rec)
        n2, _ = self.plan("c1-r2", only="s1", prompt="the next step for s1")
        self.assertIn("after 2 rounds already made.", n2["shards"][0]["prompt"])


if __name__ == "__main__":
    unittest.main()
