"""rr2-service-process: the process for one service session (R1 to R6, R8).

The policy (delivery, the restart's guards, the stop's order) runs through the seam with a
made clock and made children, the stream host's fixtures replayed. The process layer runs
`tests/stand_in_child.py`, never `claude`; each test ends the processes it started and
asserts none is left.
"""

import errno
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentik_runner import service as sv  # noqa: E402
from agentik_runner import stream_host as sh  # noqa: E402
from agentik_runner.stream_host import ServiceConfig  # noqa: E402
from _timing import scaled  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "stream_host")
STAND_IN = os.path.join(HERE, "stand_in_child.py")
SID = "0b7e5a1c-2f3d-4e5a-9b1c-00000000c0de"
T0 = 1_800_000_000.0
STARTER = {"PATH": "/usr/bin:/bin", "DEMO_VAR": "kept", "CLAUDE_SESSION_DEPTH": "1", "RELAY_ROW": "demo-row",
           "CLAUDE_CODE_ENTRYPOINT": "cli"}


def made_uuid(n):
    return "00000000-0000-4000-8000-%012d" % n


def line(obj):
    return (json.dumps(obj) + "\n").encode()


INIT = line({"type": "system", "subtype": "init", "session_id": SID})
HOOK = line({"type": "system", "subtype": "hook_started", "hook_event": "PreToolUse", "hook_name": "PreToolUse"})
CHECKPOINT = line({"type": "system", "subtype": "hook_response", "hook_event": "Stop",
                   "output": json.dumps({"systemMessage": "CHECKPOINT: 75% context; land the act"})})
EXIT = line({"type": "system", "subtype": "hook_response", "hook_event": "Stop", "output": "EXIT: the budget is spent"})


def result(self_started=False, cost=0.01):
    obj = {"type": "result", "subtype": "success", "total_cost_usd": cost}
    if self_started:
        obj["origin"] = {"kind": "task-notification"}
    return line(obj)


def wake(uuid="00000000-0000-4000-8000-0000000000aa"):
    return line({"type": "command_lifecycle", "command_uuid": uuid, "state": "started", "wakeup_source": "loop_wakeup"})


ANSWER = INIT + result()


class Child:
    """A made child: `segments[0]` at its start, `segments[k]` after its k-th message line;
    `later` holds (time, bytes) released once the clock reaches the time."""

    def __init__(self, fx, argv, env, cwd, stderr_path, segments=(b"",), later=(), ignore=(), exit_after=None,
                 group=()):
        self.fx, self.argv, self.env, self.cwd, self.stderr_path = fx, argv, env, cwd, stderr_path
        self.group = list(group)          # the child's own children in its group: "ignore-term" or "dies"
        self.pid = 4000 + len(fx.children)
        self.sid = next(a.split("=", 1)[1] for a in argv if a.startswith("--session-id="))
        self.segments, self.later, self.ignore, self.exit_after = list(segments), list(later), set(ignore), exit_after
        self.out = bytearray(self.segments[0] if self.segments else b"")
        self.written = bytearray()
        self.lines = []
        self.rc = None
        self.input_closed = False
        self.signals = []
        self.wrote = bytearray(self.out)

    def emit(self, data):
        self.out += data
        self.wrote += data

    def take(self, data):
        self.written += data
        while b"\n" in self.written:
            one, _, rest = bytes(self.written).partition(b"\n")
            self.written = bytearray(rest)
            self.lines.append(json.loads(one)["message"]["content"])
            k = len(self.lines)
            if k < len(self.segments):
                self.emit(self.segments[k])
            if self.exit_after is not None and k == self.exit_after[0]:
                self.rc = self.exit_after[1]

    def tick(self):
        for at, data in list(self.later):
            if self.fx.t >= at:
                self.later.remove((at, data))
                self.emit(data)


class Fake(sv.ServiceEffects):
    """The seam with a made clock and made children; the files are real, in a temp folder."""

    def __init__(self, factory=None, **child):
        self.t = T0
        self.children = []
        self.child = factory or child
        self.n = 0
        self.handler = None
        self.untrapped = None
        self.unreadable = False

    def now(self):
        return self.t

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    def uuid(self):
        self.n += 1
        return made_uuid(self.n)

    def environ(self):
        return dict(STARTER)

    def start(self, argv, env, cwd, stderr_path):
        kw = self.child(len(self.children)) if callable(self.child) else self.child
        c = Child(self, argv, env, cwd, stderr_path, **kw)
        self.children.append(c)
        return c

    def read(self, proc, timeout):
        proc.tick()
        if proc.out:
            data = bytes(proc.out)
            proc.out.clear()
            return data
        if proc.rc is not None:
            return b""
        self.t += timeout
        proc.tick()
        return None

    def write(self, proc, data):
        if proc.input_closed or proc.rc is not None:
            return None
        proc.take(data)
        return len(data)

    def close_input(self, proc):
        proc.input_closed = True
        if "eof" not in proc.ignore and proc.rc is None:
            proc.rc = 0

    def poll(self, proc):
        return proc.rc

    def wait(self, proc, timeout):
        if proc.rc is None:
            self.t += timeout
        return proc.rc

    def send(self, proc, sig):
        proc.signals.append((self.t, sig))
        if "term" not in proc.ignore and proc.rc is None:
            proc.rc = -sig

    def kill_group(self, proc, sig):
        proc.signals.append((self.t, "group", sig))
        if proc.rc is None:
            proc.rc = -sig
        proc.group = [m for m in proc.group if m == "ignore-term" and sig != signal.SIGKILL]

    def group_alive(self, proc):
        return proc.rc is None or bool(proc.group)

    def release(self, proc):
        pass

    def trap(self, handler):
        self.handler = handler
        return "previous"

    def untrap(self, previous):
        self.untrapped = previous

    def record_tail(self, path, previous):
        if self.unreadable and path.endswith(sv.RECORD):
            raise PermissionError(13, "made unreadable", path)
        return super().record_tail(path, previous)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rr2-")
        self.home = os.path.join(self.tmp, "home")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def settings(self, **kw):
        base = dict(host=ServiceConfig(session_id=SID, model="made-model", allowed_tools=["Read"]),
                    cwd=self.tmp, home=self.home, prompt="read the page", poll=1.0)
        base.update(kw)
        return sv.ServiceSettings(**base)

    def service(self, fx, work=None, until=None, passes=None, hold=None, trap=False, **kw):
        """A service whose stop gives `done` once `until(svc)` holds or after `passes` passes."""
        self.passes = 0

        def stop():
            self.passes += 1
            if self.passes > 100000:
                return "runaway"
            if passes is not None and self.passes > passes:
                return "done"
            if until is not None and until(svc):
                return "done"
            return None
        svc = sv.Service(self.settings(**kw), work or (lambda: []), hold=hold, stop=stop, effects=fx, trap=trap)
        return svc

    def record(self, kind=None):
        path = os.path.join(self.home, sv.RECORD)
        out = []
        if os.path.exists(path):
            with open(path) as f:
                out = [json.loads(x) for x in f]
        return [r for r in out if kind is None or r["kind"] == kind]

    def state(self):
        with open(os.path.join(self.home, sv.STATE)) as f:
            return json.load(f)


class StartTest(Base):
    def test_the_start_through_the_seam(self):
        fx = Fake(segments=[b"", ANSWER])
        svc = self.service(fx, until=lambda s: s.inited and s.count == 0)
        self.assertEqual(svc.run(), sv.Outcome("done", 0))
        (c,) = fx.children
        host = self.settings().host
        self.assertEqual(c.argv, sh.argv(host))
        self.assertEqual(c.env, sh.environment(STARTER, host))
        for name in ("CLAUDE_SESSION_DEPTH", "RELAY_ROW", "CLAUDE_CODE_ENTRYPOINT"):
            self.assertNotIn(name, c.env)
        self.assertEqual((c.env["DEMO_VAR"], c.env["CLAUDE_SESSION_SERVICE"]), ("kept", SID))
        self.assertEqual((c.cwd, c.stderr_path), (self.tmp, os.path.join(self.home, SID + ".stderr")))
        self.assertEqual(c.lines, ["read the page"])
        self.assertEqual(self.record("start")[0]["predecessor"], None)

    def test_a_configuration_with_no_prompt_or_a_bad_guard_is_refused(self):
        for kw in (dict(prompt=""), dict(prompt=None), dict(floor=-1), dict(cap=0), dict(poll=0), dict(cwd="")):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                sv.Service(self.settings(**kw), lambda: [])


class HomeTest(Base):
    def test_failed_snapshot_is_retried_even_without_a_state_change(self):
        fx = Fake()
        svc = self.service(fx)
        os.makedirs(self.home)
        svc._set("starting")
        with patch.object(fx, "replace", side_effect=OSError(errno.ENOSPC, "full")):
            svc._set("idle")
        self.assertEqual(self.state()["state"], "starting")
        self.assertEqual(svc.faults, 1)
        svc._set("idle")
        self.assertEqual(self.state()["state"], "idle")

    def test_failed_sync_leaves_only_previous_snapshot(self):
        fx = Fake()
        os.makedirs(self.home)
        path = os.path.join(self.home, sv.STATE)
        fx.replace(path, b"old")
        with patch.object(sv.os, "fsync", side_effect=OSError(errno.ENOSPC, "full")):
            with self.assertRaises(OSError):
                fx.replace(path, b"new")
        self.assertEqual(os.listdir(self.home), [sv.STATE])
        self.assertEqual(fx.read_text(path), "old")

    def test_stream_write_failure_still_processes_answer(self):
        fx = Fake(segments=[b"", ANSWER])
        svc = self.service(fx, until=lambda s: s.inited and not s.count)
        with patch.object(fx, "append", side_effect=OSError(errno.ENOSPC, "full")):
            self.assertEqual(svc.run(), sv.Outcome("done", 0))
        self.assertEqual(svc.faults, 1)
        self.assertEqual(len(self.record("turn_end")), 1)

    def test_the_state_is_replaced_whole(self):
        fx = sv.ServiceEffects()
        os.makedirs(self.home)
        path = os.path.join(self.home, sv.STATE)
        fx.replace(path, b'{"state": "idle"}\n')
        seen = []
        real = os.replace

        def spy(a, b):
            with open(b) as f:
                seen.append(json.load(f))      # the old file, whole, up to the rename
            with open(a) as f:
                seen.append(json.load(f))      # the new one, whole, before it
            real(a, b)
        with patch.object(sv.os, "replace", spy):
            fx.replace(path, b'{"state": "busy"}\n')
        self.assertEqual(seen, [{"state": "idle"}, {"state": "busy"}])
        self.assertEqual(fx.read_text(path), '{"state": "busy"}\n')
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


def segments_of(data):
    """The fixture cut for a made child: the start's lines, then one segment for each
    message, ending at that message's own (not self-started) result."""
    reader = sh.StreamReader()
    lines = data.splitlines(True)
    first = next(i for i, x in enumerate(lines) if b'"UserPromptSubmit"' in x)
    out, cur = [b"".join(lines[:first])], b""
    for x in lines[:first]:
        reader.feed(x)
    for x in lines[first:]:
        cur += x
        if any(e.kind == "turn_end" and not e.data["self_started"] for e in reader.feed(x)):
            out.append(cur)
            cur = b""
    return out, cur


class DeliveryTest(Base):
    def test_b1_replayed_work_asked_only_when_idle(self):
        with open(os.path.join(FIXTURES, "b1.jsonl"), "rb") as f:
            data = f.read()
        segs, rest = segments_of(data)
        self.assertEqual(rest, b"")
        texts = ["text %d" % i for i in range(1, len(segs) - 1)]
        asked = []

        def work():
            self.assertTrue(svc.inited and svc.count == 0 and svc.armed is None and not svc.out)
            asked.append(fx.t)
            return [texts.pop(0)] if texts else []
        fx = Fake(segments=segs)
        svc = self.service(fx, work=work, until=lambda s: not texts and s.count == 0 and s.inited)
        self.assertEqual(svc.run(), sv.Outcome("done", 0))
        self.assertEqual(fx.children[0].lines, ["read the page"] + ["text %d" % i for i in range(1, len(segs) - 1)])
        ends = self.record("turn_end")
        self.assertEqual(sum(1 for r in ends if r["self_started"]), 2)
        self.assertEqual(len(self.record("message")), len(segs) - 1)
        with open(os.path.join(self.home, SID + ".stream.jsonl"), "rb") as f:
            self.assertEqual(f.read(), data)
        self.assertEqual(self.state()["cost_usd"], 0.018055)

    def test_not_asked_before_init(self):
        asked = []
        fx = Fake(segments=[HOOK, HOOK])      # the prompt is never answered
        self.service(fx, work=lambda: asked.append(1) or [], passes=10).run()
        self.assertEqual(asked, [])
        self.assertEqual(self.state()["state"], "stopped")

    def test_texts_joined_in_order_and_the_rest_following(self):
        big = "b" * (100 * 1024)
        batches = [["one", "two", "three"], [big + "1", big + "2", big + "3"], ["", "kept", 5, "x" * (300 * 1024)]]
        fx = Fake(segments=[b"", ANSWER, ANSWER, ANSWER, ANSWER, ANSWER, ANSWER])
        svc = self.service(fx, work=lambda: batches.pop(0) if batches else [],
                           until=lambda s: not batches and s.count == 0)
        svc.run()
        lines = fx.children[0].lines
        self.assertEqual(lines[1], "one\n\ntwo\n\nthree")
        self.assertEqual(lines[2:4], [big + "1\n\n" + big + "2", big + "3"])
        self.assertEqual(lines[4:], ["kept"])
        msgs = self.record("message")
        self.assertEqual([m["texts"] for m in msgs], [1, 3, 2, 1, 1])
        self.assertEqual(len(msgs[2]["text"]), sv.EXCERPT)
        self.assertEqual(len(self.record("refused")), 3)

    def test_a_self_started_end_does_not_lower_the_count_and_it_never_goes_below_zero(self):
        counts = []
        fx = Fake(segments=[b"", INIT + result(self_started=True)],
                  later=[(T0 + 5, result()), (T0 + 10, result() + result())])
        svc = self.service(fx, passes=20)
        orig = svc._events

        def spy(events):
            orig(events)
            counts.extend(svc.count for e in events if e.kind == "turn_end")
        svc._events = spy
        svc.run()
        self.assertEqual(counts, [1, 0, 0, 0])

    def test_the_overlap_of_a_wake_s_turn_and_a_message_s_turn(self):
        # rr1's N5: whichever result carries the wake's mark, the count is zero after both
        for order in ((wake(), result(), result()), (result(), wake(), result())):
            with self.subTest(order=order):
                shutil.rmtree(self.home, True)
                fx = Fake(segments=[b"", ANSWER, b"".join(order)])
                works = [["x"]]
                svc = self.service(fx, work=lambda: works.pop(0) if works else [],
                                   until=lambda s: len(self.record("turn_end")) == 3)
                svc.run()
                self.assertEqual(svc.count, 0)
                self.assertEqual(sorted(r["self_started"] for r in self.record("turn_end")[1:]), [False, True])


class RestartTest(Base):
    def run_restart(self, signal_line, **kw):
        fx = Fake(lambda n: dict(segments=[b"", ANSWER + signal_line] if n == 0 else [b"", ANSWER]))
        svc = self.service(fx, until=lambda s: len(fx.children) == 2 and s.count == 0 and s.inited, **kw)
        self.assertEqual(svc.run(), sv.Outcome("done", 0))
        return fx, svc

    def test_armed_by_checkpoint_and_by_exit_the_successor(self):
        for signal_line in (CHECKPOINT, EXIT):
            with self.subTest(line=signal_line[-40:]):
                shutil.rmtree(self.home, True)
                fx, svc = self.run_restart(signal_line, floor=0)
                a, b = fx.children
                self.assertEqual(b.sid, made_uuid(1))
                self.assertNotEqual(a.sid, b.sid)
                self.assertEqual(b.lines, ["read the page"])
                self.assertEqual(self.record("start")[1]["predecessor"], SID)
                self.assertEqual(self.record("child_exit")[0], dict(self.record("child_exit")[0], reason="restart", status=0))
                self.assertGreaterEqual(fx.t, T0 + 60)            # the settle time
                for sid in (a.sid, b.sid):
                    self.assertTrue(os.path.exists(os.path.join(self.home, sid + ".stream.jsonl")))
                with open(os.path.join(self.home, b.sid + ".stream.jsonl"), "rb") as f:
                    self.assertEqual(f.read(), ANSWER)

    def held_reasons(self, fx, svc):
        return [r["reason"] for r in self.record("held")]

    def test_not_before_the_count_is_zero(self):
        fx = Fake(segments=[b"", CHECKPOINT], later=[(T0 + 500, ANSWER)], )
        svc = self.service(fx, until=lambda s: len(fx.children) == 2, floor=0, settle=10, init_wait=1000)
        svc.run()
        start2 = self.record("start")[1]["at"]
        self.assertGreaterEqual(start2, T0 + 510)
        self.assertEqual(self.held_reasons(fx, svc)[:2], ["unanswered", "settle"])

    def test_settle_starts_again_at_an_event_after_the_arming(self):
        fx = Fake(segments=[b"", ANSWER + CHECKPOINT], later=[(T0 + 40, HOOK), (T0 + 90, HOOK)])
        svc = self.service(fx, until=lambda s: len(fx.children) == 2, floor=0, settle=60)
        svc.run()
        self.assertGreaterEqual(self.record("start")[1]["at"], T0 + 150)

    def test_hold_holds_and_hold_max_ends_it(self):
        fx = Fake(segments=[b"", ANSWER + CHECKPOINT])
        svc = self.service(fx, until=lambda s: len(fx.children) == 2, floor=0, settle=0,
                           hold=lambda: "helpers busy" if fx.t < T0 + 200 else None)
        svc.run()
        self.assertGreaterEqual(self.record("start")[1]["at"], T0 + 200)
        self.assertEqual(self.record("held")[0]["detail"], "helpers busy")
        fx = Fake(segments=[b"", ANSWER + CHECKPOINT])
        shutil.rmtree(self.home)
        svc = self.service(fx, until=lambda s: len(fx.children) == 2, floor=0, settle=0, hold_max=300,
                           hold=lambda: "helpers busy")
        svc.run()
        self.assertTrue(T0 + 300 <= self.record("start")[1]["at"] < T0 + 310)

    def test_floor_holds_then_passes_with_the_made_clock(self):
        fx = Fake(segments=[b"", ANSWER + CHECKPOINT])
        svc = self.service(fx, until=lambda s: len(fx.children) == 2, floor=600, settle=0)
        svc.run()
        self.assertTrue(T0 + 600 <= self.record("start")[1]["at"] < T0 + 610)
        self.assertEqual(self.held_reasons(fx, svc), ["floor"])


class HeldTest(Base):
    """In each held case the loop still runs after ten passes and the state names why."""

    def seed(self, starts):
        os.makedirs(self.home, mode=0o700)
        with open(os.path.join(self.home, sv.RECORD), "w") as f:
            for at in starts:
                f.write(json.dumps({"at": at, "kind": "start", "session_id": SID}) + "\n")
            f.write("not json, a cut line\n")

    def ten_passes(self, fx, want, **kw):
        seen = []
        svc = self.service(fx, passes=10, **kw)
        orig = svc.stop

        def stop():
            if self.passes == 10:
                seen.append(self.state())
            return orig()
        svc.stop = stop
        self.assertEqual(svc.run().reason, "done")
        self.assertEqual(self.passes, 11)
        self.assertEqual((seen[0]["state"], seen[0]["reason"]), ("held", want))
        return svc

    def test_record_reuses_prefix_and_applies_only_new_lines(self):
        self.seed([T0])
        fx = Fake()
        svc = self.service(fx)
        self.assertEqual(svc._starts(T0), (1, T0))
        with patch.object(sv.json, "loads", wraps=json.loads) as parse:
            self.assertEqual(svc._starts(T0 + sv.DAY), (0, T0))
            parse.assert_not_called()
            svc._record("not_started", session_id=SID)
            self.assertEqual(svc._starts(T0), (0, T0))
            parse.assert_called_once()
        fx.unreadable = True
        self.assertIsNone(svc._starts(T0))

    def test_record_replacement_and_truncation_reset_guard(self):
        self.seed([T0])
        svc = self.service(Fake())
        self.assertEqual(svc._starts(T0), (1, T0))
        path = svc.path(sv.RECORD)
        svc.fx.replace(path, line(dict(kind="start", at=T0 - 1, session_id=SID)) * 2)
        self.assertEqual(svc._starts(T0), (2, T0 - 1))
        with open(path, "w"):
            pass
        self.assertEqual(svc._starts(T0), (0, None))

    def test_at_the_cap_no_start_is_made(self):
        self.seed([T0 - 86000 + 2000 * i for i in range(40)])
        fx = Fake(segments=[b"", ANSWER])
        self.ten_passes(fx, "cap")
        self.assertEqual(fx.children, [])

    def test_under_the_cap_a_start_is_made(self):
        self.seed([T0 - 90000] + [T0 - 86000 + 2000 * i for i in range(39)])
        fx = Fake(segments=[b"", ANSWER])
        self.service(fx, until=lambda s: s.inited).run()
        self.assertEqual(len(fx.children), 1)

    def test_an_unreadable_record_holds_it(self):
        fx = Fake(segments=[b"", ANSWER])
        fx.unreadable = True
        self.ten_passes(fx, "cap")
        self.assertEqual(fx.children, [])

    def test_the_floor_holds_the_first_start_of_a_new_supervisor(self):
        self.seed([T0 - 100])
        fx = Fake(segments=[b"", ANSWER])
        self.ten_passes(fx, "floor")
        self.assertEqual(fx.children, [])

    def test_a_hold_and_an_unanswered_message(self):
        fx = Fake(segments=[b"", ANSWER + CHECKPOINT])
        self.ten_passes(fx, "hold", hold=lambda: "a draft open", floor=0, settle=0)
        self.assertEqual(self.state()["state"], "stopped")
        self.assertEqual(len(fx.children), 1)
        shutil.rmtree(self.home)
        fx = Fake(segments=[b"", CHECKPOINT])
        self.ten_passes(fx, "unanswered", floor=0, settle=0)


class StopTest(Base):
    def test_stop_during_first_reservation_cancels_start(self):
        requests = []

        class Request(Fake):
            def append_line(self, path, data):
                super().append_line(path, data)
                if json.loads(data)["kind"] == "start":
                    requests.append("requested")

        fx = Request()
        service = sv.Service(self.settings(), lambda: [],
                             stop=lambda: requests.pop() if requests else None, effects=fx)
        self.assertEqual(service.run(), sv.Outcome("requested", None))
        self.assertEqual(fx.children, [])
        self.assertEqual(service._starts(fx.now()), (0, T0))
        self.assertEqual([row["session_id"] for row in self.record("not_started")], [SID])
        self.assertEqual(self.record("child_start"), [])
        self.assertEqual(self.record("stop")[0]["reason"], "requested")

    def test_signal_during_launch_preparation_cancels_child(self):
        for restart in (False, True):
            with self.subTest(restart=restart):
                shutil.rmtree(self.home, True)

                class Request(Fake):
                    def environ(self):
                        if bool(self.children) == restart:
                            self.handler(signal.SIGTERM, None)
                        return super().environ()

                fx = Request(segments=[b"", ANSWER + CHECKPOINT])
                service = self.service(fx, trap=True, floor=0, settle=0, passes=20)
                self.assertEqual(service.run(), sv.Outcome("terminated", 0 if restart else None))
                self.assertEqual(len(fx.children), int(restart))
                self.assertEqual(service._starts(fx.now())[0], int(restart))
                self.assertEqual(self.state()["session_id"], SID)
                self.assertEqual(self.state()["reason"], "terminated")
                self.assertEqual([row["session_id"] for row in self.record("not_started")],
                                 [made_uuid(1) if restart else SID])

    def test_signal_while_checking_stop_leaves_delivery_queued(self):
        fx = Fake(later=[(T0 + 1, ANSWER)])

        def stop():
            if service.inited and service.count == 0:
                fx.handler(signal.SIGTERM, None)

        def work():
            # A delivery would leave a fake child waiting forever for another answer.
            self.fail("asked for work after the answer while a stop was due")

        service = sv.Service(self.settings(), work, stop=stop, effects=fx, trap=True)
        self.assertEqual(service.run(), sv.Outcome("terminated", 0))
        self.assertEqual(fx.children[0].lines, ["read the page"])

    def test_stop_during_answer_poll_leaves_queue_and_reason_intact(self):
        reasons, queue = [], ["still queued"]

        class StopDuringRead(Fake):
            def read(self, proc, timeout):
                data = super().read(proc, timeout)
                if data == ANSWER:
                    reasons.append("requested")
                return data

        # The initial prompt also pumps once, before the next loop entry.
        # Deliver the answer in a later poll so the loop-entry check is too early.
        fx = StopDuringRead(later=[(T0 + 1, ANSWER)])
        service = sv.Service(self.settings(), lambda: [queue.pop()],
                             stop=lambda: reasons.pop() if reasons else None, effects=fx)
        self.assertEqual(service.run(), sv.Outcome("requested", 0))
        self.assertEqual(queue, ["still queued"])
        self.assertEqual(fx.children[0].lines, ["read the page"])
        self.assertEqual(self.state()["reason"], "requested")
        self.assertEqual([row["reason"] for row in self.record("stop")], ["requested"])

    def test_stop_during_checkpoint_poll_prevents_restart(self):
        reasons = []

        class Request(Fake):
            def read(self, proc, timeout):
                data = super().read(proc, timeout)
                if data == ANSWER + CHECKPOINT:
                    reasons.append("requested")
                return data

        fx = Request(later=[(T0 + 1, ANSWER + CHECKPOINT)])
        service = sv.Service(self.settings(floor=0, settle=0), lambda: [],
                             stop=lambda: reasons.pop() if reasons else None, effects=fx)
        self.assertEqual(service.run(), sv.Outcome("requested", 0))
        self.assertEqual(len(fx.children), 1)
        self.assertEqual(len(self.record("start")), 1)

    def test_stop_during_predecessor_shutdown_cancels_reserved_successor(self):
        reasons = []

        class Request(Fake):
            def close_input(self, proc):
                super().close_input(proc)
                reasons.append("requested")

        fx = Request(segments=[b"", ANSWER + CHECKPOINT])
        service = sv.Service(self.settings(floor=0, settle=0), lambda: [],
                             stop=lambda: reasons.pop() if reasons else None, effects=fx)
        self.assertEqual(service.run(), sv.Outcome("requested", 0))
        self.assertEqual(len(fx.children), 1)
        self.assertEqual([row["session_id"] for row in self.record("not_started")], [made_uuid(1)])
        self.assertEqual(service._starts(fx.now())[0], 1)
        self.assertEqual(self.state()["reason"], "requested")
        self.assertEqual([row["reason"] for row in self.record("stop")], ["requested"])

    def test_normal_answer_poll_delivers_once(self):
        queue = ["next"]
        fx = Fake(segments=[b"", ANSWER, ANSWER])
        service = self.service(fx, work=lambda: [queue.pop()],
                               until=lambda s: not queue and s.count == 0, passes=10)
        self.assertEqual(service.run(), sv.Outcome("done", 0))
        self.assertEqual(fx.children[0].lines, ["read the page", "next"])

    def test_the_order_end_of_input_sigterm_then_the_group_s_sigkill(self):
        for ignore, status, sent in (((), 0, []), (("eof",), 143, [signal.SIGTERM]),
                                     (("eof", "term"), 137, [signal.SIGTERM, ("group", signal.SIGKILL)])):
            with self.subTest(ignore=ignore):
                shutil.rmtree(self.home, True)
                fx = Fake(segments=[b"", ANSWER], ignore=ignore)
                asked = []
                out = self.service(fx, until=lambda s: s.inited and s.count == 0 and not asked.append(fx.t),
                                   grace=30).run()
                self.assertEqual(out, sv.Outcome("done", status))
                (c,) = fx.children
                self.assertTrue(c.input_closed)
                got = [s[1] if len(s) == 2 else s[1:] for s in c.signals]
                self.assertEqual(got, sent)
                for i, s in enumerate(c.signals):          # `grace` after the stop, then `grace` more
                    self.assertTrue(asked[0] + 30 * (i + 1) <= s[0] < asked[0] + 30 * (i + 1) + 1.01, s)

    def test_a_trapped_sigterm_ends_the_loop_with_its_reason(self):
        fx = Fake(segments=[b"", ANSWER])

        def work():
            fx.handler(signal.SIGTERM, None)
            return []
        out = self.service(fx, work=work, trap=True).run()
        self.assertEqual(out, sv.Outcome("terminated", 0))
        self.assertEqual(fx.untrapped, "previous")
        self.assertEqual(self.record("stop")[0]["reason"], "terminated")


class EndedTest(Base):
    def test_short_reads_after_exit_do_not_hide_final_event(self):
        fx = Fake()
        svc = self.service(fx)
        os.makedirs(self.home)
        self.assertIsNone(svc._spawn(SID))
        svc.proc.rc = 0
        chunks = [None] + [b" "] * 1025 + [ANSWER, b""]
        with patch.object(fx, "read", side_effect=chunks), patch.object(fx, "append"):
            self.assertEqual(svc._pump(0, False), 0)
        self.assertTrue(svc.inited)
        self.assertEqual(svc.count, 0)

    def test_excess_after_exit_records_truncation(self):
        fx = Fake()
        svc = self.service(fx)
        os.makedirs(self.home)
        self.assertIsNone(svc._spawn(SID))
        svc.proc.rc = 0
        with patch.object(sv, "DRAIN_LIMIT", 4), patch.object(fx, "read", side_effect=[None, b"abcd", b"x"]):
            self.assertEqual(svc._pump(0, False), 0)
        self.assertEqual(svc.faults, 1)
        self.assertEqual(self.record("stream_truncated")[0]["limit"], 4)

    def test_the_child_ends_unasked(self):
        for rc, want in ((0, sv.Outcome("ended", 0)), (3, sv.Outcome("crash", 3)), (-9, sv.Outcome("crash", 137))):
            with self.subTest(rc=rc):
                shutil.rmtree(self.home, True)
                fx = Fake(segments=[b"", ANSWER], exit_after=(1, rc))
                self.assertEqual(self.service(fx, passes=50).run(), want)
                self.assertEqual(len(fx.children), 1)
                self.assertEqual(self.state()["state"], "stopped")
                self.assertEqual(self.record("child_exit")[-1]["status"], want.status)
                # the next start is the caller's, under the floor: ten passes, no start
                fx2 = Fake(segments=[b"", ANSWER])
                fx2.t = fx.t + 10
                svc = self.service(fx2, passes=10)
                self.assertEqual(svc.run().reason, "done")
                self.assertEqual((fx2.children, self.record("held")[-1]["reason"]), ([], "floor"))


class NoSpace(Fake):
    """The record cannot be appended to: a full disk."""

    def append(self, path, data):
        if path.endswith(sv.RECORD):
            raise OSError(errno.ENOSPC, "No space left on device", path)
        return super().append(path, data)

    append_line = append              # review 2, N6: the record's lines go through `append_line`


class RecordFirstTest(Base):
    """B1: a start is counted before it is made."""

    def hour(self, make):
        t, starts, seen = T0, 0, set()
        while t < T0 + 3600:
            fx = make(segments=[b""], exit_after=(1, 1))
            fx.t = t
            svc = self.service(fx, passes=20, floor=600)
            orig = svc.stop

            def stop():
                if self.passes == 19:
                    st = self.state()
                    seen.add((st["state"], st["reason"]))
                return orig()
            svc.stop = stop
            svc.run()
            starts += len(fx.children)
            t = fx.t + 10
        return starts, seen

    def test_a_record_that_cannot_be_appended_to_makes_no_start(self):
        os.makedirs(self.home, mode=0o700)
        self.assertEqual(self.hour(NoSpace), (0, {("held", "record")}))
        path = os.path.join(self.home, sv.RECORD)
        with open(path, "w"):
            pass
        os.chmod(path, 0o444)
        self.assertEqual(self.hour(Fake), (0, {("held", "record")}))
        os.chmod(path, 0o600)
        os.unlink(path)
        self.assertEqual(self.hour(Fake)[0], 6)          # the same hour, a writable record

    def test_the_start_s_line_is_in_the_record_before_the_child_exists(self):
        test = self

        class Seen(Fake):
            def start(self, argv, env, cwd, stderr_path):
                sid = next(a.split("=", 1)[1] for a in argv if a.startswith("--session-id="))
                test.assertEqual([r["session_id"] for r in test.record("start")][-1:], [sid])
                return super().start(argv, env, cwd, stderr_path)
        fx = Seen(segments=[b"", ANSWER])
        self.service(fx, until=lambda s: s.inited and s.count == 0).run()
        self.assertEqual(len(fx.children), 1)
        self.assertEqual(self.record("child_start")[0]["pid"], fx.children[0].pid)


class Partial(Fake):
    """The child's input takes 1,000 bytes a pass."""

    def write(self, proc, data):
        return super().write(proc, data[:1000])


class DeliveredTest(Base):
    """B2: the record says what reached the child."""

    def test_a_message_s_line_only_after_its_last_byte(self):
        fx = Partial(segments=[b"", ANSWER, ANSWER])
        works = [["A" * 5000]]
        svc = self.service(fx, work=lambda: works.pop(0) if works else [],
                           until=lambda s: not works and s.count == 0 and s.inited)
        seen, orig = [], svc._record

        def spy(kind, **fields):
            if kind == "message":
                seen.append((len(fx.children[0].lines), fields["length"]))
            return orig(kind, **fields)
        svc._record = spy
        svc.run()
        self.assertEqual(fx.children[0].lines, ["read the page", "A" * 5000])
        self.assertEqual(seen, [(1, 13), (2, 5000)])

    def unwritten(self, close_input):
        fx = Partial(segments=[b"", ANSWER])
        works = [["A" * 200000, "B" * 200000]]
        left = {"passes": 0}

        def until(s):
            if works:
                return False
            left["passes"] += 1
            if close_input and left["passes"] == 4:
                fx.children[0].input_closed = True
            left["out"] = len(s.out)
            return left["passes"] > 8
        svc = self.service(fx, work=lambda: works.pop(0) if works else [], until=until)
        # review 2, B5: an input found closed ends the child, and the loop returns `input_closed`
        self.assertEqual(svc.run().reason, "input_closed" if close_input else "done")
        self.assertEqual(fx.children[0].lines, ["read the page"])
        self.assertEqual([m["length"] for m in self.record("message")], [13])
        (d,) = self.record("dropped")
        return svc, left, d

    def test_a_stop_with_bytes_unwritten_records_them_dropped(self):
        svc, left, d = self.unwritten(False)
        self.assertEqual((d["why"], d["texts"]), ("stop", 2))
        self.assertTrue(380000 < d["bytes"] == left["out"], (d, left))
        kinds = [r["kind"] for r in self.record()]
        self.assertLess(kinds.index("dropped"), kinds.index("stop"))

    def test_the_input_found_closed_records_them_dropped(self):
        svc, left, d = self.unwritten(True)
        self.assertEqual((d["why"], d["texts"]), ("input_closed", 2))
        self.assertTrue(380000 < d["bytes"], d)
        self.assertEqual(svc.count, 2)          # review 2, B5: the drop does not lower the count


class GroupTest(Base):
    """B3 through the seam: after the child has ended, its group is sent SIGTERM and then SIGKILL."""

    def test_the_group_s_sigterm_then_sigkill_after_an_end(self):
        for group, want in ((["ignore-term"], [signal.SIGTERM, signal.SIGKILL]), (["dies"], [signal.SIGTERM]),
                            ([], [])):
            with self.subTest(group=group):
                shutil.rmtree(self.home, True)
                fx = Fake(segments=[b"", ANSWER], exit_after=(1, 0), group=group)
                self.assertEqual(self.service(fx, passes=50, grace=30).run(), sv.Outcome("ended", 0))
                (c,) = fx.children
                self.assertEqual([s[2] for s in c.signals], want)
                self.assertEqual(c.group, [])
                self.assertEqual([r["signal"] for r in self.record("group")], [signal.Signals(s).name for s in want])
                if len(want) == 2:
                    self.assertTrue(1 <= c.signals[1][0] - c.signals[0][0] <= 2.01, c.signals)


class StalledTest(Base):
    """N1: a start that yields no `init` within `init_wait`."""

    def test_no_init_is_stopped_and_the_loop_returns_stalled(self):
        fx = Fake(segments=[HOOK])
        self.assertEqual(self.service(fx).run(), sv.Outcome("stalled", 0))
        (c,) = fx.children
        self.assertTrue(c.input_closed)
        self.assertTrue(T0 + 300 <= fx.t < T0 + 302, fx.t - T0)
        self.assertEqual((self.state()["state"], self.state()["reason"]), ("stopped", "stalled"))
        self.assertEqual(self.record("child_exit")[-1]["reason"], "stalled")
        fx2 = Fake(segments=[b"", ANSWER])
        fx2.t = fx.t + 10
        self.assertEqual(self.service(fx2, passes=10).run().reason, "done")
        self.assertEqual((fx2.children, self.record("held")[-1]["reason"]), ([], "floor"))


class AheadTest(Base):
    """N2: a start dated ahead does not hold the floor and is counted for the cap."""
    seed, ten_passes = HeldTest.seed, HeldTest.ten_passes

    def test_a_start_ten_years_ahead_holds_no_floor(self):
        self.seed([T0 + 10 * 365 * sv.DAY])
        fx = Fake(segments=[b"", ANSWER])
        self.service(fx, until=lambda s: s.inited, passes=50).run()
        self.assertEqual(len(fx.children), 1)

    def test_a_start_ten_years_ahead_counts_for_the_cap(self):
        self.seed([T0 - 86000 + 2000 * i for i in range(39)] + [T0 + 10 * 365 * sv.DAY])
        fx = Fake(segments=[b"", ANSWER])
        self.ten_passes(fx, "cap")
        self.assertEqual(fx.children, [])


class SymlinkHomeTest(Base):
    """N3: a home that is a symbolic link is refused."""

    def test_a_home_that_is_a_symbolic_link_is_refused(self):
        real = os.path.join(self.tmp, "real")
        os.makedirs(real, mode=0o700)
        os.symlink(real, self.home)
        fx = Fake(segments=[b"", ANSWER])
        with self.assertRaises(sv.ServiceError) as cm:
            self.service(fx, passes=3).run()
        self.assertIn("symbolic link", str(cm.exception))
        self.assertEqual((fx.children, os.listdir(real)), ([], []))


class Appends(Fake):
    """The record's appends fail with ENOSPC while `full` is set."""
    full = False

    def append(self, path, data):
        if self.full and path.endswith(sv.RECORD):
            raise OSError(errno.ENOSPC, "No space left on device", path)
        return super().append(path, data)

    def append_line(self, path, data):
        if self.full and path.endswith(sv.RECORD):
            raise OSError(errno.ENOSPC, "No space left on device", path)
        return super().append_line(path, data)


class RestartFirstTest(Base):
    """B4 (review 2): a restart counts the successor before it stops the predecessor."""

    def test_failed_start_and_snapshot_leave_predecessor_running(self):
        fx = Appends(segments=[b"", ANSWER + CHECKPOINT])

        def until(s):
            if s.armed is not None:
                fx.full = True
            if s._held == ("record", None):
                child, = fx.children
                self.assertIs(s.proc, child)
                self.assertIsNone(child.rc)
                self.assertFalse(child.input_closed)
                self.assertEqual(child.signals, [])
                return True
            return False

        svc = self.service(fx, until=until, floor=0, settle=0)
        with patch.object(fx, "replace", side_effect=OSError(errno.ENOSPC, "full")):
            self.assertEqual(svc.run(), sv.Outcome("done", 0))
        self.assertEqual([r["session_id"] for r in self.record("start")], [SID])

    def test_a_restart_whose_line_cannot_be_written_stops_nothing(self):
        fx = Appends(lambda n: dict(segments=[b"", ANSWER + CHECKPOINT] if n == 0 else [b"", ANSWER]))
        seen = {"armed": 0}

        def until(s):
            if s.armed is not None and len(fx.children) == 1 and not fx.full and not seen.get("held"):
                fx.full = True
            if fx.full:
                seen["armed"] += 1
                if seen["armed"] == 100:
                    (c,) = fx.children
                    seen["held"] = (self.state()["state"], self.state()["reason"], c.rc, c.input_closed,
                                    c.signals, s.sid)
                    fx.full = False
            return len(fx.children) == 2 and s.inited and s.count == 0
        svc = self.service(fx, until=until, floor=0, settle=0)
        self.assertEqual(svc.run(), sv.Outcome("done", 0))
        self.assertEqual(seen["held"], ("held", "record", None, False, [], SID))
        a, b = fx.children
        starts = self.record("start")
        self.assertEqual([(r["session_id"], r["predecessor"]) for r in starts], [(SID, None), (b.sid, SID)])
        kinds = [(r["kind"], r.get("reason")) for r in self.record()]
        self.assertLess(kinds.index(("start", None), 1), kinds.index(("child_exit", "restart")))
        self.assertEqual([r["pid"] for r in self.record("child_start")], [a.pid, b.pid])

    def test_a_restart_with_a_writable_record_writes_one_start_line(self):
        fx, svc = RestartTest.run_restart(self, CHECKPOINT, floor=0)
        a, b = fx.children
        self.assertEqual([r["session_id"] for r in self.record("start")], [SID, b.sid])
        kinds = [(r["kind"], r.get("reason")) for r in self.record()]
        self.assertLess(kinds.index(("start", None), 1), kinds.index(("child_exit", "restart")))


class ClosedInputTest(Base):
    """B5 (review 2): an input found closed while the child lives ends the child."""

    def test_work_is_asked_no_more_and_the_child_is_stopped(self):
        fx = Partial(segments=[b"", ANSWER], ignore=("eof",))
        asks = {"n": 0, "after": 0}
        seen = {}

        def work():
            asks["n"] += 1
            if fx.children[0].input_closed:
                asks["after"] += 1
            return ["A" * 200000] if asks["n"] == 1 else ["more %d" % asks["n"]]

        def until(s):
            if asks["n"] and not fx.children[0].input_closed and s.out:
                seen["count"] = s.count
                fx.children[0].input_closed = True
            return False
        svc = self.service(fx, work=work, until=until, passes=200)
        self.assertEqual(svc.run(), sv.Outcome("input_closed", 143))
        self.assertEqual(asks["after"], 0)
        self.assertEqual([(d["why"], d["texts"]) for d in self.record("dropped")], [("input_closed", 1)])
        self.assertEqual(svc.count, seen["count"])
        (c,) = fx.children
        self.assertEqual((c.rc, c.group), (-signal.SIGTERM, []))
        self.assertEqual(self.record("child_exit")[-1]["reason"], "input_closed")
        self.assertEqual((self.state()["state"], self.state()["reason"]), ("stopped", "input_closed"))


class RecordKindTest(Base):
    """N2, N3 (review 2): a record that is not a regular file is held at `record`, never opened."""

    def test_a_fifo_a_directory_or_a_link_to_either(self):
        import threading
        from unittest import mock
        for kind in ("fifo", "directory", "link to a fifo", "link to a directory"):
            with self.subTest(kind=kind):
                shutil.rmtree(self.home, True)
                os.makedirs(self.home, mode=0o700)
                path = os.path.join(self.home, sv.RECORD)
                target = os.path.join(self.tmp, "target") if kind.startswith("link") else path
                if os.path.lexists(target):
                    (os.rmdir if os.path.isdir(target) and not os.path.islink(target) else os.unlink)(target)
                os.mkfifo(target) if kind.endswith("fifo") else os.mkdir(target)
                if target != path:
                    os.symlink(target, path)
                opened, done, timed_out = [], threading.Event(), []

                def release():
                    # its own time limit: past it, a blocked open of the FIFO is released and the test fails
                    if not done.wait(scaled(scaled(5.0))):
                        timed_out.append(1)
                        while not done.is_set() and kind.endswith("fifo"):
                            for flags in (os.O_RDONLY | os.O_NONBLOCK, os.O_WRONLY | os.O_NONBLOCK):
                                try:
                                    os.close(os.open(target, flags))
                                except OSError:
                                    pass
                            done.wait(0.05)
                watchdog = threading.Thread(target=release, daemon=True)
                watchdog.start()
                real_open, real_os_open = open, os.open

                def spy_open(file, *a, **kw):
                    opened.append(os.fspath(file) if not isinstance(file, int) else file)
                    return real_open(file, *a, **kw)

                def spy_os_open(file, *a, **kw):
                    opened.append(os.fspath(file))
                    return real_os_open(file, *a, **kw)
                fx = Fake(segments=[b"", ANSWER])
                svc, held = self.service(fx, passes=1), []
                orig = svc.stop

                def stop():
                    if self.passes == 1:            # after one pass, before the stop's own state
                        held.append((self.state()["state"], self.state()["reason"]))
                    return orig()
                svc.stop = stop
                try:
                    with mock.patch("builtins.open", spy_open), mock.patch.object(sv.os, "open", spy_os_open):
                        out = svc.run()
                finally:
                    done.set()
                    watchdog.join(scaled(10))
                self.assertEqual(timed_out, [])
                self.assertEqual(out, sv.Outcome("done", None))
                self.assertEqual(fx.children, [])
                self.assertEqual(held, [("held", "record")])
                self.assertNotIn(path, opened)
                self.assertNotIn(target, opened)


class Missing(Fake):
    """The program is missing while `missing` is set."""
    missing = True

    def start(self, argv, env, cwd, stderr_path):
        if self.missing:
            raise FileNotFoundError(errno.ENOENT, "No such file or directory", argv[0])
        return super().start(argv, env, cwd, stderr_path)


class SpawnTest(Base):
    """N1 (review 2): a start whose child could not be started returns `spawn`; it counts for the
    floor and not for the cap."""

    def test_a_missing_program(self):
        t, spawns = T0, []
        while len(spawns) < 100:
            fx = Missing(segments=[b"", ANSWER])
            fx.t = t
            out = self.service(fx, until=lambda s: s._held is not None, floor=60).run()
            if out.reason == "spawn":
                self.assertEqual(out, sv.Outcome("spawn", None))
                spawns.append(t)
            t = fx.t + 10
        self.assertLess(t - T0, sv.DAY)
        self.assertEqual({r["reason"] for r in self.record("held")}, {"floor"})
        self.assertTrue(all(b - a >= 60 for a, b in zip(spawns, spawns[1:])))
        recs = self.record()
        self.assertEqual(len(self.record("start")), 100)
        self.assertEqual(len(self.record("not_started")), 100)
        i = [r["kind"] for r in recs].index("start")
        self.assertEqual((recs[i + 1]["kind"], recs[i + 1]["session_id"]), ("not_started", SID))
        fx = Missing(segments=[b"", ANSWER])
        fx.missing = False
        fx.t = t + 60
        self.assertEqual(self.service(fx, until=lambda s: s.inited and s.count == 0, floor=60).run(),
                         sv.Outcome("done", 0))
        self.assertEqual(len(fx.children), 1)
        self.assertNotIn("cap", [r["reason"] for r in self.record("held")])


class CutLineTest(Base):
    """N6 (review 2): a record whose last byte is not a line feed gets one before the next line."""

    def test_a_start_line_after_a_cut_line_is_counted(self):
        os.makedirs(self.home, mode=0o700)
        path = os.path.join(self.home, sv.RECORD)
        cut = '{"at": %r, "kind": "sta' % (T0 - 5000)
        with open(path, "w") as f:
            f.write(cut)
        fx = Fake(segments=[b"", ANSWER])
        svc = self.service(fx, until=lambda s: s.inited and s.count == 0)
        self.assertEqual(svc.run(), sv.Outcome("done", 0))
        with open(path) as f:
            lines = f.read().split("\n")
        self.assertEqual(lines[0], cut)
        self.assertEqual(json.loads(lines[1])["kind"], "start")
        self.assertEqual(svc._starts(fx.t)[0], 1)


def gone(pid, wait=3.0, kill=os.kill):
    """Whether the process (or, with os.killpg, the group) is gone, looked at once at least; `wait`
    is multiplied by the tests' time factor."""
    end = time.time() + scaled(wait)
    while True:
        try:
            kill(pid, 0)
        except ProcessLookupError:
            return True
        if time.time() >= end:
            return False
        time.sleep(0.02)


def group_gone(pgid, wait=3.0):
    return gone(pgid, wait, os.killpg)


class StandIn(sv.ServiceEffects):
    def __init__(self, where, mode="", code="0"):
        self.env = {"PATH": "/usr/bin:/bin", "STAND_IN_DIR": where, "STAND_IN_MODE": mode, "STAND_IN_CODE": code,
                    "CLAUDE_SESSION_DEPTH": "1", "RELAY_ROW": "demo-row"}
        self.pids = []

    started = []          # every child of every test of the process layer, for its tearDown

    def environ(self):
        return dict(self.env)

    def start(self, argv, env, cwd, stderr_path):
        assert argv[0] == STAND_IN and os.path.basename(argv[0]) != "claude", argv[0]   # never `claude`
        proc = super().start(argv, env, cwd, stderr_path)
        self.pids.append(proc.pid)
        StandIn.started.append(proc.pid)
        return proc


class ProcessLayerTest(Base):
    def setUp(self):
        super().setUp()
        self.where = os.path.join(self.tmp, "child")
        os.makedirs(self.where)
        StandIn.started = []

    def settings(self, **kw):
        return super().settings(**dict(dict(program=STAND_IN, poll=0.02, grace=0.3, settle=0, floor=0), **kw))

    def tearDown(self):
        # every child started is gone, and so is its process group (the child is its group's leader)
        for pid in StandIn.started:
            self.assertTrue(gone(pid), "a child left behind: %d" % pid)
            self.assertTrue(group_gone(pid), "a child's group left behind: %d" % pid)

    def fresh(self):
        shutil.rmtree(self.home, True)
        shutil.rmtree(self.where, True)
        os.makedirs(self.where)

    def grandchild(self, sid=SID):
        return int(self.read(sid + ".grandchild"))

    def read(self, name, mode="r"):
        with open(os.path.join(self.where, name), mode) as f:
            return f.read()

    def test_pipes_a_message_answered_the_home_and_end_of_input(self):
        self.fx = StandIn(self.where)
        works = [["second"]]
        svc = self.service(self.fx, work=lambda: works.pop(0) if works else [],
                           until=lambda s: not works and s.count == 0 and s.inited)
        self.assertEqual(svc.run(), sv.Outcome("done", 0))
        self.assertEqual([json.loads(x) for x in self.read(SID + ".in").splitlines()], ["read the page", "second"])
        env = json.loads(self.read(SID + ".env.json"))
        self.assertIn("CLAUDE_SESSION_SERVICE", env)
        self.assertEqual([n for n in ("CLAUDE_SESSION_DEPTH", "RELAY_ROW") if n in env], [])
        with open(os.path.join(self.home, SID + ".stream.jsonl"), "rb") as f:
            self.assertEqual(f.read(), self.read(SID + ".out", "rb"))
        with open(os.path.join(self.home, SID + ".stderr")) as f:
            self.assertEqual([s for s in f if s.startswith("stand-in ")], ["stand-in %s started\n" % SID])
        self.assertEqual(stat.S_IMODE(os.stat(self.home).st_mode), 0o700)
        for name in (SID + ".stream.jsonl", SID + ".stderr", sv.RECORD, sv.STATE, sv.LOCK):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.home, name)).st_mode), 0o600, name)
        self.assertEqual(sorted(os.listdir(self.home)),
                         sorted([SID + ".stream.jsonl", SID + ".stderr", sv.RECORD, sv.STATE, sv.LOCK]))
        self.assertEqual(self.state()["cost_usd"], 0.02)

    def test_sigterm_for_a_child_that_ignores_end_of_input(self):
        self.fx = StandIn(self.where, "ignore-eof")
        out = self.service(self.fx, until=lambda s: s.inited and s.count == 0).run()
        self.assertEqual(out, sv.Outcome("done", 143))

    def test_the_group_s_sigkill_for_a_child_that_ignores_both(self):
        self.fx = StandIn(self.where, "ignore-eof,ignore-term,grandchild")
        out = self.service(self.fx, until=lambda s: s.inited and s.count == 0).run()
        self.assertEqual(out, sv.Outcome("done", 137))
        self.assertTrue(gone(int(self.read(SID + ".grandchild"))))
        self.assertEqual([r["signal"] for r in self.record("signal")], ["SIGTERM", "SIGKILL"])

    def test_a_child_that_exits_unasked(self):
        for code, want in (("0", sv.Outcome("ended", 0)), ("3", sv.Outcome("crash", 3)),
                           ("kill", sv.Outcome("crash", 137))):
            with self.subTest(code=code):
                shutil.rmtree(self.home, True)
                self.fx = StandIn(self.where, "exit-after-1", code)
                self.assertEqual(self.service(self.fx).run(), want)
                self.assertEqual(len(self.fx.pids), 1)
                self.assertTrue(gone(self.fx.pids[0]))

    def test_a_restart_with_the_successor_s_first_message(self):
        self.fx = StandIn(self.where, "checkpoint-first")
        svc = self.service(self.fx, until=lambda s: s.sid != SID and s.inited and s.count == 0)
        self.assertEqual(svc.run(), sv.Outcome("done", 0))
        (first, second) = self.record("start")
        self.assertEqual((first["session_id"], second["predecessor"]), (SID, SID))
        succ = second["session_id"]
        self.assertNotEqual(succ, SID)
        self.assertEqual([json.loads(x) for x in self.read(succ + ".in").splitlines()], ["read the page"])
        for sid in (SID, succ):
            with open(os.path.join(self.home, sid + ".stream.jsonl"), "rb") as f:
                self.assertEqual(f.read(), self.read(sid + ".out", "rb"))
        self.assertEqual(len(self.fx.pids), 2)

    def test_a_trapped_sigterm_with_the_real_traps(self):
        self.fx = StandIn(self.where)
        before = signal.getsignal(signal.SIGTERM)
        sent = []

        def work():
            if not sent:
                sent.append(1)
                os.kill(os.getpid(), signal.SIGTERM)
            return []
        out = self.service(self.fx, work=work, trap=True).run()
        self.assertEqual(out, sv.Outcome("terminated", 0))
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_nothing_of_the_group_is_left_after_a_stop_or_an_end(self):
        for mode, want in (("grandchild", sv.Outcome("done", 0)), ("grandchild,ignore-eof", sv.Outcome("done", 143)),
                           ("grandchild,exit-after-1", sv.Outcome("ended", 0))):
            with self.subTest(mode=mode):
                self.fresh()
                self.fx = StandIn(self.where, mode)
                until = None if "exit-after-1" in mode else (lambda s: s.inited and s.count == 0)
                self.assertEqual(self.service(self.fx, until=until).run(), want)
                self.assertTrue(gone(self.grandchild(), 1.0), mode)
                self.assertTrue(group_gone(self.fx.pids[0], 1.0), mode)
                self.assertEqual([r["signal"] for r in self.record("group")], ["SIGTERM"])

    def test_the_predecessor_s_group_is_gone_when_the_successor_starts(self):
        test, seen = self, []

        class Successor(StandIn):
            def start(self, argv, env, cwd, stderr_path):
                if self.pids:
                    seen.append((group_gone(self.pids[0], 0.0), gone(test.grandchild(), 0.5)))
                return super().start(argv, env, cwd, stderr_path)
        self.fx = Successor(self.where, "checkpoint-first,grandchild")
        svc = self.service(self.fx, until=lambda s: s.sid != SID and s.inited and s.count == 0)
        self.assertEqual(svc.run(), sv.Outcome("done", 0))
        self.assertEqual(seen, [(True, True)])
        self.assertTrue(gone(self.grandchild(svc.sid), 1.0))

    def test_the_group_s_sigterm_then_sigkill_and_no_other_group(self):
        self.fx = StandIn(self.where, "grandchild,ignore-term")        # the grandchild ignores SIGTERM too
        sent, real = [], sv.os.killpg

        def spy(pgid, sig):
            sent.append((pgid, sig))
            return real(pgid, sig)
        with patch.object(sv.os, "killpg", spy):
            out = self.service(self.fx, until=lambda s: s.inited and s.count == 0).run()
        self.assertEqual(out, sv.Outcome("done", 0))
        self.assertEqual([r["signal"] for r in self.record("group")], ["SIGTERM", "SIGKILL"])
        self.assertEqual([sig for _, sig in sent if sig], [signal.SIGTERM, signal.SIGKILL])
        self.assertEqual({pgid for pgid, _ in sent}, set(self.fx.pids))
        self.assertTrue(gone(self.grandchild(), 1.0))

    def test_files_that_existed_wider_are_narrowed(self):
        os.makedirs(self.home, mode=0o755)
        names = (sv.RECORD, SID + ".stream.jsonl", SID + ".stderr", sv.STATE, sv.LOCK)
        for name in names:
            path = os.path.join(self.home, name)
            open(path, "w").close()
            os.chmod(path, 0o644)
        self.fx = StandIn(self.where)
        self.assertEqual(self.service(self.fx, until=lambda s: s.inited and s.count == 0).run(), sv.Outcome("done", 0))
        self.assertEqual(stat.S_IMODE(os.stat(self.home).st_mode), 0o700)
        for name in names:
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.home, name)).st_mode), 0o600, name)

    def test_a_second_start_in_a_locked_home_is_refused(self):
        self.fx = StandIn(self.where)
        os.makedirs(self.home, mode=0o700)
        holder = subprocess.Popen(
            [sys.executable, "-c", "import fcntl,os,sys; fd=os.open(sys.argv[1], os.O_RDWR|os.O_CREAT, 0o600); "
             "fcntl.flock(fd, fcntl.LOCK_EX); print('held', flush=True); sys.stdin.read()",
             os.path.join(self.home, sv.LOCK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            with self.assertRaises(sv.ServiceError) as cm:
                self.service(self.fx).run()
            self.assertIn("lock", str(cm.exception))
            self.assertEqual(self.fx.pids, [])
        finally:
            holder.stdin.close()
            holder.wait(10)
            holder.stdout.close()
        self.assertIsNotNone(holder.returncode)

    def test_an_input_closed_while_the_child_lives_ends_it(self):
        self.fx = StandIn(self.where, "close-stdin,grandchild")
        asks = []

        def work():
            asks.append(time.time())
            return ["text %d" % len(asks)]
        svc = self.service(self.fx, work=work, passes=400)
        self.assertEqual(svc.run(), sv.Outcome("input_closed", 143))
        self.assertEqual(len(asks), 1)
        self.assertEqual([(d["why"], d["texts"]) for d in self.record("dropped")], [("input_closed", 1)])
        self.assertEqual(len(self.fx.pids), 1)
        self.assertTrue(gone(self.fx.pids[0], 1.0))
        self.assertTrue(group_gone(self.fx.pids[0], 1.0))
        self.assertTrue(gone(self.grandchild(), 1.0))
        self.assertEqual(self.record("child_exit")[-1]["reason"], "input_closed")


if __name__ == "__main__":
    unittest.main()
