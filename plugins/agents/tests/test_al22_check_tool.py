#!/usr/bin/python3
"""Packet al22-check-tool: a writing helper runs its job's check inside its turn through one
tool, `mcp__lane__check`, which the lane serves through `<run>/tool/` (rulings 2 to 8).

Run as `python3 tests/test_al22_check_tool.py [Class]`. No test starts the real claude: the
server is the lane's own body run by this interpreter's system twin, the CLI is the suite's
`fake-claude` against the probe's loopback stub, every repo a throwaway, every key made up and
the wall a list's copy. Stdlib, 3.9.
"""
import ast
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al21b_check_step as al21b  # noqa: E402  (its writers' world with a check)
import test_al9b_implement as al9b  # noqa: E402
from apilane import argv as A  # noqa: E402
from apilane import checktool as CT  # noqa: E402
from apilane import env as ENV  # noqa: E402
from apilane import probe as P  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import stubapi  # noqa: E402
from apilane import types as T  # noqa: E402

FAKE = os.path.join(HERE, "fake-claude")
PY = P.launch_python()
sh, ok_txt, put = al21b.sh, al21b.ok_txt, al21b.put
TOOLREC = {"ok": True, "restricted": None, "format": "stream-json",     # al24 R4
           "writer": {"checks": [{"name": "checktool", "ok": True, "detail": "made up"}],
                      "format": "stream-json"}}
NOTOOL = {"ok": True, "restricted": None, "format": "stream-json",
          "writer": {"checks": [{"name": "checktool", "ok": False, "detail": "made up"}],
                     "format": "stream-json"}}


def request(folder, n, commands="all", nonce="n0", name=None):
    body = {"n": n, "nonce": nonce}
    if commands != "all":
        body["commands"] = commands
    tmp = os.path.join(folder, ".req-%d" % n)
    with open(tmp, "w") as fh:
        json.dump(body, fh)
    os.rename(tmp, os.path.join(folder, name or "request-%d.json" % n))


def response(folder, n):
    try:
        with open(os.path.join(folder, "response-%d.json" % n)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


class Helper(object):
    """What a stand-in turn does with its `tick`, as the server and the clock would."""

    def __init__(self, k, run_dir):
        self.k, self.run_dir, self.tree = k, run_dir, k["write"]["worktree"]
        self.dir = os.path.join(run_dir, CT.FOLDER)
        self.spent, self.n = 0.0, 0

    def tick(self):
        got = self.k["tick"]()
        self.spent += got
        return got

    def ask(self, commands="all", wait=30.0, until=None):
        self.n += 1
        nonce = "nonce-%d" % self.n
        request(self.dir, self.n, commands, nonce)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            self.tick()
            got = response(self.dir, self.n)
            if got and got.get("nonce") == nonce:
                return got
            if until is not None and until():
                return None
            time.sleep(0.05)
        return None


class Tool(al21b.Checks):
    """al21b's world with the probe's record holding `checktool` true and a stand-in turn that
    plays the helper's calls through the lane's `tick`."""

    def tool(self, check, script, shards=1, rec=TOOLREC, state="ok", id="c1", **kw):
        self.kw, self.prompts, self.helpers = {}, {}, {}

        def run_shard(shard, **k):
            n, turn = k["number"], k.get("turn") or 1
            run = "%s-%02d" % (k["fanout"], n)
            self.kw[(n, turn)], self.prompts[(n, turn)] = k, shard.prompt
            run_dir = os.path.join(self.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            RUN.write_json(os.path.join(run_dir, "run.json"), {"id": run, "type": shard.type})
            h = self.helpers[(n, turn)] = Helper(k, run_dir)
            script(h, n, turn)
            return al9b.ShardResult(shard.label, shard.type, state, 0.01, False, None, None, "m")

        res = self.fan(self.cjob(check, shards=shards, id=id), run_shard=run_shard,
                       ensure_probe=lambda c: rec, **kw)
        return self.writes_of(res), res


# -- 1: the server ------------------------------------------------------------------------------
class ServerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="al22-server-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        conf = CT.config(python=PY, tool_dir=self.dir, shown=["make test"], cap_sec=5)
        s = conf["mcpServers"]["lane"]
        self.proc = subprocess.Popen([s["command"]] + s["args"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, env={})
        self.addCleanup(self.stop)
        self.timeout = s["timeout"]

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.proc.stdin.close()
        self.proc.stdout.close()

    def say(self, obj):
        self.proc.stdin.write((json.dumps(obj) + "\n").encode())
        self.proc.stdin.flush()

    def hear(self):
        return json.loads(self.proc.stdout.readline())

    def test_the_handshake_and_an_unknown_request_at_once(self):
        t0 = time.monotonic()
        self.say({"jsonrpc": "2.0", "id": "d1", "method": "server/discover", "params": {}})
        self.assertEqual(self.hear()["error"]["code"], -32601)
        self.assertLess(time.monotonic() - t0, scaled(2))
        self.say({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                  "params": {"protocolVersion": "2025-11-25"}})
        self.assertEqual(self.hear()["result"]["protocolVersion"], "2025-11-25")
        self.say({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.say({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = self.hear()["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["check"])
        self.assertIn("0 `make test`", tools[0]["description"])
        self.assertLessEqual(len(tools[0]["description"].encode()), CT.ABOUT)
        self.assertEqual(self.timeout, (CT.LIMIT_SEC + CT.MARGIN_SEC) * 1000)
        many = CT.config(python=PY, tool_dir=self.dir, shown=["c"] * 20, cap_sec=600)
        self.assertEqual(many["mcpServers"]["lane"]["timeout"], self.timeout)

    def test_a_line_that_is_no_object_is_answered_invalid_request(self):
        self.proc.stdin.write(b"[1, 2]\n")    # tw2 n181: valid JSON, no request
        self.proc.stdin.flush()
        got = self.hear()
        self.assertEqual((got["id"], got["error"]["code"]), (None, -32600))
        self.say({"jsonrpc": "2.0", "id": 3, "method": "ping"})
        self.assertEqual(self.hear()["id"], 3)

    def test_a_call_is_a_request_by_rename_and_a_forged_response_is_passed_over(self):
        self.say({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                  "params": {"name": "check", "arguments": {"commands": [0]}}})
        path = os.path.join(self.dir, "request-1.json")
        end = time.monotonic() + scaled(10)
        while not os.path.exists(path) and time.monotonic() < end:
            time.sleep(0.02)
        with open(path) as fh:
            req = json.load(fh)
        self.assertEqual((req["n"], req["commands"]), (1, [0]))
        forged = os.path.join(self.dir, "response-1.json")
        with open(forged, "w") as fh:
            json.dump({"n": 1, "nonce": "guess", "text": "forged", "error": False}, fh)
        time.sleep(0.3)
        fd = os.open(self.dir, os.O_RDONLY)
        try:
            CT.write_at(fd, "response-1.json", json.dumps(
                {"n": 1, "nonce": req["nonce"], "text": "the lane's", "error": True}).encode())
        finally:
            os.close(fd)
        got = self.hear()
        self.assertEqual((got["id"], got["result"]["content"][0]["text"], got["result"]["isError"]),
                         (7, "the lane's", True))


class EmbeddedPrograms(unittest.TestCase):
    def test_python_floor(self):
        from apilane import check
        for name, body in (("server", CT.SERVER), ("watcher", RUN.WATCHER), ("check", check.BODY),
                           ("launcher", P._LAUNCH), ("inside", P._CHECK_INSIDE)):
            with self.subTest(name=name):
                ast.parse(body, filename=name, feature_version=(3, 9))

    def test_direct_shell(self):
        subprocess.run(["/bin/sh", "-n"], input=P._DIRECT_SH, text=True, check=True)


# -- 2: the lane's side, alone --------------------------------------------------------------------
class ServeTest(unittest.TestCase):
    def setUp(self):
        self.run = tempfile.mkdtemp(prefix="al22-serve-")
        self.addCleanup(shutil.rmtree, self.run, True)
        self.ran = []
        self.serve = CT.Serve(run_dir=self.run, shown=["a", "b"], cap_sec=5, python=PY,
                              work=lambda idx, stop, n, *a: (self.ran.append(idx), ("ran", False))[1])
        self.k = self.serve.turn()
        self.addCleanup(self.serve.close)
        self.dir = os.path.join(self.run, "tool")

    def settle(self, n):
        for _ in range(100):
            self.serve.tick()
            got = response(self.dir, n)
            if got:
                return got
            time.sleep(0.02)
        return None

    def test_the_config_names_the_server_and_the_folder_is_cleared_each_turn(self):
        with open(self.k["mcp"]) as fh:
            conf = json.load(fh)
        self.assertEqual(conf["mcpServers"]["lane"]["args"][:2], ["-I", "-c"])
        put(self.dir, "request-9.json", "{}")
        self.serve.turn()
        self.assertEqual(os.listdir(self.dir), [])

    def test_each_refusal_is_answered_and_runs_nothing(self):
        request(self.dir, 1, [2])
        self.assertIn("refused: commands", self.settle(1)["text"])
        request(self.dir, 2, "zero")
        self.assertIn("refused: commands", self.settle(2)["text"])
        request(self.dir, 3, [True])
        self.assertIn("refused: commands", self.settle(3)["text"])
        request(self.dir, 9, [0])
        self.assertIn("refused: number: the lane expects request 4", self.settle(9)["text"])
        self.assertEqual(self.ran, [])
        self.assertEqual(self.serve.total, 3)

    def test_repeated_indexes_and_an_n_that_is_no_int_are_refused(self):
        request(self.dir, 1, [0] * 40)
        self.assertIn("refused: request: an index repeats", self.settle(1)["text"])
        put(self.dir, "request-2.json", json.dumps({"n": True, "nonce": "x"}))
        self.assertIn("refused: request", self.settle(2)["text"])
        put(self.dir, "request-3.json", json.dumps({"n": 3.0, "nonce": "x"}))
        self.assertIn("refused: request", self.settle(3)["text"])
        self.assertEqual(self.ran, [])

    def test_the_21st_call_reads_refused_bound(self):
        for n in range(1, CT.CALLS + 2):
            request(self.dir, n, [0])
            got = self.settle(n)
            self.serve.thread.join() if self.serve.thread else None
        self.assertEqual(got["text"], "refused: bound: %d calls a turn" % CT.CALLS)
        self.assertEqual(len(self.ran), CT.CALLS)
        self.assertEqual(self.serve.total, CT.CALLS + 1)

    def test_a_link_and_a_fifo_are_not_followed_and_do_not_hang(self):
        outside = os.path.join(self.run, "outside.json")
        put(self.run, "outside.json", json.dumps({"n": 1, "nonce": "x", "commands": [0]}))
        os.symlink(outside, os.path.join(self.dir, "request-1.json"))
        os.mkfifo(os.path.join(self.dir, "request-2.json"))
        t0 = time.monotonic()
        self.assertIn("refused: request", self.settle(1)["text"])
        self.assertIn("refused: request", self.settle(2)["text"])
        self.assertLess(time.monotonic() - t0, scaled(5))
        self.assertEqual(self.ran, [])

    def test_a_forged_response_is_replaced_by_the_lanes(self):
        put(self.dir, "response-1.json", json.dumps({"n": 1, "nonce": "n0", "text": "forged"}))
        request(self.dir, 1, [1])
        self.serve.tick()
        self.serve.thread.join()
        got = response(self.dir, 1)
        self.assertEqual((got["text"], got["nonce"], self.ran), ("ran", "n0", [[1]]))

    def test_a_call_running_when_the_turn_ends_is_ended_and_never_answered(self):
        go = threading.Event()

        def work(idx, stop, n, *a):
            go.set()
            while not stop.is_set():
                time.sleep(0.02)
            return None
        self.serve.work = work
        request(self.dir, 1)
        self.serve.tick()
        self.assertTrue(go.wait(scaled(5)))
        request(self.dir, 2)        # B3: a request while a check runs reads busy at once
        self.serve.tick()
        self.assertTrue(response(self.dir, 2)["text"].startswith("refused: busy"))
        self.assertEqual((self.serve.expected, self.serve.calls), (3, 1))
        self.serve.close()
        self.assertIsNone(response(self.dir, 1))

    def test_the_clock_stops_while_a_call_runs(self):
        now, go = [self.serve.last], threading.Event()     # the lane's clock, moved by hand
        self.serve.clock = lambda: now[0]
        self.serve.work = lambda idx, stop, n, *a: (go.wait(scaled(10)), ("ran", False))[1]
        self.addCleanup(go.set)
        request(self.dir, 1)
        self.assertEqual(self.serve.tick(), 0.0)    # picked up at once: nothing waited
        for _ in range(3):      # the call runs: each tick returns the seconds since the last
            now[0] += 0.2
            self.assertAlmostEqual(self.serve.tick(), 0.2)
        now[0] += 0.1
        go.set()
        self.serve.thread.join()
        self.assertEqual(response(self.dir, 1)["text"], "ran")
        now[0] += 5             # it has ended: its last 0.1 s, and none of these 5
        self.assertAlmostEqual(self.serve.tick(), 0.1)
        now[0] += 5
        self.assertEqual(self.serve.tick(), 0.0)


# -- 3: the turn: the seam, the lane's steps, the fake CLI ---------------------------------------
def read_turn(args, data, timeout_sec, tick=None, ready=None, **popen):
    """(stdout, stderr, cut) of a turn read by the lane's one loop, `run._read_turn` (al24): its
    stdout read back whole from the events file the loop writes, its stderr from the file the
    lane gives the process, as `run_shard` does. The turn's clock starts once the process has made
    the file `ready`, where one is named."""
    folder = tempfile.mkdtemp(prefix="al22-turn-")
    try:
        events = os.path.join(folder, "events.jsonl")
        with open(os.path.join(folder, "stderr"), "w+b") as err:
            child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=err, start_new_session=True, **popen)
            end = time.monotonic() + scaled(10)
            while ready and not os.path.exists(ready) and time.monotonic() < end:
                time.sleep(0.01)
            fd = os.open(events, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            got = RUN._read_turn(child, data, None, timeout_sec, fd, tick=tick)
            err.seek(0)
            text = err.read()
        with open(events, "rb") as f:
            return f.read(), text, got["timed_out"]
    finally:
        shutil.rmtree(folder, True)


class WaitTest(unittest.TestCase):
    def child(self, text):
        return ["/bin/sh", "-c", text]

    def test_the_ticks_seconds_move_the_deadline(self):
        got = []

        def tick():
            got.append(1)
            return 0.3 if len(got) < 8 else 0.0
        out, err, cut = read_turn(self.child("cat >/dev/null; sleep 1.2; echo done"),
                                   b"x" * 200000, 1, tick)
        self.assertEqual((out, cut), (b"done\n", False))

    def test_with_no_tick_a_turn_ends_at_its_timeout_as_before(self):
        folder = tempfile.mkdtemp(prefix="al22-ready-")
        self.addCleanup(shutil.rmtree, folder, True)
        ready = os.path.join(folder, "ready")
        t0 = time.monotonic()
        out, err, cut = read_turn(self.child("echo a; echo b >&2; : > '%s'; sleep 120" % ready),
                                  b"", scaled(0.5), ready=ready)
        self.assertEqual((out, err, cut), (b"a\n", b"b\n", True))
        self.assertLess(time.monotonic() - t0, scaled(8))
        out, err, cut = read_turn(self.child("cat; echo e >&2"), b"in", scaled(5))
        self.assertEqual((out, err, cut), (b"in", b"e\n", False))


class LaneTest(Tool):
    def test_a_call_runs_the_named_commands_and_answers_exit_and_tail(self):
        cmds = [sh("echo out-zero"), sh("echo out-one; exit 3")]
        answers = []

        def script(h, n, turn):
            put(h.tree, "ok.txt")
            answers.append(h.ask([1]))
        ws, res = self.tool({"commands": cmds, "rounds": 1}, script)
        a = answers[0]
        self.assertTrue(a["error"])
        self.assertIn("command 1 `/bin/sh -c 'echo out-one; exit 3'`: exit 3", a["text"])
        self.assertIn("out-one", a["text"])
        self.assertNotIn("out-zero", a["text"])
        v = ws[0]["verify"]
        self.assertEqual((v["tool_calls"], v["rounds"], v["why"]), (1, 1, "failed"), v)
        self.assertIn(CT.TOOL_NAME, self.prompts[(1, 1)])
        self.assertEqual(self.log(), ["c1: s1, round 1"])   # B2; al25 R2

    def test_a_call_then_an_ok_turn_one_commit_after_the_turn_and_verified(self):
        heads = []

        def script(h, n, turn):
            put(h.tree, "a.txt")
            h.ask()
            heads.append(self.git("rev-parse", "c1").strip())
            put(h.tree, "b.txt")
        ws, res = self.tool({"commands": [sh("test -f a.txt")], "rounds": 1}, script)
        self.assertEqual(heads, [self.git("rev-parse", "main").strip()])
        self.assertEqual((self.log(), ws[0]["paths"], ws[0]["verify"]["proof"]),
                         (["c1: s1, round 1"], ["a.txt", "b.txt"], "verified"), ws[0])

    def test_a_leak_or_wall_end_leaves_the_branch_as_with_no_tool(self):
        def script(h, n, turn):
            put(h.tree, "k.txt", al9b.KEY + "\n")
            if "tick" in h.k:
                self.assertIn("refused: leak", h.ask()["text"])
        for st, a, b in (("ok", "c1", "c2"), ("wall", "c3", "c4")):
            got = []
            for rec, job in ((TOOLREC, a), (NOTOOL, b)):
                ws, res = self.tool({"commands": [["true"]], "rounds": 1}, script, rec=rec,
                                    state=st, id=job)
                got.append((ws[0]["commit"], ws[0]["paths"], ws[0]["state"], self.log(job)))
            self.assertEqual(got[0], got[1], st)
            self.assertEqual(got[0][0], "none", got)

    def test_a_call_past_its_time_answers_the_last_command_not_run(self):
        # review 2 B1: `sleep 5` is longer than the whole patched call, so its cut is the call's
        # time whatever the scheduling; it never reads the wall-clock cap
        from apilane import run as R
        answers = []

        def script(h, n, turn):
            put(h.tree, "ok.txt")
            answers.append(h.ask())
        with mock.patch.object(CT, "LIMIT_SEC", 5), mock.patch.object(R, "GRACE_SEC", 0.5):
            self.tool({"commands": [sh("sleep 0.2"), sh("sleep 5"), ["true"]], "rounds": 1},
                      script)
        text = answers[0]["text"]
        self.assertIn("command 0 `/bin/sh -c 'sleep 0.2'`: exit 0", text)
        self.assertRegex(text, r"command 1 `/bin/sh -c 'sleep 5'`: (cut because the call's time "
                               r"ran out after|not run: the call's time ran out)")
        self.assertIn("command 2 `true`: not run: the call's time ran out", text)
        self.assertNotIn("wall-clock", text)

    def timed(self, cmds):
        """(seconds from the request to the answer, the answer's text, the server's own wait in
        s), under LIMIT_SEC 6, the runner's grace 1 s and no margin, so the own wait is 6 s."""
        from apilane import run as R
        got = {}

        def script(h, n, turn):
            if turn > 1:
                return
            put(h.tree, "ok.txt")
            t0 = time.monotonic()
            a = h.ask(wait=40)
            got["sec"], got["text"] = time.monotonic() - t0, (a or {}).get("text", "no answer")
        with mock.patch.object(CT, "LIMIT_SEC", 6), mock.patch.object(CT, "MARGIN_SEC", 0), \
                mock.patch.object(R, "GRACE_SEC", 1):
            own = CT.config(python="p", tool_dir="d", shown=["a"], cap_sec=1)[
                "mcpServers"]["lane"]["args"][4]
            self.tool({"commands": cmds, "rounds": 1, "wall_sec": 8}, script)
        return got["sec"], got["text"], int(own) / 1000.0

    def test_a_command_that_ignores_term_is_answered_inside_the_servers_wait(self):
        # review 2 B2: the call's deadline keeps back the runner's two graces and the write
        tag = "al22b2t%d" % os.getpid()
        sec, text, own = self.timed([sh("trap '' TERM; exec /bin/sh -c \"trap '' TERM; "
                                        "sleep 30 # %s\"" % tag)])
        self.assertLess(sec, own, text)
        self.assertIn("the call's time ran out", text)

    def test_a_grandchild_holding_stdout_is_answered_inside_the_servers_wait(self):
        tag = "al22b2g%d" % os.getpid()
        pidf = os.path.join(self.root, "gc-pid-%d" % os.getpid())
        prog = ("import os,time; os.setsid(); open(%r,'a').write('%%d ' %% os.getpid()); "
                "time.sleep(25) # %s" % (pidf, tag))
        try:
            sec, text, own = self.timed([sh("trap '' TERM; /usr/bin/python3 -c \"%s\" & "
                                            "sleep 30" % prog)])
        finally:
            try:
                with open(pidf) as fh:      # the call's grandchild and the after-turn run's
                    pids = [int(p) for p in fh.read().split()]
            except (OSError, ValueError):
                pids = []
            for p in pids:
                try:
                    os.kill(p, signal.SIGKILL)
                except OSError:
                    pass
        self.assertLess(sec, own, text)

    def made_by_check(self, calls):
        """The records with the tool and with none of a turn that writes `ok.txt` and calls the
        tool `calls` times, the check making a link (review 2 B3); and the calls' answers."""
        answers = []

        def script(h, n, turn):
            if turn > 1:
                return
            put(h.tree, "ok.txt")
            if "tick" in h.k:
                for _ in range(calls):
                    answers.append(h.ask([0])["text"])
        out = []
        for rec, job in ((TOOLREC, "c1"), (NOTOOL, "c2")):
            ws, res = self.tool({"commands": [sh("ln -sf /etc/hosts made-link")], "rounds": 1},
                                script, rec=rec, id=job)
            v = dict(ws[0]["verify"])
            v.pop("tool_calls", None)
            out.append((ws[0]["commit"], ws[0]["paths"], v["rounds"], v.get("why"),
                        [c.get("exit") for c in v["commands"]],
                        [l.split(": ", 1)[1] for l in self.log(job)]))
        return out, answers

    def test_a_path_a_call_made_is_the_checks_and_the_record_is_as_with_no_tool(self):
        (tool, none), answers = self.made_by_check(1)
        self.assertEqual(tool, none)
        self.assertEqual(tool[:4], ("refused:kind", ["ok.txt"], 1, "check-wrote:kind"), tool)
        self.assertIn("Every command passed", answers[0])

    def test_a_later_call_that_meets_the_checks_path_says_the_check_made_it(self):
        (tool, none), answers = self.made_by_check(3)
        self.assertEqual(tool, none)
        for a in answers[1:]:
            self.assertIn("made-link", a)
            self.assertIn("the check's own commands made", a)

    def test_a_tool_that_cannot_be_set_up_gives_the_prompt_with_no_tool(self):
        from apilane import verify as V
        with mock.patch.object(V, "tool_turn", lambda serve: {}):
            self.tool({"commands": [["true"]], "rounds": 1}, lambda h, n, t: put(h.tree, "ok.txt"))
        self.assertIn("You have no tool to run them inside your turn", self.prompts[(1, 1)])
        self.assertNotIn(CT.TOOL_NAME, self.prompts[(1, 1)])

    def test_a_screen_refusal_is_answered_and_runs_nothing(self):
        mark = os.path.join(self.root, "ran-mark")
        answers = []

        def script(h, n, turn):
            put(h.tree, al21b.GATED)
            answers.append(h.ask())
        self.tool({"commands": [sh("touch '%s'" % mark)], "rounds": 1}, script)
        self.assertTrue(answers[0]["text"].startswith("refused: screen:"), answers)
        self.assertIn(al21b.GATED, answers[0]["text"])
        self.assertFalse(os.path.exists(mark))

    def test_a_second_helpers_call_past_the_wait_reads_busy(self):
        held = os.path.join(self.root, "held")
        answers = {}

        def script(h, n, turn):
            put(h.tree, "ok.txt")
            if n == 1:
                answers[1] = h.ask(commands=[0])
            else:
                end = time.monotonic() + scaled(20)
                while not os.path.exists(held) and time.monotonic() < end:
                    time.sleep(0.02)
                answers[2] = h.ask(commands=[0])
        check = sh("test -f '%s' && exit 0; touch '%s'; sleep 2.5" % (held, held))
        with mock.patch.object(CT, "BUSY_SEC", 0.5):
            self.tool({"commands": [check], "jobs": 1, "rounds": 1}, script, shards=2)
        self.assertTrue(answers[2]["text"].startswith("refused: busy"), answers)
        self.assertRegex(answers[2]["text"], r"every place for 0\.[5-9] s")    # review 1 N13
        self.assertIn("exit 0", answers[1]["text"])

    def test_a_turn_that_ends_during_a_check_ends_it_and_leaves_no_process(self):
        tag = "sleep 33.%d" % os.getpid()     # B4: this process's own sleeper
        pidf = os.path.join(self.root, "pid")

        def script(h, n, turn):
            if turn > 1:
                return
            put(h.tree, "ok.txt")
            h.ask(wait=20, until=lambda: os.path.exists(pidf))
        # the lane's run after the turn finds the file and ends at once
        self.tool({"commands": [sh("test -f '%s' && exit 0; echo $$ > '%s'; %s" % (
            pidf, pidf, tag))], "rounds": 1}, script)
        self.assertEqual(al21b._sleepers(tag), [])
        self.assertIsNone(response(os.path.join(self.roots.state, "runs", "c1-01", "tool"), 1))

    def test_the_turns_clock_does_not_count_a_checks_seconds(self):
        def script(h, n, turn):
            put(h.tree, "ok.txt")
            h.ask()
        self.tool({"commands": [sh("sleep 1")], "rounds": 1}, script)
        self.assertGreater(self.helpers[(1, 1)].spent, 0.9)

    def test_the_bound_ends_a_check_a_call_started(self):
        tag = "sleep 134.%d" % os.getpid()
        pidf = os.path.join(self.root, "pid")

        def ended():
            try:
                with open(pidf) as fh:
                    os.kill(int(fh.read()), 0)
            except (OSError, ValueError):
                return os.path.exists(pidf)
            return False

        def script(h, n, turn):
            put(h.tree, "ok.txt")
            h.ask(wait=scaled(15), until=ended)
        t0 = time.monotonic()
        ws, res = self.tool({"commands": [sh("echo $$ > '%s'; exec %s" % (pidf, tag))],
                             "rounds": 1}, script, bound_sec=1)
        self.assertLess(time.monotonic() - t0, scaled(12))
        self.assertEqual(al21b._sleepers(tag), [])
        self.assertEqual(ws[0]["verify"]["why"], "bound", ws)

    def test_a_branch_deleted_during_a_check_that_changes_nothing_is_failed(self):
        res = self.fan(self.cjob({"commands": [sh("git update-ref -d refs/heads/c1")],
                                  "rounds": 1}), writes=ok_txt)
        w = self.writes_of(res)[0]
        self.assertEqual((w["state"], w["commit"], w["verify"]["proof"]),
                         ("failed", "refused:git", "unverified"), w)


class NoToolTest(Tool):
    def test_checktool_false_gives_no_server_and_a_prompt_that_says_so(self):
        self.tool({"commands": [["true"]], "rounds": 1}, lambda h, n, t: put(h.tree, "ok.txt"),
                  rec=NOTOOL)
        self.assertNotIn("tick", self.kw[(1, 1)])
        self.assertNotIn("mcp", self.kw[(1, 1)])
        self.assertIn("You have no tool to run them inside your turn", self.prompts[(1, 1)])

    def test_a_job_with_no_check_starts_no_server(self):
        seen = []

        def run_shard(shard, **k):
            seen.append(sorted(k))
            return al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None, "m")
        self.fan(self.job(), run_shard=run_shard, ensure_probe=lambda c: TOOLREC)
        self.assertFalse({"tick", "mcp"} & set(seen[0]))


# -- 4: the argv, the probe, the fake CLI against the stub ----------------------------------------
class ArgvTest(unittest.TestCase):
    def build(self):
        shard = T.TYPES["implement"]
        s = type("S", (), {"type": "implement", "fable": False, "label": "x", "prompt": "p"})()
        return A.build(s, claude="/bin/claude", dirs=["/tmp/x"], ceiling_usd=1.0,
                       run_dir="/tmp/run"), shard

    def test_the_tool_joins_allowed_tools_alone_and_no_path_rule(self):
        base, t = self.build()
        got = A.with_tool(base, "/tmp/run/mcp.json")
        self.assertEqual(got[:5], ["/bin/claude", "--bare", "--mcp-config", "/tmp/run/mcp.json",
                                   "--strict-mcp-config"])
        allowed = got[got.index("--allowedTools") + 1:got.index("--disallowedTools")]
        self.assertEqual(allowed, list(t.tools) + [CT.TOOL_NAME])
        self.assertEqual(got[got.index("--tools") + 1], ",".join(t.tools))
        self.assertEqual([a for a in got if CT.TOOL_NAME in a], [CT.TOOL_NAME])
        self.assertEqual([a for a in got if a not in ("--mcp-config", "/tmp/run/mcp.json",
                                                      "--strict-mcp-config", CT.TOOL_NAME)], base)


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="al22-e2e-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "bin"))
        self.claude = os.path.join(self.root, "bin", "claude")
        os.symlink(FAKE, self.claude)

    def test_a_scripted_call_reaches_the_lane_and_its_answer_the_stubs_next_request(self):
        run_dir = os.path.join(self.root, "run")
        os.makedirs(run_dir)
        asked = []
        serve = CT.Serve(run_dir=run_dir, shown=["check zero"], cap_sec=5, python=PY,
                         work=lambda idx, stop, n, *a: (asked.append(idx), ("answer-7f3a", False))[1])
        k = serve.turn()
        stub = stubapi.Stub(reads=[], calls=[{"tool": CT.TOOL_NAME, "input": {"commands": [0]}}])
        url = stub.start()
        try:
            argv = A.with_tool(A.build(
                type("S", (), {"type": "implement", "fable": False})(), claude=self.claude,
                dirs=[self.root], ceiling_usd=1.0, run_dir=run_dir), k["mcp"])
            env = ENV.build(key=al9b.KEY, run_dir=run_dir, home=self.root,
                            path="/usr/bin:/bin", base_url=url)
            out, err, cut = read_turn(argv, b"go", 60, serve.tick, env=env, cwd=self.root)
        finally:
            stub.stop()
            serve.close()
        self.assertFalse(cut, err)
        self.assertEqual(asked, [[0]])
        self.assertIn(CT.TOOL_NAME, stub.requests[0]["tools"])
        self.assertEqual(stub.requests[1]["tool_results"][0]["text"], "answer-7f3a")


class ProbeTest(unittest.TestCase):
    def test_the_writers_verdict_does_not_read_checktool(self):
        t = T.TYPES["implement"]
        checks = [{"name": n, "ok": True} for n in P.WRITER_CHECKS]
        w = {"version": "9", "ok": True, "type": t.name, "tools": sorted(t.tools), "checks": checks,
             "format": "stream-json"}     # al24 R4: a pass made in the format the lane reads
        self.assertIs(P.writer_verdict({"writer": w}, "9", t), True)
        self.assertFalse(P.checktool_verdict({"writer": w}))
        w["checks"] = checks + [{"name": "checktool", "ok": False}]
        self.assertIs(P.writer_verdict({"writer": w}, "9", t), True)
        self.assertFalse(P.checktool_verdict({"writer": w}))
        w["checks"] = checks + [{"name": "checktool", "ok": True}]
        self.assertTrue(P.checktool_verdict({"writer": w}))

    def test_the_probes_checktool_check_under_the_stub(self):
        root = os.path.realpath(tempfile.mkdtemp(prefix="al22-probe-"))
        self.addCleanup(shutil.rmtree, root, True)
        for d in ("bin", "job", "base", "tree", "home"):
            os.makedirs(os.path.join(root, d))
        claude = os.path.join(root, "bin", "claude")
        os.symlink(FAKE, claude)
        roots = type("R", (), {"home": os.path.join(root, "home"),
                               "state": os.path.join(root, "base")})()
        step = dict(claude=claude, roots=roots, build_argv=A.build, build_env=ENV.build,
                    wrap=lambda a, **k: list(a), job=os.path.join(root, "job"),
                    run_dir=os.path.join(root, "base"), stub_dir=None, reads=[])
        ok, detail = P._checktool(step, T.TYPES["implement"], os.path.join(root, "tree"),
                                  os.path.join(root, "base"))
        self.assertTrue(ok, detail)
        self.assertIn("cut at %d ms" % P.TOOL_WAIT_MS, detail)
        # review 1 N6: the CLI's words alone prove no cut; the attempt's seconds must fit too
        with mock.patch.object(P, "TOOL_CUT_BOUND_SEC", -P.TOOL_WAIT_MS / 1000.0):
            ok, detail = P._checktool(step, T.TYPES["implement"], os.path.join(root, "tree"),
                                      os.path.join(root, "base"))
        self.assertFalse(ok, detail)
        self.assertIn("not cut between", detail)


if __name__ == "__main__":
    unittest.main()
