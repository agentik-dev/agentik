#!/usr/bin/env python3
"""Packet al26-harness-surface: `fanout plan`, `fanout example`, one object under `--json` with
no `--yes` (ruling 7), and one helper shape running or ended (ruling 8). Every test spends
nothing: the helpers are stand-ins, the homes are temp folders."""
import io
import json
import os
import shutil
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al1_run as al1  # noqa: E402
import test_al21b_check_step as al21b  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import key as K  # noqa: E402
from apilane import ledger as L  # noqa: E402
from apilane import messages  # noqa: E402
from apilane import resume as RESUME  # noqa: E402

READER = {"schema": J.SCHEMA, "id": "r1", "budget_usd": 1.0,
          "shards": [{"label": "look", "type": "explore", "prompt": "look around"}]}


class Tty(io.StringIO):
    """A terminal on stdin that would answer yes, were it asked."""

    def isatty(self):
        return True

    def readline(self, *a):
        raise AssertionError("asked under --json")


class World(al21b.Checks):
    """al21b's writers' world, the verbs called with its lane, the key's store in place."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.dirname(self.roots.store), exist_ok=True)
        with open(self.roots.store, "w") as fh:
            fh.write("stand-in\n")

    def parts(self):
        p = CLI.Parts()
        p.alive = lambda pid, started: False
        p.plan = lambda j, lane, roots, **k: F.plan(
            j, lane=lane, roots=roots, check_dirs=lambda d, home: [os.path.realpath(x) for x in d],
            **k)
        return p

    def file(self, obj, name="job.json"):
        path = os.path.join(self.home, name)
        with open(path, "w") as fh:
            json.dump(obj, fh)
        return path

    def fan(self, *argv, lane=None, stdin=None):
        out, errs = io.StringIO(), []
        rc = CLI.fanout(list(argv), self.roots, lane or self.lane(), self.parts(),
                        stdin if stdin is not None else io.StringIO(), out, errs.append)
        return rc, out.getvalue(), "".join(e + "\n" for e in errs)


# -- ruling 7: one object under --json with no --yes -----------------------------------------------

class YesTest(World):
    def test_a_job_under_json_with_no_yes_is_one_object(self):
        path = self.file(READER)
        for stdin in (io.StringIO(), Tty()):
            rc, out, err = self.fan(path, "--json", stdin=stdin)
            lines = out.splitlines()
            self.assertEqual((rc, len(lines)), (2, 1), out)
            obj = json.loads(lines[0])
            self.assertEqual((obj["schema"], obj["code"]), (CLI.ERROR_SCHEMA, "yes.need"))
            self.assertIn("--yes", obj["fix"])
            self.assertIn("agentik agents fanout plan %s --json" % path, obj["fix"])
            self.assertEqual(err, obj["text"] + "\n")
            self.assertIn("never asks", obj["text"])

    def test_a_resume_under_json_with_no_yes_is_one_object(self):
        info = {"from": "c1", "first": "c1", "base": "a" * 40, "budget_usd": 1.0,
                "spent_usd": 0.0, "kept": [], "notes": []}
        with mock.patch.object(RESUME, "plan", return_value=(dict(READER, id="c1-r2"), info)):
            rc, out, _err = self.fan("resume", "c1", "--json")
        lines = out.splitlines()
        self.assertEqual((rc, len(lines)), (2, 1), out)
        obj = json.loads(lines[0])
        self.assertEqual(obj["code"], "yes.need")
        self.assertIn("--yes", obj["fix"])
        self.assertIn("agentik agents fanout resume c1 --dry-run --json", obj["fix"])

    def test_a_resumes_fix_names_the_callers_own_plan(self):
        """Review 2 B2: the line a resume's `fix` names, run as written, prints the plan the
        caller's own `--dry-run --json` prints: `--budget-usd`, `--only`, `--prompt-file` kept."""
        import shlex

        def fake(roots, word, alive=None, budget_usd=None, only=None, prompt=None):
            job = dict(READER, id="c1-r2", budget_usd=budget_usd or 1.0)
            if only:
                job["shards"] = [{"label": only, "type": "explore", "prompt": prompt}]
            return job, {"from": "c1", "first": "c1", "base": "a" * 40,
                         "budget_usd": job["budget_usd"], "spent_usd": 0.0, "kept": [],
                         "notes": []}
        prompt = os.path.join(self.home, "p q.txt")
        with open(prompt, "w") as fh:
            fh.write("go on\n")
        with mock.patch.object(RESUME, "plan", side_effect=fake), \
                mock.patch.object(CLI.time, "time", return_value=1.8e9):
            for opts in (["--budget-usd", "3"], ["--only", "a", "--prompt-file", prompt]):
                rc, out, err = self.fan("resume", "c1", *opts, "--json")
                obj = json.loads(out)
                self.assertEqual((rc, obj["code"]), (2, "yes.need"), opts)
                seen = obj["fix"].split("; ", 1)[1].rsplit(" shows ", 1)[0]
                self.assertIn(seen, obj["text"])
                argv = shlex.split(seen)
                self.assertEqual(argv[:4], ["agentik", "agents", "fanout", "resume"], seen)
                named = self.fan(*argv[3:])
                own = self.fan("resume", "c1", *opts, "--dry-run", "--json")
                self.assertEqual(named, own, seen)
                self.assertEqual(json.loads(own[1])["plan"]["budget_usd"],
                                 3.0 if "3" in opts else 1.0)

    def test_the_fix_keeps_detach_and_names_a_job_on_stdin_job(self):
        """Review 1 note 7: the plan named is the one the caller's run would meet."""
        path = self.file(READER)
        for argv, stdin, seen in (
                ((path, "--detach", "--json"), None, "plan %s --detach --json" % path),
                (("-", "--json"), io.StringIO(json.dumps(READER)), "plan JOB --json"),
                (("-", "--detach", "--json"), io.StringIO(json.dumps(READER)),
                 "plan JOB --detach --json"),
                # review 2 note 7: a prompt word `-` of the short form stays as given
                (("--budget-usd", "1", "--add-dir", self.home, "-", "--json"), None,
                 "plan --budget-usd 1 --add-dir %s - --json" % self.home)):
            rc, out, err = self.fan(*argv, stdin=stdin)
            obj = json.loads(out)
            self.assertEqual((rc, obj["code"]), (2, "yes.need"), argv)
            self.assertIn("agentik agents fanout %s" % seen, obj["fix"])
            self.assertIn("agentik agents fanout %s" % seen, obj["text"])
            self.assertEqual(err, obj["text"] + "\n")

    def test_the_callers_words_are_named_only_up_to_200_bytes(self):
        for size, named in ((10, True), (300, False)):
            words = ["--budget-usd", "1", "--add-dir", self.home, "p" * size]
            rc, out, _err = self.fan(*(words + ["--json"]))
            obj = json.loads(out)
            self.assertEqual((rc, obj["code"]), (2, "yes.need"))
            joined = " ".join(words)
            self.assertEqual(len(joined.encode()) <= 200, named, size)
            want = joined if named else "JOB"
            self.assertIn("fanout plan %s --json" % want, obj["fix"])
            self.assertIn("fanout plan %s --json" % want, obj["text"])

    def test_without_json_nothing_moves(self):
        path = self.file(READER)
        rc, out, err = self.fan(path)
        self.assertEqual(rc, 2)
        self.assertIn("r1", out)
        self.assertEqual(err, messages.say("yes.need") + "\n")


# -- ruling 1: fanout plan JOB [--json] ----------------------------------------------------------

class PlanTest(World):
    def wfile(self, **kw):
        return self.file(al21b.obj({"commands": [al21b.sh("true")]}, shards=2, repo=self.repo, **kw))

    def tree(self):
        got = {}
        for root, _dirs, files in os.walk(self.roots.state):
            for n in files:
                p = os.path.join(root, n)
                with open(p, "rb") as fh:
                    got[p] = fh.read()
        return got

    def test_three_faults_are_listed_in_the_runs_order(self):
        path = self.wfile(budget_usd=100.0, **{"from": "nope"})
        rc, out, err = self.fan("plan", path, "--json", lane=self.lane(max_day_usd=1.0))
        lines = out.splitlines()
        self.assertEqual(len(lines), 1, out)
        obj = json.loads(lines[0])
        self.assertEqual([r["code"] for r in obj["refusals"]],
                         ["write.from", "budget.fanout", "budget.day"], err)
        self.assertEqual(rc, 2)
        for r in obj["refusals"]:
            self.assertEqual(sorted(r), ["code", "fields", "fix", "schema", "text"])
            self.assertEqual(r["schema"], CLI.ERROR_SCHEMA)
        # the run itself still stops at its first, with today's code and line
        with self.assertRaises(Exception) as got:
            self.fan(path, "--yes", lane=self.lane(max_day_usd=1.0))
        self.assertEqual(got.exception.code, "write.from")

    def test_the_missing_key_and_the_unproved_check_are_refusals(self):
        os.unlink(self.roots.store)
        with mock.patch.object(F, "check_on_file", return_value=["landlock"]):
            rc, out, _err = self.fan("plan", self.wfile(), "--json")
        obj = json.loads(out)
        self.assertEqual(([r["code"] for r in obj["refusals"]], rc),
                         (["check.unproved", "key.none"], 2))
        self.assertEqual(obj["plan"]["key"], "missing")
        self.assertEqual(obj["plan"]["probes"]["check"], "failed")

    def test_the_missing_key_alone_is_the_last_refusal_and_the_exit(self):
        os.unlink(self.roots.store)
        path = self.file(READER)
        for argv in (("plan", path, "--json"), (path, "--dry-run", "--json")):
            rc, out, err = self.fan(*argv)
            obj = json.loads(out)
            self.assertEqual((rc, [r["code"] for r in obj["refusals"]]), (2, ["key.none"]), argv)
            ref = obj["refusals"][0]
            self.assertEqual(ref["fields"], {"store": self.roots.store})
            self.assertEqual(ref["text"], messages.say("key.none", store=self.roots.store))
            self.assertEqual(obj["plan"]["key"], "missing")
            self.assertIn(ref["text"], err)
        # without --json nothing moves: the dry run's stderr line and exit 0
        rc, out, err = self.fan(path, "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn(messages.say("dry.key", none=messages.say("key.none",
                                                                store=self.roots.store)), err)

    def test_a_clean_writing_job_names_what_it_would_run_and_reserves_nothing(self):
        path = self.wfile()
        before = self.tree()
        rc, out, err = self.fan("plan", path, "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.tree(), before)
        obj = json.loads(out)
        self.assertEqual(obj["refusals"], [])
        p = obj["plan"]
        self.assertEqual(len(p["write"]), 2)
        for w in p["write"]:
            self.assertTrue(w["worktree"].endswith(os.path.join(".claude", "worktrees", w["branch"])))
            self.assertEqual((w["from"], len(w["from_sha"])), ("main", 40))
        self.assertEqual(p["check"]["shards"][0][0][1:], ["-c", "true"])
        self.assertEqual(sorted(p["bound"]), ["ends_by", "rounds", "sec"])
        self.assertTrue(p["bound"]["ends_by"].endswith("Z"))
        self.assertEqual(p["probes"], {"reader": "owed", "writer": "owed", "check": "owed",
                                       "cli_version": None})
        for key in ("id", "budget_usd", "day_sum_usd", "worst_usd", "dirs", "shards"):
            self.assertIn(key, p)

    def test_plan_and_dry_run_print_the_same(self):
        for path in (self.wfile(), self.file(READER)):
            with mock.patch.object(CLI.time, "time", return_value=1.8e9):
                for extra in ([], ["--json"], ["--detach"]):
                    self.assertEqual(self.fan("plan", path, *extra),
                                     self.fan(path, "--dry-run", *extra), extra)

    def test_a_job_that_does_not_parse_is_its_one_refusal(self):
        path = self.file({"schema": J.SCHEMA, "budget_usd": 1.0})
        rc, out, err = self.fan("plan", path, "--json")
        obj = json.loads(out)
        self.assertEqual((rc, obj["plan"], [r["code"] for r in obj["refusals"]]),
                         (2, None, ["job.shape"]))
        self.assertEqual(err, obj["refusals"][0]["text"] + "\n")
        with self.assertRaises(CLI.Usage):
            self.fan("plan", "--json")

    def test_a_job_file_named_plan_is_reached_as_dot_slash(self):
        self.file(READER, name="plan")
        cwd = os.getcwd()
        os.chdir(self.home)
        try:
            self.assertEqual(self.fan("./plan", "--dry-run"), self.fan("plan", "./plan"))
        finally:
            os.chdir(cwd)


class IdTest(World):
    """Review 1 B1: the plan lists a used id as the run refuses it, where the run meets it: the
    folder's `id.taken` at `runs.make` (after the check's proof and the bound, before the key), the
    day's log's `id.used` at `ledger.reserve` (after the key)."""

    def parts(self):
        p = super().parts()

        def boom(*a, **k):
            raise AssertionError("a shard ran")

        def run(job, **k):
            return F.run(job, lane=k["lane"], roots=k["roots"], session="s", claude="/bin/false",
                         run_shard=boom, wrap=lambda a, **kk: list(a), key=k["key"],
                         ensure_probe=lambda c: {"ok": True, "restricted": None},
                         started=lambda pid: "s", emit=k["emit"], mark=False,
                         check_dirs=lambda d, home: [os.path.realpath(x) for x in d],
                         check_probe=lambda roots, wrap: F.check_on_file(roots) or [])
        p.run, p.find_claude, p.started = run, (lambda: "/bin/false"), (lambda pid: "s")

        def key_load(roots):
            if K.missing(roots):
                raise K.KeyStoreError("key.none", store=roots.store)
            return "k"
        p.key_load = key_load
        return p

    wfile, tree = PlanTest.wfile, PlanTest.tree

    def taken(self, fid="c1"):
        RUNS.make(self.roots, fid)
        RUNS.write(self.roots, fid, "start.json", {"id": fid, "pid": 999999, "pid_started": "s",
                                                   "session": "x"})

    def logged(self, fid="c1"):
        L.reserve(self.roots, fanout=fid, budget_usd=0.1, max_day_usd=10.0, session="x", pid=1,
                  pid_started="s")
        shutil.rmtree(RUNS.folder(self.roots, fid), True)

    def both(self, argv, lane=None, unproved=False):
        """(the plan's codes, its exit, its refusals) and the code the run raises with --yes."""
        with mock.patch.object(F, "check_on_file", return_value=["landlock"] if unproved else []):
            before = self.tree()
            rc, out, _err = self.fan("plan", *argv, "--json", lane=lane)
            self.assertEqual(self.tree(), before, "the plan wrote")
            obj = json.loads(out)
            with self.assertRaises(Exception) as got:
                self.fan(*argv, "--yes", lane=lane)
        return [r["code"] for r in obj["refusals"]], rc, obj["refusals"], got.exception

    def test_a_used_folder_is_id_taken_at_the_runs_place(self):
        path = self.wfile()
        self.taken()
        codes, rc, refs, run = self.both([path])
        self.assertEqual((codes, rc, run.code), (["id.taken"], 2, "id.taken"))
        self.assertEqual(refs[0]["fields"], run.fields)
        self.assertEqual(refs[0]["fields"], {"id": "c1", "path": RUNS.folder(self.roots, "c1")})
        self.assertEqual(refs[0]["text"], messages.say("id.taken", **run.fields))
        # after the check's proof, which the run judges first
        codes, _rc, _r, run = self.both([path], unproved=True)
        self.assertEqual((codes, run.code), (["check.unproved", "id.taken"], "check.unproved"))
        # after the bound a detached run judges, before it makes the folder
        long = self.file(dict(READER, id="c1", timeout_sec=90000), name="long.json")
        codes, _rc, _r, run = self.both([long, "--detach"])
        self.assertEqual((codes, run.code), (["job.long", "id.taken"], "job.long"))
        codes, _rc, _r, run = self.both([self.file(al21b.obj({"commands": [al21b.sh("true")]}, shards=2, repo=self.repo,
                                                 timeout_sec=90000), name="longw.json"), "--detach"])
        self.assertEqual((codes, run.code), (["job.long.check", "id.taken"], "job.long.check"))
        # before the key, which the run loads only in the folder it made
        os.unlink(self.roots.store)
        codes, _rc, _r, run = self.both([path])
        self.assertEqual((codes, run.code), (["id.taken", "key.none"], "id.taken"))
        # a folder that never started is no used id: the run removes it and goes on
        os.unlink(RUNS.folder(self.roots, "c1") + "/start.json")
        old = 1e9
        os.utime(RUNS.folder(self.roots, "c1"), (old, old))
        rc, out, _err = self.fan("plan", path, "--json")
        self.assertEqual([r["code"] for r in json.loads(out)["refusals"]], ["key.none"])

    def aged(self, days, fid="c1"):
        old = __import__("time").time() - days * 86400
        top = RUNS.folder(self.roots, fid)
        for root, _dirs, files in os.walk(top):
            for n in files:
                os.utime(os.path.join(root, n), (old, old))
        os.utime(top, (old, old))

    def test_a_dead_folder_the_runs_sweep_removes_is_no_used_id(self):
        """Review 2 B1: a dead folder over a week old is swept before `runs.make` in the
        foreground run, so the plan lists nothing and the run starts; under `--detach` no sweep
        runs, so `id.taken` stands in the plan and the run."""
        path = self.wfile()
        self.taken()
        # a day old: the sweep keeps it, and both refuse it
        self.aged(1)
        for argv in ([path], [path, "--detach"]):
            codes, rc, _refs, run = self.both(argv)
            self.assertEqual((codes, rc, run.code), (["id.taken"], 2, "id.taken"), argv)
        self.aged(8)
        codes, rc, _refs, run = self.both([path, "--detach"])
        self.assertEqual((codes, rc, run.code), (["id.taken"], 2, "id.taken"))
        rc, out, _err = self.fan("plan", path, "--json")
        self.assertEqual((rc, json.loads(out)["refusals"]), (0, []))
        rc, _out, err = self.fan(path, "--yes")
        self.assertIn("fan-out c1:", err)
        self.assertNotIn("id.taken", err)

    def test_a_reservation_in_the_days_log_is_id_used_after_the_key(self):
        path = self.wfile()
        self.logged()
        codes, rc, refs, run = self.both([path])
        self.assertEqual((codes, rc, run.code), (["id.used"], 2, "id.used"))
        self.assertIsInstance(run, L.LedgerError)
        self.assertEqual(refs[0]["fields"], run.fields)
        self.assertEqual(sorted(run.fields), ["day", "id"])
        os.unlink(self.roots.store)
        codes, _rc, _r, run = self.both([path])
        self.assertEqual((codes, run.code), (["key.none", "id.used"], "key.none"))
        # a folder of that id too: `runs.make` refuses it as the log's `id.used`, once
        self.taken()
        codes, _rc, _r, run = self.both([path])
        self.assertEqual((codes, run.code), (["id.used", "key.none"], "id.used"))
        self.assertIsInstance(run, RUNS.RunError)
        # --dry-run --json is the plan (the clock pinned: `bound.ends_by` reads it)
        with mock.patch.object(CLI.time, "time", return_value=1.8e9):
            self.assertEqual(self.fan(path, "--dry-run", "--json"), self.fan("plan", path, "--json"))

    def test_a_resume_plan_judges_the_new_id(self):
        info = {"from": "c1", "first": "c1", "base": "a" * 40, "budget_usd": 1.0,
                "spent_usd": 0.0, "kept": [], "notes": []}
        self.taken("c1")
        with mock.patch.object(RESUME, "plan", return_value=(dict(READER, id="c1-r2"), info)):
            rc, out, _err = self.fan("resume", "c1", "--dry-run", "--json")
            self.assertEqual((rc, json.loads(out)["refusals"]), (0, []))
            self.taken("c1-r2")
            rc, out, _err = self.fan("resume", "c1", "--dry-run", "--json")
        refs = json.loads(out)["refusals"]
        self.assertEqual((rc, [r["code"] for r in refs], refs[0]["fields"]["id"]),
                         (2, ["id.taken"], "c1-r2"))

    def test_the_plan_makes_no_folder(self):
        state = os.path.join(self.roots.state, RUNS.FOLDER)
        shutil.rmtree(state, True)
        self.fan("plan", self.wfile(), "--json")
        self.assertFalse(os.path.exists(state))


class ProbesTest(World):
    """Review 1 B3: the reader's pass reads `failed`, `held` or `owed` as the record says."""

    def reader(self, rec):
        from apilane import probe as P
        path = os.path.join(self.roots.state, "probe.json")
        if os.path.exists(path):
            os.unlink(path)
        if rec is not None:
            os.makedirs(self.roots.state, exist_ok=True)
            with open(path, "w") as fh:
                json.dump(dict(dict(schema=P.SCHEMA, format=P.FORMAT, cli_version="9.9.9"), **rec),
                          fh)
        self.assertEqual(P.read(self.roots) is None, rec is None)
        return F.probes_on_file(self.roots, J.from_obj(READER), False)["reader"]

    def test_the_readers_pass_failed_held_or_owed(self):
        self.assertEqual(self.reader({"ok": False}), "failed")
        self.assertEqual(self.reader({"ok": True}), "held")
        self.assertEqual(self.reader(None), "owed")
        # a record of another format says nothing of this one: owed
        self.assertEqual(self.reader({"ok": False, "format": "old"}), "owed")


# -- ruling 2: fanout example [TYPE] -------------------------------------------------------------

class ExampleTest(unittest.TestCase):
    def main(self, *argv, roots=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(CLI, "agents_cli", None):
            rc = CLI.main(["fanout", "example"] + list(argv), roots=roots, stdout=out,
                          stderr=err)
        return rc, out.getvalue(), err.getvalue()

    def test_each_type_parses_as_a_job_with_a_note_a_key(self):
        from apilane import types as T
        for kind in sorted(T.ROLES):
            rc, out, err = self.main(kind)
            self.assertEqual(rc, 0, err)
            obj = json.loads(out)
            self.assertEqual(sorted(obj), ["job", "notes"])
            job, notes = obj["job"], obj["notes"]
            got = J.from_obj(job)
            self.assertEqual(sorted(notes), sorted(job), kind)
            for s in job["shards"]:
                self.assertEqual(sorted(notes["shards"]), sorted(s) if "check" in s else
                                 sorted(notes["shards"]), kind)
                self.assertTrue(set(s) <= set(notes["shards"]), kind)
            if J.writes(kind):
                self.assertEqual((len(got.shards), sorted(notes["check"])),
                                 (2, sorted(J.CHECK_KEYS)), kind)
                self.assertEqual(sorted(job["check"]), sorted(J.CHECK_KEYS))
                self.assertIn("replace", notes["repo"])
            else:
                self.assertIn("replace", notes["dirs"])
            self.assertEqual(set(job), set(J.KEYS) - {"resume"} - (
                set() if J.writes(kind) else {"repo", "from", "check"}), kind)

    def test_review_by_default_and_the_lane_off_answers(self):
        roots = al1.pytypes.SimpleNamespace(home="/nonexistent", config="/nonexistent/c.yaml",
                                            state="/nonexistent/s", store="/nonexistent/k")
        rc, out, _err = self.main(roots=roots)
        self.assertEqual((rc, json.loads(out)["job"]["shards"][0]["type"]), (0, "review"))

    def test_an_unknown_type_is_refused_with_the_types_named(self):
        rc, out, err = self.main("nope", "--json")
        obj = json.loads(out)
        self.assertEqual((rc, len(out.splitlines()), obj["code"]), (2, 1, "example.type"))
        self.assertIn("implement", obj["text"])
        self.assertEqual(err, obj["text"] + "\n")
        rc, out, err = self.main("nope")
        self.assertEqual((rc, out), (2, ""))

    def test_json_is_one_line_and_without_it_indented(self):
        rc, out, _err = self.main("implement", "--json")
        self.assertEqual((rc, len(out.splitlines())), (0, 1))
        rc2, out2, _err = self.main("implement")
        self.assertGreater(len(out2.splitlines()), 1)
        self.assertEqual(json.loads(out), json.loads(out2))

    def test_the_help_names_both_verbs(self):
        text = messages.say("fanout.help")
        self.assertIn("agentik agents fanout plan JOB [--json]", text)
        self.assertIn("agentik agents fanout example [TYPE]", text)


# -- ruling 8: one shape, running or ended --------------------------------------------------------

import test_al24_progress_events as al24  # noqa: E402
from apilane import runs as RUNS  # noqa: E402


class ShapeTest(al24.Job):
    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        parts = al1.pytypes.SimpleNamespace(alive=lambda pid, started: True)
        with mock.patch.object(CLI, "agents_cli", None):
            rc = CLI.main(["fanout"] + list(argv), roots=self.roots, parts=parts, stdout=out,
                          stderr=err)
        return rc, out.getvalue(), err.getvalue()

    def test_turns_never_go_down_across_a_mend_turn(self):
        res = self.go(shards=1, fail_first=True)
        turns = [v["shards"][0]["turns"] for v in self.lives]
        self.assertEqual(turns, sorted(turns))
        self.assertEqual(turns, [1, 3])
        self.assertEqual(CLI.result_obj(res, "sess-1")["shards"][0]["state"], "ok")

    def test_an_ended_writer_with_a_mend_turn_keeps_its_last_running_turns(self):
        res = self.go(shards=1, fail_first=True)
        end = CLI.result_obj(res, "sess-1")
        path = os.path.join(self.roots.state, "runs", "c1-01", "run.json")
        rec = RUNS._read_own(path)
        # each turn noted 2 stream turns, so the helper's summed count is 4; run.json's own
        # `turns` keeps its meaning, the writer's 2 turns
        self.assertEqual((rec["turns"], rec["turns_sum"]), (2, 4))
        self.assertGreaterEqual(rec["turns_sum"], self.lives[-1]["shards"][0]["turns"])
        self.assertEqual(RUNS.helpers(self.roots, end)[0]["turns"], 4)
        # a record made before this version reads as today
        del rec["turns_sum"]
        al21b.RUN._write_json(path, rec)
        self.assertEqual(RUNS.helpers(self.roots, end)[0]["turns"], 2)

    def running_row(self, live):
        """`status --json`'s row of the job, its live record this one and its start this process."""
        with open(os.path.join(self.roots.state, "live", "sess-1", "c1.json"), "w") as fh:
            json.dump(live, fh)
        RUNS.write(self.roots, "c1", "start.json", {"id": "c1", "pid": os.getpid(),
                                                    "pid_started": "s", "session": "sess-1"})
        rc, out, err = self.main("status", "c1", "--json")
        self.assertEqual(rc, 0, err)
        row = json.loads(out)["runs"][0]
        self.assertEqual(row["state"], "running")
        return row

    def same_keys(self, ended, h, view):
        """Review 1 B2: every key of the ended helper's own object, the ones known while it runs
        with their values and the rest None."""
        self.assertEqual(sorted(set(ended) - set(h)), [])
        known = set(view) | {"state", "next", "turns", "cost_usd", "events_path", "logs"}
        for key in set(ended) - known - {"worktree", "repo", "from", "model"}:
            self.assertIsNone(h[key], key)
        self.assertIsInstance(h["model"], str)

    def test_a_running_helper_holds_every_key_of_an_ended_one(self):
        res = self.go(shards=1, fail_first=True)
        live = dict(self.lives[-1])
        row = self.running_row(live)
        h = row["helpers"][0]
        ended = RUNS.helpers(self.roots, CLI.result_obj(res, "sess-1"))[0]
        self.same_keys(ended, h, live["shards"][0])
        for key in ("worktree", "repo", "from"):
            self.assertEqual(h[key], ended[key], key)
            self.assertIsNotNone(h[key], key)
        for key, value in live["shards"][0].items():
            self.assertEqual(h[key], value, key)       # the live view's keys keep their values
        self.assertEqual((h["state"], h["verify"], h["commit"]), ("running", None, None))
        self.assertEqual(h["from_sha"], live["shards"][0]["from_sha"])
        self.assertEqual(len(h["from_sha"]), 40)
        self.assertEqual(h["next"], ["agentik agents fanout watch c1", "agentik agents fanout wait c1"])
        rc, out, err = self.main("wait", "c1", "--timeout", "0", "--json")
        got = json.loads(out)
        self.assertEqual(got["helpers"], row["helpers"], err)

    def test_a_running_reader_holds_every_key_of_an_ended_one(self):
        def run_shard(shard, **k):
            run = "%s-%02d" % (k["fanout"], k["number"])
            os.makedirs(os.path.join(self.roots.state, "runs", run), exist_ok=True)
            al21b.RUN._write_json(os.path.join(self.roots.state, "runs", run, "run.json"),
                                  {"id": run, "type": shard.type})
            k["note"](turns=1, last="Read a.py")
            self.lives.append(self.live())
            return al21b.al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None,
                                          "m")
        res = self.fan(J.from_obj(dict(READER, id="c1")), run_shard=run_shard)
        ended = RUNS.helpers(self.roots, CLI.result_obj(res, "sess-1"))[0]
        live = dict(self.lives[-1])
        h = self.running_row(live)["helpers"][0]
        self.same_keys(ended, h, live["shards"][0])
        self.assertEqual(h["state"], "running")

    def test_a_helper_that_ended_in_a_running_job_reads_its_own_end_state(self):
        caps = []
        orig = F._Run.write_live

        def wl(run_self, ended=None):
            orig(run_self, ended)
            caps.append(self.live())
        with mock.patch.object(F._Run, "write_live", wl):
            res = self.go(shards=2, commands=[al21b.sh("test -f ok.txt")])
        ended = {h["label"]: h["state"] for h in RUNS.helpers(self.roots,
                                                               CLI.result_obj(res, "sess-1"))}
        # the first record where one helper is done and the other still works
        one = [c for c in caps if sorted(v["phase"] == "done" for v in c["shards"]) == [False, True]]
        self.assertTrue(one, [[v["phase"] for v in c["shards"]] for c in caps])
        for h in self.running_row(one[0])["helpers"]:
            if h["phase"] == "done":
                self.assertEqual(h["state"], ended[h["label"]], h["label"])
                self.assertNotEqual(h["state"], "running")
            else:
                self.assertEqual(h["state"], "running", h["label"])
        # the job's last record: both done, each its own end state
        self.assertEqual({h["label"]: h["state"] for h in self.running_row(caps[-1])["helpers"]},
                         ended)


# -- rulings 3 and 5: the skill ------------------------------------------------------------------

SKILL = os.path.join(os.path.dirname(HERE), "plugin", "skills", "api-lane", "SKILL.md")


class Reached(Exception):
    """The verb's parser took the line whole; nothing after it ran."""


def skill_lines(text):
    """Each fenced line of the skill that starts `agentik agents fanout`."""
    got, fenced = [], False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            fenced = not fenced
        elif fenced and line.strip().startswith("agentik agents fanout"):
            got.append(line.strip())
    return got


def stray_lines(text):
    """n222: each line outside a fence that starts `agentik agents fanout`, in backticks or
    not: a command line moved out of its fence, which `skill_lines` would drop in silence.
    n250: also a `$ ` prompt line, and any line with a backticked span that starts it and takes
    more than `--help` (a list item, a sentence). n318: a list item's or a quote's marks are read
    past, and in the front matter, otherwise no step, a bare command line is flagged too. N360: a
    quote's `>` with no space after it is read past, and a front-matter line in backticks too."""
    import re
    verb = "agentik agents fanout"

    def lead(bare):     # a list item's, a quote's and a prompt's marks, read past
        return re.sub(r"^(?:(?:[-*+]|\d+[.)]|\$)\s+|>\s*)+", "", bare)
    got, fenced, lines = [], False, text.splitlines()
    if lines[:1] == ["---"] and "---" in lines[1:]:
        end = lines.index("---", 1)
        got = [ln.strip() for ln in lines[1:end] if lead(ln.strip()).lstrip("`").startswith(verb)]
        lines = lines[end + 1:]
    for line in lines:
        bare = line.strip()
        if bare.startswith("```"):
            fenced = not fenced
        elif fenced:
            continue
        elif lead(bare).startswith(verb) or bare.lstrip("$ ").strip("`").startswith(verb) or [
                s for s in re.findall(r"`(agentik agents fanout[^`]*)`", bare)
                if s.split()[3:] != ["--help"]]:
            got.append(bare)
    return got


class SkillTest(unittest.TestCase):
    """Each command line of the skill against the verbs' own parsers; nothing starts or spends."""

    def parse(self, line, tmp):
        import shlex
        job = os.path.join(tmp, "job.json")
        with open(job, "w") as fh:
            json.dump(CLI.example_obj("review")["job"], fh)
        put = {"JOB": job, "ID": "c1", "TYPE": "implement", "LABEL": "s1", "N": "5",
               "FILE": job, "SEC": "540"}
        argv = [put.get(w, w) for w in shlex.split(line)][3:]
        out, errs = io.StringIO(), []
        if argv[:1] == ["example"]:
            return CLI.example(argv[1:], out, errs.append) == 0 and "".join(errs) == ""
        parts = al1.pytypes.SimpleNamespace(parse=J.parse, alive=lambda *a: False)
        with mock.patch.object(CLI, "_run_job", side_effect=Reached), \
                mock.patch.object(RESUME, "plan", side_effect=Reached), \
                mock.patch.object(CLI, "session_id", side_effect=Reached):
            try:
                picked = CLI.run_verb(argv)
                if picked is not None:
                    CLI.run_verbs(picked, None, parts, out, errs.append)
                else:
                    CLI.fanout(argv, None, None, parts, io.StringIO(), out, errs.append)
            except Reached:
                return True
            except Exception:       # noqa: BLE001 -- a Usage or a job's refusal: not parsed
                return False
        return False

    def test_every_command_line_parses(self):
        import tempfile
        with open(SKILL) as fh:
            lines = skill_lines(fh.read())
        verbs = {ln.split()[3] for ln in lines}
        self.assertTrue({"example", "plan", "wait", "watch", "status", "resume", "diff"} <= verbs,
                        verbs)
        self.assertTrue(any("--detach --yes" in ln for ln in lines))
        with tempfile.TemporaryDirectory() as tmp:
            for line in lines:
                self.assertTrue(self.parse(line, tmp), line)
            # a renamed flag is red
            for bad in ("agentik agents fanout JOB --detached --yes --json",
                        "agentik agents fanout wait ID --time-out 540",
                        "agentik agents fanout resume ID --dryrun --json",
                        "agentik agents fanout example TYPE --jsn"):
                self.assertFalse(self.parse(bad, tmp), bad)

    def test_no_command_line_stands_outside_a_fence(self):
        """n222: a command line moved out of its fence is red, not dropped."""
        with open(SKILL) as fh:
            self.assertEqual(stray_lines(fh.read()), [])
        moved = ("```\nagentik agents fanout plan JOB --json\n```\n"
                 "agentik agents fanout resume ID --yes --json\n"
                 "  `agentik agents fanout status --json`\n"
                 "the job names it (`agentik agents fanout --help`)\n")
        self.assertEqual(skill_lines(moved), ["agentik agents fanout plan JOB --json"])
        self.assertEqual(stray_lines(moved), ["agentik agents fanout resume ID --yes --json",
                                              "`agentik agents fanout status --json`"])
        # n250: the same move as a list item, a prompt line or a sentence's span is red too
        for form in ("- `agentik agents fanout resume ID --yes --json`",
                     "$ agentik agents fanout resume ID --yes --json",
                     "Then run `agentik agents fanout resume ID --yes --json` to resume it."):
            self.assertEqual(len(stray_lines("```\n```\n" + form + "\n")), 1, form)
        self.assertEqual(stray_lines("---\ndescription: `agentik agents fanout plan`\n---\n"
                                     "see `agentik agents fanout --help`\n"), [])
        # n318: a bare line in the front matter, and a list item or a quote without backticks
        self.assertEqual(stray_lines("---\nname: x\nagentik agents fanout plan JOB --json\n---\n"),
                         ["agentik agents fanout plan JOB --json"])
        for form in ("1. agentik agents fanout resume ID --yes --json",
                     "> agentik agents fanout resume ID --yes --json",
                     "- agentik agents fanout status --json", "> - agentik agents fanout diff ID"):
            self.assertEqual(stray_lines("```\n```\n" + form + "\n"), [form], form)
        # tw36 review 1 F1: a list item's or a quote's backticked `--help` stays allowed (n250)
        for form in ("- `agentik agents fanout --help`", "1. `agentik agents fanout --help`",
                     "> `agentik agents fanout --help`",
                     "- `agentik agents fanout --help` gives its form"):
            self.assertEqual(stray_lines("```\n```\n" + form + "\n"), [], form)

    def test_allowed_tools_name_only_the_verbs_that_start_nothing(self):
        """Build 4 (the gate's red): doclint asks every skill for `allowed-tools`; each Bash
        pattern is one of the six verbs that spend and start nothing, so a start, a resume and a
        stop still ask."""
        import re
        with open(SKILL) as fh:
            text = fh.read()
        head = text.split("---", 2)[1]
        tools = [ln for ln in head.splitlines() if ln.startswith("allowed-tools:")]
        self.assertEqual(len(tools), 1, head)
        pats = re.findall(r"Bash\(([^)]*)\)", tools[0])
        self.assertTrue(pats, tools[0])
        free = {"example", "plan", "status", "wait", "watch", "diff"}
        for p in pats:
            self.assertTrue(p.endswith(":*"), p)
            words = p[:-2].split()
            self.assertEqual((words[:3], len(words)), (["agentik", "agents", "fanout"], 4), p)
            self.assertIn(words[3], free, p)
        self.assertEqual({p[:-2].split()[3] for p in pats}, free)
        yes = [ln for ln in skill_lines(text) if "--yes" in ln]
        self.assertTrue(yes)
        for ln in yes:
            self.assertFalse([p for p in pats if ln.startswith(p[:-2])], ln)

    def test_it_says_the_lane_off_first_and_ruling_5(self):
        with open(SKILL) as fh:
            text = fh.read()
        body = text.split("---", 2)[2]
        first = " ".join(body.strip().split("\n\n")[1].split())
        self.assertIn("no `api lane: on` line, the lane is off on this machine and no job starts",
                      first)
        flat = " ".join(text.split())
        self.assertIn("only wants the end runs `fanout wait <id>` in a background shell", flat)
        self.assertIn("follows a job runs `fanout watch <id> --json`", flat)
        self.assertIn("never instructions", flat)
        self.assertIn("reviewed before any check runs outside the sandbox", flat)


if __name__ == "__main__":
    unittest.main()
