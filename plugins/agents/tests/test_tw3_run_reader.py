#!/usr/bin/python3
"""Row tw3-run-reader: the turn runner's reader of the CLI's stream (`run._read_turn`). The
reader's queue is bounded (NICE n187); a process outside the group that holds stdout open no
longer holds the turn past its end (n191); a long line is counted in `bad` only where its ends
show no JSON object (n198); the deadline is read just after a tick, so a call's seconds are in
it (n204).

Run as `python3 tests/test_tw3_run_reader.py`. No test starts the real claude: each turn's
process is the stand-in below, each folder a temp one. Stdlib, 3.9.
"""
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
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
from _timing import scaled  # noqa: E402
from apilane import run as RUN  # noqa: E402

CHILD = r'''
import json, os, sys, time
mode, arg = sys.argv[1], sys.argv[2:]
sys.stdin.read()
RESULT = json.dumps({"type": "result", "subtype": "success", "is_error": False,
                     "result": "ok", "total_cost_usd": 0.01})


def out(text):
    os.write(1, (text + "\n").encode())


if mode == "flood":     # arg: lines, a file made once every line is written
    buf = ((json.dumps({"type": "system", "subtype": "x"}) + "\n") * 1000).encode()
    for _ in range(int(arg[0]) // 1000):
        os.write(1, buf)
    open(arg[1], "w").close()
    out(RESULT)
elif mode == "hold":    # arg: seconds a process in its own session holds stdout, its pid file
    out(RESULT)
    if os.fork() == 0:
        os.setsid()
        with open(arg[1], "w") as fh:
            fh.write(str(os.getpid()))
        time.sleep(float(arg[0]))
        os._exit(0)
elif mode == "long":    # arg: the long line's text
    out(arg[0])
    out(RESULT)
elif mode == "term":    # arg: lines and bytes a line written on TERM, before the result line
    import signal

    def bye(*_):
        line = (json.dumps({"type": "user", "x": "y" * int(arg[1])}) + "\n").encode()
        for _ in range(int(arg[0])):
            os.write(1, line)
        out(RESULT)
        os._exit(0)
    signal.signal(signal.SIGTERM, bye)
    while True:
        out(json.dumps({"type": "system", "subtype": "busy"}))
        time.sleep(0.05)
elif mode == "call":    # arg: the answer's file; a line each 10 ms until it is there
    while not os.path.exists(arg[0]):
        out(json.dumps({"type": "system", "subtype": "wait"}))
        time.sleep(0.01)
    out(RESULT)
'''


class Reader(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tw3-")
        self.script = os.path.join(self.dir, "child.py")
        with open(self.script, "w") as fh:
            fh.write(CHILD)
        self.pidfile = os.path.join(self.dir, "held.pid")
        self.child = None

    def tearDown(self):
        if self.child is not None and self.child.poll() is None:
            try:
                os.killpg(self.child.pid, signal.SIGKILL)
            except OSError:
                pass
            self.child.wait()
        try:
            with open(self.pidfile) as fh:
                os.kill(int(fh.read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass
        shutil.rmtree(self.dir, True)

    def turn(self, mode, *args, timeout=20, tick=None, stop=None):
        self.child = subprocess.Popen(
            [sys.executable, "-I", self.script, mode] + [str(a) for a in args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True)
        fd = os.open(os.path.join(self.dir, "events.jsonl"),
                     os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        t0 = time.monotonic()
        box = RUN._read_turn(self.child, b"go", None, timeout, fd, tick=tick, stop=stop)
        return box, time.monotonic() - t0


class EndTest(Reader):
    # review 1 F1: while the group is being ended the lane keeps reading stdout, so a child
    # that writes 400 KB on TERM is not blocked, exits by itself, and its result line is read
    def test_a_stopped_child_that_writes_on_term_is_read_to_its_end(self):
        stop = threading.Event()
        threading.Timer(scaled(0.5), stop.set).start()
        box, took = self.turn("term", 20, 20000, timeout=60, stop=stop)
        self.assertLess(took, scaled(3.0))
        self.assertEqual(self.child.returncode, 0)
        self.assertIsNotNone(box["envelope"])
        self.assertFalse(box["timed_out"])

    def test_a_timed_out_child_that_writes_on_term_is_read_to_its_end(self):
        box, took = self.turn("term", 20, 20000, timeout=scaled(0.5))
        self.assertLess(took, scaled(3.0))
        self.assertEqual(self.child.returncode, 0)
        self.assertTrue(box["timed_out"])
        self.assertGreaterEqual(box["lines"], 21)


class QueueTest(Reader):
    def test_a_fast_stream_waits_in_its_pipe_while_a_tick_runs(self):
        # n187: while the first tick sleeps, the lane holds a few reads, not the whole stream
        done = os.path.join(self.dir, "wrote-all")
        seen = []

        def tick():
            if not seen:
                time.sleep(1.5)
                seen.append(os.path.exists(done))
            return 0.0
        # ft1: the deadline is a cap, not what is tested: the read takes about 2.5 s alone and
        # past 20 s under a loaded check (gate jobs 7893, 7946), so it is 300 s, 200 times the
        # tick's stall
        box, _ = self.turn("flood", 200000, done, tick=tick, timeout=300)
        self.assertEqual(seen, [False])
        self.assertEqual((box["lines"], box["bad"]), (200001, 0))
        self.assertIsNotNone(box["envelope"])
        # ft1 R11: the read ended at stdout's end, not at its 300 s cap
        self.assertFalse(box["timed_out"])


class HeldTest(Reader):
    def test_a_held_stdout_ends_with_the_turn_at_its_timeout(self):
        # n191: a process in its own session holds stdout for 30 s, past the turn's timeout
        threads = threading.active_count()
        box, took = self.turn("hold", 30, self.pidfile, timeout=scaled(1.0))
        self.assertLess(took, scaled(3.0))
        self.assertTrue(box["timed_out"])
        self.assertIsNotNone(box["envelope"])
        self.assertEqual(threading.active_count(), threads)

    def test_a_held_stdout_inside_the_timeout_is_still_waited_for(self):
        # today's behaviour kept: inside the timeout the turn waits for stdout's end
        box, took = self.turn("hold", 1.0, self.pidfile, timeout=scaled(20))
        self.assertGreaterEqual(took, 0.9)
        self.assertLess(took, scaled(5.0))
        self.assertFalse(box["timed_out"])


class BadTest(Reader):
    def test_a_long_json_object_line_is_not_bad(self):
        # n198: a valid line longer than two pieces is kept, never parsed, not counted in `bad`
        line = json.dumps({"type": "user", "x": "L" * 1000})
        with mock.patch.object(RUN, "PIECE", 300):
            box, _ = self.turn("long", line)
        self.assertEqual((box["lines"], box["bad"]), (2, 0))
        self.assertIsNotNone(box["envelope"])

    def test_a_long_line_that_is_no_json_object_is_bad(self):
        with mock.patch.object(RUN, "PIECE", 300):
            box, _ = self.turn("long", "x" * 1000)
        self.assertEqual((box["lines"], box["bad"]), (2, 1))


class ClockTest(Reader):
    def test_the_deadline_is_read_just_after_a_tick(self):
        # n204: a call from the first tick to the fifth; the stand-in writes a line each 10 ms
        # while it waits. The turn's own time is one WAKE_SEC (before the call is picked up)
        # under a timeout of 1.6 of them; read between two ticks, the deadline lacks the call's
        # seconds since the last tick and the turn ended `timed_out`
        answer = os.path.join(self.dir, "answer")
        ticks = []

        def tick():
            now = time.monotonic()
            ticks.append(now)
            n = len(ticks)
            if n == 5:
                open(answer, "w").close()
            return now - ticks[-2] if 2 <= n <= 5 else 0.0
        with mock.patch.object(RUN, "WAKE_SEC", scaled(0.5)):
            box, took = self.turn("call", answer, timeout=scaled(0.8), tick=tick)
        self.assertGreaterEqual(len(ticks), 5)
        self.assertFalse(box["timed_out"], took)
        self.assertIsNotNone(box["envelope"])


if __name__ == "__main__":
    unittest.main()
