#!/usr/bin/python3
"""Packet al24-progress-events: the turn read as a stream (rulings 2, 3), the probe in that format
(4), each helper's phase (5), the job's events (6), `fanout watch` (7), the result a harness reads
(8), one object an answer (9), and the CLI's own traffic switched off (carried).

Run as `python3 tests/test_al24_progress_events.py [Class]`. No test starts the real claude: each
turn is the suite's fake CLI or a stand-in, each key made up, each home a temp folder. Stdlib, 3.9.
"""
import io
import json
import os
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al1_run as al1  # noqa: E402  (its temp home, the fake CLI on a bare PATH)
from apilane import env as ENV  # noqa: E402
from apilane import run as RUN  # noqa: E402

KEY = al1.KEY
AGE = al1.AGE
ANSWER = "The answer is in a.py at line 1, where the reader opens it."


def tool(name, path, mid):
    return json.dumps({"type": "assistant", "message": {"id": mid, "content": [
        {"type": "tool_use", "id": "t-" + mid, "name": name, "input": {"file_path": path}}]}})


def user(text):
    return json.dumps({"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t", "content": text}]}})


def result(**kw):
    obj = {"type": "result", "subtype": "success", "is_error": False,
           "terminal_reason": "completed", "result": ANSWER, "total_cost_usd": 0.0421,
           "num_turns": 2, "written_at": "2026-12-08T00:00:00Z",
           "model_usage_since_last_result": {}}
    obj.update(kw)
    return json.dumps(obj)


class Stream(al1.World):
    """al1's world; a turn whose stdout is a scripted stream."""

    def turn(self, lines, *, tick=None, note=None, timeout=30, stop=None):
        script = os.path.join(self.root, "stream.txt")
        with open(script, "w") as fh:
            fh.write("\n".join(lines) + "\n")
        shard = al1.pytypes.SimpleNamespace(
            label="s", type="explore",
            prompt="fake-mode: stream\nfake-stream: %s\nfake-record: %s\n" % (script, self.rec))
        t0 = time.monotonic()
        r = RUN.run_shard(shard, grant_usd=0.5, fanout="f1", number=1, session="sess-1",
                          roots=self.roots, lane=self.lane,
                          claude=al1.mod("argv").find_claude(self.bin), dirs=[self.work],
                          timeout_sec=timeout, wrap=self.stand_in, key=self.key, tick=tick,
                          note=note, stop=stop)
        self.took = time.monotonic() - t0
        return r

    @property
    def run_dir(self):
        return os.path.join(self.roots.state, "runs", "f1-01")

    def job_events(self):     # the turn's events file, as lines
        with open(os.path.join(self.run_dir, "events-1.jsonl"), "rb") as fh:
            return fh.read().splitlines()

    def run_rec(self):
        with open(os.path.join(self.run_dir, "run.json")) as fh:
            return json.load(fh)


# -- rulings 2 and 3: the turn read as it runs -----------------------------------------------
class StreamTest(Stream):
    def test_last_and_turns_move_as_the_stream_runs(self):
        a, b = os.path.join(self.work, "a.py"), os.path.join(self.work, "b.py")
        seen = []
        r = self.turn([tool("Read", a, "m1"), "sleep 0.6", tool("Grep", b, "m2"), "sleep 0.6",
                       result()], note=lambda **f: seen.append((time.monotonic(), f)))
        self.assertEqual(r.state, "ok")
        # tw4 n233: the result line read before any end is told as the turn's billed figure
        self.assertEqual([f for _t, f in seen], [{"turns": 1, "last": "Read " + a},
                                                 {"turns": 2, "last": "Grep " + b},
                                                 {"billed": 0.0421}])
        self.assertLess(seen[0][0], seen[1][0] - 0.4, "the first note came as its line came")
        self.assertEqual(self.run_rec()["stream"], {"lines": 4, "bad": 0, "dropped": 0,
                                                    "turns": 2})
        self.assertEqual(os.stat(os.path.join(self.run_dir, "events-1.jsonl")).st_mode & 0o777,
                         0o600)

    def test_a_stream_with_no_result_line_is_a_missing_envelope(self):
        r = self.turn([tool("Read", "a.py", "m1")])
        self.assertEqual((r.state, r.reason, r.result_path), ("failed", "invalid:envelope", None))
        self.assertEqual(len(self.job_events()), 2)

    def test_a_line_that_is_no_json_is_kept_and_counted(self):
        r = self.turn(["not json {", "[1, 2]", result()])
        self.assertEqual(r.state, "ok")
        self.assertEqual(self.run_rec()["stream"]["bad"], 2)
        self.assertIn(b"not json {", self.job_events())

    def test_last_shows_control_characters_and_is_cut_to_120_bytes(self):
        self.assertEqual(RUN.last_of({"name": "Read", "input": {"file_path": "a\x1bb\nc\x7f"}}),
                         "Read a\\x1bb\\x0ac\\x7f")
        long = RUN.last_of({"name": "Read", "input": {"file_path": "é" * 300}})
        self.assertLessEqual(len(long.encode()), 120)
        self.assertEqual(long, ("Read " + "é" * 300).encode()[:120].decode("utf-8", "ignore"))
        tree = os.path.join(self.root, "wt")
        self.assertEqual(RUN.last_of({"name": "Edit", "input": {"file_path": tree + "/x/y.py"}},
                                     tree), "Edit x/y.py")
        self.assertEqual(RUN.last_of({"name": "Glob", "input": {}}), "Glob")

    def test_result_json_is_the_json_formats_envelope(self):
        r = self.run_mode("cost")
        with open(r.result_path) as fh:
            streamed = json.load(fh)
        import subprocess
        out = subprocess.run([al1.FAKE, "--output-format", "json", "--print"],
                             input=b"fake-mode: cost\n", capture_output=True).stdout
        self.assertEqual(streamed, json.loads(out))
        self.assertEqual(RUN._envelope(out.decode()), streamed)

    def test_result_json_keeps_the_streams_two_added_keys(self):
        r = self.turn([result()])
        with open(r.result_path) as fh:
            got = json.load(fh)
        self.assertEqual(got, json.loads(result()))
        self.assertIn("written_at", got)     # the packet's choice: the line as the CLI wrote it


class LeakTest(Stream):
    def test_the_key_in_a_stream_line_ends_the_turn_leak_and_leaves_no_events_file(self):
        r = self.turn([tool("Read", "a.py", "m1"), user("the key: " + KEY), "sleep 120",
                       result()])
        self.assertEqual(r.state, "leak")
        self.assertLess(self.took, scaled(15))
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "events-1.jsonl")))
        self.assertEqual(self.run_rec()["state"], "leak")
        for name in os.listdir(self.run_dir):
            if os.path.isfile(os.path.join(self.run_dir, name)):
                with open(os.path.join(self.run_dir, name), "rb") as fh:
                    self.assertNotIn(KEY.encode(), fh.read(), name)

    def test_the_age_prefix_in_a_tool_result_is_no_leak(self):
        r = self.turn([tool("Read", "write.py", "m1"), user("AGE = %r" % AGE), result()])
        self.assertEqual(r.state, "ok")
        self.assertIn(AGE.encode(), b"\n".join(self.job_events()))

    def test_the_age_prefix_in_the_result_line_is_a_leak(self):
        r = self.turn([result(result="found " + AGE)])
        self.assertEqual(r.state, "leak")
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "events-1.jsonl")))

    def test_past_the_bound_lines_are_counted_and_dropped(self):
        with mock.patch.object(RUN, "STREAM_CAP", 2000):
            r = self.turn(["repeat 40 " + user("x" * 60), result()])
        self.assertEqual(r.state, "ok")
        rec = self.run_rec()["stream"]
        self.assertLessEqual(sum(len(l) + 1 for l in self.job_events()), 2000)
        self.assertGreater(rec["dropped"], 0)
        self.assertEqual(rec["lines"], 42)

    def test_a_dropped_line_is_scanned_first(self):
        with mock.patch.object(RUN, "STREAM_CAP", 2000):
            r = self.turn(["repeat 40 " + user("x" * 60), user(KEY), result()])
        self.assertEqual(r.state, "leak")
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "events-1.jsonl")))


class PipeTest(Stream):
    def test_a_full_stderr_pipe_does_not_stall_the_turn(self):
        r = self.turn(["stderr 5000000", tool("Read", "a.py", "m1"), result()], timeout=20)
        self.assertEqual(r.state, "ok")     # n195: 5 MB, as N16 names
        self.assertEqual(os.path.getsize(os.path.join(self.run_dir, "stderr.txt")), 5000000)
        self.assertFalse([n for n in os.listdir(self.run_dir) if n.endswith(".part")])

    def test_a_slow_tick_loses_no_line_and_fills_no_pipe(self):
        calls = []

        def tick():
            calls.append(time.monotonic())
            if len(calls) == 1:
                time.sleep(1.5)     # a check's wall, while the CLI writes past a pipe's size
            return 0.0
        r = self.turn(["repeat 3000 " + user("y" * 200), result()], tick=tick)
        self.assertEqual(r.state, "ok")
        self.assertEqual(self.run_rec()["stream"]["lines"], 3002)
        self.assertEqual(len(self.job_events()), 3002)

    def test_the_tick_is_called_and_moves_the_deadline(self):
        calls = []

        def tick():
            calls.append(time.monotonic())
            return 0.5
        r = self.turn(["sleep 2.5", result()], tick=tick, timeout=1)
        self.assertEqual(r.state, "ok")
        gaps = [b - a for a, b in zip(calls, calls[1:])]
        self.assertTrue(gaps and max(gaps) < scaled(0.3), gaps)     # review 1 B2

    def test_no_tick_the_deadline_holds(self):
        r = self.turn(["sleep 120", result()], timeout=1)
        self.assertEqual(r.state, "timeout")
        self.assertLess(self.took, scaled(12))

    def test_a_stop_set_while_the_turn_runs_ends_its_group(self):
        stop = threading.Event()
        set_at = []
        threading.Timer(0.5, lambda: (set_at.append(time.monotonic()), stop.set())).start()
        r = self.turn(["sleep 20", result()], stop=stop)
        ended = time.monotonic()
        self.assertNotEqual(r.state, "ok")
        self.assertLess(ended - set_at[0], scaled(1.0))     # n195: the brief's "within a second"


# -- review 1 (build 3): a stand-in CLI whose modes are the reviewer's probes ----------------
FAKE24 = r'''
import json, os, sys, time
RESULT = json.dumps({"type": "result", "subtype": "success", "is_error": False,
                     "terminal_reason": "completed", "result": "The answer is in a.py.",
                     "total_cost_usd": 0.01, "num_turns": 1})
def out(b):
    os.write(1, b if isinstance(b, bytes) else b.encode())
mode, args = sys.argv[1], sys.argv[2:]
sys.stdin.read()
run_dir = os.environ.get("CLAUDE_CODE_TMPDIR", "")
if mode == "plant":     # turn 1 leaves links for turn 2, and swaps its own stderr file
    os.symlink(args[0], os.path.join(run_dir, "events-2.jsonl"))
    os.symlink(args[1], os.path.join(run_dir, ".stderr-2.part"))
    part = os.path.join(run_dir, ".stderr-1.part")
    os.unlink(part)
    os.symlink(args[2], part)
    os.write(2, b"TURN-ONE-STDERR\n")
    out(RESULT + "\n")
elif mode == "talk":
    os.write(2, b"PLANTED-STDERR-TEXT from the helper\n")
    out(json.dumps({"type": "system", "subtype": "init", "text": "PLANTED-STREAM-TEXT"}) + "\n")
    out(RESULT + "\n")
elif mode == "fast":
    if args:
        open(args[0], "w").close()
    out(RESULT + "\n")
elif mode == "every":
    gap, end = float(args[0]), time.time() + float(args[1])
    while time.time() < end:
        out(json.dumps({"type": "system", "subtype": "x"}) + "\n")
        time.sleep(gap)
    out(RESULT + "\n")
elif mode == "closeout":
    out(RESULT + "\n")
    os.close(1)
    os.close(2)
    if args[1:]:        # stdout's end is written: the mark says so
        open(args[1], "w").close()
    time.sleep(float(args[0]))
elif mode == "splice":
    n = int(args[0])
    out(json.dumps({"type": "system", "subtype": "a", "pad": "a" * 150}) + "\n")
    out(b'{"type": "user", "x": "' + b"L" * n)
    time.sleep(0.3)
    out(b"M" * n)
    time.sleep(0.3)
    out(b"N" * 50 + b'"}\n')
    time.sleep(0.3)
    out(json.dumps({"type": "system", "subtype": "z"}) + "\n")
    out(RESULT + "\n")
elif mode == "errrace":   # review 2 B1: a grandchild still writes to the inherited stderr
    size, secs, pidfile = int(args[0]), float(args[1]), args[2]
    os.write(2, b"HEAD-MARK\n")
    line = b"A" * 1023 + b"\n"
    left = size
    while left > 0:
        left -= os.write(2, line * min(1024, max(1, left // 1024)))
    os.write(2, b"TAIL-MARK\n")
    pid = os.fork()
    if pid == 0:
        os.setsid()
        os.close(0)
        os.close(1)
        end = time.time() + secs
        while time.time() < end:
            os.write(2, b"g" * 4096)
            time.sleep(0.0001)
        os._exit(0)
    with open(pidfile, "w") as fh:
        fh.write(str(pid))
    out(RESULT + "\n")
'''


class Lane(Stream):
    """A turn of the real `run_shard` whose CLI is FAKE24 in `mode`, in a thread with its own
    deadline, so a turn that blocks is a failure and never a hung suite."""

    def go(self, mode, *args, turn=None, timeout=30, tick=None, stop=None, deadline=20):
        fake = os.path.join(self.root, "fake24.py")
        if not os.path.exists(fake):
            with open(fake, "w") as fh:
                fh.write(FAKE24)
        shard = al1.pytypes.SimpleNamespace(label="s", type="explore", prompt="x\n")
        box = {}

        def body():
            try:
                box["r"] = RUN.run_shard(
                    shard, grant_usd=0.5, fanout="f1", number=1, session="sess-1",
                    roots=self.roots, lane=self.lane,
                    claude=al1.mod("argv").find_claude(self.bin), dirs=[self.work],
                    timeout_sec=timeout, key=self.key, tick=tick, stop=stop, turn=turn,
                    wrap=lambda argv, **kw: [sys.executable, "-I", fake, mode] + [str(a) for a in args])
            except BaseException as e:   # noqa: BLE001 -- raised again in the test's thread
                box["e"] = e
        t0 = time.monotonic()
        th = threading.Thread(target=body, daemon=True)
        th.start()
        th.join(deadline)
        self.took = time.monotonic() - t0
        if th.is_alive():
            for p in getattr(self, "fifos", ()):     # release a thread blocked in an open
                try:
                    os.close(os.open(p, os.O_RDONLY | os.O_NONBLOCK))
                except OSError:
                    pass
            th.join(scaled(10))
            self.fail("the turn did not end within %s s" % deadline)
        if "e" in box:
            raise box["e"]
        return box["r"]

    def read(self, name, mode="rb"):
        with open(os.path.join(self.run_dir, name), mode) as fh:
            return fh.read()


class PlantedTest(Lane):
    """B1: the lane makes its stderr and events files itself and follows no link to them."""

    def test_links_planted_by_turn_one_are_never_followed(self):
        outside = os.path.join(self.root, "outside")
        os.makedirs(outside)
        files = {}
        for name, text in (("events", b"USER FILE A\n"), ("err", b"USER FILE B\n"),
                           ("secret", b"OUTSIDE-SECRET-CONTENT\n")):
            files[name] = os.path.join(outside, name + ".txt")
            with open(files[name], "wb") as fh:
                fh.write(text)
        before = {p: Path(p).read_bytes() for p in files.values()}
        r1 = self.go("plant", files["events"], files["err"], files["secret"])
        self.assertEqual(r1.state, "ok")
        st1 = self.read("stderr.txt")
        self.assertIn(b"TURN-ONE-STDERR", st1)            # the turn's own, through the lane's fd
        self.assertNotIn(b"OUTSIDE-SECRET", st1)
        r2 = self.go("talk", turn=2)
        self.assertEqual(r2.state, "ok")
        for p, text in before.items():
            self.assertEqual(Path(p).read_bytes(), text, p)
        self.assertFalse(os.path.islink(os.path.join(self.run_dir, "events-2.jsonl")))
        self.assertIn(b"PLANTED-STREAM-TEXT", self.read("events-2.jsonl"))
        self.assertIn(b"PLANTED-STDERR-TEXT", self.read("stderr-2.txt"))
        self.assertEqual(os.stat(os.path.join(self.run_dir, "events-2.jsonl")).st_mode & 0o777,
                         0o600)

    def test_a_folder_at_the_events_path_ends_the_turn_before_its_process(self):
        os.makedirs(os.path.join(self.run_dir, "events-2.jsonl", "inner"))
        ran = os.path.join(self.root, "ran")
        r = self.go("fast", ran, turn=2, deadline=15)
        self.assertEqual((r.state, r.reason, r.cost_usd), ("wall", "wall:127", 0.0))
        self.assertFalse(os.path.exists(ran), "the turn's process never started")
        rec = self.run_rec()
        self.assertEqual((rec["state"], rec["pid"]), ("wall", None))
        self.assertFalse([n for n in os.listdir(self.run_dir) if n.endswith(".part")])
        os.rmdir(os.path.join(self.run_dir, "events-2.jsonl", "inner"))
        r = self.go("fast", ran, turn=2, deadline=15)     # an empty folder is removed
        self.assertEqual(r.state, "ok")
        self.assertTrue(os.path.isfile(os.path.join(self.run_dir, "events-2.jsonl")))

    def test_a_fifo_at_either_path_is_removed_and_the_turn_runs_on_fresh_files(self):
        os.makedirs(self.run_dir)
        self.fifos = [os.path.join(self.run_dir, n) for n in (".stderr-2.part", "events-2.jsonl")]
        for p in self.fifos:
            os.mkfifo(p)
        r = self.go("talk", turn=2, deadline=scaled(15))
        self.assertEqual(r.state, "ok")
        self.assertLess(self.took, scaled(15))
        self.assertIn(b"PLANTED-STREAM-TEXT", self.read("events-2.jsonl"))
        self.assertIn(b"PLANTED-STDERR-TEXT", self.read("stderr-2.txt"))

    def test_the_jobs_events_file_follows_no_link(self):
        folder = os.path.join(self.root, "job")
        os.makedirs(folder)
        outside = os.path.join(self.root, "outside.txt")
        with open(outside, "wb") as fh:
            fh.write(b"USER FILE\n")
        os.symlink(outside, os.path.join(folder, PROG.NAME))
        self.assertIsNone(PROG.open_for(folder))
        with open(outside, "rb") as fh:
            self.assertEqual(fh.read(), b"USER FILE\n")


class StderrTest(Lane):
    """Review 2 B1 and note 13: the lane reads stderr back from its own offset, and a fault of
    the events' write still takes the stderr file."""

    def test_a_grandchild_still_writing_stderr_costs_none_of_the_childs_bytes(self):
        size = 16 * 1024 * 1024
        pidfile = os.path.join(self.root, "grandchild-%d.pid" % os.getpid())
        try:
            r = self.go("errrace", size, 2.0, pidfile, deadline=60)
        finally:
            try:
                with open(pidfile) as fh:
                    os.kill(int(fh.read()), 9)
            except (OSError, ValueError):
                pass
        self.assertEqual(r.state, "ok")
        got = self.read("stderr.txt").replace(b"g", b"")
        want = b"HEAD-MARK\n" + (b"A" * 1023 + b"\n") * (size // 1024) + b"TAIL-MARK\n"
        self.assertEqual(len(got), len(want), "short by %d B" % (len(want) - len(got)))
        self.assertTrue(got == want, "the child's bytes are out of order")

    def test_a_fault_of_the_events_write_still_takes_the_stderr_file(self):
        events = os.path.join(self.run_dir, "events-1.jsonl")
        real_write, real_fresh, made = os.write, RUN._fresh, []

        def write(fd, data):
            try:
                hit = os.fstat(fd).st_ino == os.stat(events).st_ino
            except OSError:
                hit = False
            if hit:
                raise OSError(28, "No space left on device")
            return real_write(fd, data)

        def fresh(path, flags=0):
            fd = real_fresh(path, flags)
            made.append((path, fd, os.fstat(fd).st_ino))
            return fd
        with mock.patch.object(RUN, "_fresh", fresh), mock.patch.object(RUN.os, "write", write):
            with self.assertRaises(OSError):
                self.go("talk", deadline=30)
        self.assertFalse(os.path.lexists(os.path.join(self.run_dir, ".stderr-1.part")))
        (path, fd, ino), = [m for m in made if m[0].endswith(".stderr-1.part")]
        try:
            same = os.fstat(fd).st_ino == ino
        except OSError:
            same = False
        self.assertFalse(same, "the stderr descriptor is still open")


class ReaderTest(Lane):
    """Review 2 notes 2 and 3: ruling 8's reader follows no link the helper left in its folder."""

    def test_links_at_result_and_run_json_give_no_key_of_the_outside_file(self):
        outside = os.path.join(self.root, "outside")
        os.makedirs(outside)
        victim = os.path.join(outside, "victim.json")
        with open(victim, "w") as fh:
            json.dump({"result": "OUTSIDE-TEXT", "turns": 99, "cost_usd": 77.0,
                       "started": "2026-01-01T00:00:00Z", "ended": "2026-01-02T00:00:00Z"}, fh)
        r = self.go("fast")
        self.assertEqual(r.state, "ok")
        for name in (os.path.basename(r.result_path), "run.json", "events-1.jsonl"):
            p = os.path.join(self.run_dir, name)
            os.unlink(p)
            os.symlink(victim, p)
        h = RUNS.helper(self.roots, {"run": "f1-01", "state": "ok",
                                     "result_path": r.result_path})
        self.assertIsNone(h["result"])
        self.assertNotIn("OUTSIDE-TEXT", json.dumps(h))
        self.assertIsNone(h["turns"])
        self.assertIsNone(h["seconds"])
        self.assertIsNone(h["events_path"])


class ReadLoopTest(Lane):
    """B3: after stdout's end the loop wakes until the process exits; B2: `tick` is on time."""

    def test_a_child_that_closes_stdout_and_lives_on_is_a_timeout(self):
        r = self.go("closeout", 60, timeout=3, deadline=scaled(30))
        self.assertEqual((r.state, r.reason), ("timeout", "timeout:3"))
        self.assertLess(self.took, scaled(6))

    def test_a_stop_after_stdout_ends_ends_the_group_and_the_tick_goes_on(self):
        times = []
        stop = threading.Event()
        closed = os.path.join(self.root, "closed")

        def stopper():      # two ticks after the child has closed its stdout, or at the cap
            end = time.monotonic() + scaled(5)
            while not os.path.exists(closed) and time.monotonic() < end:
                time.sleep(0.01)
            seen = len(times)
            while len(times) < seen + 2 and time.monotonic() < end:
                time.sleep(0.01)
            stop.set()
        threading.Thread(target=stopper, daemon=True).start()
        self.go("closeout", 60, closed, timeout=scaled(scaled(3)), stop=stop, deadline=scaled(30),
                tick=lambda: times.append(time.monotonic()) or 0.0)
        self.assertLess(self.took, scaled(1.6))
        self.assertGreaterEqual(len(times), 2, "the tick is called while the child lives")

    def test_the_tick_is_never_late_while_lines_arrive(self):
        times = []
        r = self.go("every", 0.19, 3.0, deadline=30,
                    tick=lambda: times.append(time.monotonic()) or 0.0)
        self.assertEqual(r.state, "ok")
        gaps = [b - a for a, b in zip(times, times[1:])]
        self.assertTrue(gaps and max(gaps) < scaled(0.3), gaps)

    def test_a_long_line_partly_past_the_bound_is_dropped_whole_and_counted_once(self):
        # B4: a line's fate is decided once; the CLI writes it in three parts, the second past
        # the bound
        with mock.patch.object(RUN, "PIECE", 300), mock.patch.object(RUN, "STREAM_CAP", 1000):
            r = self.go("splice", 500, deadline=30)
        self.assertEqual(r.state, "ok")
        wrote = {json.dumps({"type": "system", "subtype": "a", "pad": "a" * 150}).encode(),
                 b'{"type": "user", "x": "' + b"L" * 500 + b"M" * 500 + b"N" * 50 + b'"}',
                 json.dumps({"type": "system", "subtype": "z"}).encode()}
        got = self.read("events-1.jsonl")
        self.assertTrue(got.endswith(b"\n"), got[-80:])
        for line in got.splitlines():
            self.assertTrue(line in wrote or line.startswith(b'{"type": "result"'), line[:80])
        self.assertNotIn(b"LLLN", got)
        self.assertEqual(self.run_rec()["stream"]["dropped"], 1)


class EnvTest(Stream):
    def test_the_switch_is_in_every_turns_environment(self):
        e = ENV.build(key=KEY, run_dir="/r", home="/h", path="/usr/bin")
        self.assertEqual(e["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"], "1")
        self.run_mode("cost")
        with open(self.rec) as fh:
            self.assertEqual(json.load(fh)["env"]["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"], "1")
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "config", "telemetry")))


# -- rulings 5 to 9: the phase, the job's events, watch, the harness's result, one object ------
import test_al21b_check_step as al21b  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import progress as PROG  # noqa: E402
from apilane import runs as RUNS  # noqa: E402


class Job(al21b.Checks):
    """al21b's writers' world, the job's folder made as the verb makes it, the turn a stand-in
    that tells the lane its tool calls."""

    def setUp(self):
        super().setUp()
        os.makedirs(RUNS.folder(self.roots, "c1"), mode=0o700)
        self.lives = []

    def go(self, shards=2, fail_first=False, commands=None):
        def run_shard(shard, **k):
            n, turn = k["number"], k.get("turn") or 1
            run = "%s-%02d" % (k["fanout"], n)
            run_dir = os.path.join(self.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            RUN.write_json(os.path.join(run_dir, "run.json"), {"id": run, "type": shard.type})
            k["note"](turns=1, last="Read a.py")
            self.lives.append(self.live())
            k["note"](turns=2, last="Edit ok.txt")
            al21b.put(k["write"]["worktree"], "ok%d.txt" % turn)
            bad = fail_first and turn == 1
            if not bad:
                al21b.put(k["write"]["worktree"], "ok.txt")
            return al1.pytypes.SimpleNamespace(state="ok", cost_usd=0.01, estimated=False,
                                               result_path=None, reason=None, model="m")
        return self.fan(self.cjob({"commands": commands or [al21b.sh("test -f ok.txt")]},
                                  shards=shards), run_shard=run_shard)

    def live(self):
        with open(os.path.join(self.roots.state, "live", "sess-1", "c1.json")) as fh:
            return json.load(fh)

    def job_events(self):
        got, _ = PROG.read(os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME))
        return got


class EventsTest(Job):
    def test_a_plan_fault_closes_the_event_file(self):
        from apilane import fanout
        events = PROG.open_for(RUNS.folder(self.roots, "c1"))
        self.addCleanup(events.close)
        with mock.patch.object(PROG, "open_for", return_value=events), \
                mock.patch.object(fanout, "plan", side_effect=ValueError("bad plan")):
            with self.assertRaisesRegex(ValueError, "bad plan"):
                self.go()
        self.assertIsNone(events.fd)

    def test_the_live_record_holds_each_helpers_phase_as_its_turn_runs(self):
        self.go()
        v = [s for s in self.lives[0]["shards"] if s["run"] == "c1-01"][0]
        self.assertEqual((v["phase"], v["turns"], v["last"], v["round"], v["rounds"]),
                         ("turn", 1, "Read a.py", 1, 3))     # the check's rounds, 3 by default
        self.assertEqual(v["branch"], "c1-01" if v["branch"] == "c1-01" else v["branch"])
        for key in ("label", "type", "run", "check", "check_sec", "cost_usd", "head", "changed"):
            self.assertIn(key, v)
        done = self.live()["shards"]
        self.assertEqual([s["phase"] for s in done], ["done", "done"])
        self.assertTrue(all(s["head"] and s["turns"] == 2 for s in done), done)

    def test_a_job_of_two_helpers_with_a_check_writes_each_event_once_in_order(self):
        self.go()
        ev = self.job_events()
        self.assertEqual([e["n"] for e in ev], list(range(1, len(ev) + 1)))
        names = [e["event"] for e in ev]
        self.assertEqual((names[0], names[1], names[-1]), ("plan", "reserved", "done"))
        for run in ("c1-01", "c1-02"):
            mine = [e["event"] for e in ev if e.get("run") == run]
            self.assertEqual(mine, ["shard.start", "turn.start", "turn.end", "commit",
                                    "check.start", "check.end", "shard.end"], run)
        end = [e for e in ev if e["event"] == "check.end"][0]
        self.assertEqual((end["exit"], end["cut"], end["argv"][0]), (0, None, "/bin/sh"))
        start = [e for e in ev if e["event"] == "check.start"][0]
        self.assertEqual(start["argv"], end["argv"])     # review 1 B6: the command's alone
        rec = [e for e in ev if e["event"] == "shard.end"][0]["record"]
        self.assertEqual(rec["write"]["verify"]["proof"], "verified")
        text = Path(RUNS.folder(self.roots, "c1"), PROG.NAME).read_text(encoding="utf-8")
        self.assertNotIn("do it", text)         # no prompt
        self.assertNotIn('"tail"', text)        # no check's tail
        self.assertEqual(os.stat(os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME))
                         .st_mode & 0o777, 0o600)

    def test_the_live_record_names_the_one_command_running_and_restarts_its_seconds(self):
        # review 1 B6: two commands; a reader sees the first, then the second from 0 s
        seen, halt = [], threading.Event()

        def poll():
            while not halt.is_set():
                try:
                    v = [s for s in self.live()["shards"] if s["run"] == "c1-01"]
                except (OSError, ValueError, KeyError):
                    v = []
                if v and v[0]["phase"] == "check" and (not seen or seen[-1][0] != v[0]["check"]):
                    seen.append((v[0]["check"], v[0]["check_sec"]))
                time.sleep(0.005)
        cmds = [al21b.sh("sleep 0.6; echo first"), al21b.sh("sleep 0.8; test -f ok.txt")]
        th = threading.Thread(target=poll, daemon=True)
        th.start()
        try:
            self.fan(self.cjob({"commands": cmds}, shards=1),
                     writes=lambda tree, n, turn: al21b.put(tree, "ok.txt"))
        finally:
            halt.set()
            th.join(scaled(5))
        self.assertEqual(len(seen), 2, seen)
        self.assertIn("echo first", seen[0][0])
        self.assertNotIn("test -f", seen[0][0])
        self.assertIn("test -f ok.txt", seen[1][0])
        self.assertNotIn("echo first", seen[1][0])
        self.assertLess(seen[1][1], 0.5, "check_sec restarts at the second command")
        ev = [e for e in self.job_events() if e["event"] in ("check.start", "check.end")]
        self.assertEqual([(e["event"], e["argv"]) for e in ev],
                         [("check.start", cmds[0]), ("check.end", cmds[0]),
                          ("check.start", cmds[1]), ("check.end", cmds[1])])
        self.assertEqual([e["exit"] for e in ev[1::2]], [0, 0])
        self.assertTrue(all(isinstance(e["seconds"], (int, float)) for e in ev[1::2]), ev)
        self.assertGreaterEqual(ev[1]["seconds"], 0.5)
        ns = [e["n"] for e in self.job_events()]
        self.assertEqual(ns, list(range(1, len(ns) + 1)))

    def test_a_mend_turn_is_its_own_turn_and_round(self):
        self.go(shards=1, fail_first=True)
        names = [(e["event"], e.get("round")) for e in self.job_events() if e.get("run")]
        self.assertIn(("turn.start", 2), names)
        self.assertIn(("turn.end", 2), names)

    def test_overlap_and_trial_are_lines_of_the_writer(self):
        path = os.path.join(self.root, "e.jsonl")
        ev = PROG.Events(path)
        PROG.overlap(ev, {"files": [{"path": "a.py", "helpers": ["s1", "s2"], "meet": True}]})
        PROG.trial(ev, {"branch": "c1-trial", "verify": {"proof": "verified"}})
        got, _ = PROG.read(path)
        self.assertEqual([(e["n"], e["event"]) for e in got], [(1, "overlap"), (2, "trial")])
        self.assertEqual(got[1]["trial"]["branch"], "c1-trial")
        self.assertIsNone(PROG.overlap(None, {}))


class NoCheckDoneTest(Job):
    def test_a_writer_of_a_job_with_no_check_ends_done_after_its_screen(self):
        # review 3 note 1: the screen and the commit run after `finish`; the last word is `done`
        from apilane import write as WRITE
        during = []

        def settle(w, **kw):
            during.append(self.live())
            return WRITE.settle(w, **kw)
        self.fan(self.cjob(None, shards=2), settle_write=settle,
                 writes=lambda tree, n, turn: al21b.put(tree, "f%d.txt" % n))
        self.assertEqual(len(during), 2, during)
        for seen in during:
            self.assertIn("screen", [s["phase"] for s in seen["shards"]], seen)
        end = self.live()["shards"]
        self.assertEqual([s["phase"] for s in end], ["done", "done"], end)
        self.assertTrue(all(s["head"] for s in end), end)     # the commit's head kept


class CommandNumberTest(Job):
    def test_the_plain_watch_line_of_a_check_event_names_its_command(self):
        # review 2 note 6: two commands' lines differ
        self.go(shards=1, commands=[al21b.sh("true"), al21b.sh("test -f ok.txt")])
        ev = [e for e in self.job_events() if e["event"] in ("check.start", "check.end")]
        self.assertEqual([(e["event"], e["command"]) for e in ev],
                         [("check.start", 1), ("check.end", 1), ("check.start", 2),
                          ("check.end", 2)])
        lines = [PROG.brief(e) for e in ev]
        self.assertTrue(lines[0].endswith(" round=1 command=1"), lines[0])
        self.assertTrue(lines[2].endswith(" round=1 command=2"), lines[2])
        self.assertNotEqual(lines[0].split(" ", 1)[1], lines[2].split(" ", 1)[1])


class ShardEndsTest(unittest.TestCase):
    def test_first_valid_end_survives_bad_run_id_and_duplicate(self):
        def end(run, state):
            return {"event": "shard.end", "run": run, "record": {"state": state}}

        rows = [end([], "invalid"), end("c1-01", "ok"), end("c1-01", "failed")]
        self.assertEqual(PROG.shard_ends(rows), {"c1-01": {"state": "ok"}})


class ToolCallEventsTest(unittest.TestCase):
    def test_a_tool_calls_commands_are_events_with_its_call_and_the_view_names_each(self):
        from apilane import verify as VERIFY
        events, views = [], []
        ctx = al1.pytypes.SimpleNamespace(
            event=lambda name, **f: events.append(dict(f, event=name)),
            progress=lambda slot, **f: views.append(f))
        slot = al1.pytypes.SimpleNamespace(run="c1-01")

        def once(ctx, slot, cmds, tree, run_dir, round_no, started=None, **kw):
            started(1, cmds[0])
            return [{"argv": cmds[0], "exit": 0, "cut": None, "seconds": 0.1,
                     "log": "/r/round-%d-1.log" % round_no}], None
        with mock.patch.object(VERIFY, "check_once", once), \
                mock.patch.object(VERIFY, "_round", lambda slot, d: 4):
            got = VERIFY._tool_cmds(ctx, slot, al1.pytypes.SimpleNamespace(cap_sec=60),
                                    [["/bin/echo", "a"], ["/bin/echo", "b"]], {"worktree": "/w"},
                                    "/r", time.monotonic() + 300, threading.Event(), [], 3)
        self.assertEqual(got, (None, False))
        self.assertEqual([(e["event"], e["run"], e["call"], e["command"], e["argv"][-1])
                          for e in events],
                         [("check.start", "c1-01", 3, 1, "a"), ("check.end", "c1-01", 3, 1, "a"),
                          ("check.start", "c1-01", 3, 2, "b"), ("check.end", "c1-01", 3, 2, "b")])
        self.assertNotIn("trial", events[0])
        self.assertEqual(views, [{"check": "/bin/echo a"}, {"check": None},
                                 {"check": "/bin/echo b"}, {"check": None}])   # no phase moved


import test_al22_check_tool as al22  # noqa: E402


class ToolCallNumberTest(al22.Tool):
    """Review 3 B1: a call's `command` is the command's number in the job's own commands, and
    the plain `watch` line names the call and the trial."""

    def setUp(self):
        super().setUp()
        os.makedirs(RUNS.folder(self.roots, "c1"), mode=0o700)

    def test_a_later_call_of_the_second_command_alone_names_it_as_the_after_turn_check_does(self):
        cmds = [al21b.sh("true"), al21b.sh("test -f ok.txt")]
        answers = []

        def script(h, n, turn):
            al21b.put(h.tree, "ok.txt")
            al21b.put(h.tree, "f%d.txt" % n)
            answers.append((h.ask(), h.ask([1])))
        self.tool({"commands": cmds, "rounds": 1}, script, shards=2)
        self.assertTrue(all(a and b for a, b in answers), answers)
        ev, _ = PROG.read(os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME))
        checks = [e for e in ev if e["event"] in ("check.start", "check.end")]
        for run in ("c1-01", "c1-02"):
            calls = [(e["event"], e["call"], e["command"], e["argv"]) for e in checks
                     if e.get("run") == run and "call" in e]
            self.assertEqual(calls, [("check.start", 1, 1, cmds[0]), ("check.end", 1, 1, cmds[0]),
                                     ("check.start", 1, 2, cmds[1]), ("check.end", 1, 2, cmds[1]),
                                     ("check.start", 2, 2, cmds[1]), ("check.end", 2, 2, cmds[1])])
            after = [(e["event"], e["command"], e["argv"]) for e in checks
                     if e.get("run") == run and "call" not in e]
            self.assertIn(("check.start", 2, cmds[1]), after)
        lines = [PROG.brief(e) for e in checks]
        rest = [x.split(" ", 1)[1] for x in lines]
        self.assertEqual(len(set(rest)), len(rest), lines)     # distinct after their `n`
        mine = [x for x, e in zip(rest, checks) if e.get("run") == "c1-01"]
        self.assertIn("check.start run=c1-01 call=1 command=2", mine)
        self.assertIn("check.start run=c1-01 call=2 command=2", mine)
        self.assertIn("check.start run=c1-01 round=1 command=2", mine)
        trial = [x for x, e in zip(rest, checks) if e.get("trial")]
        self.assertEqual(trial[0], "check.start trial=True round=1 command=1", lines)


class JoinTest(Job):
    """Phase 2: al23's overlap report and trial merge are events, and the trial a job-level
    phase of the live record while it runs."""

    def test_a_job_of_two_writers_holds_one_overlap_then_one_trial_before_done(self):
        from apilane import trial as TRIAL
        real, seen = TRIAL.run, []

        def run(**kw):
            seen.append(self.live())
            rec = {"id": "c1", "folder": RUNS.folder(self.roots, "c1"), "end": None,
                   "start": {"pid": os.getpid(), "session": "sess-1"}}
            seen.append(RUNS.row(self.roots, rec, lambda *a: True))
            return real(**kw)
        from apilane import verify as VERIFY
        real_once, in_check = VERIFY.check_once, []

        def once(ctx, slot, *a, started=None, **kw):
            def st(n, argv):
                started(n, argv)
                in_check.append(self.live())
            return real_once(ctx, slot, *a, started=st if slot is None and started else started,
                             **kw)
        with mock.patch.object(TRIAL, "run", run), mock.patch.object(VERIFY, "check_once", once):
            res = self.go()
        ev = self.job_events()
        self.assertEqual([e["n"] for e in ev], list(range(1, len(ev) + 1)))
        names = [e["event"] for e in ev]
        self.assertEqual((names.count("overlap"), names.count("trial")), (1, 1), names)
        last_end = max(i for i, n in enumerate(names) if n == "shard.end")
        self.assertLess(last_end, names.index("overlap"))
        self.assertLess(names.index("overlap"), names.index("trial"))
        self.assertEqual(names[-1], "done")
        as_read = lambda obj: json.loads(json.dumps(PROG.clean(obj)))   # noqa: E731
        self.assertEqual(ev[names.index("overlap")]["overlap"], as_read(res.overlap))
        self.assertEqual(ev[names.index("trial")]["trial"], as_read(res.trial))
        self.assertTrue(res.trial and res.trial.get("branch") == "c1-trial", res.trial)
        self.assertEqual(seen[0]["phase"], "trial")
        self.assertEqual(seen[1]["phase"], "trial")         # `fanout status`'s row
        from apilane import cli as CLI
        self.assertEqual(CLI.trial_line(seen[1]), "trial merge: running")
        self.assertNotIn("phase", self.live())      # the trial ended: no job-level phase
        # the trial's check: its events marked apart, the job-level view naming its command
        mid = ev[names.index("overlap") + 1:names.index("trial")]
        self.assertEqual([(e["event"], e.get("trial"), e.get("command"), e.get("run"))
                          for e in mid], [("check.start", True, 1, None),
                                          ("check.end", True, 1, None)])
        self.assertEqual(res.trial["verify"]["proof"], "verified", res.trial)
        self.assertEqual(in_check[0]["phase"], "trial")
        self.assertIn("test -f ok.txt", in_check[0]["check"])
        self.assertIsInstance(in_check[0]["check_sec"], float)

    def test_a_job_of_one_writer_holds_neither(self):
        self.go(shards=1)
        names = [e["event"] for e in self.job_events()]
        self.assertNotIn("overlap", names)
        self.assertNotIn("trial", names)
        self.assertEqual(names[-1], "done")


class WatchTest(Job):
    def watch(self, since=0, alive=True, as_json=True):
        out, err = io.StringIO(), []
        rc = CLI.watch(self.roots, "c1", since, "sess-1", as_json,
                       al1.pytypes.SimpleNamespace(alive=lambda pid, started: alive), out,
                       err.append)
        return rc, [json.loads(l) if as_json else l for l in out.getvalue().splitlines()], err

    def start(self):
        RUNS.write(self.roots, "c1", "start.json", {"id": "c1", "pid": 1, "pid_started": "x",
                                                    "session": "sess-1"})

    def test_a_watch_of_an_ended_job_prints_its_events_and_ends_with_its_code(self):
        res = self.go()
        RUNS.write(self.roots, "c1", "fanout.json", {"id": "c1", "rc": res.rc, "shards": []})
        rc, got, _ = self.watch()
        self.assertEqual((rc, [e["n"] for e in got]), (res.rc, list(range(1, len(got) + 1))))
        self.assertEqual(got, self.job_events())

    def test_since_starts_after_event_n(self):
        self.go()
        RUNS.write(self.roots, "c1", "fanout.json", {"id": "c1", "rc": 0, "shards": []})
        _rc, got, _ = self.watch(since=3)
        self.assertEqual(got[0]["n"], 4)
        _rc, plain, _ = self.watch(since=3, as_json=False)
        self.assertTrue(plain[0].startswith("4 "), plain[0])

    def test_a_watch_that_starts_before_the_first_event_waits_for_it(self):
        self.start()
        path = os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME)

        def later():
            time.sleep(0.5)
            ev = PROG.Events(path)
            ev.add("plan", plan={})
            with open(path, "ab") as fh:
                fh.write(b'{"n": 2, "at": "x", "ev')     # a line half written
            time.sleep(0.5)
            with open(path, "ab") as fh:
                fh.write(b'ent": "done"}\n')
            RUNS.write(self.roots, "c1", "fanout.json", {"id": "c1", "rc": 0, "shards": []})
        threading.Thread(target=later).start()
        rc, got, _ = self.watch()
        self.assertEqual((rc, [(e["n"], e["event"]) for e in got]), (0, [(1, "plan"), (2, "done")]))

    def test_a_watch_of_a_lost_job_ends_with_waits_code(self):
        self.start()
        ev = PROG.Events(os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME))
        ev.add("plan", plan={})
        rc, got, err = self.watch(alive=False)
        self.assertEqual((rc, len(got)), (1, 1))
        self.assertIn("c1", "".join(err))


class JsonTest(Job):
    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        parts = al1.pytypes.SimpleNamespace(alive=lambda pid, started: False)
        with mock.patch.object(CLI, "agents_cli", None):
            rc = CLI.main(["fanout"] + list(argv), roots=self.roots, parts=parts, stdout=out,
                          stderr=err)
        return rc, out.getvalue().splitlines(), err.getvalue()

    def test_each_verbs_refusal_is_one_object_with_its_exit_code(self):
        for argv in (["wait", "nope9", "--json"], ["status", "nope9", "--json"],
                     ["stop", "nope9", "--json"], ["diff", "nope9", "--json"],
                     ["watch", "nope9", "--json"]):
            rc, lines, err = self.main(*argv)
            self.assertEqual(len(lines), 1, argv)
            obj = json.loads(lines[0])
            self.assertEqual((rc, obj["schema"], obj["code"]),
                             (2, "agentik.fanout.error/1", "run.unknown"), argv)
            self.assertEqual(sorted(obj), ["code", "fields", "fix", "schema", "text"])
            if argv[0] != "status":
                self.assertIn(obj["text"], err)
        rc, lines, err = self.main("watch", "--since", "x", "--json")
        self.assertEqual((rc, json.loads(lines[0])["code"]), (2, "lane.usage"))
        rc, lines, err = self.main("job.json", "--json")
        self.assertEqual((rc, len(lines), json.loads(lines[0])["schema"]),
                         (2, 1, "agentik.fanout.error/1"))

    def test_since_takes_ascii_digits_alone(self):
        # review 1 B5: a non-ASCII digit is the usage refusal, never a traceback
        x_rc, x_lines, x_err = self.main("watch", "c1", "--since", "x")
        for argv in (["--since", "\u00b2"], ["--since=\u00b2"]):
            rc, lines, err = self.main("watch", "c1", *argv, "--json")
            self.assertEqual((rc, len(lines)), (2, 1), argv)
            self.assertEqual(json.loads(lines[0])["code"], "lane.usage", argv)
            rc, lines, err = self.main("watch", "c1", *argv)
            self.assertEqual((rc, lines, err), (x_rc, x_lines, x_err), argv)

    def test_wait_json_gives_each_helper_as_a_harness_reads_it(self):
        res = self.go(shards=1)
        obj = CLI.result_obj(res, "sess-1")
        run_dir = os.path.join(self.roots.state, "runs", "c1-01")
        with open(os.path.join(run_dir, "result.json"), "w") as fh:
            json.dump({"type": "result", "result": "\u00e9" * 9000}, fh)
        obj["shards"][0]["result_path"] = os.path.join(run_dir, "result.json")
        obj["shards"][0]["write"]["trial_key_of_another_row"] = {"kept": True}
        RUNS.write(self.roots, "c1", "start.json", {"id": "c1", "pid": 1, "session": "sess-1"})
        time.sleep(0.01)
        RUNS.write(self.roots, "c1", "fanout.json", dict(obj, overlap=[], trial=None))
        rc, lines, _ = self.main("wait", "c1", "--json")
        got = json.loads(lines[0])
        self.assertEqual((rc, "overlap" in got, "trial" in got), (0, True, True))
        h = got["helpers"][0]
        for key in ("state", "verify", "commit", "branch", "head", "from_sha", "paths", "rounds",
                    "turns", "cost_usd", "seconds", "result", "result_path", "events_path",
                    "logs", "next"):
            self.assertIn(key, h)
        self.assertEqual(h["trial_key_of_another_row"], {"kept": True})
        self.assertLessEqual(len(h["result"].encode()), 16 * 1024)
        self.assertTrue(h["result"].startswith("\u00e9"))
        self.assertTrue(h["next"][0].startswith("git -C ") and " merge --no-ff " in h["next"][0], h["next"])
        self.assertEqual(len(h["next"]), 3)

    def test_wait_and_status_json_carry_overlap_trial_and_tool_calls(self):
        # phase 2: the record's `overlap` and `trial` (al23) and `verify.tool_calls` (al22)
        obj = CLI.result_obj(self.go(), "sess-1")
        self.assertIsNotNone(obj["trial"])
        self.assertIsNotNone(obj["overlap"])
        obj["shards"][0]["write"]["verify"]["tool_calls"] = 2
        RUNS.write(self.roots, "c1", "start.json", {"id": "c1", "pid": 1, "session": "sess-1"})
        time.sleep(0.01)
        RUNS.write(self.roots, "c1", "fanout.json", obj)
        want = json.loads(json.dumps(obj))
        for verb in ("wait", "status"):
            rc, lines, _ = self.main(verb, "c1", "--json")
            got = json.loads(lines[0])
            if verb == "status":
                got = got["runs"][0]
            self.assertEqual((got["overlap"], got["trial"]), (want["overlap"], want["trial"]),
                             verb)
            self.assertEqual(got["helpers"][0]["verify"]["tool_calls"], 2, verb)


# -- ruling 4: the probe's two passes read the stream ------------------------------------------
import test_al9a_wall as al9a  # noqa: E402
al2w = al9a.al2     # the al2 module whose `ProbeCase.cli` al9a's cases call
from apilane import argv as ARGV  # noqa: E402

RESULT_LINE = 'print(json.dumps({"type": "result", "result": "done", "terminal_reason": "completed"}))'
STREAMED = ('print(json.dumps({"type": "system", "subtype": "init"}))\nprint("not json {")\n'
            + RESULT_LINE)


class ProbeTest(al2w.ProbeCase):
    """The probe's reader's pass under the real wall, its CLI a stand-in that prints a stream."""

    def test_the_lanes_argv_asks_for_the_stream(self):
        a = ARGV.build(al1.pytypes.SimpleNamespace(label="p", type="explore", prompt="x"),
                       claude="/x/claude", dirs=["/tmp"], ceiling_usd=0.05, run_dir="/r")
        i = a.index("--output-format")
        self.assertEqual(a[i:i + 3], ["--output-format", "stream-json", "--verbose"])

    def test_the_readers_pass_reads_a_stream_and_records_its_format(self):
        with mock.patch.object(al2w, "FAKE_CLI", al2w.FAKE_CLI.replace(RESULT_LINE, STREAMED)):
            rec = self.run_probe("good")
        self.assertEqual((rec["ok"], rec["format"]), (True, "stream-json"), rec)
        self.assertEqual(self.checks(rec)["stream"], True)
        self.assertEqual(rec["checks"][-1]["detail"], "the result line carries terminal_reason")

    def test_a_stream_the_lane_cannot_read_fails_the_readers_pass(self):
        for text in ('print(json.dumps({"type": "result", "result": "done"}))',
                     'print("not json at all")'):
            with mock.patch.object(al2w, "FAKE_CLI", al2w.FAKE_CLI.replace(RESULT_LINE, text)):
                rec = self.run_probe("good")
            self.assertEqual((rec["ok"], self.checks(rec)["stream"]), (False, False), text)

    def test_a_json_format_record_is_owed_and_api_status_says_so(self):
        P = self.probe
        w = {"version": al2w.VERSION, "ok": True, "type": "implement", "tools": ["Edit", "Read"],
             "checks": [{"name": n, "ok": True} for n in P.WRITER_CHECKS]}
        rec = {"schema": P.SCHEMA, "cli_version": al2w.VERSION, "ok": True, "restricted": True,
               "checks": [{"name": n, "ok": True} for n in P.CHECKS], "writer": w}
        os.makedirs(self.roots.state, exist_ok=True)
        with open(os.path.join(self.roots.state, "probe.json"), "w") as fh:
            json.dump(rec, fh)
        self.assertFalse(P.passed(self.roots, al2w.VERSION))
        self.assertIsNone(P.writer_verdict(rec, al2w.VERSION))
        self.assertTrue(P.passed(self.roots, al2w.VERSION) is False and P.reader_passes(
            dict(rec, format="stream-json"), al2w.VERSION))
        lane = al1.pytypes.SimpleNamespace(
            enabled=True, max_fanout_usd=2.0, max_day_usd=10.0, console_limit_usd=None,
            proxy=None, ca_file=None, write_repos=())
        parts = al1.pytypes.SimpleNamespace(key_present=lambda r: True, probe_read=lambda r: rec,
                                            day=lambda r: {"sum_usd": 0.0},
                                            alive=lambda pid: False)
        with mock.patch.object(CLI, "old_forward", lambda path=None: None):
            out = CLI.status(self.roots, lane, parts)
        self.assertIn("probe:     owed again: the record at CLI %s is of the json format"
                      % al2w.VERSION, out)
        self.assertIn(al2w.M.say("step.probe") if hasattr(al2w, "M") else
                      "agentik agents api probe", out)


class PromptLineTest(unittest.TestCase):
    """al24 R5: the session's prompt line and the status tool's rows, one a helper, a writer's
    with its phase; a reader's as main's."""

    def setUp(self):
        import tempfile
        import shutil
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="al24-line-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.roots = al1.pytypes.SimpleNamespace(home=self.root,
                                                 state=os.path.join(self.root, "state"))
        live = os.path.join(self.roots.state, "live", "sess-1")
        os.makedirs(live)
        shards = []
        for n, (kind, phase, branch) in enumerate((("implement", "check", "f1-01"),
                                                   ("implement", "turn", "f1-02"),
                                                   ("explore", "turn", None)), start=1):
            run = "f1-%02d" % n
            os.makedirs(os.path.join(self.roots.state, "runs", run))
            RUN.write_json(os.path.join(self.roots.state, "runs", run, "run.json"),
                            {"id": run, "type": kind, "pid": 4242, "label": "s%d" % n,
                             "started": "2026-12-08T00:00:00Z"})
            shards.append({"run": run, "type": kind, "label": "s%d" % n, "phase": phase,
                           "branch": branch, "turns": 3, "cost_usd": 0.02, "last": "Edit a.py",
                           "changed": "2026-12-08T00:01:00Z"})
        RUN.write_json(os.path.join(live, "f1.json"), {
            "fanout": "f1", "pid": 4242, "pid_started": "s", "queued": 0, "ok": 0, "failed": 0,
            "spent_usd": 0.05, "budget_usd": 1.0, "ended": None, "shards": shards,
            "running": [{"run": s["run"], "type": s["type"]} for s in shards]})
        from apilane import report
        self.report = report

    def test_the_prompt_line_gains_each_writers_phase(self):
        got = self.report.line("sess-1", self.roots, alive=lambda pid, started: True)
        self.assertEqual(got, "api lane: 3 agents running (2 implement: check/turn, 1 explore), "
                              "$0.05 of $1.00 spent")

    def test_one_row_a_helper_a_writers_with_its_phase(self):
        rows = self.report.rows(self.roots, alive=lambda pid, started=None: True, now=0)
        self.assertEqual([r["what"] for r in rows], ["api implement: s1 (check)",
                                                     "api implement: s2 (turn)",
                                                     "api explore: s3"])
        self.assertEqual((rows[0]["turns"], rows[0]["last_tool"]), (3, "Edit a.py"))
        self.assertEqual((rows[2]["turns"], rows[2]["last_tool"]), (None, None))


class WriterProbeTest(al9a.WriterCase):
    """The probe's writer's pass under the real wall, its CLI a stand-in that prints a stream."""

    def test_the_writers_pass_reads_a_stream_and_records_its_format(self):
        with mock.patch.object(al9a, "FAKE_WRITER", al9a.FAKE_WRITER.replace(RESULT_LINE, STREAMED)):
            rec = self.run_writer("good")
        w = rec["writer"]
        self.assertEqual((w["ok"], w["format"], self.wchecks(rec)["stream"]["ok"]),
                         (True, "stream-json", True), w)

    def test_a_stream_the_lane_cannot_read_fails_the_writers_pass(self):
        with mock.patch.object(al9a, "FAKE_WRITER",
                               al9a.FAKE_WRITER.replace(RESULT_LINE, 'print("not json")')):
            rec = self.run_writer("good")
        self.assertEqual((rec["writer"]["ok"], self.wchecks(rec)["stream"]["ok"]), (False, False))


if __name__ == "__main__":
    unittest.main()
