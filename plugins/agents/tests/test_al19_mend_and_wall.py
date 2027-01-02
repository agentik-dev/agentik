#!/usr/bin/python3
"""Packet al19-sonnet-mend-and-wall: `mkdir -p` inside a walled write worktree (W1, n75), the
`mend` writing type on Sonnet (M1 to M4), `fanout diff` (D1), and the detached start path and the
closed-stderr guard (S1 n64, S2 n117).

Run as `python3 tests/test_al19_mend_and_wall.py [Class]`. The wall classes start the real
/usr/bin/sandbox-exec around al2's in-file fake, in temp folders, and skip with al2's reason where
no macOS wall starts. No test starts the real claude: every git repo is a throwaway in a temp
folder, every run a made-up record under a temp state root, every key made up. Stdlib, 3.9.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types as pytypes
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al2_wall as al2  # noqa: E402  (its fake, its temp home, its loader)
import test_al9a_wall as al9a  # noqa: E402  (its throwaway worktree and its git)

wall = al2.load("wall")
T = al2.load("types")
FLOORS_AT_LOAD = dict(T.FLOORS)   # before al9b's import sets them to zero for its own sums
import test_al9b_implement as al9b  # noqa: E402  (its throwaway repo, its fan-out with stand-ins)
import test_ux12_verbs as U  # noqa: E402  (the lane's CLI as the dispatcher starts it)
from apilane import argv as A  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import probe as P  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import write as W  # noqa: E402
from _timing import scaled  # noqa: E402

SESSION = "s-al19-made-up"


# -- W1: `mkdir -p` inside a walled write worktree (n75) -----------------------------------------

class MkdirWorktreeTest(al9a.WriteCase):
    """A relative `mkdir -p a/b/c` from inside the worktree, and an absolute one, under the real
    sandbox-exec; then the same with the worktree given through a path holding a symlink."""

    def mkdir_in(self, tree, write):
        run = self.sh("cd '%s' && /bin/mkdir -p a/b/c && /bin/mkdir -p '%s'"
                      % (tree, os.path.join(tree, "x", "y", "z")), write=write)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        real = os.path.realpath(tree)
        self.assertTrue(os.path.isdir(os.path.join(real, "a", "b", "c")))
        self.assertTrue(os.path.isdir(os.path.join(real, "x", "y", "z")))

    def test_mkdir_p_relative_and_absolute(self):
        self.mkdir_in(self.tree, [self.run_dir, self.tree])

    def linked_tree(self, top):
        """A worktree under `top`, a folder reached through a symlink: its unresolved path."""
        if not os.path.islink(top):
            self.skipTest("%s is no symlink here" % top)
        root = tempfile.mkdtemp(prefix="al19-", dir=top)
        self.addCleanup(shutil.rmtree, root, True)
        al9a.worktree(root)
        tree = os.path.join(root, "src", "tree")
        self.assertNotEqual(os.path.realpath(tree), tree)
        return tree

    def test_mkdir_p_through_tmp(self):
        self.need_wall()
        tree = self.linked_tree("/tmp")
        self.mkdir_in(tree, [self.run_dir, tree])

    def test_mkdir_p_through_var(self):
        self.need_wall()
        if not os.path.isdir("/var/tmp") or not os.access("/var/tmp", os.W_OK):
            self.skipTest("/var/tmp is not writable here")
        tree = self.linked_tree("/var/tmp") if os.path.islink("/var/tmp") else None
        if tree is None:
            if not os.path.islink("/var"):
                self.skipTest("/var is no symlink here")
            root = tempfile.mkdtemp(prefix="al19-", dir="/var/tmp")
            self.addCleanup(shutil.rmtree, root, True)
            al9a.worktree(root)
            tree = os.path.join(root, "src", "tree")
        self.assertNotEqual(os.path.realpath(tree), tree)
        self.mkdir_in(tree, [self.run_dir, tree])

    def test_a_linked_trees_parents_take_no_write(self):
        self.need_wall()
        tree = self.linked_tree("/tmp")
        outside = os.path.join(os.path.dirname(tree), "al19-out")
        run = self.sh("/bin/mkdir -p '%s'" % os.path.join(outside, "b"), write=[self.run_dir, tree])
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertFalse(os.path.lexists(outside))


# -- M1: the `mend` type ------------------------------------------------------------------------

def code_of(fn, *a, **k):
    try:
        fn(*a, **k)
    except (J.JobError, W.WriteError) as e:
        return e.code, e.fields
    return None


def job_obj(shards, **kw):
    return dict({"schema": J.SCHEMA, "id": "m1", "budget_usd": 5, "dirs": [], "shards": shards},
                **kw)


class MendTypeTest(unittest.TestCase):
    def test_the_row(self):
        t = T.TYPES["mend"]
        self.assertEqual((t.name, t.model, t.tools, t.schema, t.writes),
                         ("mend", T.SONNET, T.WRITE_TOOLS, None, True))
        self.assertEqual(T.SONNET, "claude-sonnet-5-5")
        self.assertEqual(FLOORS_AT_LOAD["mend"], 3.0)
        self.assertIn("mend", T.NO_FABLE)
        self.assertIn("explore", T.NO_FABLE)
        self.assertEqual(T.EFFORT["mend"], T.EFFORT["implement"])

    def test_its_role_is_its_own_entry_with_implements_text(self):
        self.assertIn("mend", T.ROLES)
        self.assertEqual(T.ROLES["mend"], T.ROLES["implement"])

    def test_the_job_rules_are_implements(self):
        self.assertTrue(J.writes("mend"))
        self.assertEqual(code_of(J.from_obj, job_obj([{"type": "mend", "prompt": "p",
                                                       "fable": True}], repo="/x")),
                         ("job.fable", {"type": "mend"}))
        self.assertEqual(code_of(J.from_obj, job_obj([{"type": "mend", "prompt": "p"}])),
                         ("job.shape", {"field": "repo", "why": "missing"}))
        self.assertEqual(code_of(J.from_obj, job_obj([{"type": "mend", "prompt": "p"},
                                                      {"type": "review", "prompt": "q"}], repo="/x")),
                         ("write.shape", {"shards": 2, "type": "review"}))   # al20 R2
        self.assertEqual(code_of(J.from_argv, ["--budget-usd", "1", "--profile", "mend", "p"]),
                         ("write.short", {"profile": "mend"}))
        j = J.from_obj(job_obj([{"type": "mend", "prompt": "p"}], repo="/x"))
        self.assertEqual((j.repo, j.from_branch), ("/x", "main"))

    def test_argv_is_implements_on_sonnet(self):
        def build(kind):
            s = pytypes.SimpleNamespace(label="l", type=kind, prompt="p")
            return A.build(s, claude="/x/claude", dirs=[], ceiling_usd=0.5, run_dir="/x/run")
        mend, impl = build("mend"), build("implement")
        self.assertEqual(mend[mend.index("--model") + 1], T.SONNET)
        strip = lambda a: [x for i, x in enumerate(a) if a[i - 1] != "--model" and x != "--model"]
        self.assertEqual(strip(mend), strip(impl))


class MendMessagesTest(unittest.TestCase):
    def test_job_type_and_fable(self):
        text = M.say("job.type", type="nosuch")
        for name in T.TYPES:
            self.assertIn(name, text)
        fable = M.say("job.fable", type="mend")
        self.assertIn("mend shard runs on Sonnet", fable)
        self.assertNotIn("quick reads", fable)

    def test_session_start_line(self):
        w = M.say("hook.write")
        self.assertIn("implement", w)
        self.assertIn("mend", w)

    def test_help(self):
        h = M.say("fanout.help")
        self.assertIn("mend on Sonnet", h)
        self.assertIn("mend $%d" % FLOORS_AT_LOAD["mend"], h)
        self.assertIn("fanout diff [ID] [--json]", h)


def writer_rec(kind, version="9.9.9"):
    t = T.TYPES[kind]
    return {"writer": {"version": version, "type": t.name, "tools": sorted(t.tools), "ok": True,
                       "format": "stream-json", "checks": [{"name": n, "ok": True} for n in P.WRITER_CHECKS]}}


class MendProbeTest(unittest.TestCase):
    def test_the_default_reads_either_writing_types_pass(self):
        for kind in ("implement", "mend"):
            with self.subTest(kind):
                self.assertIs(P.writer_verdict(writer_rec(kind), "9.9.9"), True)
                self.assertIs(CLI._writer_ok(dict(writer_rec(kind), cli_version="9.9.9")), True)

    def test_a_job_asks_for_its_own_type(self):
        self.assertIs(P.writer_verdict(writer_rec("mend"), "9.9.9", T.TYPES["mend"]), True)
        self.assertIsNone(P.writer_verdict(writer_rec("mend"), "9.9.9", T.TYPES["implement"]))
        self.assertIsNone(P.writer_verdict(writer_rec("implement"), "9.9.9", T.TYPES["mend"]))

    def test_a_read_types_name_is_no_writer(self):
        rec = writer_rec("mend")
        rec["writer"]["type"] = "explore"
        self.assertIsNone(P.writer_verdict(rec, "9.9.9"))


class MendJob(al9b.World):
    def job(self, id="w1", label="fix", repo=None, frm="main", shards=None, kind="mend"):
        return J.Job(id, 1.0, (), shards or (J.Shard(label, kind, "make it so"),), None, 4,
                     900, None, repo or self.repo, frm)


class MendCommitTest(MendJob):
    def test_the_lane_commits_a_mend_and_names_it(self):
        res = self.fan(self.job(), writes=lambda tree: al9b.put(os.path.join(tree, "new.txt")))
        self.assertEqual(res.write[0]["commit"], "ok", res.write[0])
        self.assertEqual(self.git("log", "-1", "--format=%B", "w1"),
                         "w1: fix\n\napi lane mend, run w1-01, state ok")

    def test_an_implement_commit_is_as_it_was(self):
        res = self.fan(self.job(kind="implement"),
                       writes=lambda tree: al9b.put(os.path.join(tree, "new.txt")))
        self.assertEqual(res.write[0]["commit"], "ok", res.write[0])
        self.assertEqual(self.git("log", "-1", "--format=%B", "w1"),
                         "w1: fix\n\napi lane implement, run w1-01, state ok")

    def test_an_unlisted_repo_is_refused(self):
        other = os.path.join(self.root, "other")
        os.makedirs(other)
        self.assertEqual(code_of(W.plan, self.job(repo=other), self.lane(), self.roots)[0],
                         "write.repo")
        self.assertEqual(code_of(W.plan, self.job(), self.lane(repos=()), self.roots)[0],
                         "write.off")


# -- D1: fanout diff ----------------------------------------------------------------------------

class DiffTest(MendJob):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SESSION})
        env.start()
        self.addCleanup(env.stop)

    def fan(self, job, **kw):
        """The job's folder made first, as the launcher makes it, so the lane keeps each
        worktree's identity there and `fanout diff` reads the worktree (review 7)."""
        RUNS.make(self.roots, job.id)
        return super().fan(job, **kw)

    def plant(self, fid, shards, session=SESSION):
        d = os.path.join(self.roots.state, "fanouts", fid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "start.json"), "w") as fh:
            json.dump({"schema": RUNS.START_SCHEMA, "id": fid, "pid": 999999, "session": session,
                       "pid_started": "t", "budget_usd": 3.0}, fh)
        with open(os.path.join(d, "fanout.json"), "w") as fh:
            json.dump({"schema": "agentik.fanout/1", "id": fid, "rc": 0, "session": session,
                       "spent_usd": 0.1, "budget_usd": 3.0, "shards": shards}, fh)

    def written(self, fid="w1"):
        def writes(tree):
            al9b.put(os.path.join(tree, "Makefile"), "all:\n\ttrue\n")
            al9b.put(os.path.join(tree, "scripts", "build.sh"), "#!/bin/sh\n")
            al9b.put(os.path.join(tree, "src", "a.txt"), "two\n")
        res = self.fan(self.job(id=fid), writes=writes)
        self.assertEqual(res.write[0]["commit"], "ok", res.write[0])
        self.plant(fid, [{"label": "fix", "type": "mend", "state": "ok", "write": res.write[0]}])
        return res.write[0]

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        rc = CLI.main(["fanout", "diff"] + list(argv), roots=self.roots, stdout=out, stderr=err)
        return rc, out.getvalue(), err.getvalue()

    def test_the_diff_the_flags_and_the_gate(self):
        w = self.written()
        rc, out, err = self.cli("w1")
        self.assertEqual(rc, 0, err)
        self.assertIn("w1 fix (mend): %s, branch w1" % w["worktree"], out)
        self.assertIn("Makefile", out)
        self.assertIn("3 files changed", out)
        self.assertIn("inspect_before_check: Makefile, scripts/build.sh\n", out)
        self.assertIn("gate: agentik session gate run %s --check\n" % w["worktree"], out)

    def test_json(self):
        w = self.written()
        rc, out, err = self.cli("w1", "--json")
        self.assertEqual(rc, 0, err)
        doc = json.loads(out)
        self.assertEqual((doc["ok"], doc["id"]), (True, "w1"))
        s = doc["shards"][0]
        self.assertEqual(s["files"], ["Makefile", "scripts/build.sh", "src/a.txt"])
        self.assertEqual(s["inspect_before_check"], ["Makefile", "scripts/build.sh"])
        self.assertEqual((s["base"], s["head"], s["type"]), (w["from_sha"], w["head"], "mend"))
        self.assertEqual(s["gate"], "agentik session gate run %s --check" % w["worktree"])

    def test_no_id_takes_this_sessions_newest_write_run(self):
        self.written()
        self.plant("r1", [{"label": "a", "type": "explore", "state": "ok"}])
        self.plant("o1", [{"label": "a", "type": "mend", "state": "ok",
                           "write": {"commit": "none", "worktree": "/nowhere"}}], session="s-other")
        rc, out, err = self.cli()
        self.assertEqual(rc, 0, err)
        self.assertTrue(out.startswith("w1 fix (mend)"), out)

    def test_a_commit_not_ok_exits_1_naming_it(self):
        for commit in ("none", "refused:gated"):
            with self.subTest(commit):
                self.plant("b1", [{"label": "fix", "type": "mend", "state": "ok",
                                   "write": {"commit": commit, "worktree": "/nowhere"}}])
                rc, out, err = self.cli("b1")
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn(commit, err)
                self.assertIn("fix", err)

    def test_a_read_run_and_no_run(self):
        self.plant("r1", [{"label": "a", "type": "explore", "state": "ok"}])
        rc, _out, err = self.cli("r1")
        self.assertEqual(rc, 2)
        self.assertIn("r1", err)
        rc, _out, err = self.cli("nosuch")
        self.assertEqual(rc, 2)
        os.environ["CLAUDE_CODE_SESSION_ID"] = "s-none-here"
        rc, _out, err = self.cli()
        self.assertEqual(rc, 2)
        self.assertNotIn("Traceback", err)

    def test_the_flag_rule(self):
        for path, flagged in (("Makefile", True), ("sub/Makefile", True), ("setup", True),
                              ("setup.py", True), ("scripts/x", True), ("a/hooks/h.sh", True),
                              (".claude/settings.json", True), (".github/workflows/c.yml", True),
                              ("src/a.txt", False), ("README.md", False), ("setups.txt", False),
                              ("scripts", False)):
            with self.subTest(path):
                self.assertIs(RUNS.inspect(path), flagged)


# -- S1 (n64): the detached start path; S2 (n117): a closed stderr -----------------------------

CHILD = r"""
import json, os, sys
path = sys.argv[1]
tmp = path + ".tmp"
with open(tmp, "w") as fh:
    json.dump({"pid": os.getpid(), "session": "s-made-up"}, fh)
os.rename(tmp, path)
sys.stdin.read()
"""


class DetachStartPathTest(unittest.TestCase):
    def test_start_window_includes_writing_to_the_child(self):
        from apilane import runs
        import threading

        with tempfile.TemporaryDirectory() as root:
            roots = pytypes.SimpleNamespace(home=root, config=os.path.join(root, "c.yaml"),
                                            state=os.path.join(root, "state"), store=None)
            job = J.from_obj(job_obj([{"type": "explore", "prompt": "p"}], id="d1"))
            read, write = os.pipe()
            kid = mock.Mock(pid=123, stdin=os.fdopen(write, "wb"))
            kid.poll.return_value = None
            # Release a blocked writer on the old code, so a failure is bounded.
            released = threading.Event()

            def release():
                released.set()
                os.close(read)

            timer = threading.Timer(3, release)
            timer.start()
            try:
                with mock.patch.object(CLI.subprocess, "Popen", return_value=kid), \
                        mock.patch.object(CLI, "job_obj", return_value={"data": "x" * (2 << 20)}), \
                        mock.patch.object(runs, "START_SEC", 0.2):
                    rc = CLI.detach_run(job, roots, io.StringIO(), lambda line: None, True,
                                        started=lambda pid: "start")
                self.assertEqual(rc, 124)
                self.assertFalse(released.is_set())
                self.assertTrue(kid.stdin.closed)
            finally:
                timer.cancel()
                timer.join()
                if not released.is_set():
                    os.close(read)
                if not kid.stdin.closed:
                    try:
                        kid.stdin.close()
                    except BrokenPipeError:
                        pass

    def test_stalled_reader_does_not_hold_startup_open(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        pipe = os.fdopen(write, "wb")
        with mock.patch.object(CLI.time, "monotonic", side_effect=[10, 11]):
            CLI._feed_job(pipe, b"x" * (2 << 20), 11)
        self.assertTrue(pipe.closed)
        self.assertEqual(os.read(read, 1), b"x")

    def test_short_job_writes_are_retried(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        send = os.write
        with mock.patch.object(os, "write", side_effect=lambda fd, data: send(fd, data[:2])):
            CLI._feed_job(os.fdopen(write, "wb"), b"abcdef", CLI.time.monotonic() + 5)
        self.assertEqual(os.read(read, 10), b"abcdef")
        self.assertEqual(os.read(read, 1), b"")

    def test_the_json_line_names_start_json(self):
        root = os.path.realpath(tempfile.mkdtemp(prefix="al19-det-"))
        self.addCleanup(shutil.rmtree, root, True)
        roots = pytypes.SimpleNamespace(home=root, config=os.path.join(root, "c.yaml"),
                                        state=os.path.join(root, "state"), store=None)
        job = J.from_obj(job_obj([{"type": "explore", "prompt": "p"}], id="d1"))
        start = os.path.join(root, "state", "fanouts", "d1", "start.json")
        out, err = io.StringIO(), io.StringIO()
        rc = CLI.detach_run(job, roots, out, lambda t: err.write(t + "\n"), True,
                            child=[sys.executable, "-I", "-c", CHILD, start])
        self.assertEqual(rc, 0, err.getvalue())
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["start_path"], start)
        self.assertTrue(os.path.isabs(doc["start_path"]))
        self.assertTrue(os.path.isfile(doc["start_path"]))


class ClosedStderrTest(U.Home):
    lane = U.ClosedPipe.lane

    def test_each_verb_keeps_its_code(self):
        self.env["CLAUDE_CODE_SESSION_ID"] = SESSION
        for argv in (["fanout", "status", "nosuch"], ["fanout", "wait"], ["fanout", "diff"],
                     ["api", "status"], ["fanout", "x.json"], ["bogus"]):
            with self.subTest(argv=argv):
                shut = subprocess.run(["/bin/sh", "-c", 'exec "$@" 2>&-', "sh"] + self.lane(*argv),
                                      stdout=subprocess.PIPE, env=self.env, cwd=self.home,
                                      text=True, timeout=scaled(60))
                open_ = subprocess.run(self.lane(*argv), capture_output=True, env=self.env,
                                       cwd=self.home, text=True, timeout=scaled(60))
                self.assertNotIn("Traceback", open_.stderr)
                self.assertEqual(open_.returncode, 2, open_.stderr[-300:])
                self.assertEqual(shut.returncode, 2)

    def test_err_drops_a_gone_stream(self):
        class Gone:
            def write(self, text):
                raise OSError(9, "Bad file descriptor")

            def flush(self):
                raise OSError(9, "Bad file descriptor")
        rc = CLI.main(["fanout", "status", "nosuch"], roots=pytypes.SimpleNamespace(
            home=self.home, config=os.path.join(self.home, "c"),
            state=os.path.join(self.home, "s"), store=None), stdout=io.StringIO(), stderr=Gone())
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
