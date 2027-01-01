#!/usr/bin/python3
"""Row tw12-check: the check tool and the check (rows al21, al21b, al22), the cases no review ran.
Run as `python3 tests/test_tw12_check.py [Class]`. No test starts the real claude: the turn is
al22's stand-in, which plays the helper's calls through the lane's `tick`, every repo a
throwaway, every key made up. Stdlib, 3.9.

- n203: a `check.end`'s `seconds` are the command's own, never the view's time before it.
- n186, left: a path the turn writes while a call's commands run is read as the check's, so the
  after-turn check runs once with it unscreened; the settle after that check screens it, so it
  reaches the branch only screened and a refused one never does.
- n185: a turn ending `timeout` after a call and a stop after a call read as with no tool; 20
  calls each cut by the call's whole (patched) bound, then the 21st refused; a call that waits for a place
  most of its bound still answers inside it; a socket planted as a request is refused at once.
"""
import contextlib
import os
import shutil
import signal
import socket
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
import test_al22_check_tool as al22  # noqa: E402  (its stand-in turn and its writers' world)
from apilane import checktool as CT  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import verify as V  # noqa: E402

sh, put, al21b = al22.sh, al22.put, al22.al21b
TOOLREC, NOTOOL = al22.TOOLREC, al22.NOTOOL


# -- n203: the seconds of a `check.end` -----------------------------------------------------------
class _Ctx(object):
    def __init__(self):
        self.events = []

    def event(self, name, **f):
        self.events.append((name, f))


class TellerTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0        # the teller's clock, moved by the view alone
        clock = types.SimpleNamespace(**dict(vars(time), monotonic=lambda: self.now))
        patch = mock.patch.object(V, "time", clock)
        patch.start()
        self.addCleanup(patch.stop)

    def look(self, argv):
        self.now += 0.6

    def test_a_slow_view_adds_nothing_to_the_commands_seconds(self):
        ctx = _Ctx()
        started, _told, raised = V.teller(ctx, "/nonexistent-run", 1, self.look)
        started(1, ["a"])
        started(2, ["b"])      # command 1 ended at once, after its view's 0.6 s
        ends = [f for n, f in ctx.events if n == "check.end"]
        self.assertEqual(len(ends), 1, ctx.events)
        self.assertLess(ends[0]["seconds"], 0.3, ends)

    def test_a_slow_view_that_raises_adds_nothing_to_the_commands_seconds(self):
        ctx = _Ctx()

        def view(argv):
            self.look(argv)
            raise RuntimeError("view")
        started, _told, raised = V.teller(ctx, "/nonexistent-run", 1, view)
        with self.assertRaises(RuntimeError):
            started(1, ["a"])
        raised()
        ends = [f for n, f in ctx.events if n == "check.end"]
        self.assertEqual(len(ends), 1, ctx.events)
        self.assertLess(ends[0]["seconds"], 0.3, ends)


# -- n186: a path the turn writes while a call's commands run -----------------------------------
class ParallelTest(al22.Tool):
    """The lane cannot tell a write of the turn during a call from the call's commands' own, so
    such a path is held out of the helper's commit; the settle after the after-turn check screens
    it, so it reaches the branch only screened, and a refused one never does."""

    def parallel(self, name, body):
        """(record, verify, the branch's files) of a turn that writes `ok.txt`, then `name` while
        its one call's command runs."""
        def script(h, n, turn):
            if turn > 1:
                return
            put(h.tree, "ok.txt")
            t = threading.Thread(target=during, args=(h.tree,), daemon=True)
            t.start()
            self.assertIn("exit 0", h.ask([0])["text"])
            t.join()
        began, wrote = os.path.join(self.root, "began"), os.path.join(self.root, "wrote")

        def during(tree):       # the turn's write, once the command has begun
            end = time.monotonic() + scaled(8)
            while not os.path.exists(began) and time.monotonic() < end:
                time.sleep(0.02)
            put(tree, name, body)
            put(self.root, "wrote")
        # the command ends once the write is there; one that never comes is its exit 1
        cmd = sh("touch '%s'; i=0; while [ ! -e '%s' ] && [ $i -lt %d ]; do sleep 0.05; "
                 "i=$((i+1)); done; test -e '%s'" % (began, wrote, int(scaled(160)), wrote))
        ws, _res = self.tool({"commands": [cmd], "rounds": 1}, script)
        files = self.git("ls-tree", "-r", "--name-only", "c1").split()
        return ws[0], ws[0]["verify"], files

    def test_a_clean_path_written_during_a_call_is_committed_by_the_checks_settle(self):
        w, v, files = self.parallel("Makefile", "all:\n\ttrue\n")
        self.assertEqual((w["commit"], w["paths"], v["proof"]),
                         ("ok", ["Makefile", "ok.txt"], "verified"), w)
        self.assertIn("Makefile", files)
        self.assertEqual(v["rounds"], 2, v)     # today's: the settle after the check commits it

    def test_a_gated_path_written_during_a_call_never_reaches_the_branch(self):
        w, v, files = self.parallel(al21b.GATED, "x\n")
        self.assertTrue(w["commit"].startswith("refused:"), w)
        self.assertNotIn(al21b.GATED, files)
        self.assertIn("ok.txt", files)
        self.assertEqual(v["why"], "check-wrote:%s" % w["commit"].split(":", 1)[1], v)


# -- n185: the tool's cases no review ran ------------------------------------------------------
@contextlib.contextmanager
def fast(limit, answer=0.3):
    """The call's bound at `limit` s, the runner's grace and the answer's write cut small."""
    with mock.patch.object(CT, "LIMIT_SEC", limit), mock.patch.object(RUN, "GRACE_SEC", 0.1), \
            mock.patch.object(V, "ANSWER_SEC", answer):
        yield


class EndTest(al22.Tool):
    def as_with_no_tool(self, script, **kw):
        got = []
        for rec, job in ((TOOLREC, "c1"), (NOTOOL, "c2")):
            ws, _res = self.tool({"commands": [["true"]], "rounds": 1}, script, rec=rec, id=job,
                                **kw)
            v = dict(ws[0]["verify"])
            got.append((ws[0]["state"], ws[0]["commit"], ws[0]["paths"], v.get("proof"),
                        v.get("why"), v.get("rounds"),
                        [l.split(": ", 1)[1] for l in self.log(job)]))
        self.assertEqual(got[0], got[1], got)
        return got[0]

    def test_a_turn_ending_timeout_after_a_call_reads_as_with_no_tool(self):
        def script(h, n, turn):
            put(h.tree, "ok.txt")
            if "tick" in h.k:
                self.assertIn("exit 0", h.ask()["text"])
        st = self.as_with_no_tool(script, state="timeout")
        self.assertEqual(st[:3], ("timeout", "ok", ["ok.txt"]), st)

    def test_a_stop_after_a_call_reads_as_with_no_tool_and_leaves_no_process(self):
        tag = "sleep 135.%d" % os.getpid()

        def script(h, n, turn):
            put(h.tree, "ok.txt")
            if "tick" in h.k:
                self.assertIn("exit 0", h.ask([0])["text"])
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.3)
        got = []
        for rec, job in ((TOOLREC, "c1"), (NOTOOL, "c2")):
            t0 = time.monotonic()
            ws, _res = self.tool({"commands": [["true"], sh(tag)], "rounds": 1}, script,
                                rec=rec, id=job)
            self.assertLess(time.monotonic() - t0, scaled(20))
            v = ws[0]["verify"]
            got.append((ws[0]["commit"], ws[0]["paths"], v.get("why"),
                        [l.split(": ", 1)[1] for l in self.log(job)]))
        self.assertEqual(got[0], got[1], got)
        self.assertEqual(got[0][2], "stopped", got)
        self.assertEqual(al21b._sleepers(tag), [])


class BoundTest(al22.Tool):
    def test_twenty_calls_each_cut_by_the_whole_bound_then_the_21st_is_refused(self):
        """n185 at a patched bound: each call's cap is `scaled(3.0)` s, not the real `LIMIT_SEC` (540),
        and each command's wall is `int` of what is left. The count of 20 and the 21st's
        refusal are exact; the real bound is not covered here, only by a gate-length run (n265)."""
        texts, secs = [], []

        def script(h, n, turn):
            if turn > 1:
                return
            put(h.tree, "ok.txt")
            for _ in range(CT.CALLS + 1):
                t0 = time.monotonic()
                a = h.ask([0], wait=scaled(10))
                secs.append(time.monotonic() - t0)
                texts.append((a or {}).get("text", "no answer"))
            put(self.root, "turn-over")       # the after-turn run passes at once
        cmd = sh("test -f '%s' && exit 0; sleep 30" % os.path.join(self.root, "turn-over"))
        # what is left of each call's cap past what is kept back is the command's wall of 1 s and
        # `scaled(0.9)` for the call's own steps before it (at factor 1: 3 s, 1.1 s kept back); a
        # wall sized from the call's cap alone would answer past the bound
        limit = scaled(3.0)
        with fast(limit, answer=limit - 0.2 - 1 - scaled(0.9)):
            ws, _res = self.tool({"commands": [cmd], "rounds": 1, "wall_sec": int(scaled(8))},
                                 script)
        self.assertEqual(len(texts), CT.CALLS + 1, texts)
        for t in texts[:CT.CALLS]:
            self.assertIn("cut because the call's time ran out", t)
        self.assertEqual(texts[-1], "refused: bound: %d calls a turn" % CT.CALLS)
        # review 1 N1: the median holds the bound whatever one host-wide stall adds to a call,
        # and no call runs unbounded
        calls = sorted(secs[:CT.CALLS])
        self.assertLess(calls[len(calls) // 2], limit, secs)
        self.assertLess(calls[-1], 3 * limit, secs)
        self.assertEqual((ws[0]["verify"]["proof"], ws[0]["verify"]["tool_calls"]),
                         ("verified", CT.CALLS + 1), ws[0]["verify"])


class PlaceTest(al22.Tool):
    def test_a_call_that_waits_most_of_its_bound_for_a_place_answers_inside_it(self):
        """At a patched 5 s cap and a 10 s `BUSY_SEC`: the second call waits about 2.5 s for its
        place, then is cut inside its cap. Its upper check keeps about 1.3 s of margin, and the
        real 540 s cap and 120 s `BUSY_SEC` are not covered here (n265)."""
        held, over = os.path.join(self.root, "held"), os.path.join(self.root, "over")
        got = {}

        def script(h, n, turn):
            if turn > 1:
                return
            put(h.tree, "ok.txt")
            if n == 1:     # the turn lasts until the second call has its answer
                got[1] = h.ask([0])
                end = time.monotonic() + scaled(20)
                while not os.path.exists(over) and time.monotonic() < end:
                    time.sleep(0.02)
                return
            end = time.monotonic() + scaled(20)
            while not os.path.exists(held) and time.monotonic() < end:
                time.sleep(0.02)
            t0 = time.monotonic()
            got[2] = h.ask([1], wait=20)
            got["sec"] = time.monotonic() - t0
            put(self.root, "over")
        hold = sh("test -f '%s' && exit 0; touch '%s'; sleep 2.5" % (held, held))
        long_ = sh("test -f '%s' && exit 0; sleep 30" % over)
        with mock.patch.object(CT, "BUSY_SEC", 10), fast(5):
            self.tool({"commands": [hold, long_], "jobs": 1, "rounds": 1, "wall_sec": 8},
                      script, shards=2)
        self.assertIn("exit 0", got[1]["text"])
        self.assertIn("cut because the call's time ran out", got[2]["text"])
        self.assertGreater(got["sec"], 2.0, got)
        self.assertLess(got["sec"], 5.0, got)


class SocketTest(unittest.TestCase):
    def test_a_socket_planted_as_a_request_is_refused_at_once_as_a_fifo_is(self):
        # review 1 N7: an AF_UNIX path holds 104 bytes on macOS; a long TMPDIR takes /tmp
        run = tempfile.mkdtemp(prefix="tw12-", dir=None if len(tempfile.gettempdir()) < 60
                               else "/tmp")
        self.addCleanup(shutil.rmtree, run, True)
        ran = []
        serve = CT.Serve(run_dir=run, shown=["a"], cap_sec=5, python=al22.PY,
                         work=lambda idx, stop, n, *a: (ran.append(idx), ("ran", False))[1])
        serve.turn()
        self.addCleanup(serve.close)
        folder = os.path.join(run, CT.FOLDER)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(s.close)
        s.bind(os.path.join(folder, "request-1.json"))
        s.listen(1)
        t0, got = time.monotonic(), None
        while got is None and time.monotonic() - t0 < scaled(5):
            serve.tick()
            got = al22.response(folder, 1)
            time.sleep(0.02)
        self.assertIsNotNone(got)
        self.assertIn("refused: request", got["text"])
        self.assertLess(time.monotonic() - t0, scaled(2))
        self.assertEqual(ran, [])
        al22.request(folder, 2, [0])
        t0, got = time.monotonic(), None
        while got is None and time.monotonic() - t0 < scaled(5):
            serve.tick()
            got = al22.response(folder, 2)
            time.sleep(0.02)
        # as after a link or a FIFO: the refused file takes no number, and nothing ran
        self.assertEqual((got or {}).get("text"), "refused: number: the lane expects request 1")
        self.assertEqual(ran, [])


if __name__ == "__main__":
    unittest.main()
