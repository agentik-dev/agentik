#!/usr/bin/python3
"""Packet al20-writers-job: several writing shards in one job, each in its own worktree and branch
(rulings 2 to 9), the role text with no size (1), the edit-gates list opened without following a
link or blocking on a FIFO (10), and `fanout diff`'s check list, state and gate line (11).

Run as `python3 tests/test_al20_writers_job.py [Class]`, or with `--pin OUT` to write the
one-shard record this checkout makes (the golden `tests/al20-one-shard.json` was taken so at the
pin). No test starts the real claude: every repo is a throwaway in a temp folder, every shard a
stand-in, every run a record under a temp state root, every key made up, the wall a list's copy.
Stdlib, 3.9.
"""
import io
import json
import os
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
# The commits a test makes are the same at every run: the golden holds their shas.
os.environ.update(GIT_AUTHOR_DATE="2026-01-01T00:00:00Z", GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
import test_al9b_implement as al9b  # noqa: E402  (its throwaway repo and its stand-ins)
from _timing import scaled  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import types as T  # noqa: E402
from apilane import write as W  # noqa: E402

GOLDEN = os.path.join(HERE, "al20-one-shard.json")
SESSION = "s-al20-made-up"
ROLE = ("You are making a change to a repository, as the brief you are given asks. Your working "
        "folder is a new git worktree of it: write only there, never outside it. Your tools are "
        "Read and Edit, by exact file path. To make a new file, Edit its path with an empty "
        "old_string and the file's whole text as new_string. There is no shell, no test run and "
        "no way to invoke a binary, so do not try. Never write a .git, a CLAUDE.md, a "
        "DECISIONS.md, a settings.json or a file under hooks/: the lane refuses the whole change "
        "if you do. Build the whole of what the brief asks. Stop when it is done, or when "
        "something the brief does not cover blocks you, and say which. Do not commit; the lane "
        "commits what you wrote. End with a short summary of what changed and which test or "
        "command would prove it.")


def code_of(fn, *a, **k):
    try:
        fn(*a, **k)
    except Exception as e:   # noqa: BLE001 -- the code is the answer
        return getattr(e, "code", type(e).__name__), getattr(e, "fields", {})
    return None, {}


def obj_of(shards, **kw):
    obj = {"schema": J.SCHEMA, "id": "w1", "budget_usd": 3.0, "repo": "/nowhere",
           "shards": [{"label": "s%d" % n, "type": t, "prompt": "do it"}
                      for n, t in enumerate(shards, 1)]}
    obj.update(kw)
    return obj


def result_obj(res, session):
    """The record `fanout` writes as fanout.json, as this checkout's CLI builds it."""
    if hasattr(CLI, "result_obj"):
        return CLI.result_obj(res, session)
    obj = {"schema": "agentik.fanout/1", "id": res.id, "rc": res.rc, "session": session,
           "spent_usd": res.spent_usd, "budget_usd": res.budget_usd,
           "shards": [CLI._as_dict(s) for s in res.shards]}
    if res.write is not None and obj["shards"]:
        obj["shards"][0]["write"] = res.write   # the pin's form: one record, on the first shard
    return obj


class Writers(al9b.World):
    """The World of al9b with a fan-out whose stand-in shards each know their own number."""

    def job(self, id="w1", label="fix", repo=None, frm="main", shards=None, kinds=None):
        if kinds:
            shards = tuple(J.Shard("s%d" % n, k, "do it") for n, k in enumerate(kinds, 1))
        return J.Job(id, 3.0, (), shards or (J.Shard(label, "implement", "make it so"),), None, 4,
                     900, None, repo or self.repo, frm)

    def fan(self, job, writes=None, state="ok", lane=None, after=None, **kw):
        """`writes(worktree, n)` is shard n's work; `after(n)` runs once it is done."""
        self.calls, self.trees = [], {}

        def run_shard(shard, **k):
            n = k["number"]
            run = "%s-%02d" % (k["fanout"], n)
            self.calls.append(("shard", n))
            run_dir = os.path.join(self.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            RUN.write_json(os.path.join(run_dir, "run.json"), {"id": run, "type": shard.type})
            self.trees[n] = k["write"]["worktree"]
            if writes:
                writes(k["write"]["worktree"], n)
            if after:
                after(n)
            return al9b.ShardResult(shard.label, shard.type, state, 0.01, False, None, None, "m")

        def probe(c):
            self.calls.append("probe")
            return {"ok": True, "restricted": None}

        self.events = []
        args = dict(run_shard=run_shard, wrap=lambda a, **k: list(a), key=lambda: al9b.KEY,
                    ensure_probe=probe, started=lambda pid: "s",
                    emit=lambda e, **f: self.events.append((e, f)),
                    check_dirs=lambda d, home: [os.path.realpath(x) for x in d])
        args.update(kw)
        return F.run(job, lane=lane or self.lane(), roots=self.roots, session="sess-1",
                     claude="/bin/false", **args)

    def writes_of(self, res):
        """FanoutResult.write as a list, whichever form this checkout returns."""
        return res.write if isinstance(res.write, list) else [res.write]

    def branches(self):
        return sorted(self.git("branch", "--list", "--format=%(refname:short)").split())


NO_CHECK_WORDS = ("edited, not verified (no-check)", "ok".ljust(11))


def but_al21b(obj):
    """al21b R12: a record but each `verify` object and ruling 8's words for a job with no
    check, so the pin's record and this checkout's compare; a JSON line is read and written
    again as `json.dumps` wrote it."""
    if isinstance(obj, dict):
        # al23 R9: and the record's `overlap` and `trial`, null for one writer
        return {k: but_al21b(v) for k, v in obj.items() if k != "verify"
                and not (k in ("overlap", "trial") and v is None)}
    if isinstance(obj, list):
        return [but_al21b(v) for v in obj]
    if isinstance(obj, str):
        lines = []
        for line in obj.split("\n"):
            if line.startswith("{"):
                try:
                    line = json.dumps(but_al21b(json.loads(line)))
                except ValueError:
                    pass
            lines.append(line.replace(*NO_CHECK_WORDS))
        return "\n".join(lines)
    return obj


def one_shard_record(world):
    """Every thing a one-shard job makes and prints, its temp root read as `<root>`."""
    job = world.job()

    def writes(tree, _n):
        al9b.put(os.path.join(tree, "new.txt"), "two\n")
        al9b.put(os.path.join(tree, "src", "a.txt"), "changed\n")
        al9b.put(os.path.join(tree, "Makefile"), "all:\n")
        al9b.put(os.path.join(tree, "x.log"), "ignored\n")

    plan = F.plan(job, lane=world.lane(), roots=world.roots,
                  check_dirs=lambda d, home: list(d))
    res = world.fan(job, writes=writes)
    wrec = world.writes_of(res)[0]
    with open(os.path.join(world.roots.state, "runs", "w1-01", "run.json")) as fh:
        run_json = json.load(fh)
    obj = result_obj(res, "sess-1")
    rec = {"plan_text": M.plan(plan, world.lane()), "plan": plan, "write": wrec,
           "run_json": run_json, "fanout_json": obj, "rc": res.rc,
           "lines": [M.shard(s, wrec if n == 0 else None) for n, s in enumerate(res.shards)],
           "commit": world.git("log", "-1", "--format=%H%n%B", "w1"),
           "branches": world.branches(),
           "worktrees": world.git("worktree", "list", "--porcelain"),
           "events": [e for e, _f in world.events if e != "beat"]}
    return json.loads(json.dumps(rec, sort_keys=True).replace(world.root, "<root>"))


# -- 1: the role text ---------------------------------------------------------------------------

class RoleTest(unittest.TestCase):
    def test_each_writing_type_reads_the_ruling_and_names_no_size(self):
        for kind in ("implement", "mend"):
            with self.subTest(kind):
                self.assertEqual(T.ROLES[kind], ROLE)
                self.assertNotIn("fifty", T.ROLES[kind])
                self.assertNotIn("small", T.ROLES[kind])


# -- 2, 3: the job's shape and its id -----------------------------------------------------------

class ShapeTest(unittest.TestCase):
    def test_a_reader_and_a_writer_are_refused(self):
        for kinds in (("review", "implement"), ("mend", "explore")):
            with self.subTest(kinds):
                code, _f = code_of(J.from_obj, obj_of(kinds))
                self.assertEqual(code, "write.shape")
        text = M.say("write.shape", shards=2, type="review")
        self.assertIn("review", text)
        self.assertNotIn("exactly one", text)

    def test_several_writers_and_two_writing_types_are_allowed(self):
        job = J.from_obj(obj_of(("implement", "mend", "implement")))
        self.assertEqual([s.type for s in job.shards], ["implement", "mend", "implement"])
        self.assertEqual(job.repo, "/nowhere")

    def test_an_id_of_56_with_two_writers_is_refused_55_is_not(self):
        self.assertEqual(code_of(J.from_obj, obj_of(("implement", "mend"), id="a" * 56))[0],
                         "job.id")
        self.assertIsNone(code_of(J.from_obj, obj_of(("implement", "mend"), id="a" * 55))[0])
        self.assertIsNone(code_of(J.from_obj, obj_of(("implement",), id="a" * 56))[0])
        code, fields = code_of(J.from_obj, obj_of(("implement", "mend"), id="a" * 56))
        # review 2 N2: the sentence is true for the bound; the id's form is not what is wrong
        self.assertEqual(M.say(code, **fields), "agentik agents: the job's id %s is too long for "
                         "a job of several writers, which names its branches <id>-NN: its id is "
                         "at most 55 characters in all. Nothing ran." % ("a" * 56))
        self.assertEqual(M.say("job.id", id="x"), "agentik agents: the job's id x is not a letter "
                         "or digit then at most 63 letters, digits or dashes. Nothing ran.")


# -- 3 to 6: a job of three writers -------------------------------------------------------------

class ThreeWritersTest(Writers):
    def test_three_worktrees_three_branches_three_commits_three_lines(self):
        def writes(tree, n):
            al9b.put(os.path.join(tree, "f%d.txt" % n), "shard %d\n" % n)
        res = self.fan(self.job(kinds=("implement", "mend", "implement")), writes=writes)
        ws = self.writes_of(res)
        self.assertEqual(res.rc, 0, ws)
        self.assertEqual(len(ws), 3)
        top = os.path.join(self.repo, ".claude", "worktrees")
        for n, w in enumerate(ws, 1):
            name = "w1-%02d" % n
            self.assertEqual((w["commit"], w["branch"], w["worktree"], w["paths"]),
                             ("ok", name, os.path.join(top, name), ["f%d.txt" % n]))
            self.assertEqual(self.git("log", "-1", "--format=%B", name),
                             "%s: s%d\n\napi lane %s, run %s, state ok"
                             % (name, n, ("implement", "mend", "implement")[n - 1], name))
            self.assertEqual(self.git("rev-parse", name + "~1"), w["from_sha"])
        # al23 R3: and the trial's branch, which the lane leaves
        self.assertEqual(self.branches(), ["main", "w1-01", "w1-02", "w1-03", "w1-trial"])
        lines = [M.shard(s, w) for s, w in zip(res.shards, ws)]
        self.assertEqual(len(lines), 3)
        for n, line in enumerate(lines, 1):
            self.assertIn("branch w1-%02d at " % n, line)
        obj = result_obj(res, "sess-1")
        self.assertEqual([s["write"]["branch"] for s in obj["shards"]], ["w1-01", "w1-02", "w1-03"])
        for n in (1, 2, 3):   # each shard's run.json names its own worktree (runs.left reads it)
            with open(os.path.join(self.roots.state, "runs", "w1-%02d" % n, "run.json")) as fh:
                self.assertEqual(json.load(fh)["worktree"], os.path.join(top, "w1-%02d" % n))

    def test_the_plan_names_each_and_the_dry_run_prints_each(self):
        p = F.plan(self.job(kinds=("implement", "mend")), lane=self.lane(), roots=self.roots,
                   check_dirs=lambda d, home: list(d))
        self.assertEqual([w["branch"] for w in p["write"]], ["w1-01", "w1-02"])
        text = M.plan(p, self.lane())
        for name in ("w1-01", "w1-02"):
            self.assertIn("branch %s from main at" % name, text)
        self.assertEqual(self.branches(), ["main"])     # the plan makes nothing

    def test_the_second_shards_path_taken_refuses_the_whole_plan(self):
        os.makedirs(os.path.join(self.repo, ".claude", "worktrees", "w1-02"))
        code, fields = code_of(self.fan, self.job(kinds=("implement", "implement", "mend")))
        self.assertEqual(code, "write.taken")
        self.assertIn("w1-02", fields["path"])
        self.assertEqual(self.calls, [])                 # no probe, no shard
        self.assertEqual(self.branches(), ["main"])      # nothing reserved

    def test_the_second_shards_branch_taken_refuses_the_whole_plan(self):
        self.git("branch", "w1-02", "main")
        code, fields = code_of(F.plan, self.job(kinds=("implement", "implement")),
                               lane=self.lane(), roots=self.roots)
        self.assertEqual((code, fields.get("path")), ("write.taken", "branch w1-02"))

    def test_an_id_of_56_with_two_writers_is_refused_at_the_plan(self):
        code, _f = code_of(F.plan, self.job(id="a" * 56, kinds=("implement", "implement")),
                           lane=self.lane(), roots=self.roots)
        self.assertEqual(code, "job.id")

    def test_a_worktree_that_cannot_be_made_skips_that_shard_alone(self):
        blocker = os.path.join(self.repo, ".claude", "worktrees", "w1-02")

        def probe(c):     # after the plan, before the reservation: the path is taken under it
            al9b.put(blocker, "a file where the worktree goes\n")
            return {"ok": True, "restricted": None}

        res = self.fan(self.job(kinds=("implement", "implement", "implement")),
                       writes=lambda tree, n: al9b.put(os.path.join(tree, "f.txt"), "%d\n" % n),
                       ensure_probe=probe)
        ws = self.writes_of(res)
        self.assertEqual(res.rc, 1)
        self.assertEqual([r.state for r in res.shards], ["ok", "skipped", "ok"])
        self.assertEqual(res.shards[1].reason, "worktree")
        self.assertEqual([w["commit"] for w in ws], ["ok", "none", "ok"])
        self.assertTrue(ws[1]["error"].startswith("worktree:"), ws[1])
        self.assertTrue(ws[1].get("branch_left"), ws[1])     # its branch stays, at the base
        self.assertEqual(self.git("rev-parse", "w1-02"), ws[1]["from_sha"])
        self.assertIn("branch w1-02 left at", M.shard(res.shards[1], ws[1]))
        self.assertAlmostEqual(res.spent_usd, 0.02)          # its grant was freed
        self.assertEqual(sorted(n for c, n in self.calls if c == "shard"), [1, 3])

    def test_one_shard_that_writes_a_gated_file_is_refused_alone(self):
        def writes(tree, n):
            al9b.put(os.path.join(tree, "CLAUDE.md" if n == 2 else "f.txt"), "x\n")
        res = self.fan(self.job(kinds=("implement", "mend", "implement")), writes=writes)
        ws = self.writes_of(res)
        self.assertEqual([w["commit"] for w in ws], ["ok", "refused:gated", "ok"])
        self.assertEqual(ws[1]["refused"], ["CLAUDE.md"])
        self.assertEqual(res.rc, 1)

    def test_a_reader_and_a_writer_are_refused_at_the_plan(self):
        code, _f = code_of(F.plan, self.job(kinds=("implement", "review")), lane=self.lane(),
                           roots=self.roots)
        self.assertEqual(code, "write.shape")

    def test_each_settle_runs_on_its_shards_thread_under_the_jobs_one_lock(self):
        seen = []

        def settle(w, **kw):
            seen.append((threading.current_thread().name, kw.get("lock")))
            return W.settle(w, **kw)
        res = self.fan(self.job(kinds=("implement", "implement")), settle_write=settle,
                       writes=lambda tree, n: al9b.put(os.path.join(tree, "f.txt"), "x\n"))
        self.assertEqual(res.rc, 0)
        self.assertEqual(sorted(t for t, _l in seen), ["shard-w1-01", "shard-w1-02"])
        locks = {id(lock) for _t, lock in seen}
        self.assertEqual(len(locks), 1)
        self.assertIsNotNone(seen[0][1])
        self.assertEqual(sorted(f["run"] for e, f in self.events if e == "write.end"),
                         ["w1-01", "w1-02"])

    def test_a_stop_during_three_writers_leaves_three_settled_records(self):
        started = threading.Barrier(3, timeout=scaled(10))

        def writes(tree, n):
            al9b.put(os.path.join(tree, "f.txt"), "%d\n" % n)
            started.wait()
            if n == 3:
                os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(1.0)

        res = self.fan(self.job(kinds=("implement", "mend", "implement")), writes=writes)
        ws = self.writes_of(res)
        self.assertEqual(res.rc, 1)
        self.assertEqual([r.reason for r in res.shards], ["signal:SIGTERM"] * 3)
        self.assertEqual([w["commit"] for w in ws], ["ok", "ok", "ok"])
        for n, w in enumerate(ws, 1):
            self.assertTrue(self.git("log", "-1", "--format=%B", w["branch"])
                            .endswith("state failed"), w)

    def test_the_probe_is_asked_for_each_writing_type(self):
        asked = []

        def ensure(**kw):
            asked.append(kw.get("writer_type").name if kw.get("writer") else None)
            return {"ok": True, "restricted": None}
        from apilane import probe as P
        with mock.patch.object(P, "ensure", ensure):
            self.fan(self.job(kinds=("implement", "mend", "implement")), ensure_probe=None)
        self.assertEqual(asked, ["implement", "mend"])
        self.assertEqual(F.writer_types(self.job(kinds=("mend", "implement", "mend"))),
                         ["mend", "implement"])


# -- 6: a lost job of several -------------------------------------------------------------------

class LostTest(Writers):
    def test_fanout_status_reads_each_worktree_with_its_two_lines(self):
        ws = W.plan(self.job(kinds=("implement", "mend")), self.lane(), self.roots)
        self.assertIsInstance(ws, list)
        for n, w in enumerate(ws, 1):
            self.assertIsNone(W.make(w))
            al9b.put(os.path.join(w["worktree"], "f%d.txt" % n), "x\n")
            run_dir = os.path.join(self.roots.state, "runs", w["branch"])
            os.makedirs(run_dir)
            RUN.write_json(os.path.join(run_dir, "run.json"),
                            dict(w, id=w["branch"], type="implement"))
        d = os.path.join(self.roots.state, "fanouts", "w1")
        os.makedirs(d)
        with open(os.path.join(d, "start.json"), "w") as fh:
            json.dump({"schema": RUNS.START_SCHEMA, "id": "w1", "pid": 999999, "session": SESSION,
                       "pid_started": "t", "budget_usd": 3.0}, fh)
        for w in ws:        # as the lane keeps each worktree's identity, before its turn
            RUNS.keep_tree(self.roots, w["branch"], w)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SESSION}):
            CLI.main(["fanout", "status", "w1"], roots=self.roots, stdout=out, stderr=err)
        text = out.getvalue() + err.getvalue()
        for n, w in enumerate(ws, 1):
            self.assertIn("worktree left: %s; changed: f%d.txt" % (w["worktree"], n), text)
            self.assertIn("commit", text)
            self.assertIn("worktree remove --force %s" % w["worktree"], text)
        left = sorted(x["run"] for x in RUNS.left(self.roots, home=self.home))
        self.assertEqual(left, ["w1-01", "w1-02"])


# -- 9: one shard is as it was -------------------------------------------------------------------

class OneShardPinTest(Writers):
    def test_the_one_shard_record_is_byte_equal_to_the_pins_but_the_role(self):
        with open(GOLDEN) as fh:
            pin = json.load(fh)
        now = one_shard_record(self)
        self.assertEqual(json.dumps(but_al21b(now), sort_keys=True, indent=1),
                         json.dumps(but_al21b(pin), sort_keys=True, indent=1))


# -- 10: a FIFO at .claude/edit-gates -----------------------------------------------------------

class FifoTest(Writers):
    def returns(self, fn, *a, **k):
        box = []
        t = threading.Thread(target=lambda: box.append(fn(*a, **k)), daemon=True)
        t.start()
        t.join(scaled(10))
        self.assertFalse(t.is_alive(), "%s hung on the FIFO" % fn.__name__)
        return box[0]

    def test_neither_settle_nor_lost_hangs(self):
        w = self.worktree()
        al9b.put(os.path.join(w["worktree"], "f.txt"), "x\n")
        os.makedirs(os.path.join(w["worktree"], ".claude"))
        fifo = os.path.join(w["worktree"], ".claude", "edit-gates")
        os.mkfifo(fifo)
        rec = self.returns(W.lost, dict(w), home=self.home)
        self.assertTrue(rec["refused"])          # a FIFO is no file the lane commits
        rec = self.returns(self.settle, dict(w))
        self.assertEqual(rec["commit"], "refused:kind", rec)

    def test_a_link_reads_as_no_list(self):
        w = self.worktree()
        real = al9b.put(os.path.join(self.root, "list"), "f.txt\n")
        os.makedirs(os.path.join(w["worktree"], ".claude"))
        os.symlink(real, os.path.join(w["worktree"], ".claude", "edit-gates"))
        self.assertEqual(W._gate_lines(os.path.join(w["worktree"], ".claude", "edit-gates"),
                                       follow=False), [])
        self.assertEqual(W._gate_lines(real), ["f.txt"])


# -- 11: fanout diff and the README -------------------------------------------------------------

class DiffTest(Writers):
    def fan(self, job, **kw):
        """The job's folder made first, as the launcher makes it, so the lane keeps each
        worktree's identity there and `fanout diff` reads the worktree (review 7)."""
        RUNS.make(self.roots, job.id)
        return Writers.fan(self, job, **kw)

    def plant(self, fid, shards):
        d = os.path.join(self.roots.state, "fanouts", fid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "start.json"), "w") as fh:
            json.dump({"schema": RUNS.START_SCHEMA, "id": fid, "pid": 999999, "session": SESSION,
                       "pid_started": "t", "budget_usd": 3.0}, fh)
        with open(os.path.join(d, "fanout.json"), "w") as fh:
            json.dump({"schema": "agentik.fanout/1", "id": fid, "rc": 0, "session": SESSION,
                       "spent_usd": 0.1, "budget_usd": 3.0, "shards": shards}, fh)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SESSION}):
            rc = CLI.main(["fanout", "diff"] + list(argv), roots=self.roots, stdout=out,
                          stderr=err)
        return rc, out.getvalue(), err.getvalue()

    def written(self, state="ok"):
        def writes(tree, _n):
            for rel in ("GNUmakefile", "sub/makefile", ".gitattributes", "tests/test_x.py"):
                al9b.put(os.path.join(tree, rel), "x\n")
        res = self.fan(self.job(), writes=writes, state=state)
        w = self.writes_of(res)[0]
        self.assertEqual(w["commit"], "ok", w)
        self.plant("w1", [{"label": "fix", "type": "implement", "state": state, "write": w}])
        return w

    def test_the_check_list_is_the_lanes_own_too(self):
        self.written()
        rc, out, err = self.cli("w1", "--json")
        self.assertEqual(rc, 0, err)
        s = json.loads(out)["shards"][0]
        self.assertEqual(s["inspect_before_check"], [".gitattributes", "GNUmakefile", "sub/makefile"])
        self.assertEqual((s["state"], s["commit"]), ("ok", "ok"))

    def test_a_shard_not_ok_is_not_shown_as_ready(self):
        w = self.written(state="timeout")
        rc, out, err = self.cli("w1")
        self.assertEqual(rc, 0, err)
        self.assertIn("state timeout, commit ok", out)
        self.assertNotIn("gate: agentik session gate run", out)
        rc, out, err = self.cli("w1", "--json")
        s = json.loads(out)["shards"][0]
        self.assertEqual((s["state"], s["ready"], s["gate"]), ("timeout", False, None))
        self.assertTrue(w["worktree"])

    def test_an_ok_shard_is_ready(self):
        w = self.written()
        rc, out, _err = self.cli("w1")
        self.assertIn("state ok, commit ok", out)
        self.assertIn("gate: agentik session gate run %s --check\n" % w["worktree"], out)

    # review 2 B2: one shard's commit not ok hides none of the others
    def three_with_the_middle_refused(self):
        res = self.fan(self.job(kinds=("implement",) * 3),
                       writes=lambda t, n: al9b.put(os.path.join(
                           t, "CLAUDE.md" if n == 2 else "f%d.txt" % n), "x\n"))
        ws = self.writes_of(res)
        self.assertEqual([w["commit"] for w in ws], ["ok", "refused:gated", "ok"])
        self.plant("w1", [{"label": "s%d" % n, "type": "implement", "state": "ok", "write": w}
                          for n, w in enumerate(ws, 1)])
        return ws

    def test_three_writers_the_middle_refused_plain(self):
        ws = self.three_with_the_middle_refused()
        rc, out, err = self.cli("w1")
        self.assertEqual((rc, err), (1, ""))
        for n in (1, 3):
            self.assertIn("w1 s%d (implement): %s, branch w1-0%d" % (n, ws[n - 1]["worktree"], n),
                          out)
            self.assertIn("f%d.txt" % n, out)
            self.assertIn("gate: agentik session gate run %s --check\n" % ws[n - 1]["worktree"],
                          out)
        self.assertIn("state ok, commit refused:gated\n", out)
        self.assertIn("gate: none: the shard's commit is refused:gated, not ok; nothing of it "
                      "was committed to check\n", out)
        self.assertNotIn("CLAUDE.md", out)
        self.assertEqual(out.count("gate: agentik session gate run"), 2)

    def test_three_writers_the_middle_refused_json(self):
        self.three_with_the_middle_refused()
        rc, out, err = self.cli("w1", "--json")
        self.assertEqual((rc, err), (1, ""))
        got = json.loads(out)["shards"]
        self.assertEqual([(s["label"], s["commit"], s["ready"], bool(s["gate"]), s["files"])
                          for s in got],
                         [("s1", "ok", True, True, ["f1.txt"]),
                          ("s2", "refused:gated", False, False, []),
                          ("s3", "ok", True, True, ["f3.txt"])])
        self.assertEqual((got[1]["stat"], got[1]["inspect_before_check"]), ([], []))

    def test_no_shard_committed_is_still_diff_commit(self):
        res = self.fan(self.job(kinds=("implement",) * 2),
                       writes=lambda t, n: al9b.put(os.path.join(t, "CLAUDE.md"), "x\n"))
        self.plant("w1", [{"label": "s%d" % n, "type": "implement", "state": "ok", "write": w}
                          for n, w in enumerate(self.writes_of(res), 1)])
        rc, out, err = self.cli("w1")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("run w1's shard s1 has commit refused:gated, not ok", err)


class ReadmeAndLinesTest(unittest.TestCase):
    def test_the_readme_names_mend_fanout_diff_and_a_worktree_a_shard(self):
        with open(os.path.join(os.path.dirname(HERE), "README.md")) as fh:
            text = fh.read()
        self.assertIn("`mend`", text)
        self.assertIn("fanout diff", text)
        self.assertIn("one new worktree a shard", text)
        self.assertNotIn("One type writes", text)

    def test_the_session_line_and_the_help_say_one_worktree_a_shard(self):
        self.assertIn("one new worktree a shard", M.say("hook.write"))
        self.assertIn("one new worktree a shard", M.say("fanout.help").replace("\n", " "))


# -- review 1: a writing job through the CLI's foreground (B1, N2) --------------------------------

GOLDEN_CLI = os.path.join(HERE, "al20-one-shard-cli.json")


class Parts(CLI.Parts):
    """The CLI's parts with nothing spent: each stand-in shard writes `f<n>.txt` in its worktree,
    the probe passes and says which writing types it was asked for."""

    def __init__(self, world, emit_raises=None):
        self.world, self.probed, self.emit_raises = world, [], emit_raises

    def wall_backend(self):
        return "stand-in"

    def find_claude(self):
        return "/bin/false"

    def key_load(self, roots):
        return al9b.KEY

    def started(self, pid):
        return "s"

    def alive(self, pid, started=None):
        return False

    def wrap(self, argv, **_k):
        return list(argv)

    def probe_ensure(self, **k):
        self.probed.append(k.get("writer_type").name if k.get("writer_type") else None)
        return {"ok": True, "restricted": None}

    def run(self, job, **kw):
        world = self.world

        def run_shard(shard, **k):
            n = k["number"]
            run = "%s-%02d" % (k["fanout"], n)
            run_dir = os.path.join(world.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            RUN.write_json(os.path.join(run_dir, "run.json"), {"id": run, "type": shard.type})
            al9b.put(os.path.join(k["write"]["worktree"], "f%d.txt" % n), "x\n")
            return al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None, "m")
        kw.update(run_shard=run_shard, check_dirs=lambda d, home: [os.path.realpath(x) for x in d])
        return F.run(job, **kw)


def cli_run(world, n, *flags, child=False, kinds=None):
    """`fanout -` with a job of `n` writers; `child` runs it as the detached child does, its stdout
    the run folder's log.txt. Returns (rc, stdout, stderr)."""
    from apilane import runs as _runs
    al9b.put(world.roots.config, "api:\n  enabled: true\n  max_fanout_usd: 5\n  max_day_usd: 10\n"
             "  console_limit_usd: 5\n  write_repos: [%s]\n" % world.repo)
    kinds = kinds or ("implement",) * n
    obj = {"id": "w1", "budget_usd": 3.0, "repo": world.repo,
           "shards": [{"label": "s%d" % i, "type": t, "prompt": "p"}
                      for i, t in enumerate(kinds, 1)]}
    errs = []
    stderr = type("Err", (), {"write": lambda _s, t: errs.append(t), "flush": lambda _s: None})()
    world.parts = Parts(world)
    argv = ["fanout", "-"] + list(flags)
    with mock.patch.object(CLI, "session_id", lambda env=None: "sess-1"):
        if not child:
            out = io.StringIO()
            rc = CLI.main(argv, roots=world.roots, parts=world.parts,
                          stdin=io.StringIO(json.dumps(obj)), stdout=out, stderr=stderr)
            return rc, out.getvalue(), "".join(errs)
        folder = _runs.make(world.roots, "w1")[0]
        _runs.write(world.roots, "w1", "child.json",
                    {"pid": os.getpid(), "pid_started": "s", "opus_model": T.OPUS})
        log = os.path.join(folder, "log.txt")
        with open(log, "w") as out:
            rc = CLI.main(argv, roots=world.roots, parts=world.parts,
                          stdin=io.StringIO(json.dumps(obj)), stdout=out, stderr=stderr)
        with open(log) as fh:
            return rc, fh.read(), "".join(errs)


def ledger_of(world):
    """The day's reservations of job `w1` and whether each is settled."""
    from apilane import ledger as _ledger
    day = _ledger.day(world.roots)
    with open(os.path.join(world.roots.state, "usage.jsonl")) as fh:
        kinds = [json.loads(t).get("kind") for t in fh.read().splitlines() if '"w1"' in t]
    return kinds, day["held_usd"], [u["fanout"] for u in day["unsettled"]]


def one_shard_cli_record(world):
    """The CLI's own stdout for one writer, plain and --json, its temp root read as `<root>`."""
    rec = {}
    for name, flags in (("plain", ("--yes",)), ("json", ("--yes", "--json"))):
        rc, out, _err = cli_run(world, 1, *flags)
        rec[name] = {"rc": rc, "stdout": out}
        world.git("worktree", "remove", "--force", os.path.join(world.repo, ".claude", "worktrees",
                                                                "w1"))
        world.git("branch", "-D", "w1")
        import shutil
        shutil.rmtree(world.roots.state, True)
    return json.loads(json.dumps(rec, sort_keys=True).replace(world.root, "<root>"))


class CliOneWriterTest(Writers):
    """B1 and N2: one writer through `cli._foreground`, plain, --json and the detached child."""

    def test_plain(self):
        rc, out, err = cli_run(self, 1, "--yes")
        self.assertEqual(rc, 0, err)
        lines = out.splitlines()
        self.assertEqual(len(lines), 1, out)
        self.assertRegex(lines[0], r"^edited, not verified \(no-check\) .* s1  branch w1 at [0-9a-f]{7}, 1 path$")
        self.assertEqual(self.parts.probed, ["implement"])
        self.assertEqual(ledger_of(self), (["reserve", "shard", "settle"], 0.0, []))

    def test_json(self):
        rc, out, err = cli_run(self, 1, "--yes", "--json")
        self.assertEqual(rc, 0, err)
        obj = json.loads(out)
        self.assertEqual(obj["rc"], 0)
        w = obj["shards"][0]["write"]
        self.assertEqual((w["branch"], w["commit"], w["paths"]), ("w1", "ok", ["f1.txt"]))
        self.assertEqual(ledger_of(self), (["reserve", "shard", "settle"], 0.0, []))

    def test_the_detached_childs_path(self):
        rc, out, err = cli_run(self, 1, "--yes", child=True)
        self.assertEqual(rc, 0, err + out)
        self.assertRegex(out, r"(?m)^edited, not verified \(no-check\) .* s1  branch w1 at [0-9a-f]{7}, 1 path$")
        folder = os.path.join(self.roots.state, "fanouts", "w1")
        with open(os.path.join(folder, "fanout.json")) as fh:
            rec = json.load(fh)
        self.assertEqual(rec["shards"][0]["write"]["commit"], "ok")
        self.assertTrue(os.path.exists(os.path.join(folder, "start.json")))
        self.assertEqual(ledger_of(self), (["reserve", "shard", "settle"], 0.0, []))

    def test_the_clis_stdout_is_byte_equal_to_the_pins(self):
        with open(GOLDEN_CLI) as fh:
            pin = json.load(fh)
        self.assertEqual(json.dumps(but_al21b(one_shard_cli_record(self)), sort_keys=True, indent=1),
                         json.dumps(but_al21b(pin), sort_keys=True, indent=1))


class CliSeveralWritersTest(Writers):
    """B2 and N2: several writers through `cli._foreground`, plain, --json and the detached child."""

    LINE = r"(?m)^edited, not verified \(no-check\) .* s%d  branch w1-0%d at [0-9a-f]{7}, 1 path$"

    def settled(self, n):
        self.assertEqual(ledger_of(self), (["reserve"] + ["shard"] * n + ["settle"], 0.0, []))
        with open(os.path.join(self.roots.state, "fanouts", "w1", "start.json")) as fh:
            self.assertEqual(json.load(fh)["cwd"], self.repo)
        self.assertEqual([b for b in self.branches() if b.startswith("w1")],
                         ["w1-0%d" % i for i in range(1, n + 1)] + ["w1-trial"])    # al23 R3

    def test_plain(self):
        rc, out, err = cli_run(self, 2, "--yes", kinds=("implement", "mend"))
        self.assertEqual(rc, 0, err)
        # al23 R6: the trial's line and the two that remove what it left
        self.assertEqual(len(out.splitlines()), 5, out)
        self.assertRegex(out.splitlines()[2], r"^trial: branch w1-trial at [0-9a-f]{7}, merged 2 of 2")
        for i in (1, 2):
            self.assertRegex(out, self.LINE % (i, i))
        self.assertEqual(self.parts.probed, ["implement", "mend"])
        self.settled(2)

    def test_json(self):
        rc, out, err = cli_run(self, 3, "--yes", "--json")
        self.assertEqual(rc, 0, err)
        obj = json.loads(out)
        self.assertEqual([(s["write"]["branch"], s["write"]["commit"], s["write"]["paths"])
                          for s in obj["shards"]],
                         [("w1-0%d" % i, "ok", ["f%d.txt" % i]) for i in (1, 2, 3)])
        self.settled(3)

    def test_the_detached_childs_path(self):
        rc, out, err = cli_run(self, 2, "--yes", child=True)
        self.assertEqual(rc, 0, err + out)
        for i in (1, 2):
            self.assertRegex(out, self.LINE % (i, i))
        with open(os.path.join(self.roots.state, "fanouts", "w1", "fanout.json")) as fh:
            rec = json.load(fh)
        self.assertEqual([s["write"]["commit"] for s in rec["shards"]], ["ok", "ok"])
        self.settled(2)


class ReserveReleaseTest(Writers):
    """B2: a raise after the ledger's reservation, in the caller's `reserved` line or later,
    settles the reservation with what was booked, then goes on up."""

    def boom_at(self, at):
        def emit(event, **_f):
            if event == at:
                raise RuntimeError("made-up fault at " + at)
        return emit

    def test_a_raise_in_the_reserved_line_settles_it(self):
        with self.assertRaises(RuntimeError):
            self.fan(self.job(kinds=("implement", "implement")), emit=self.boom_at("reserved"))
        self.assertEqual(ledger_of(self), (["reserve", "settle"], 0.0, []))
        self.assertEqual([b for b in self.branches() if b.startswith("w1")], [])

    def test_a_raise_at_a_shards_start_settles_what_was_booked(self):
        with self.assertRaises(RuntimeError):
            self.fan(self.job(), emit=self.boom_at("shard.start"))
        kinds, held, unsettled = ledger_of(self)
        self.assertEqual((kinds[0], kinds[-1], held, unsettled), ("reserve", "settle", 0.0, []))


# -- review 1 B3: a settle the main thread's join outlasts -----------------------------------------

class SettleInFlightTest(Writers):
    """The main thread waits on a settle in flight, and every record is a dict with a commit."""

    def short_joins(self, held):
        """The main thread's 60 s join given up on the thread whose settle is held in flight
        alone. n300: a fixed 0.05 s join also gave up on a thread a loaded host had not yet
        brought to its settle, and the main thread then settled that shard itself."""
        real = threading.Thread.join

        def join(thread, timeout=None):
            if timeout != 60:
                return real(thread, timeout)
            end = time.monotonic() + scaled(30)
            while thread.is_alive() and thread is not held.get("thread") \
                    and time.monotonic() < end:
                real(thread, 0.05)
        return mock.patch.object(threading.Thread, "join", join)

    def run_slow(self, settle):
        """Shard 2's settle holds until the main thread has given up its join."""
        gate, where, held = threading.Event(), {}, {}

        def slow(w, **k):
            where[k["run"]] = threading.current_thread() is threading.main_thread()
            if k["run"] == "w1-02":
                held["thread"] = threading.current_thread()
                gate.wait(scaled(10))
            return settle(w, **k)
        timer = threading.Timer(0.5, gate.set)
        timer.start()
        self.addCleanup(timer.cancel)
        with self.short_joins(held):
            res = self.fan(self.job(kinds=("implement", "implement")),
                           writes=lambda t, n: al9b.put(os.path.join(t, "f%d.txt" % n), "x\n"),
                           settle_write=slow)
        return res, where

    def test_a_slow_settle_is_waited_on_on_its_own_thread(self):
        res, where = self.run_slow(W.settle)
        self.assertEqual([(w["branch"], w["commit"]) for w in res.write],
                         [("w1-01", "ok"), ("w1-02", "ok")])
        self.assertEqual(res.rc, 0)
        self.assertEqual(where, {"w1-01": False, "w1-02": False})
        self.assertEqual([e for e, _f in self.events if e == "write.end"], ["write.end"] * 2)

    def test_a_slow_settle_that_raises_still_gives_a_record(self):
        def settle(w, **k):
            if k["run"] == "w1-02":
                raise OSError("made-up fault")
            return W.settle(w, **k)
        res, _where = self.run_slow(settle)
        self.assertEqual([(w["commit"], w.get("error")) for w in res.write],
                         [("ok", None), ("refused:git", "error:OSError")])
        self.assertEqual(res.rc, 1)

    def test_a_settle_that_raises_or_returns_none(self):
        def settle(w, **k):
            if k["run"] == "w1-02":
                raise ValueError("made-up fault")
            if k["run"] == "w1-03":
                return None
            return W.settle(w, **k)
        res = self.fan(self.job(kinds=("implement",) * 3),
                       writes=lambda t, n: al9b.put(os.path.join(t, "f%d.txt" % n), "x\n"),
                       settle_write=settle)
        self.assertEqual([(w["commit"], w.get("error")) for w in res.write],
                         [("ok", None), ("refused:git", "error:ValueError"),
                          ("refused:git", "error:record")])
        self.assertTrue(all(isinstance(w, dict) for w in res.write))
        self.assertEqual(res.rc, 1)


# -- review 1 B4: N12, an id that would name another job's helper -------------------------------

class SuffixTest(Writers):
    """A writing job's id may not end in -NN where that names another job's helper, and a job of
    several writers may not name its helpers as another job's id."""

    def plan_code(self, job):
        return code_of(W.plan, job, self.lane(), self.roots)

    def test_w1_01_after_a_job_w1_of_two_writers_is_refused(self):
        res = self.fan(self.job(kinds=("implement", "implement")),
                       writes=lambda t, n: al9b.put(os.path.join(
                           t, "CLAUDE.md" if n == 1 else "ok.txt"), "x\n"))
        self.assertEqual([(w["branch"], w["commit"]) for w in res.write],
                         [("w1-01", "refused:gated"), ("w1-02", "ok")])
        self.git("worktree", "remove", "--force", res.write[0]["worktree"])
        self.git("branch", "-D", "w1-01")
        code, fields = self.plan_code(self.job(id="w1-01"))
        self.assertEqual((code, fields.get("id")), ("job.id", "w1-01"))
        self.assertIn("job w1", fields.get("writers", ""))
        # review 2 N2: a sentence true for this case, with no clause about the id's form
        self.assertEqual(M.say(code, **fields), "agentik agents: the job's id w1-01 would name "
                         "the helper w1-01 of job w1, so an id may not end in -NN where another "
                         "job's id is the rest. Nothing ran.")
        self.assertEqual(code_of(self.fan, self.job(id="w1-01"))[0], "job.id")
        self.assertFalse(os.path.lexists(os.path.join(self.repo, ".claude", "worktrees", "w1-01")))
        trees = [f["worktree"] for f in RUNS.left(self.roots, home=self.home,
                                                  alive=lambda *a: False)]
        self.assertEqual(len(trees), len(set(trees)), trees)

    def test_an_id_ending_in_nn_with_no_such_job_plans(self):
        self.assertEqual(self.plan_code(self.job(id="w1-01"))[0], None)
        self.assertEqual(self.plan_code(self.job(id="w1-01", kinds=("implement",) * 2))[0], None)
        self.fan(self.job(id="other"), writes=lambda t, n: al9b.put(os.path.join(t, "a"), "x\n"))
        self.assertEqual(self.plan_code(self.job(id="w1-01"))[0], None)

    def test_the_reverse_order_a_job_w1_of_several_after_w1_01_is_refused(self):
        self.fan(self.job(id="w1-01"), writes=lambda t, n: al9b.put(os.path.join(t, "a"), "x\n"))
        self.git("worktree", "remove", "--force",
                 os.path.join(self.repo, ".claude", "worktrees", "w1-01"))
        self.git("branch", "-D", "w1-01")
        code, fields = self.plan_code(self.job(kinds=("implement", "implement")))
        self.assertEqual((code, fields.get("id")), ("job.id", "w1"))
        self.assertIn("job w1-01", fields.get("writers", ""))
        self.assertEqual(M.say(code, **fields), "agentik agents: the job's id w1 would name its "
                         "helper w1-01 as the worktree and branch of job w1-01, so a job of "
                         "several writers may not be named so. Nothing ran.")
        # one writer names its worktree `w1`, which is no other job's: it plans
        self.assertEqual(self.plan_code(self.job())[0], None)

    # review 2 N4: exactly the names a plan gives its shards, `-01` to `-99`, then `-100` on
    def test_the_rule_matches_exactly_the_names_a_plan_gives(self):
        self.fan(self.job(), writes=lambda t, n: al9b.put(os.path.join(t, "a"), "x\n"))
        for sfx in ("01", "09", "10", "99", "100", "120"):
            self.assertEqual(self.plan_code(self.job(id="w1-" + sfx))[0], "job.id", sfx)
        for sfx in ("00", "001", "1", "0100"):
            self.assertEqual(self.plan_code(self.job(id="w1-" + sfx))[0], None, sfx)
        many = self.job(id="m", kinds=("implement",) * 101)
        self.assertEqual(W.names(many)[-2:], ["m-100", "m-101"])
        self.assertTrue(all(W.HELPER_RE.match(n) for n in W.names(many)))


# -- review 2 B3: ids that differ only by case name one folder on a volume that folds case --------

class CaseFoldTest(Writers):
    def plan_code(self, job):
        return code_of(W.plan, job, self.lane(), self.roots)

    def test_w1_01_after_a_job_W1_of_two_writers_is_refused(self):
        res = self.fan(self.job(id="W1", kinds=("implement", "implement")),
                       writes=lambda t, n: al9b.put(os.path.join(
                           t, "CLAUDE.md" if n == 1 else "ok.txt"), "x\n"))
        self.assertEqual([(w["branch"], w["commit"]) for w in res.write],
                         [("W1-01", "refused:gated"), ("W1-02", "ok")])
        self.git("worktree", "remove", "--force", res.write[0]["worktree"])
        self.git("branch", "-D", "W1-01")
        code, fields = self.plan_code(self.job(id="w1-01"))
        self.assertEqual((code, fields.get("id")), ("job.id", "w1-01"))
        # review 3 N2: the helper as the held job spells it
        self.assertIn("helper W1-01 of job W1", M.say(code, **fields))
        self.assertEqual(code_of(self.fan, self.job(id="w1-01"))[0], "job.id")
        trees = [f["worktree"] for f in RUNS.left(self.roots, home=self.home,
                                                  alive=lambda *a: False)]
        self.assertEqual(len({t.lower() for t in trees}), len(trees), trees)

    def test_a_job_w1_of_several_after_W1_01_is_refused(self):
        self.fan(self.job(id="W1-01"), writes=lambda t, n: al9b.put(os.path.join(t, "a"), "x\n"))
        self.git("worktree", "remove", "--force",
                 os.path.join(self.repo, ".claude", "worktrees", "W1-01"))
        self.git("branch", "-D", "W1-01")
        code, fields = self.plan_code(self.job(kinds=("implement", "implement")))
        self.assertEqual(code, "job.id")
        self.assertIn("job W1-01", M.say(code, **fields))

    def test_an_id_that_differs_only_by_case_from_a_held_one_is_refused(self):
        self.fan(self.job(id="W1"), writes=lambda t, n: al9b.put(os.path.join(t, "a"), "x\n"))
        self.git("worktree", "remove", "--force", os.path.join(self.repo, ".claude", "worktrees",
                                                               "W1"))
        self.git("branch", "-D", "W1")
        code, fields = self.plan_code(self.job(id="w1"))
        self.assertEqual(M.say(code, **fields), "agentik agents: the job's id w1 differs from "
                         "job W1's only by case, and a volume that folds case names one folder "
                         "and one branch for both. Nothing ran.")

    def test_a_branch_that_differs_only_by_case_is_taken(self):
        self.git("branch", "W1", "main")
        self.git("pack-refs", "--all")      # a packed ref is matched by its exact case only
        code, fields = self.plan_code(self.job(id="w1"))
        self.assertEqual((code, fields.get("path")), ("write.taken", "branch W1"))
        code, fields = self.plan_code(self.job(id="x", kinds=("implement", "implement")))
        self.assertIsNone(code)
        self.git("branch", "X-02", "main")
        self.git("pack-refs", "--all")
        code, fields = self.plan_code(self.job(id="x", kinds=("implement", "implement")))
        self.assertEqual((code, fields.get("path")), ("write.taken", "branch X-02"))

    def test_a_worktree_folder_that_differs_only_by_case_is_taken(self):
        os.makedirs(os.path.join(self.repo, ".claude", "worktrees", "W1"))
        code, fields = self.plan_code(self.job(id="w1"))
        self.assertEqual(code, "write.taken")
        self.assertEqual(os.path.basename(fields.get("path")), "W1")

    def test_a_run_named_in_another_case_is_read_under_its_own_id(self):
        self.fan(self.job(id="w1"), writes=lambda t, n: al9b.put(os.path.join(t, "a"), "x\n"))
        d = os.path.join(self.roots.state, "fanouts", "w1")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "start.json"), "w") as fh:
            json.dump({"schema": RUNS.START_SCHEMA, "id": "w1", "pid": 999999, "session": SESSION,
                       "pid_started": "t", "budget_usd": 3.0}, fh)
        self.assertEqual(RUNS.read(self.roots, "W1")["id"], "w1")
        self.assertEqual(RUNS.resolve(self.roots, "W1", SESSION, lambda *a: False,
                                      "status")["id"], "w1")


# -- review 2 B1: a raise after the reservation while a shard still runs ------------------------

class RaiseInFlightTest(Writers):
    """A raise after the reservation stops every running shard as a stop does, waits for each to
    end and settle its tree, and only then settles the day, never below what may still be spent."""

    def setUp(self):
        super().setUp()
        self.spawned, self.ended, self.grants = threading.Event(), threading.Event(), {}

    def emit(self, event, **f):
        if event == "write.end" and f.get("run") == "w1-01":
            self.ended.set()
        if event == "shard.start" and f.get("run") == "w1-02":
            self.spawned.wait(scaled(10))       # shard 1 is in its work
            raise RuntimeError("made-up fault at the second shard's start line")

    def record(self, shard, k, **extra):
        n = k["number"]
        self.grants[n] = k["grant_usd"]
        al9b.put(os.path.join(k["write"]["worktree"], "f%d.txt" % n), "x\n")
        run = "%s-%02d" % (k["fanout"], n)
        run_dir = os.path.join(self.roots.state, "runs", run)
        os.makedirs(run_dir, exist_ok=True)
        RUN.write_json(os.path.join(run_dir, "run.json"), dict(extra, id=run, type=shard.type))
        return run_dir

    def test_shard_one_is_stopped_its_tree_settled_and_the_day_counts_it(self):
        procs = {}

        def run_shard(shard, **k):
            p = subprocess.Popen(["/bin/sleep", "30"], start_new_session=True)
            k["began"](p)       # R41: the lane knows the worker by its handle, never run.json
            self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
            procs[k["number"]] = p
            self.record(shard, k, pid=p.pid)
            self.spawned.set()
            p.wait()
            return al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None, "m")
        with self.assertRaises(RuntimeError):
            self.fan(self.job(kinds=("implement", "implement")), run_shard=run_shard,
                     emit=self.emit)
        self.assertEqual(sorted(procs), [1])
        try:
            procs[1].wait(scaled(10))
        except subprocess.TimeoutExpired:
            pass
        self.assertEqual(procs[1].returncode, -signal.SIGTERM, "shard 1 was not stopped")
        with open(os.path.join(self.roots.state, "runs", "w1-01", "run.json")) as fh:
            rec = json.load(fh)
        self.assertEqual((rec.get("commit"), rec.get("state")), ("ok", "failed"), rec)
        self.assertTrue(self.git("log", "-1", "--format=%B", "w1-01").endswith("state failed"))
        kinds, held, unsettled = ledger_of(self)
        self.assertEqual((kinds[0], kinds[-1], held, unsettled), ("reserve", "settle", 0.0, []))
        from apilane import ledger as _ledger
        self.assertEqual(_ledger.day(self.roots)["sum_usd"], round(self.grants[1], 6))

    def test_a_shard_that_ignores_the_stop_counts_its_whole_grant(self):
        release = threading.Event()

        def run_shard(shard, **k):
            self.record(shard, k)           # no pid: the stop cannot reach it
            self.spawned.set()
            release.wait(scaled(30))
            return al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None, "m")
        self.addCleanup(release.set)
        t0 = time.time()
        with mock.patch.object(F, "STOP_GRACE_SEC", 0.3), self.assertRaises(RuntimeError):
            self.fan(self.job(kinds=("implement", "implement")), run_shard=run_shard,
                     emit=self.emit)
        self.assertLess(time.time() - t0, scaled(5))
        from apilane import ledger as _ledger
        day = _ledger.day(self.roots)
        self.assertEqual((day["sum_usd"], day["held_usd"]), (round(self.grants[1], 6), 0.0))
        self.assertGreater(self.grants[1], 0.0)
        release.set()       # it ends now, and its own thread settles its tree
        self.assertTrue(self.ended.wait(scaled(10)))
        self.assertEqual(_ledger.day(self.roots)["sum_usd"], round(self.grants[1], 6))



# -- review 3 B1, B2: a second fault during a stop ------------------------------------------------

class _Again(Exception):
    pass


# (the line, the run it names or None for any, main thread only)
LINES = {"reserved": ("reserved", None), "start1": ("shard.start", "w1-01"),
         "start2": ("shard.start", "w1-02"), "start3": ("shard.start", "w1-03"),
         "end1": ("shard.end", "w1-01"), "wend1": ("write.end", "w1-01"), "done": ("done", None),
         "sigend": ("shard.end", None)}


class SecondFaultTest(Writers):
    """After a raise that follows the reservation, the day's sum is never below what the shards
    spent or may still spend, whatever a second fault does to the stop (review 3)."""

    def setUp(self):
        super().setUp()
        self.setUp_more()

    def reap(self):
        for p in self.procs.values():
            if p.poll() is None:
                p.kill()
                p.wait()

    def shard(self, quick=False, ignore=False, kill_lane=False, sleep="3"):
        def run_shard(shard, **k):
            m = k["number"]
            self.grants[m] = k["grant_usd"]
            al9b.put(os.path.join(k["write"]["worktree"], "f%d.txt" % m), "x\n")
            rd = os.path.join(self.roots.state, "runs", "w1-%02d" % m)
            os.makedirs(rd, exist_ok=True)
            rec = {"id": "w1-%02d" % m, "type": shard.type}
            if quick is True or quick == m:
                RUN.write_json(os.path.join(rd, "run.json"), rec)
                self.returned[m] = 0.01
                return al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None,
                                        "m")
            if ignore:
                RUN.write_json(os.path.join(rd, "run.json"), rec)
                self.started.set()
                self.release.wait(scaled(20))
                return al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None,
                                        "m")
            p = subprocess.Popen(["/bin/sleep", sleep], start_new_session=True)
            k["began"](p)       # R41: the lane knows the worker by its handle, never run.json
            self.procs[m] = p
            RUN.write_json(os.path.join(rd, "run.json"), dict(rec, pid=p.pid))
            self.started.set()
            if m == 2:
                self.second.set()       # its process runs and its record holds the pid
            if kill_lane and m == kill_lane:
                self.second.wait(scaled(10))
                os.kill(os.getpid(), signal.SIGTERM)    # as `fanout stop` does
            p.wait()
            if p.returncode == 0:
                self.returned[m] = 0.01
            return al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None, "m")
        return run_shard

    def holds(self, n, raised=True):
        """The day at or above the floor, nothing held, no shard alive, every record a commit."""
        from apilane import ledger as _ledger
        day = _ledger.day(self.roots)
        floor = round(sum(self.returned.get(m, g) for m, g in self.grants.items()), 6)
        self.assertGreaterEqual(day["sum_usd"] + 1e-9, floor, (day, self.grants, self.returned))
        self.assertEqual((day["held_usd"], day["unsettled"]), (0.0, []))
        self.assertEqual([m for m, p in self.procs.items() if p.poll() is None], [])
        self.release.set()
        end = time.time() + scaled(10)
        recs = {}
        while time.time() < end:
            recs = {}
            for m in self.grants:
                try:
                    with open(os.path.join(self.roots.state, "runs", "w1-%02d" % m,
                                           "run.json")) as fh:
                        recs[m] = json.load(fh).get("commit")
                except (OSError, ValueError):
                    recs[m] = None
            if all(isinstance(c, str) for c in recs.values()):
                break
            time.sleep(0.05)
        self.assertTrue(all(isinstance(c, str) for c in recs.values()), recs)

    def test_a_raise_at_a_stop_line(self):
        def emit(event, **f):
            if event == "shard.end" and threading.current_thread() is threading.main_thread():
                raise OSError("made-up closed stdout at %s" % f.get("run"))
        with self.assertRaises(OSError):
            self.fan(self.job(kinds=("implement", "implement")),
                     run_shard=self.shard(kill_lane=1, sleep="120"), emit=emit)
        self.assertEqual(sorted(self.grants), [1, 2])
        self.assertEqual({m: p.returncode for m, p in self.procs.items()},
                         {1: -signal.SIGTERM, 2: -signal.SIGTERM})
        self.holds(2)
        with open(os.path.join(self.roots.state, "usage.jsonl")) as fh:
            runs = [json.loads(t).get("run") for t in fh.read().splitlines()
                    if json.loads(t).get("kind") == "shard"]
        self.assertEqual(sorted(runs), ["w1-01", "w1-02"])     # a line for each stopped shard

    def test_a_second_ctrl_c_inside_halt(self):
        def emit(event, **f):
            if event == "shard.start" and f.get("run") == "w1-02":
                self.started.wait(scaled(5))
                raise RuntimeError("made-up fault at w1-02's start line")
        real, sent = F._Run._group, []

        def group(run, slot):       # the halt's first look for a group to end: it is under way
            if not sent:
                sent.append(slot.run)
                os.kill(os.getpid(), signal.SIGINT)
            return real(run, slot)
        with mock.patch.object(F, "STOP_GRACE_SEC", 0.5), \
                mock.patch.object(F._Run, "_group", group), self.assertRaises(RuntimeError):
            self.fan(self.job(kinds=("implement", "implement")),
                     run_shard=self.shard(ignore=True), emit=emit)
        self.assertEqual(sent, ["w1-01"])
        self.assertEqual(sorted(self.grants), [1])
        self.holds(2)

    def each_line(self, exc, again):
        for name, (ev, run) in LINES.items():
            for n in (2, 3):
                if name == "start3" and n < 3:
                    continue
                with self.subTest(line=name, n=n, exc=exc.__name__, again=again):
                    self.tearDown_one()
                    fired = [False]

                    def emit(event, **f):
                        if fired[0] and again:
                            raise exc("again at %s" % event)
                        if event == ev and (run is None or f.get("run") == run) and not fired[0]:
                            if (name == "sigend" and threading.current_thread()
                                    is not threading.main_thread()):
                                return
                            if name in ("start2", "start3"):
                                self.started.wait(scaled(5))
                            fired[0] = True
                            raise exc("first at %s %s" % (event, f.get("run")))
                    quick = {"end1": 1, "wend1": 1, "done": True}.get(name, False)
                    with mock.patch.object(F, "STOP_GRACE_SEC", 0.3):
                        try:
                            self.fan(self.job(kinds=("implement",) * n), emit=emit,
                                     run_shard=self.shard(quick=quick, kill_lane=(
                                         1 if name == "sigend" else False)))
                        except BaseException:   # noqa: BLE001 -- the floor is what is asked
                            pass
                    self.holds(n)

    def tearDown_one(self):
        """A fresh world for each line: the repo, the ledger and the shards of the last one go."""
        self.reap()
        self.doCleanups()
        Writers.setUp(self)
        self.setUp_more()

    def setUp_more(self):
        hook = threading.excepthook     # a worker whose own line raises ends quietly here
        threading.excepthook = lambda args: None
        self.addCleanup(setattr, threading, "excepthook", hook)
        self.procs, self.grants, self.returned = {}, {}, {}
        self.started, self.release = threading.Event(), threading.Event()
        self.second = threading.Event()
        self.addCleanup(self.release.set)
        self.addCleanup(self.reap)

    def test_a_keyboard_interrupt_at_each_line(self):
        self.each_line(KeyboardInterrupt, True)

    def test_a_system_exit_at_each_line(self):
        self.each_line(SystemExit, True)

    def test_a_keyboard_interrupt_once_at_each_line(self):
        self.each_line(KeyboardInterrupt, False)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pin-cli"]:
        case = Writers("run")
        case.run = lambda: None
        case.setUp()
        try:
            rec = one_shard_cli_record(case)
        finally:
            case.doCleanups()
        with open(sys.argv[2], "w") as fh:
            json.dump(rec, fh, sort_keys=True, indent=1)
            fh.write("\n")
        sys.exit(0)
    if sys.argv[1:2] == ["--pin"]:
        case = Writers("run")
        case.run = lambda: None
        case.setUp()
        try:
            rec = one_shard_record(case)
        finally:
            case.doCleanups()
        with open(sys.argv[2], "w") as fh:
            json.dump(rec, fh, sort_keys=True, indent=1)
            fh.write("\n")
        sys.exit(0)
    unittest.main(verbosity=1)
