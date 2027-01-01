#!/usr/bin/python3
"""Row tw2-checktool: four defects of the in-turn check tool (`apilane.checktool`, row al22).
Run as `python3 tests/test_tw2_checktool.py [Class]`. No test starts the real claude: the server
is the lane's own body run by this interpreter's system twin, every folder a throwaway. Stdlib,
3.9.

- n178: a tick reads only the request numbers of its window, never the folder's whole list, so
  junk requests neither slow it nor leave a response each.
- n179: a `notifications/cancelled` for a call reaches the lane: a call it runs is ended and never
  answered, and a request it has not read yet never runs and is not one of the 20.
- n181: valid JSON that is no object is answered -32600; a blank line is answered -32700.
- n184: a request refused for a repeated index is not one of the turn's 20 calls.
"""
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al22_check_tool as al22  # noqa: E402  (its server, request and response helpers)
from apilane import run as RUN  # noqa: E402

CT, PY, request, response, put = al22.CT, al22.PY, al22.request, al22.response, al22.put


class Server(object):
    """The lane's server body from a config, spoken to over its pipes."""

    def __init__(self, test, conf):
        s = conf["mcpServers"]["lane"]
        self.proc = subprocess.Popen([s["command"]] + s["args"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, env={})
        self.buf = b""      # n346: the bytes read past the last line heard
        test.addCleanup(self.stop)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.proc.stdin.close()
        self.proc.stdout.close()

    def raw(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def say(self, obj):
        self.raw((json.dumps(obj) + "\n").encode())

    def hear(self, sec=10):
        """n346: the next line, from this reader's own buffer, filled by `os.read` past Python's
        buffer, so the second of two lines in one write is heard too."""
        end = time.monotonic() + sec
        while b"\n" not in self.buf:
            r, _w, _x = select.select([self.proc.stdout], [], [], max(0, end - time.monotonic()))
            got = os.read(self.proc.stdout.fileno(), 65536) if r else None
            if not got:
                raise AssertionError("the server said nothing in %s s" % sec)
            self.buf += got
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def quiet(self, sec=0.5):
        """No line held, whole or partial (n359: a partial line is a line begun), and none
        arrives in `sec` seconds."""
        return not self.buf and not select.select([self.proc.stdout], [], [], sec)[0]


def wait_for(cond, sec=10):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Lane(unittest.TestCase):
    def setUp(self):
        self.run = tempfile.mkdtemp(prefix="tw2-serve-")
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

    def live(self, own_ms=None):
        """The real server on this lane's folder, with the lane ticking on a thread."""
        conf = CT.config(python=PY, tool_dir=os.path.realpath(self.dir), shown=["a", "b"],
                         cap_sec=5, own_ms=own_ms)
        srv = Server(self, conf)
        halt = threading.Event()

        def ticks():
            while not halt.is_set():
                self.serve.tick()
                time.sleep(0.05)
        t = threading.Thread(target=ticks, daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(halt.set)
        return srv

    def call(self, srv, rid, commands, sec=10):
        """(seconds, text) of one `tools/call` through the real server."""
        srv.say({"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                 "params": {"name": "check", "arguments": {"commands": commands}}})
        t0 = time.monotonic()
        got = srv.hear(sec)
        return time.monotonic() - t0, got["result"]["content"][0]["text"]

    def test_large_response_survives_short_reads_and_pipe_writes(self):
        payload = "x" * (192 * 1024) + " last line"
        self.serve.work = lambda *args: (payload, False)
        short = """import os
read, write = os.read, os.write
os.read = lambda fd, size: read(fd, min(1021, size))
os.write = lambda fd, data: write(fd, data[:997 if fd == 1 else 17])
"""
        with mock.patch.object(CT, "SERVER", short + CT.SERVER):
            server = self.live(own_ms=5000)
        self.assertEqual(self.call(server, 5, [0])[1], payload)

    def test_failed_turn_releases_open_directory(self):
        self.serve.close()
        opened = []
        real_open = os.open

        def record(path, *args, **kwargs):
            fd = real_open(path, *args, **kwargs)
            if path == self.dir:
                opened.append(fd)
            return fd

        with mock.patch.object(os, "open", record), mock.patch.object(RUN, "write_json", side_effect=OSError):
            with self.assertRaises(OSError):
                self.serve.turn()
        self.assertIsNone(self.serve.fd)
        with self.assertRaises(OSError):
            os.fstat(opened[-1])

    def test_failed_answer_leaves_no_temporary(self):
        with mock.patch.object(os, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                CT.write_at(self.serve.fd, "response-1.json", b"answer")
        self.assertEqual(os.listdir(self.dir), [])

    def blocking(self):
        """A work that runs until its stop is set; (started, ended) events."""
        go, done = threading.Event(), threading.Event()

        def work(idx, stop, n, *a):
            self.ran.append(idx)
            go.set()
            while not stop.is_set():
                time.sleep(0.02)
            done.set()
            return ("ended", True)
        self.serve.work = work
        return go, done


class TransportTest(Lane):
    def test_large_response_survives_short_reads_and_pipe_writes(self):
        payload = "x" * (192 * 1024) + " last line"
        self.serve.work = lambda *args: (payload, False)
        short = """import os
read, write = os.read, os.write
os.read = lambda fd, size: read(fd, min(1021, size))
os.write = lambda fd, data: write(fd, data[:997 if fd == 1 else 17])
"""
        with mock.patch.object(CT, "SERVER", short + CT.SERVER):
            server = self.live(own_ms=5000)
        self.assertEqual(self.call(server, 5, [0])[1], payload)

    def test_failed_turn_releases_open_directory(self):
        self.serve.close()
        opened = []
        real_open = os.open

        def record(path, *args, **kwargs):
            fd = real_open(path, *args, **kwargs)
            if path == self.dir:
                opened.append(fd)
            return fd

        with mock.patch.object(os, "open", record), \
                mock.patch.object(RUN, "write_json", side_effect=OSError):
            with self.assertRaises(OSError):
                self.serve.turn()
        self.assertIsNone(self.serve.fd)
        with self.assertRaises(OSError):
            os.fstat(opened[-1])

    def test_failed_answer_leaves_no_temporary(self):
        with mock.patch.object(os, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                CT.write_at(self.serve.fd, "response-1.json", b"answer")
        self.assertEqual(os.listdir(self.dir), [])

    def test_answer_handles_short_writes_and_request_handles_short_reads(self):
        write, read = os.write, os.read
        data = b"complete"
        with mock.patch.object(os, "write", lambda fd, part: write(fd, part[:2])):
            CT.write_at(self.serve.fd, "answer", data)
        with mock.patch.object(os, "read", lambda fd, n: read(fd, min(n, 2))):
            self.assertEqual(CT.read_at(self.serve.fd, "answer", len(data)), data)

    def test_request_growing_over_the_limit_is_rejected(self):
        CT.write_at(self.serve.fd, "request", b"abcde")
        with mock.patch.object(os, "fstat", return_value=types.SimpleNamespace(
                st_mode=0o100600, st_size=4)):
            self.assertIsNone(CT.read_at(self.serve.fd, "request", 4))

    def test_failed_request_rename_removes_staging_file(self):
        os.mkdir(os.path.join(self.dir, "request-1.json"))
        conf = CT.config(python=PY, tool_dir=self.dir, shown=["a"], cap_sec=5)
        srv = Server(self, conf)
        self.assertIn("refused:", self.call(srv, 1, [0])[1])
        self.assertEqual(os.listdir(self.dir), ["request-1.json"])


# -- n184 --------------------------------------------------------------------------------------
class CountTest(Lane):
    def test_a_repeated_index_is_refused_and_not_counted(self):
        request(self.dir, 1, [0, 0])
        self.assertIn("refused: request: an index repeats", self.settle(1)["text"])
        self.assertEqual((self.serve.calls, self.serve.total), (0, 0))

    def test_twenty_calls_run_after_repeats(self):
        for n in range(1, 4):
            request(self.dir, n, [1, 1])
            self.assertIn("an index repeats", self.settle(n)["text"])
        for n in range(4, 4 + CT.CALLS):
            request(self.dir, n, [0])
            self.assertEqual(self.settle(n)["text"], "ran")
            self.serve.thread.join()
        self.assertEqual(len(self.ran), CT.CALLS)
        request(self.dir, 4 + CT.CALLS, [0])
        self.assertIn("refused: bound", self.settle(4 + CT.CALLS)["text"])


# -- n178 --------------------------------------------------------------------------------------
class JunkTest(Lane):
    def test_ten_thousand_junk_requests_neither_slow_a_tick_nor_get_answers(self):
        for n in range(1, 10001):
            with open(os.path.join(self.dir, "request-%d.json" % n), "w") as fh:
                fh.write("junk")
        calls = {}

        def counted(name):
            real = getattr(os, name)

            def call(*a, **k):
                calls[name] = calls.get(name, 0) + 1
                return real(*a, **k)
            return mock.patch.object(os, name, call)
        with counted("listdir"), counted("scandir"), counted("stat"), counted("open"):
            self.serve.tick()
        answers = [x for x in os.listdir(self.dir) if x.startswith("response-")]
        # the tick's work is the window's, whatever the folder holds: no listing, and for each of
        # the window's names one look and at most two opens, the request's and its answer's
        self.assertEqual((calls.get("listdir", 0), calls.get("scandir", 0)), (0, 0), calls)
        self.assertLessEqual(calls["stat"], CT.WINDOW + 1, calls)
        self.assertLessEqual(calls["open"], 2 * (CT.WINDOW + 1), calls)
        self.assertLessEqual(len(answers), CT.WINDOW + 1)
        for n in (1, CT.WINDOW + 1):     # the window's own are answered as at the pin
            self.assertIn("refused: request: not a regular file", response(self.dir, n)["text"])
        self.assertIsNone(response(self.dir, CT.WINDOW + 2))
        self.assertEqual(self.ran, [])

    def test_a_request_far_past_the_window_is_never_read_and_the_next_runs(self):
        request(self.dir, 500, [0])
        request(self.dir, 1, [1])
        self.assertEqual(self.settle(1)["text"], "ran")
        self.serve.thread.join()
        self.serve.tick()
        self.assertIsNone(response(self.dir, 500))
        self.assertEqual(self.ran, [[1]])


# -- n179 --------------------------------------------------------------------------------------
class CancelTest(Lane):
    def cancel(self, n, nonce="n0"):
        put(self.dir, "cancel-%d.json" % n, json.dumps({"n": n, "nonce": nonce}))

    def test_a_cancel_ends_the_running_call_unanswered_and_it_stays_counted(self):
        go, done = self.blocking()
        request(self.dir, 1)
        self.serve.tick()
        self.assertTrue(go.wait(scaled(5)))
        self.cancel(1, "other")       # a cancel without the request's nonce ends nothing
        self.serve.tick()
        self.assertFalse(done.wait(0.3))
        self.cancel(1)
        self.serve.tick()
        self.assertTrue(done.wait(scaled(5)))
        self.serve.thread.join(scaled(5))
        self.assertIsNone(response(self.dir, 1))
        self.assertEqual((self.serve.expected, self.serve.calls), (2, 1))
        self.serve.work = lambda idx, stop, n, *a: (self.ran.append(idx), ("ran", False))[1]
        request(self.dir, 2, [1])
        self.assertEqual(self.settle(2)["text"], "ran")

    def test_a_cancel_before_the_lane_reads_the_request_runs_nothing_and_takes_its_number(self):
        request(self.dir, 1, [0])
        self.cancel(1)
        self.serve.tick()
        self.assertIsNone(response(self.dir, 1))
        self.assertEqual((self.ran, self.serve.expected, self.serve.calls), ([], 2, 0))
        request(self.dir, 2, [1])
        self.assertEqual(self.settle(2)["text"], "ran")
        self.assertEqual((self.ran, self.serve.calls), ([[1]], 1))

    def test_the_server_tells_the_lane_and_the_counts_do_not_drift(self):
        go, done = self.blocking()
        with open(self.k["mcp"]) as fh:
            srv = Server(self, json.load(fh))
        stop = threading.Event()

        def ticks():
            while not stop.is_set():
                self.serve.tick()
                time.sleep(0.05)
        t = threading.Thread(target=ticks, daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(stop.set)
        srv.say({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}})
        srv.hear()
        srv.say({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                 "params": {"name": "check", "arguments": {"commands": [0]}}})
        self.assertTrue(go.wait(scaled(10)))
        srv.say({"jsonrpc": "2.0", "method": "notifications/cancelled",
                 "params": {"requestId": 5, "reason": "timed out"}})
        self.assertTrue(done.wait(scaled(5)))
        self.assertTrue(wait_for(lambda: not self.serve.thread.is_alive()))
        self.assertIsNone(response(self.dir, 1))
        self.serve.work = lambda idx, stop, n, *a: (self.ran.append(idx), ("ran", False))[1]
        srv.say({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                 "params": {"name": "check", "arguments": {"commands": [1]}}})
        got = srv.hear()
        self.assertEqual((got["id"], got["result"]["content"][0]["text"]), (6, "ran"))
        self.assertEqual((self.ran, self.serve.calls), ([[0], [1]], 2))


# -- n204, the pickup half -----------------------------------------------------------------------
class PickupTest(Lane):
    def test_the_wait_before_the_pickup_does_not_count_against_the_turn(self):
        now = [self.serve.last]     # the lane's clock, moved by hand

        def work(idx, stop, n, *a):
            now[0] += 0.1
            return ("ran", False)
        self.serve.clock, self.serve.work = lambda: now[0], work
        spent = self.serve.tick()
        self.assertEqual(spent, 0.0)
        request(self.dir, 1)
        now[0] += 0.5       # the next tick is 0.5 s after the last, the request's write 0.4 s back
        wrote = time.time() - 0.4
        os.utime(os.path.join(self.dir, "request-1.json"), (wrote, wrote))
        spent += self.serve.tick()
        self.serve.thread.join()
        self.assertIsNotNone(response(self.dir, 1))
        now[0] += 5         # the call has ended: these seconds are the turn's own
        spent += self.serve.tick()
        self.assertGreater(spent, 0.45)     # the 0.4 s wait and the 0.1 s call
        self.assertLess(spent, 0.65)        # never more than the time since the tick before
        self.assertEqual(self.serve.tick(), 0.0)


    def test_the_pickup_tick_itself_returns_the_wait(self):     # review 1 F1
        self.serve.tick()
        request(self.dir, 1)
        time.sleep(0.3)
        self.assertGreater(self.serve.tick(), 0.25)

    def test_a_deadline_between_the_write_and_the_pickup_is_moved_by_the_wait(self):
        # Wait for the atomic rename before starting _read_turn. Its first two reads set the
        # deadline (+1.2) and last_tick. The wait calculation and due check then see +1.3.
        d, start = self.dir, self.serve.last
        asked = os.path.join(d, "request-1.json")
        reads, ticks = 0, []

        def clock():
            nonlocal reads
            reads += 1
            return start if reads <= 2 else start + 1.3

        def tick():
            # Record before the scan reads the clock. _read_turn catches tick exceptions.
            count = reads
            credit = self.serve.tick()
            ticks.append((count, credit))
            return credit

        # The request waited half a second. The instant worker adds no time.
        fake = types.SimpleNamespace(**dict(
            vars(time), monotonic=clock, time=lambda: os.stat(asked).st_mtime + 0.5))
        self.serve.clock = clock
        script = ('cd "$1" || exit 1; '
                  "printf '{\"n\": 1, \"nonce\": \"x\"}' > .r; mv .r request-1.json; "
                  "i=0; while [ ! -f response-1.json ] && [ $i -lt 100 ]; "
                  "do sleep 0.05; i=$((i+1)); done; [ -f response-1.json ] && echo done")
        with mock.patch.object(RUN, "time", fake), mock.patch.object(CT, "time", fake):
            out, _err, cut = al22.read_turn(["/bin/sh", "-c", script, "sh", d], b"x", 1.2,
                                            tick=tick, ready=asked)
        self.assertEqual((cut, out, self.serve.total), (False, b"done\n", 1))
        self.assertEqual(ticks, [(4, 0.5)])
        self.assertEqual(response(d, 1)["text"], "ran")


# -- review 1 F2 and N1 --------------------------------------------------------------------------
class StepTest(Lane):
    def test_an_oversize_call_is_refused_at_once_and_the_numbering_stays_in_step(self):
        srv = self.live(own_ms=4000)
        secs, text = self.call(srv, 1, [0] * 1500)
        self.assertLess(secs, scaled(2))
        self.assertEqual(text, "refused: request: over %d bytes; nothing ran" % CT.CAP)
        for rid in range(2, CT.CALLS + 5):  # past the window and the bound: each at once
            secs, text = self.call(srv, rid, [1])
            want = "ran" if rid <= CT.CALLS + 1 else "refused: bound: %d calls a turn" % CT.CALLS
            self.assertEqual((rid, text), (rid, want))
            self.assertLess(secs, scaled(2))
            self.assertTrue(wait_for(lambda: not self.serve.thread.is_alive()))
        self.assertEqual(self.serve.expected, CT.CALLS + 4)

    def test_a_request_the_server_could_not_write_takes_no_number(self):
        srv = self.live(own_ms=4000)
        os.chmod(self.dir, 0o500)
        try:
            secs, text = self.call(srv, 1, [0])
        finally:
            os.chmod(self.dir, 0o700)
        self.assertTrue(text.startswith("refused: the lane's folder"), text)
        secs, text = self.call(srv, 2, [0])
        self.assertEqual((text, self.serve.expected), ("ran", 2))
        self.assertLess(secs, scaled(2))

    def test_a_call_while_a_cancelled_one_is_ended_is_told_to_call_again_shortly(self):
        go, done = threading.Event(), threading.Event()

        def work(idx, stop, n, *a):
            go.set()
            while not stop.is_set():
                time.sleep(0.02)
            time.sleep(1)       # the group's TERM grace
            done.set()
            return None
        self.serve.work = work
        request(self.dir, 1)
        self.serve.tick()
        self.assertTrue(go.wait(scaled(5)))
        put(self.dir, "cancel-1.json", json.dumps({"n": 1, "nonce": "n0"}))
        self.serve.tick()
        request(self.dir, 2)
        self.serve.tick()
        self.assertEqual(response(self.dir, 2)["text"], "refused: busy: a cancelled check of "
                         "yours is being ended; call again shortly")
        self.assertTrue(done.wait(scaled(5)))


# -- n181 --------------------------------------------------------------------------------------
class RpcTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tw2-server-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.srv = Server(self, CT.config(python=PY, tool_dir=self.dir, shown=["make test"],
                                          cap_sec=5))

    def code(self, data):
        self.srv.raw(data)
        got = self.srv.hear()
        return got["id"], got["error"]["code"]

    def test_valid_json_that_is_no_object_is_invalid_request(self):
        self.assertEqual(self.code(b"[1, 2]\n"), (None, -32600))
        self.assertEqual(self.code(b'"ping"\n'), (None, -32600))
        self.assertEqual(self.code(b"[]\n"), (None, -32600))

    def test_a_line_that_is_no_json_and_a_blank_line_are_parse_errors(self):
        self.assertEqual(self.code(b"{nope\n"), (None, -32700))
        self.assertEqual(self.code(b"\n"), (None, -32700))
        self.srv.say({"jsonrpc": "2.0", "id": 3, "method": "ping"})
        self.assertEqual(self.srv.hear()["id"], 3)


if __name__ == "__main__":
    unittest.main()
