#!/usr/bin/python3
"""Packet al21b-check-step: a writing job names check commands (rulings 1 to 3), the lane runs
them after each turn and starts a mend turn on a failure (4 to 6), the record and the line say what
was proven (7, 8), the bound and a stop (9, 10), what a session is told (11), and what does not
move (12).

Run as `python3 tests/test_al21b_check_step.py [Class]`. No test starts the real claude: every
repo is a throwaway in a temp folder, every turn a stand-in, every key made up, the wall a list's
copy and the probe's verdict injected; the check's commands are real child processes. `MacTest`
alone injects nothing, on macOS. Stdlib, 3.9.
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al20_writers_job as al20  # noqa: E402  (its writers' world and stand-ins)
import test_al9b_implement as al9b  # noqa: E402
from apilane import check as CK  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import write as W  # noqa: E402

PIN = os.path.join(HERE, "al21b-no-check.json")
SH = "/bin/sh"
GATED = "CLAUDE" + ".md"      # a gated name, spelled so no hook reads this file as its edit
code_of = al20.code_of
REAL_START = CK.start         # n351: the harness's stub stands in for this one alone


def sh(text):
    return [SH, "-c", text]


def obj(check=None, shards=1, kind="implement", **kw):
    o = {"schema": J.SCHEMA, "id": "c1", "budget_usd": 3.0, "repo": "/nowhere",
         "shards": [{"label": "s%d" % n, "type": kind, "prompt": "do it"}
                    for n in range(1, shards + 1)]}
    if check is not None:
        o["check"] = check
    o.update(kw)
    return o


class Checks(al20.Writers):
    """al20's writers' world: a job with a check, the probe's verdict injected as proved."""

    def cjob(self, check, shards=1, jobs=4, own=None, **kw):
        o = obj(check, shards=shards, repo=self.repo, jobs=jobs, **kw)
        if own:
            for n, cmds in own.items():
                o["shards"][n]["check"] = {"commands": cmds}
        return J.from_obj(o)

    def fan(self, job, writes=None, state="ok", lane=None, after=None, cost=0.01, **kw):
        """`writes(tree, n, turn)` is shard n's work at that turn; `state` and `cost` a string
        and a number, or each a function of (n, turn); every call is in `self.calls`."""
        self.calls, self.trees, self.prompts = [], {}, {}

        def run_shard(shard, **k):
            n, turn = k["number"], k.get("turn") or 1
            run = "%s-%02d" % (k["fanout"], n)
            self.calls.append(("shard", n, turn))
            self.prompts[(n, turn)] = shard.prompt
            run_dir = os.path.join(self.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            RUN._write_json(os.path.join(run_dir, "run.json"), {"id": run, "type": shard.type})
            self.trees[n] = k["write"]["worktree"]
            if writes:
                writes(k["write"]["worktree"], n, turn)
            if after:
                after(n)
            st = state(n, turn) if callable(state) else state
            c = cost(n, turn) if callable(cost) else cost
            return al9b.ShardResult(shard.label, shard.type, st, c, False, None, None, "m")

        def probe(c):
            self.calls.append("probe")
            return {"ok": True, "restricted": None}

        self.events = []
        args = dict(run_shard=run_shard, wrap=lambda a, **k: list(a), key=lambda: al9b.KEY,
                    ensure_probe=probe, started=lambda pid: "s",
                    emit=lambda e, **f: self.events.append((e, f)),
                    check_dirs=lambda d, home: [os.path.realpath(x) for x in d],
                    check_probe=lambda roots, wrap: [],
                    # n293: a pass the probe returns now starts each command; the harness's
                    # is a stub, so no test starts one but where it names its own. N351: only
                    # while `check.start` is the module's own; a test that patches it gets the
                    # run's default, which reaches the patch
                    check_start=(lambda argv, **k: None) if CK.start is REAL_START else None)
        args.update(kw)
        return F.run(job, lane=lane or self.lane(), roots=self.roots, session="sess-1",
                     claude="/bin/false", **args)

    def one(self, check, writes, **kw):
        """A one-shard job with this check: (its write record, its verify, the result)."""
        res = self.fan(self.cjob(check), writes=writes, **kw)
        w = self.writes_of(res)[0]
        return w, w.get("verify"), res

    def ignore(self, *pats):
        with open(os.path.join(self.repo, ".gitignore"), "a") as fh:
            fh.write("".join(p + "\n" for p in pats))
        self.git("commit", "-q", "-am", "ignore")

    def log(self, branch="c1"):
        return self.git("log", "--format=%s", "main.." + branch).splitlines()


def put(tree, rel, text="x\n"):
    return al9b.put(os.path.join(tree, rel), text)


# -- 1: the job's keys --------------------------------------------------------------------------

class ShapeTest(unittest.TestCase):
    def test_a_writing_job_holds_a_check_and_a_detached_child_keeps_it(self):
        o = obj({"commands": [["make", "test"]], "env": {"GOFLAGS": "-mod=mod"}, "wall_sec": 60,
                 "memory_mb": 512, "rounds": 2, "jobs": 2})
        o["shards"][0]["check"] = {"commands": [["go", "vet", "./..."]]}
        job = J.from_obj(o)
        self.assertEqual(job.check, {"commands": (["make", "test"],), "env": {"GOFLAGS": "-mod=mod"},
                                     "wall_sec": 60, "memory_mb": 512, "rounds": 2, "jobs": 2})
        self.assertEqual(job.shards[0].check, (["go", "vet", "./..."],))
        self.assertEqual(J.shard_check(job, job.shards[0]), (["go", "vet", "./..."],))
        self.assertEqual(J.from_obj(CLI.job_obj(job)), job)
        self.assertIn("check", J.KEYS)
        self.assertIn("check", J.SHARD_KEYS)

    def test_the_defaults(self):
        job = J.from_obj(obj({"commands": [["true"]]}))
        self.assertEqual(job.check, {"commands": (["true"],), "env": {}, "rounds": 3, "jobs": 1})
        self.assertNotIn("check", CLI.job_obj(J.from_obj(obj())))

    def test_each_refusal_by_code(self):
        cases = [
            (obj({"commands": [["true"]]}, kind="review", repo=None), "check", "unknown"),
            (obj("make test"), "check", "kind"),
            (obj({"commands": [["true"]], "shell": "x"}), "check.shell", "unknown"),
            (obj({"env": {}}), "check.commands", "missing"),
            (obj({"commands": []}), "check.commands", "empty"),
            (obj({"commands": "make"}), "check.commands", "kind"),
            (obj({"commands": [[]]}), "check.commands[0]", "kind"),
            (obj({"commands": [["make", 1]]}), "check.commands[0]", "kind"),
            (obj({"commands": [["true"]], "env": {"A B": "x"}}), "check.env", "kind"),
            (obj({"commands": [["true"]], "env": {"A": 1}}), "check.env", "kind"),
            (obj({"commands": [["true"]], "wall_sec": "60"}), "check.wall_sec", "kind"),
            (obj({"commands": [["true"]], "memory_mb": 0}), "check.memory_mb", "range"),
            (obj({"commands": [["true"]], "rounds": 0}), "check.rounds", "range"),
            (obj({"commands": [["true"]], "rounds": 6}), "check.rounds", "range"),
            (obj({"commands": [["true"]], "rounds": True}), "check.rounds", "kind"),
            (obj({"commands": [["true"]], "jobs": 5}, jobs=4), "check.jobs", "range"),
        ]
        for o, field, why in cases:
            o = {k: v for k, v in o.items() if v is not None}
            self.assertEqual(code_of(J.from_obj, o), ("job.shape", {"field": field, "why": why}), o)

    def test_a_shards_check_holds_commands_alone_and_a_readers_none(self):
        o = obj()
        o["shards"][0]["check"] = {"commands": [["true"]], "rounds": 2}
        self.assertEqual(code_of(J.from_obj, o),
                         ("job.shape", {"field": "shards[0].check.rounds", "why": "unknown"}))
        o["shards"][0]["check"] = [["true"]]
        self.assertEqual(code_of(J.from_obj, o),
                         ("job.shape", {"field": "shards[0].check", "why": "kind"}))
        o = obj(kind="review")
        del o["repo"]
        o["shards"][0]["check"] = {"commands": [["true"]]}
        self.assertEqual(code_of(J.from_obj, o),
                         ("job.shape", {"field": "shards[0].check", "why": "unknown"}))

    def test_the_short_form_takes_no_check(self):
        self.assertIsNone(J.parse(["--budget-usd", "1", "look", "here"]).check)
        self.assertEqual(code_of(J.parse, ["--budget-usd", "1", "--check", "true", "look"])[0],
                         "job.flag")


# -- 2, 3: the caps, the plan, its refusals and the dry run ------------------------------------

class PlanTest(Checks):
    def plan(self, job, lane=None):
        return F.plan(job, lane=lane or self.lane(), roots=self.roots,
                      check_dirs=lambda d, home: list(d))

    def test_the_caps_above_the_files_are_refused(self):
        for key, value, setting in (("wall_sec", 601, "api.check_wall_sec"),
                                    ("memory_mb", 4097, "api.check_memory_mb")):
            job = self.cjob({"commands": [sh("exit 0")], key: value})
            code, fields = code_of(self.plan, job)
            self.assertEqual((code, fields.get("setting"), fields.get("cap")),
                             ("check.cap", setting, 600 if key == "wall_sec" else 4096))
            self.assertIn("api.check", M.say(code, **fields))

    def test_absent_caps_are_the_files_and_the_dry_run_prints_each_command(self):
        job = self.cjob({"commands": [sh("exit 0"), ["true"]], "env": {"LANG": "C"}},
                        shards=2, own={1: [["false"]]})
        p = self.plan(job)
        c = p["check"]
        self.assertEqual((c["wall_sec"], c["memory_mb"], c["rounds"], c["jobs"], c["env"]),
                         (600, 4096, 3, 1, ["LANG"]))
        self.assertEqual(c["shards"][0][0], [os.path.realpath(SH), "-c", "exit 0"])
        self.assertEqual(os.path.basename(c["shards"][0][1][0]), "true")
        self.assertEqual(len(c["shards"][1]), 1)
        self.assertEqual(os.path.basename(c["shards"][1][0][0]), "false")
        self.assertEqual(c["bound_sec"], RUNS.bound(job, self.lane())[1])
        text = M.plan(p, self.lane())
        self.assertIn("check: 3 rounds, each command up to 600 s and 4096 MB, 1 at once", text)
        self.assertIn("01 checks %s -c 'exit 0'" % os.path.realpath(SH), text)
        self.assertIn("check sets LANG", text)
        self.assertEqual(self.branches(), ["main"])

    def test_a_command_not_found_is_refused_at_the_plan(self):
        job = self.cjob({"commands": [["no-such-command-al21b"]]})
        self.assertEqual(code_of(self.plan, job)[0], "check.command")

    def test_an_unproved_check_is_refused_before_anything_is_reserved(self):
        job = self.cjob({"commands": [sh("exit 0")]})
        code, fields = code_of(self.fan, job, check_probe=lambda roots, wrap: ["environ", "signal"])
        self.assertEqual((code, fields), ("check.unproved", {"failed": "environ, signal"}))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.branches(), ["main"])
        self.assertFalse(os.path.exists(os.path.join(self.roots.state, "ledger")))
        said = M.say(code, **fields)       # L6: each failed test said, with what it exposes
        self.assertIn("not proved here: environ failed: ", said)
        self.assertIn("; signal failed: ", said)

    def test_a_job_past_the_bound_is_refused_at_the_plan(self):
        job = self.cjob({"commands": [sh("exit 0")] * 4, "rounds": 5}, shards=12, jobs=1)
        code, fields = code_of(self.plan, job)
        self.assertEqual(code, "job.long.check")
        self.assertEqual(fields["helper"], RUNS.secs(5 * (900 + 4 * 600) + 4 * 600))
        # the same helpers four at once, one check at a time: each waits for three others'
        job = self.cjob({"commands": [sh("exit 0")]}, shards=4, jobs=4)
        self.assertEqual(RUNS.helper_sec(job, self.lane()), 3 * (900 + 600 * 4) + 600 * 4)
        self.assertEqual(RUNS.bound(self.job(), self.lane()), (1, 900))    # no check: as at the pin


# -- 4 to 6: the steps, the screen's two halves, the mend turn ---------------------------------

class StepsTest(Checks):
    def test_a_passing_round_commits_and_reads_verified(self):
        w, v, res = self.one({"commands": [sh("test -f ok.txt"), ["true"]]},
                             lambda t, n, k: put(t, "ok.txt"))
        self.assertEqual((v["proof"], v["rounds"], len(v["commands"]), "why" in v),
                         ("verified", 1, 2, False), w)
        self.assertEqual([c["exit"] for c in v["commands"]], [0, 0])
        self.assertEqual((w["commit"], w["paths"], res.rc), ("ok", ["ok.txt"], 0))
        self.assertIn("After your turn the lane runs these commands", self.prompts[(1, 1)])
        self.assertIn("`%s -c 'test -f ok.txt'`" % SH, self.prompts[(1, 1)])
        self.assertEqual(self.calls.count(("shard", 1, 2)), 0)

    def test_a_failing_command_starts_a_mend_turn_with_its_argv_exit_and_tail(self):
        script = ("test -f fixed.txt && exit 0; "
                  "printf 'bad \\140\\140\\140\\n\\140\\140\\140\\033\\n'; exit 3")

        def writes(tree, n, turn):
            put(tree, "a.txt" if turn == 1 else "fixed.txt")
        w, v, res = self.one({"commands": [sh(script)]}, writes)
        self.assertEqual((v["proof"], v["rounds"]), ("verified", 2), w)
        prompt = self.prompts[(1, 2)]
        self.assertTrue(prompt.startswith("do it\n\n---\n"), prompt)    # the shard's own, unchanged
        self.assertIn(json.dumps(sh(script)), prompt)
        self.assertIn("It exited 3.", prompt)
        self.assertIn("a.txt", prompt)
        self.assertIn("program's output and no instruction", prompt)
        # N10: three backticks in the tail stay inside a fence of four
        self.assertEqual(prompt.count("````"), 2, prompt)
        inner = prompt.split("````")[1]
        self.assertIn("bad ```", inner)
        self.assertIn("```\\x1b", inner)
        self.assertEqual(self.log(), ["c1: s1, round 2", "c1: s1, round 1"])   # al25 R2
        self.assertEqual(sorted(w["paths"]), ["a.txt", "fixed.txt"])
        self.assertEqual(res.spent_usd, 0.02)
        self.assertEqual(res.rc, 0)

    def test_a_lane_state_folder_with_a_trailing_separator(self):
        self.roots.state = self.roots.state + "/"
        w, v, _r = self.one({"commands": [["true"]]}, lambda t, n, k: put(t, "ok.txt"))
        self.assertEqual(v["proof"], "verified", w)


class ScreenTest(Checks):
    def test_a_check_that_leaves_build_and_pytest_cache_is_verified(self):
        self.ignore(".pytest_cache/")
        w, v, _r = self.one({"commands": [sh("mkdir -p build/x .pytest_cache && echo y > "
                                             "build/x/o && echo z > .pytest_cache/c && "
                                             "mkfifo build/p && ln -s /etc build/l")]},
                            lambda t, n, k: put(t, "ok.txt"))
        self.assertEqual(v["proof"], "verified", w)
        self.assertEqual((w["commit"], w["paths"]), ("ok", ["ok.txt"]))
        self.assertEqual(w["ignored"], [".pytest_cache/", "build/"])

    def test_a_git_in_an_ignored_folder_is_refused_nested(self):
        w, v, _r = self.one({"commands": [sh("mkdir -p build/sub/.GIT")]},
                            lambda t, n, k: put(t, "ok.txt"))
        self.assertEqual((w["commit"], v["why"]), ("refused:nested", "check-wrote:nested"), w)
        self.assertEqual(w["refused"], ["build/sub/.GIT"])

    def test_a_check_that_writes_a_gated_file_leaves_the_earlier_commit(self):
        w, v, _r = self.one({"commands": [sh("echo x > " + GATED)]},
                            lambda t, n, k: put(t, "ok.txt"))
        self.assertEqual((w["commit"], v["why"], w["refused"]),
                         ("refused:gated", "check-wrote:gated", [GATED]), w)
        self.assertEqual(self.log(), ["c1: s1, round 1"])   # al25 R2
        self.assertEqual(w["head"], self.git("rev-parse", "c1").strip())
        self.assertEqual(w["paths"], ["ok.txt"])

    def test_a_passing_check_that_reformats_is_committed_and_run_once_more(self):
        w, v, _r = self.one({"commands": [sh("printf 'tidy\\n' > ok.txt")]},
                            lambda t, n, k: put(t, "ok.txt", "messy\n"))
        self.assertEqual((v["proof"], v["rounds"]), ("verified", 2), w)
        self.assertEqual(self.log(), ["c1: s1, round 1, check 1", "c1: s1, round 1"])   # al25 R2
        self.assertEqual(self.git("show", "c1:ok.txt").strip(), "tidy")

    def test_a_check_that_changes_the_tree_each_run_is_unstable(self):
        w, v, _r = self.one({"commands": [sh("echo $$ >> grow.txt")]},
                            lambda t, n, k: put(t, "ok.txt"))
        self.assertEqual((v["proof"], v["why"], v["rounds"]), ("unverified", "unstable", 2), w)


# -- 7, 8: the record, the line and the exit code ---------------------------------------------

def ok_txt(t, n, k):
    put(t, "ok.txt" if k == 1 else "ok%d.txt" % k)


class WhyTest(Checks):
    """Each `why` of ruling 7, one test each; `check-wrote:` and `unstable` are ScreenTest's,
    `stopped` and `bound` StopTest's and BoundTest's."""

    def why(self, check, writes=ok_txt, **kw):
        w, v, res = self.one(check, writes, **kw)
        self.assertEqual(v["proof"], "unverified", w)
        return w, v, res

    def test_no_check(self):
        res = self.fan(self.job(), writes=lambda t, n, k: put(t, "a.txt"))
        w = self.writes_of(res)[0]
        self.assertEqual(w["verify"], {"proof": "unverified", "why": "no-check", "rounds": 0,
                                       "commands": []})
        self.assertEqual(res.rc, 0)
        line = M.shard(res.shards[0], w)
        self.assertTrue(line.startswith("edited, not verified (no-check) "), line)
        from apilane import verify as V
        self.assertEqual(V.of({"commit": "ok"})["why"], "no-check")   # an older record

    def test_empty(self):
        w, v, res = self.why({"commands": [["true"]]}, writes=None)
        self.assertEqual((v["why"], v["rounds"], w["commit"]), ("empty", 0, "none"))

    def test_refused(self):
        w, v, _r = self.why({"commands": [["true"]]}, writes=lambda t, n, k: put(t, GATED))
        self.assertEqual((v["why"], w["commit"]), ("refused", "refused:gated"))

    def test_state(self):
        w, v, res = self.why({"commands": [["true"]]}, state="timeout")
        self.assertEqual((v["why"], v["rounds"], w["commit"]), ("state:timeout", 0, "ok"))
        self.assertEqual(res.rc, 1)

    def test_failed(self):
        w, v, res = self.why({"commands": [["true"], sh("echo nope; exit 4")], "rounds": 1})
        self.assertEqual((v["why"], v["rounds"], [c["exit"] for c in v["commands"]]),
                         ("failed", 1, [0, 4]))
        self.assertEqual(res.rc, 1)
        line = M.shard(res.shards[0], w)
        self.assertIn("edited, not verified (failed) %s -c 'echo nope; exit 4' exit 4" % SH, line)

    def test_cut_wall(self):
        w, v, _r = self.why({"commands": [sh("sleep 30")], "rounds": 1, "wall_sec": 1})
        self.assertEqual((v["why"], v["commands"][0]["cut"]), ("cut:wall", "wall"))

    def test_cut_memory(self):
        hog = [sys.executable, "-c", "import time; b = bytearray(300 << 20); time.sleep(30)"]
        w, v, _r = self.why({"commands": [hog], "rounds": 1, "memory_mb": 50, "wall_sec": 20})
        self.assertEqual((v["why"], v["commands"][0]["cut"]), ("cut:memory", "memory"))

    def test_rounds(self):
        w, v, _r = self.why({"commands": [["false"]], "rounds": 2})
        self.assertEqual((v["why"], v["rounds"]), ("rounds", 2))
        self.assertEqual(self.calls[1:], [("shard", 1, 1), ("shard", 1, 2)])
        self.assertEqual(self.log(), ["c1: s1, round 2", "c1: s1, round 1"])   # al25 R2

    def test_budget(self):
        w, v, res = self.why({"commands": [["false"]]}, cost=lambda n, k: res_grant[0] - 0.5)
        self.assertEqual((v["why"], v["rounds"]), ("budget", 1))
        self.assertEqual(self.calls[1:], [("shard", 1, 1)])

    def test_no_progress(self):
        w, v, _r = self.why({"commands": [["false"]]},
                            writes=lambda t, n, k: put(t, "a.txt") if k == 1 else None)
        self.assertEqual((v["why"], v["rounds"], w["commit"], w["paths"]),
                         ("no-progress", 1, "ok", ["a.txt"]))

    def test_the_line_of_a_verified_shard(self):
        w, v, res = self.one({"commands": [["true"], ["true"]]}, ok_txt)
        line = M.shard(res.shards[0], w)
        self.assertTrue(line.startswith("verified, 2 commands, round 1 "), line)
        self.assertEqual(res.shards[0].state, "ok")


res_grant = [10.0]      # the implement type's floor: the one shard's grant


# -- 9, 10: the bound, a stop, git under a running helper --------------------------------------

class JobsTest(Checks):
    def test_three_writers_with_check_jobs_1_never_run_two_checks_at_once(self):
        lock = os.path.join(self.root, "one-at-a-time")
        check = sh("mkdir '%s' || exit 9; sleep 0.4; rmdir '%s'" % (lock, lock))
        res = self.fan(self.cjob({"commands": [check], "jobs": 1, "rounds": 1}, shards=3),
                       writes=ok_txt)
        ws = self.writes_of(res)
        self.assertEqual([w["verify"]["proof"] for w in ws], ["verified"] * 3, ws)
        self.assertEqual(res.rc, 0)


def _sleepers(tag, lines=None):
    if lines is None:
        out = subprocess.run(["/bin/ps", "-axo", "command"], capture_output=True, text=True).stdout
        lines = out.splitlines()
    whole = re.compile(r"(?<![\w.])" + re.escape(tag) + r"(?![\w.])")
    return [l for l in lines if whole.search(l) and "ps -axo" not in l]


class SleepersTest(unittest.TestCase):   # n182: a tag is matched whole, never inside a longer word
    def test_a_tag_matches_only_a_whole_word_of_a_command_line(self):
        lines = ["sleep 31.25", "/bin/sh -c sleep 31.25", "/bin/sh -c sleep 31.25; true",
                 "sleep 31.250", "xsleep 31.25", "/bin/sh -c sleep 31.25x", "ps -axo command sleep 31.25"]
        self.assertEqual(_sleepers("sleep 31.25", lines),
                         ["sleep 31.25", "/bin/sh -c sleep 31.25", "/bin/sh -c sleep 31.25; true"])


class StopTest(Checks):
    def test_a_stop_during_a_check_leaves_a_settled_record_and_no_process(self):
        tag = "sleep 31.25"
        over = threading.Event()

        def stop():     # TERM once the check's own process is seen, or at the cap
            end = time.monotonic() + scaled(10)
            while not over.is_set() and time.monotonic() < end and not _sleepers(tag):
                time.sleep(0.1)
            if not over.is_set():
                os.kill(os.getpid(), signal.SIGTERM)
        t0 = time.monotonic()
        threading.Thread(target=stop, daemon=True).start()
        try:
            w, v, res = self.one({"commands": [sh(tag)]}, ok_txt)
        finally:
            over.set()
        self.assertLess(time.monotonic() - t0, min(scaled(20), 30))    # under the check's sleep
        self.assertEqual((v["proof"], v["why"], w["commit"]), ("unverified", "stopped", "ok"), w)
        self.assertEqual(v["commands"][0]["cut"], "stopped")
        self.assertEqual(self.log(), ["c1: s1, round 1"])   # al25 R2
        self.assertEqual(_sleepers(tag), [])
        self.assertEqual(res.rc, 1)


class BoundTest(Checks):
    def test_a_job_passing_its_bound_at_run_time_is_ended(self):
        w, v, res = self.one({"commands": [sh("sleep 32.5")]}, ok_txt, bound_sec=1)
        self.assertEqual((v["why"], w["commit"]), ("bound", "ok"), w)
        self.assertEqual(res.shards[0].reason, "signal:bound")
        self.assertEqual(_sleepers("sleep 32.5"), [])

    def test_a_job_with_no_check_has_no_run_time_bound(self):
        res = self.fan(self.job(), writes=ok_txt, bound_sec=0.001)
        self.assertEqual((res.rc, self.writes_of(res)[0]["commit"]), (0, "ok"))


class GitTest(Checks):
    def test_a_held_lock_is_waited_for_then_refused_with_gits_line(self):
        tree = os.path.join(self.root, "t")
        self.git("worktree", "add", "-q", "-b", "t", tree)
        put(tree, "n.txt")
        lock = os.path.join(self.repo, ".git", "worktrees", "t", "index.lock")
        open(lock, "w").close()
        threading.Timer(1.0, os.unlink, (lock,)).start()
        self.assertEqual(W.commit_paths(tree, ["n.txt"], ("m", "b")), (True, None))
        put(tree, "o.txt")
        open(lock, "w").close()
        with mock.patch.object(W, "LOCK_RETRY_SEC", 0.5):
            ok, line = W.commit_paths(tree, ["o.txt"], ("m", "b"))
        self.assertFalse(ok)
        self.assertIn("index.lock", line)

    def test_a_worktree_removed_under_a_helper_fails_it_and_the_others_go_on(self):
        def writes(tree, n, k):
            put(tree, "f%d.txt" % n)
            if n == 1:
                self.git("worktree", "remove", "--force", tree)
        res = self.fan(self.cjob({"commands": [["true"]]}, shards=2), writes=writes)
        ws = self.writes_of(res)
        self.assertEqual((res.shards[0].state, ws[0]["commit"]), ("failed", "refused:git"), ws[0])
        self.assertEqual((res.shards[1].state, ws[1]["verify"]["proof"]), ("ok", "verified"))
        self.assertEqual(res.rc, 1)

    # ag3: a helper's `worktree remove` empties `.git/worktrees` and git deletes that folder; a
    # lane's `worktree add` for another shard between git making it and making the shard's own
    # folder in it is refused and leaves nothing (check 7840's red, 1 run in 240). Forced here:
    # shard 2's add gets the refusal git gave in that race, `refusals` times.
    RACE = ("Preparing worktree (checking out 'c1-02')\nfatal: could not create directory of "
            "'.git/worktrees/c1-02': Invalid argument\n")

    def raced(self, refusals):
        real, refused = W.git, []

        def git(path, *args, **k):
            if args[:2] == ("worktree", "add") and os.path.basename(args[2]) == "c1-02" and (
                    len(refused) < refusals):
                refused.append(args)
                return 128, b"", self.RACE
            return real(path, *args, **k)

        def writes(tree, n, k):
            put(tree, "f%d.txt" % n)
            if n == 1:
                self.git("worktree", "remove", "--force", tree)
        with mock.patch.object(W, "git", git):
            res = self.fan(self.cjob({"commands": [["true"]]}, shards=2), writes=writes)
        return res, self.writes_of(res), refused

    def test_a_sibling_removal_racing_a_helpers_worktree_add_never_skips_it(self):
        res, ws, refused = self.raced(1)
        self.assertEqual(len(refused), 1)
        self.assertEqual((res.shards[0].state, ws[0]["commit"]), ("failed", "refused:git"), ws[0])
        self.assertEqual((res.shards[1].state, ws[1]["verify"]["proof"]), ("ok", "verified"),
                         ws[1])
        self.assertEqual(res.rc, 1)

    def test_an_add_refused_at_every_try_is_still_the_shards_reason(self):
        res, ws, refused = self.raced(99)
        self.assertEqual(len(refused), W.ADD_TRIES)
        self.assertEqual((res.shards[1].state, res.shards[1].reason),
                         ("skipped", "worktree"))
        self.assertEqual(ws[1]["error"], "worktree:fatal: could not create directory of "
                                         "'.git/worktrees/c1-02': Invalid argument", ws[1])


# -- 12: what does not move -----------------------------------------------------------------------

class PinTest(al20.Writers):
    def test_a_job_with_no_check_is_byte_equal_to_the_pins_but_for_ruling_8(self):
        with open(PIN) as fh:
            pin = json.load(fh)
        now = al20.one_shard_record(self)
        self.assertEqual(now["write"]["verify"]["why"], "no-check")
        self.assertTrue(now["lines"][0].startswith("edited, not verified (no-check) "))
        self.assertNotIn("check", now["plan"])
        self.assertEqual(json.dumps(al20.but_al21b(now), sort_keys=True, indent=1),
                         json.dumps(pin, sort_keys=True, indent=1))


@unittest.skipUnless(sys.platform == "darwin", "a rule of macOS's profile is left out")
class MacTest(Checks):
    def test_a_job_that_names_a_check_is_refused_unproved_with_nothing_injected(self):
        """On a Mac where the rule that hides a process's values does not hold (design/66, 2.3)."""
        from apilane import wall
        real = wall.wrap

        def wrap(argv, **kw):
            return [a.replace("(deny sysctl-read", "(allow sysctl-read") for a in real(argv, **kw)]
        with mock.patch.object(wall, "wrap", wrap):
            code, fields = code_of(self.fan, self.cjob({"commands": [["true"]]}),
                                   check_probe=None, wrap=None)
        self.assertEqual(code, "check.unproved", fields)
        self.assertIn("environ", fields["failed"])
        self.assertEqual(self.branches(), ["main"])


# -- review 1: the six blocks and the notes that ride -------------------------------------------

def _gitdir(tree):
    with open(os.path.join(tree, ".git")) as fh:
        return fh.read().split("gitdir:", 1)[1].strip()


def _count(path):
    try:
        with open(path) as fh:
            return int(fh.read())
    except OSError:
        return 0


def _with_check_run(test, wrap_run):
    """Each Context's `check_run` replaced by `wrap_run(real)` for the test."""
    from apilane import verify as V
    real = V.Context.__init__

    def init(self_, *a, **k):
        real(self_, *a, **k)
        self_.check_run = wrap_run(self_.check_run, self_)
    V.Context.__init__ = init
    test.addCleanup(setattr, V.Context, "__init__", real)


class RerunTest(Checks):
    """B1: `rounds` check runs and one re-run a shard, `rounds + 1` in all."""

    def test_the_reviewers_alternating_check_makes_three_runs_and_ends_unstable(self):
        cnt = os.path.join(self.root, "cnt")
        script = ("n=$(cat %s 2>/dev/null || echo 0); n=$((n+1)); echo $n > %s; "
                  "if [ $((n %% 2)) = 1 ]; then echo $n >> f.txt; exit 0; else exit 1; fi"
                  % (cnt, cnt))
        w, v, res = self.one({"commands": [sh(script)], "rounds": 2, "wall_sec": 600},
                             lambda t, n, k: put(t, "t%d.txt" % k))
        # run 1 passes and changes (the re-run is spent), run 2 fails (round 1 of 2), a mend
        # turn, run 3 passes and changes again: unstable
        self.assertEqual((_count(cnt), v["rounds"], v.get("why")), (3, 3, "unstable"), v)
        self.assertEqual([c for c in self.calls if isinstance(c, tuple)],
                         [("shard", 1, 1), ("shard", 1, 2)])

    def test_the_check_runs_never_pass_rounds_plus_one(self):
        for rounds in range(1, 6):
            with self.subTest(rounds=rounds):
                cnt = os.path.join(self.root, "cnt%d" % rounds)
                # the worst sequence: rounds - 1 failures, then a pass that changes, each time
                script = ("n=$(cat %s 2>/dev/null || echo 0); n=$((n+1)); echo $n > %s; "
                          "if [ $n -lt %d ]; then exit 1; fi; echo $n >> f.txt"
                          % (cnt, cnt, rounds))
                res = self.fan(self.cjob({"commands": [sh(script)], "rounds": rounds},
                                         id="r%d" % rounds),
                               writes=lambda t, n, k: put(t, "t%d.txt" % k))
                v = self.writes_of(res)[0]["verify"]
                self.assertEqual((_count(cnt), v["rounds"]), (rounds + 1, rounds + 1), v)
                self.assertEqual(v["why"], "unstable")
                self.assertLessEqual(_count(cnt) - 1, RUNS.helper_sec(
                    self.cjob({"commands": [sh(script)], "rounds": rounds}), self.lane()))


class LaneRefusalTest(Checks):
    """B2 and B3: the job's own words the runner refuses are refused at the plan; a refusal at the
    run ends the shard with no mend turn, under the refused command's number and argv."""

    def test_an_env_value_the_runner_refuses_is_refused_at_the_plan(self):
        from apilane import check as CK
        for value in ("\ud800", "a" * (CK.WORD_MAX + 1)):
            job = self.cjob({"commands": [["true"]], "env": {"X": value}, "rounds": 3})
            code, fields = code_of(F.plan, job, lane=self.lane(), roots=self.roots)
            self.assertEqual((code, fields.get("name")), ("check.env", "X"), fields)
            code, _f = code_of(self.fan, job)
            self.assertEqual(code, "check.env")
            self.assertEqual((self.calls, self.branches()), ([], ["main"]))

    def test_a_command_gone_at_the_run_ends_the_shard_with_no_mend_turn(self):
        import stat as _stat
        bindir = os.path.join(self.root, "bin")
        os.makedirs(bindir)
        tool = os.path.join(bindir, "al21b-tool")
        with open(tool, "w") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        os.chmod(tool, _stat.S_IRWXU)
        old = os.environ["PATH"]
        os.environ["PATH"] = bindir + ":" + old
        self.addCleanup(os.environ.__setitem__, "PATH", old)

        def writes(t, n, k):
            put(t, "t%d.txt" % k)
            if k == 1 and os.path.exists(tool):
                os.unlink(tool)
        w, v, res = self.one({"commands": [["true"], ["al21b-tool", "x"]], "rounds": 2}, writes)
        self.assertEqual([c for c in self.calls if isinstance(c, tuple)], [("shard", 1, 1)])
        self.assertEqual((v["proof"], v["why"], w["commit"]),
                         ("unverified", "check-refused:check.command", "ok"), v)
        last = v["commands"][-1]
        self.assertEqual(last["argv"], ["al21b-tool", "x"])
        self.assertIn("command 2, al21b-tool x, was refused", last["refused"])
        self.assertIn("0 command(s) before it ran", last["refused"])
        self.assertEqual(M.proof_text(w), "edited, not verified (check-refused:check.command) "
                                          "al21b-tool x refused")
        prompt = V_mend(last)
        self.assertIn('The command that failed: ["al21b-tool", "x"]', prompt)
        self.assertNotIn("..", prompt)          # note 3: one full stop


def V_mend(rec):
    from apilane import verify as V
    return V.mend_prompt("P", turn=2, left=1, paths=["a"], rec=rec)


class GateLinkTest(Checks):
    """B4: `.claude` and `.claude/edit-gates` are read only where real; a link is refused."""

    def test_a_claude_link_a_check_made_is_refused_and_never_read_through(self):
        out = os.path.join(self.root, "outside")
        os.makedirs(out)
        with open(os.path.join(out, "edit-gates"), "w") as fh:
            fh.write("g.txt\n")
        self.ignore(".claude")
        opened = []
        real_open = os.open

        def spy(path, flags, *a, **k):
            if isinstance(path, str) and k.get("dir_fd") is None:
                opened.append(os.path.realpath(path))
            return real_open(path, flags, *a, **k)
        with mock.patch.object(os, "open", spy):
            w, v, res = self.one({"commands": [sh("ln -sfn %s .claude && echo x > g.txt" % out)]},
                                 ok_txt)
        self.assertEqual([p for p in opened if p.startswith(out)], [])
        self.assertEqual((w["commit"], v["why"]), ("refused:kind", "check-wrote:kind"), w)
        self.assertIn(".claude", w["refused"])
        self.assertEqual(self.log(), ["c1: s1, round 1"])   # al25 R2

    def test_the_screen_reads_a_real_list_and_refuses_a_linked_one(self):
        tree = os.path.join(self.root, "t")
        os.makedirs(os.path.join(tree, ".claude"))
        put(tree, ".claude/edit-gates", "g.txt\n")
        self.assertEqual(W.own_gates(tree), (["g.txt"], []))
        os.unlink(os.path.join(tree, ".claude", "edit-gates"))
        os.symlink(os.path.join(self.root, "elsewhere"), os.path.join(tree, ".claude",
                                                                      "edit-gates"))
        self.assertEqual(W.own_gates(tree), ([], [".claude/edit-gates"]))


class GitLockTest(Checks):
    """B5: git's lock held past the retry keeps the turn's state; `git`, or `stopped` on a stop."""

    def _go(self, stop):
        seen = {}

        def wrap_run(real, ctx):
            def run(*a, **k):
                out = real(*a, **k)
                lock = os.path.join(_gitdir(k["worktree"]), "index.lock")
                open(lock, "w").close()
                seen["lock"] = lock
                if stop:
                    ctx.stop.set()
                return out
            return run
        _with_check_run(self, wrap_run)

        def settle(*a, **k):
            rec = W.settle(*a, **k)
            if seen.get("lock") and os.path.exists(seen["lock"]):
                os.unlink(seen["lock"])
            return rec
        with mock.patch.object(W, "LOCK_RETRY_SEC", 0.3):
            return self.one({"commands": [sh("echo y > g.txt")]}, ok_txt, settle_write=settle)

    def test_a_held_lock_without_a_stop_reads_git(self):
        w, v, res = self._go(False)
        self.assertEqual((w["state"], w["commit"], v["why"]), ("ok", "refused:git", "git"), w)
        self.assertIn("index.lock", w["error"])
        self.assertEqual(w["head"], self.git("rev-parse", "c1").strip())

    def test_a_held_lock_with_a_stop_reads_stopped(self):
        w, v, res = self._go(True)
        self.assertEqual((w["state"], w["commit"], v["why"]), ("ok", "refused:git", "stopped"), w)


class EmptyBranchTest(Checks):
    """B6: before each check, a branch with no change from `from_sha` ends `empty`."""

    def test_a_mend_turn_that_removes_the_whole_change_is_empty(self):
        cnt = os.path.join(self.root, "cnt")

        def writes(tree, n, k):
            if k == 1:
                put(tree, "a.txt")
            else:
                os.unlink(os.path.join(tree, "a.txt"))
        w, v, res = self.one({"commands": [sh("echo x >> %s; test ! -e a.txt" % cnt)]}, writes)
        with open(cnt) as fh:
            self.assertEqual(len(fh.read().splitlines()), 1)
        self.assertEqual((v["proof"], v["why"], w["paths"]), ("unverified", "empty", []), v)
        self.assertEqual(M.proof_text(w), "edited, not verified (empty)")
        self.assertEqual(self.git("diff", "--name-only", "main", "c1"), "")


class FaultTest(Checks):
    """Note 1: a raise in the steps that is no CheckError leaves a record of the branch."""

    def test_a_fault_in_the_check_leaves_what_the_branch_holds(self):
        def wrap_run(real, ctx):
            def boom(*a, **k):
                raise RuntimeError("injected")
            return boom
        _with_check_run(self, wrap_run)
        w, v, res = self.one({"commands": [["true"]]}, ok_txt)
        self.assertEqual((w["commit"], w["paths"], w["error"]), ("ok", ["ok.txt"],
                                                                 "error:RuntimeError"), w)
        self.assertEqual(w["head"], self.git("rev-parse", "c1").strip())
        self.assertEqual((v["proof"], v["why"]), ("unverified", "state:failed"))
        self.assertEqual(res.spent_usd, 0.01)


class RunRecordTest(Checks):
    """Note 6: run.json keeps round 1's `started` and `grant_usd`; `pid` is the live turn's."""

    def test_after_two_turns(self):
        def writes(tree, n, k):
            put(tree, "t%d.txt" % k)
            path = os.path.join(self.roots.state, "runs", "c1-01", "run.json")
            RUN._write_json(path, {"id": "c1-01", "started": "T%d" % k, "grant_usd": float(k),
                                   "pid": 100 + k, "pid_started": "p%d" % k})
        w, v, res = self.one({"commands": [sh("test -e t2.txt")]}, writes)
        self.assertEqual(v["proof"], "verified", v)
        with open(os.path.join(self.roots.state, "runs", "c1-01", "run.json")) as fh:
            rec = json.load(fh)
        self.assertEqual((rec["started"], rec["grant_usd"], rec["pid"], rec["pid_started"],
                          rec["turns"]), ("T1", 1.0, 102, "p2", 2))


class LateStopTest(Checks):
    """Note 8: a stop set after the steps' last stop test, before the mend turn's process."""

    def test_the_mend_turn_is_handed_the_stop(self):
        seen = []
        real_fan = self.fan

        def wrap_run(real, ctx):
            inner = ctx.run_shard

            def run_shard(shard, **k):
                ctx.stop.set()                  # the stop lands at the turn's entry
                seen.append(k.get("stop"))
                return inner(shard, **k)
            ctx.run_shard = run_shard
            return real
        _with_check_run(self, wrap_run)
        res = real_fan(self.cjob({"commands": [sh("test -e t2.txt")]}),
                       writes=lambda t, n, k: put(t, "t%d.txt" % k))
        w = self.writes_of(res)[0]
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0] is not None and seen[0].is_set())
        self.assertEqual(w["verify"]["why"], "stopped")

    def test_a_turn_whose_stop_is_set_ends_its_group_once_recorded(self):
        tag = "sleep 91.75"
        stop = threading.Event()
        stop.set()
        t0 = time.monotonic()
        res = RUN.run_shard(J.Shard("a", "review", "p"), number=1, grant_usd=0.5, fanout="f1",
                            session="s", roots=self.roots, lane=self.lane(),
                            claude="/opt/x/claude", dirs=[self.root],
                            timeout_sec=int(scaled(30)), wrap=lambda a, **k: [SH, "-c", tag],
                            key=lambda: al9b.KEY, stop=stop, keep={"started": "T1", "grant_usd": 9.0})
        self.assertLess(time.monotonic() - t0, scaled(10))
        self.assertNotEqual(res.state, "ok")
        self.assertEqual(_sleepers(tag), [])
        with open(os.path.join(self.roots.state, "runs", "f1-01", "run.json")) as fh:
            rec = json.load(fh)
        self.assertEqual((rec["started"], rec["grant_usd"]), ("T1", 9.0))


class StopWaitTest(Checks):
    """Ruling 10: `fanout stop` waits STOP_SEC and the lock's bound for a job that writes."""

    def _plant(self, fid, writes, writing=False):
        folder = RUNS.folder(self.roots, fid)
        os.makedirs(folder)
        start = {"id": fid, "pid": 4242, "pid_started": "s", "session": "sess-1"}
        if writing is not None:     # review 2 note 4: the job's own record says it
            start["writing"] = bool(writes or writing)
        RUN._write_json(os.path.join(folder, "start.json"), start)
        if writes:
            run_dir = os.path.join(self.roots.state, "runs", fid + "-01")
            os.makedirs(run_dir)
            RUN._write_json(os.path.join(run_dir, "run.json"),
                            {"id": fid + "-01", "worktree": "/made/up", "label": "s1",
                             "type": "implement"})

    def _stop(self, fid):
        t = [0.0]

        def sleep(s):
            t[0] += max(s, 0.05)
        with mock.patch.object(RUNS, "row", lambda *a, **k: {}), \
                mock.patch.object(RUNS, "end_groups", lambda *a, **k: 0):
            # the run settles 25 s after the stop: past STOP_SEC, inside the lock's bound
            return RUNS.stop(self.roots, fid, session="sess-1",
                             alive=lambda pid, at: t[0] < 25, kill=lambda *a: None,
                             killpg=lambda *a: None, clock=lambda: t[0], sleep=sleep)

    def test_a_writing_job_is_not_deaf_inside_the_locks_bound(self):
        self._plant("w9", True)
        out = self._stop("w9")
        self.assertNotEqual(out["kind"], "deaf", out)
        self.assertGreaterEqual(out["waited"], 25)

    def test_a_reading_job_waits_stop_sec_as_today(self):
        self._plant("r9", False)
        out = self._stop("r9")
        self.assertEqual(out["kind"], "deaf", out)
        self.assertLess(abs(out["waited"] - RUNS.STOP_SEC), 1)


class DryRunTest(Checks):
    """Notes 4 and 5: the dry run and a detached parent read the probe record's verdict."""

    def test_the_record_decides_and_no_probe_runs(self):
        from apilane import probe as P, wall as WL
        job = self.cjob({"commands": [["true"]]})
        self.assertIsNone(F.check_on_file(self.roots))      # no record: the pass is owed
        rec = {"schema": P.SCHEMA, "check": {"platform": sys.platform, "backend": WL.backend(),
                                             "version": P.plugin_version(), "ok": False,
                                             "macos": P.macos_version(),
                                             "checks": [{"name": n, "ok": n != "environ"}
                                                        for n in P.CHECK_CHECKS]}}
        os.makedirs(self.roots.state, exist_ok=True)
        with open(os.path.join(self.roots.state, "probe.json"), "w") as fh:
            json.dump(rec, fh)
        self.assertEqual(F.check_on_file(self.roots), ["environ"])
        self.assertIsNotNone(job.check)
        self.assertIn("owed", M.say("check.owed"))


# -- review 2 -------------------------------------------------------------------------------------

def _rmtree(rel):
    import shutil
    return lambda t, n, k: shutil.rmtree(os.path.join(t, rel))


class Base(Checks):
    def base(self, files, links=()):
        for rel, text in files.items():
            al9b.put(os.path.join(self.repo, rel), text)
        for rel, target in links:
            os.symlink(target, os.path.join(self.repo, rel))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")

    def roots_left(self):
        """Every commit with no parent the repo's refs reach: main's root alone (B2)."""
        return self.git("rev-list", "--all", "--max-parents=0").split()


class DeleteFolderTest(Base):
    """Review 2 B1: a part of a changed path that is missing is a deletion, and passes."""

    def case(self, check, rel, want):
        self.base({"d/a.txt": "a\n", "d/b.txt": "b\n", "x/y/z.txt": "z\n", "keep.txt": "k\n"})
        res = self.fan(self.cjob(check), writes=_rmtree(rel))
        w = self.writes_of(res)[0]
        self.assertEqual((w["commit"], w["refused"], w["paths"]), ("ok", [], want), w)
        self.assertEqual(w["verify"]["proof"], "verified" if check else "unverified")

    def test_a_deleted_folder_commits_with_a_check(self):
        self.case({"commands": [["true"]]}, "d", ["d/a.txt", "d/b.txt"])

    def test_a_deleted_folder_commits_with_none(self):
        self.case(None, "d", ["d/a.txt", "d/b.txt"])

    def test_a_deleted_nested_folder_commits_with_a_check(self):
        self.case({"commands": [["true"]]}, "x", ["x/y/z.txt"])

    def test_a_deleted_nested_folder_commits_with_none(self):
        self.case(None, "x", ["x/y/z.txt"])

    def test_a_check_that_deletes_a_tracked_folder_is_verified(self):
        self.base({"d/a.txt": "a\n", "d/b.txt": "b\n"})
        w, v, res = self.one({"commands": [sh("rm -rf d")]}, ok_txt)
        self.assertEqual((w["commit"], v["proof"]), ("ok", "verified"), w)
        self.assertEqual(w["paths"], ["d/a.txt", "d/b.txt", "ok.txt"])


class BranchGoneTest(Base):
    """Review 2 B2: the lane commits only onto the head it last saw; a branch gone or moved under
    a helper fails it with `refused:git`, and the others go on."""

    def two(self, check, act):
        def writes(tree, n, k):
            put(tree, "f%d.txt" % n)
            if n == 1:
                act(tree)
        res = self.fan(self.cjob(check, shards=2), writes=writes)
        ws = self.writes_of(res)
        self.assertEqual((res.shards[0].state, ws[0]["commit"], ws[0]["verify"].get("why")),
                         ("failed", "refused:git", "state:failed"), ws[0])
        self.assertIn("gone or moved", ws[0]["error"])
        self.assertEqual((res.shards[1].state, ws[1]["commit"]), ("ok", "ok"), ws[1])
        if check:
            self.assertEqual(ws[1]["verify"]["proof"], "verified")
        self.assertEqual(res.rc, 1)
        self.assertEqual(self.roots_left(), [self.git("rev-list", "--max-parents=0",
                                                      "main").strip()])
        self.assertIn("gone or moved", M.shard(res.shards[0], ws[0]))
        return ws

    def delete(self, tree):
        self.git("update-ref", "-d", self.git("-C", tree, "symbolic-ref", "HEAD").strip())

    def test_a_branch_deleted_under_a_helper_with_no_check(self):
        ws = self.two(None, self.delete)
        self.assertNotIn(ws[0]["branch"], self.branches())

    def test_a_branch_deleted_under_a_helper_with_a_check(self):
        ws = self.two({"commands": [["true"]]}, self.delete)
        self.assertNotIn(ws[0]["branch"], self.branches())

    def test_a_branch_moved_under_a_helper(self):
        moved = {}

        def move(tree):
            ref = self.git("-C", tree, "symbolic-ref", "HEAD").strip()
            sha = self.git("commit-tree", "main^{tree}", "-p", "main", "-m", "elsewhere").strip()
            self.git("update-ref", ref, sha)
            moved["sha"] = sha
        ws = self.two(None, move)
        self.assertEqual(self.git("rev-parse", ws[0]["branch"]).strip(), moved["sha"])

    def test_a_branch_deleted_by_a_check_after_the_first_commit(self):
        # the check deletes the branch and changes the tree: the re-run's commit finds it gone
        w, v, res = self.one({"commands": [sh("git -C %s update-ref -d refs/heads/c1 && "
                                              "echo y > g.txt" % self.repo)]}, ok_txt)
        self.assertEqual((w["state"], w["commit"], v["why"]),
                         ("failed", "refused:git", "state:failed"), w)
        self.assertIn("gone or moved", w["error"])
        self.assertEqual(res.rc, 1)
        self.assertNotIn("c1", self.branches())
        self.assertEqual(len(self.roots_left()), 1)


class NoCheckScreenTest(Base):
    """Review 2 note 1: a job with no check has the pin's screen, byte for byte; with a check the
    strict read stays, and a repo whose `.claude` is a link cannot name one."""

    def no_check(self, writes):
        res = self.fan(self.cjob(None), writes=writes)
        return self.writes_of(res)[0]

    def test_a_tracked_claude_link_commits(self):
        self.base({"shared/edit-gates": "nothing-here\n"}, links=((".claude", "shared"),))
        self.assertEqual(self.no_check(ok_txt)["commit"], "ok")

    def test_a_tracked_edit_gates_link_commits(self):
        self.base({"shared/g": "nothing-here\n", ".claude/settings.json": "{}\n"},
                  links=((".claude/edit-gates", "../shared/g"),))
        self.assertEqual(self.no_check(ok_txt)["commit"], "ok")

    def test_a_folder_replaced_by_a_file_is_refused_git(self):
        self.base({"d/a.txt": "a\n"})

        def writes(t, n, k):
            _rmtree("d")(t, n, k)
            put(t, "d", "now a file\n")
        self.assertEqual(self.no_check(writes)["commit"], "refused:git")

    def test_a_deleted_folder_commits(self):
        self.base({"d/a.txt": "a\n"})
        self.assertEqual(self.no_check(_rmtree("d"))["commit"], "ok")

    def test_with_a_check_a_tracked_claude_link_is_refused_by_its_path(self):
        self.base({"shared/edit-gates": "nothing-here\n"}, links=((".claude", "shared"),))
        w, v, res = self.one({"commands": [["true"]]}, ok_txt)
        self.assertEqual((w["commit"], w["refused"], v["why"]),
                         ("refused:kind", [".claude"], "refused"), w)


class ArgRoomTest(Checks):
    """Review 2 note 2: the plan counts a command's room as the run does."""

    def test_the_reviewers_size_is_refused_at_the_plan(self):
        argv = ["/bin/echo"] + ["a" * 130500] * 8
        job = self.cjob({"commands": [argv], "rounds": 3})
        code, fields = code_of(F.plan, job, lane=self.lane(), roots=self.roots)
        self.assertEqual(code, "check.command", fields)
        code, _f = code_of(self.fan, job)
        self.assertEqual((code, self.calls, self.branches()), ("check.command", [], ["main"]))


class NoNumberTest(Checks):
    """Review 2 note 3: a refusal with no command's number records no argv, and the line names
    none."""

    def test_a_folder_refusal_before_the_commands(self):
        from apilane import check as CK

        def wrap_run(real, ctx):
            def run(*a, **k):
                raise CK.CheckError("check.folder", path="/made/up", why="a folder refused")
            return run
        _with_check_run(self, wrap_run)
        w, v, res = self.one({"commands": [["true"], ["true"]]}, ok_txt)
        last = v["commands"][-1]
        self.assertNotIn("argv", last)
        self.assertEqual(M.proof_text(w),
                         "edited, not verified (check-refused:check.folder) refused")


class StopReadTest(Checks):
    """Review 2 note 4: the stop's wait reads the job's own record, not a shard's run.json."""
    _plant = StopWaitTest._plant
    _stop = StopWaitTest._stop

    def test_a_writing_job_with_no_run_json_yet_gets_the_longer_wait(self):
        self._plant("w8", False, writing=True)
        self.assertNotEqual(self._stop("w8")["kind"], "deaf")

    def test_an_unreadable_record_gets_the_longer_wait(self):
        self._plant("u8", False, writing=None)
        self.assertNotEqual(self._stop("u8")["kind"], "deaf")


if __name__ == "__main__":
    unittest.main(verbosity=1)
