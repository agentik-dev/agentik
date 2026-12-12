"""rr1-stream-host: the argument list, the environment, the message and the stream reader
(R2 to R5), the reader proven by replaying fixtures cut from recorded streams (R6)."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentik_runner import stream_host as sh  # noqa: E402
from agentik_runner.stream_host import ServiceConfig, StreamHostError, StreamReader  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "stream_host")
SID = "0b7e5a1c-2f3d-4e5a-9b1c-00000000c0de"


def fixture(name):
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return f.read()


def replay(data, step=None, reader=None):
    r = reader or StreamReader()
    events = []
    if step is None:
        events += r.feed(data)
    else:
        for i in range(0, len(data), step):
            events += r.feed(data[i:i + step])
    events += r.close()
    return events, r


def kinds(events, kind):
    return [e.data for e in events if e.kind == kind]


class ArgvTest(unittest.TestCase):
    def test_the_list_with_no_optional_value(self):
        self.assertEqual(sh.argv(ServiceConfig(session_id=SID, model="demo-model")), [
            "claude", "-p", "--input-format=stream-json", "--output-format=stream-json",
            "--verbose", "--include-hook-events", "--session-id=" + SID, "--model=demo-model",
            "--permission-mode=dontAsk", "--permission-prompts=none"])

    def test_the_list_with_every_optional_value(self):
        cfg = ServiceConfig(session_id=SID, model="demo-model", permission_mode="acceptEdits",
                            allowed_tools=["Read", "Grep", "Bash(git log *)"],
                            disallowed_tools=["AskUserQuestion"], settings="/work/demo/settings.json",
                            effort="high", max_turns=20, append_system_prompt="a rule\nand a second",
                            chain="demo-chain", profile="service")
        self.assertEqual(sh.argv(cfg, program="/work/bin/claude"), [
            "/work/bin/claude", "-p", "--input-format=stream-json", "--output-format=stream-json",
            "--verbose", "--include-hook-events", "--session-id=" + SID, "--model=demo-model",
            "--permission-mode=acceptEdits", "--permission-prompts=none",
            "--allowedTools=Read,Grep,Bash(git log *)", "--disallowedTools=AskUserQuestion",
            "--settings=/work/demo/settings.json", "--effort=high", "--max-turns=20",
            "--append-system-prompt=a rule\nand a second"])

    def test_every_one_value_option_is_one_argument(self):
        # R2 amended (N6): a value that starts with `-` cannot be read as an option
        cfg = ServiceConfig(session_id=SID, model="--dangerously-skip-permissions", effort="-p",
                            settings="--settings", append_system_prompt="--permission-mode=bypassPermissions")
        out = sh.argv(cfg)
        self.assertIn("--model=--dangerously-skip-permissions", out)
        self.assertIn("--effort=-p", out)
        self.assertIn("--settings=--settings", out)
        self.assertIn("--append-system-prompt=--permission-mode=bypassPermissions", out)
        for arg in out[1:]:
            self.assertTrue(arg == "-p" or arg.startswith("--"), arg)
            if arg not in ("-p", "--verbose", "--include-hook-events"):
                self.assertIn("=", arg)

    def test_a_tool_list_item_that_starts_with_a_dash_is_refused(self):
        for kw in ({"allowed_tools": ["Read", "--dangerously-skip-permissions"]},
                   {"disallowed_tools": ("-p",)}, {"allowed_tools": ["-x"]}):
            with self.subTest(kw=kw):
                self.refused("'-", **kw)

    def test_a_tool_list_given_as_one_string_is_refused(self):
        # R7 (rr1's N1): an entry such as `Bash(agentik spec intake *)` holds spaces, so one
        # string cannot be split into the items the `-` test must see
        for kw in ({"allowed_tools": "Read,Bash(agentik spec intake *)"}, {"disallowed_tools": "AskUserQuestion"},
                   {"allowed_tools": "Read,--dangerously-skip-permissions"}, {"allowed_tools": ""}):
            with self.subTest(kw=kw):
                self.refused("tool list", **kw)
                cfg = ServiceConfig(**dict({"session_id": SID, "model": "demo-model"}, **kw))
                with self.assertRaises(StreamHostError) as cm:
                    sh.check(cfg)
                self.assertIn(repr(next(iter(kw.values()))), str(cm.exception))
        for tools, want in ((["Read", "Bash(agentik spec intake *)"], "--allowedTools=Read,Bash(agentik spec intake *)"),
                            (("Read",), "--allowedTools=Read"), ([], None), (None, None)):
            out = sh.argv(ServiceConfig(session_id=SID, model="demo-model", allowed_tools=tools))
            self.assertEqual([a for a in out if a.startswith("--allowedTools")], [want] if want else [])

    def refused(self, needle, **kw):
        cfg = ServiceConfig(**dict({"session_id": SID, "model": "demo-model"}, **kw))
        with self.assertRaises(StreamHostError) as cm:
            sh.argv(cfg)
        self.assertIn(needle, str(cm.exception))
        with self.assertRaises(StreamHostError):
            sh.environment({}, cfg)

    def test_a_session_id_that_is_no_uuid(self):
        for bad in ("demo-session", SID[:-1], SID + "0", "{%s}" % SID, SID.replace("-", ""), "", None):
            with self.subTest(bad=bad):
                self.refused(repr(bad), session_id=bad)

    def test_the_mode_bypass_permissions(self):
        self.refused("'bypassPermissions'", permission_mode="bypassPermissions")

    def test_the_mode_auto(self):
        self.refused("'auto'", permission_mode="auto")

    def test_only_the_four_modes_pass(self):
        # R2 amended (N5): an exact allowlist, so no other spelling passes
        for bad in ("auto", "AUTO", " auto", "auto\n", "BypassPermissions", "bypassPermissions",
                    "default", "", None):
            with self.subTest(bad=bad):
                self.refused("permission mode %r" % (bad,), permission_mode=bad)
        for good in ("dontAsk", "acceptEdits", "plan", "manual"):
            with self.subTest(good=good):
                self.assertIn("--permission-mode=" + good,
                              sh.argv(ServiceConfig(session_id=SID, model="demo-model", permission_mode=good)))

    def test_an_empty_model(self):
        for bad in ("", "  ", None):
            with self.subTest(bad=bad):
                self.refused("model %r" % (bad,), model=bad)

    def test_a_max_turns_that_is_no_positive_count(self):
        for bad in (0, -1, True, "20"):
            with self.subTest(bad=bad):
                self.refused("max turns", max_turns=bad)


class EnvironmentTest(unittest.TestCase):
    STARTER = {"CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CODE_SESSION_ID": "parent",
               "CLAUDE_CODE_CHILD_SESSION": "1", "CLAUDE_CODE_MESSAGING_TOKEN": "t",
               "CLAUDECODE": "1", "CLAUDE_PID": "4242", "CLAUDE_SESSION_HELPER": "1",
               "CLAUDE_SESSION_DEPTH": "1", "CLAUDE_SESSION_PROFILE": "frontier",
               "CLAUDE_SESSION_CONFIG": "demo", "CLAUDE_EFFORT": "high",
               "PATH": "/usr/bin:/bin", "DEMO_VAR": "kept", "CLAUDE_CONFIG_DIR": "/work/cfg",
               "RELAY_ROW": "demo-row"}

    def test_the_starter_s_session_is_dropped_and_the_mark_set(self):
        env = sh.environment(dict(self.STARTER), ServiceConfig(session_id=SID, model="demo-model"))
        for name in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION",
                     "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDECODE", "CLAUDE_PID", "CLAUDE_SESSION_HELPER",
                     "CLAUDE_SESSION_DEPTH", "CLAUDE_SESSION_PROFILE", "CLAUDE_SESSION_CONFIG",
                     "CLAUDE_EFFORT", "CLAUDE_SESSION_CHAIN", "RELAY_ROW"):
            self.assertNotIn(name, env)
        self.assertEqual(env["CLAUDE_SESSION_SERVICE"], SID)
        self.assertEqual({k: env[k] for k in ("PATH", "DEMO_VAR", "CLAUDE_CONFIG_DIR")},
                         {"PATH": "/usr/bin:/bin", "DEMO_VAR": "kept", "CLAUDE_CONFIG_DIR": "/work/cfg"})
        self.assertEqual(len(env), 4)

    def test_the_chain_and_the_profile_where_named(self):
        env = sh.environment(dict(self.STARTER), ServiceConfig(session_id=SID, model="demo-model",
                                                               chain="demo-chain", profile="service"))
        self.assertEqual((env["CLAUDE_SESSION_CHAIN"], env["CLAUDE_SESSION_PROFILE"]), ("demo-chain", "service"))

    def test_the_starter_s_chain_turn_limit_and_model_are_not_the_child_s(self):
        # R3 amended (N2): as launch.SCRUB drops them; the chain only where the configuration names one
        starter = dict(self.STARTER, CLAUDE_SESSION_CHAIN="starter-chain", CLAUDE_SESSION_MAX_TURNS="3",
                       CLAUDE_SESSION_MODEL="demo-small")
        names = ("CLAUDE_SESSION_CHAIN", "CLAUDE_SESSION_MAX_TURNS", "CLAUDE_SESSION_MODEL", "CLAUDE_SESSION_PROFILE")
        for chain, profile in ((None, None), ("", ""), (None, "")):
            with self.subTest(chain=chain, profile=profile):
                env = sh.environment(starter, ServiceConfig(session_id=SID, model="demo-model",
                                                            chain=chain, profile=profile))
                self.assertEqual([n for n in names if n in env], [])
        env = sh.environment(starter, ServiceConfig(session_id=SID, model="demo-model", chain="demo-chain"))
        self.assertEqual({n: env[n] for n in names if n in env}, {"CLAUDE_SESSION_CHAIN": "demo-chain"})

    def test_the_starter_s_mapping_is_not_changed(self):
        starter = dict(self.STARTER)
        sh.environment(starter, ServiceConfig(session_id=SID, model="demo-model"))
        self.assertEqual(starter, self.STARTER)


class MessageTest(unittest.TestCase):
    def test_one_line_that_reads_back_as_the_object(self):
        text = 'first line\nsecond "quoted" C:\\path caf\u00e9 \u2028 \U0001F600'
        line = sh.message(text)
        self.assertTrue(line.endswith("\n"))
        self.assertEqual(line.count("\n"), 1)
        self.assertTrue(line.isascii())
        self.assertEqual(len(line[:-1].splitlines()), 1)
        self.assertEqual(json.loads(line), {"type": "user", "message": {"role": "user", "content": text},
                                            "parent_tool_use_id": None, "session_id": ""})

    def test_an_empty_text_is_refused(self):
        for bad in ("", " \n ", None):
            with self.subTest(bad=bad), self.assertRaises(StreamHostError):
                sh.message(bad)

    def test_a_value_that_is_not_text_is_refused_as_such(self):
        # R6 amended (N9)
        for bad in (b"abc", 5, ["abc"]):
            with self.subTest(bad=bad), self.assertRaises(StreamHostError) as cm:
                sh.message(bad)
            self.assertIn("not text", str(cm.exception))
            self.assertNotIn("empty", str(cm.exception))

    def test_a_text_over_the_bound_is_refused(self):
        sh.message("x" * sh.MESSAGE_LIMIT)
        with self.assertRaises(StreamHostError) as cm:
            sh.message("x" * (sh.MESSAGE_LIMIT + 1))
        self.assertIn(str(sh.MESSAGE_LIMIT), str(cm.exception))
        with self.assertRaises(StreamHostError):     # the bound is in bytes: 2 each
            sh.message("\u00e9" * (sh.MESSAGE_LIMIT // 2 + 1))


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.b1, self.r1 = replay(fixture("b1.jsonl"))

    def test_only_the_closed_set_and_no_fault(self):
        for name in ("b1.jsonl", "b2.jsonl", "b3.jsonl", "made.jsonl"):
            events, r = replay(fixture(name))
            self.assertTrue(events)
            self.assertLessEqual({e.kind for e in events}, set(sh.KINDS), name)
            self.assertEqual(dict(r.faults), {}, name)

    def test_init(self):
        init = kinds(self.b1, "init")
        self.assertTrue(init)
        self.assertEqual((init[0]["model"], init[0]["permission_mode"]), ("claude-haiku-5-5", "dontAsk"))
        self.assertEqual(len(init[0]["session_id"]), 36)

    def test_a_turn_that_ends_with_a_tool_call_in_it(self):
        ends = kinds(self.b1, "turn_end")
        self.assertEqual(len(ends), 9)
        first = ends[0]
        self.assertEqual((first["is_error"], first["num_turns"], first["stop_reason"], first["self_started"]),
                         (False, 2, "end_turn", False))
        self.assertIn("claude-haiku-5-5", first["usage"])
        self.assertGreater(first["cost_usd"], 0)
        # the cost is the process's, so it only grows
        costs = [e["cost_usd"] for e in ends]
        self.assertEqual(costs, sorted(costs))
        # a tool call came before the first turn's end
        data = fixture("b1.jsonl").splitlines()
        before = data[:next(i for i, l in enumerate(data) if b'"type": "result"' in l)]
        self.assertTrue(any(b'"tool_use"' in l for l in before))

    def test_a_turn_the_session_started_itself(self):
        started = [e for e in kinds(self.b1, "turn_end") if e["self_started"]]
        # build 2 (R5 amended, N1): the wake's turn joins the background task's
        self.assertEqual([e["origin"] for e in started], ["task-notification", "loop_wakeup"])
        self.assertEqual(self.r1.dropped["system/task_notification"], 2)

    def test_the_wake_s_turn_is_self_started_and_the_next_is_not(self):
        # R5 amended (N1): the result after a wake has no `origin` of its own
        lines = fixture("b1.jsonl").splitlines()
        wake = next(i for i, l in enumerate(lines) if b'"wakeup_source"' in l)
        self.assertEqual(json.loads(lines[wake])["state"], "started")
        events, _ = replay(b"\n".join(lines[wake:]) + b"\n")
        ends = kinds(events, "turn_end")
        self.assertGreaterEqual(len(ends), 2)
        self.assertEqual([(e["self_started"], e["origin"]) for e in ends[:2]],
                         [(True, "loop_wakeup"), (False, None)])
        self.assertTrue(all(not e["self_started"] for e in ends[1:]))
        # a lifecycle line that is no wake's start marks nothing
        r = StreamReader()
        out = r.feed(b'{"type": "command_lifecycle", "state": "completed", "wakeup_source": "loop_wakeup"}\n'
                     b'{"type": "command_lifecycle", "state": "started"}\n{"type": "result"}\n')
        self.assertEqual([(e.data["self_started"], e.data["origin"]) for e in out], [(False, None)])
        self.assertEqual(r.dropped["command_lifecycle"], 2)

    def test_a_denied_call_as_denied_and_in_the_turn_s_end(self):
        for name in ("b1.jsonl", "b3.jsonl"):
            events, _ = replay(fixture(name))
            denied = kinds(events, "denied")
            self.assertEqual(len(denied), 1, name)
            self.assertEqual((denied[0]["tool"], denied[0]["reason"]), ("Bash", "mode"))
            ends = [e for e in kinds(events, "turn_end") if e["denials"]]
            self.assertEqual(len(ends), 1, name)
            self.assertEqual(ends[0]["denials"], [{"tool": "Bash", "tool_use_id": denied[0]["tool_use_id"],
                                                   "summary": "touch /work/demo/file"}])
            # R5 amended (N3): the denied call's own input, by its tool use id
            self.assertEqual(denied[0]["summary"], "touch /work/demo/file", name)
            self.assertLess(events.index(next(e for e in events if e.kind == "denied")),
                            events.index(next(e for e in events if e.kind == "turn_end" and e.data["denials"])))

    def test_a_denied_call_with_no_held_call_carries_the_message(self):
        r = StreamReader()
        call = {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "a reply"},
            {"type": "tool_use", "id": "toolu_fakeA", "name": "Bash", "input": {"command": "touch /work/a"}}]}}
        deny = {"type": "system", "subtype": "permission_denied", "tool_name": "Bash",
                "decision_reason_type": "mode", "message": "denied (a made-up message)"}
        out = r.feed((json.dumps(call) + "\n" + json.dumps(dict(deny, tool_use_id="toolu_fakeB")) + "\n"
                      + json.dumps(dict(deny, tool_use_id="toolu_fakeA")) + "\n"
                      + json.dumps(dict(deny, tool_use_id=None)) + "\n").encode())
        self.assertEqual([e.data["summary"] for e in out],
                         ["denied (a made-up message)", "touch /work/a", "denied (a made-up message)"])
        self.assertEqual((dict(r.faults), r.dropped["assistant"]), ({}, 1))

    def test_the_held_calls_are_bounded(self):
        r = StreamReader()
        n = sh.HELD_CALLS
        for i in range(n + 1):
            r.feed((json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "toolu_fake%d" % i, "name": "Bash",
                 "input": {"command": "echo %d" % i}}]}}) + "\n").encode())
        self.assertEqual(len(r._held), n)
        deny = {"type": "system", "subtype": "permission_denied", "tool_name": "Bash", "message": "m"}
        out = r.feed((json.dumps(dict(deny, tool_use_id="toolu_fake0")) + "\n"
                      + json.dumps(dict(deny, tool_use_id="toolu_fake1")) + "\n"
                      + json.dumps(dict(deny, tool_use_id="toolu_fake%d" % n)) + "\n").encode())
        self.assertEqual([e.data["summary"] for e in out], ["m", "echo 1", "echo %d" % n])

    def test_checkpoint_and_exit_from_a_hook_s_response(self):
        events, _ = replay(fixture("b2.jsonl"))
        cp, ex = kinds(events, "checkpoint"), kinds(events, "exit")
        self.assertEqual(len(cp), 1)
        self.assertTrue(cp[0]["line"].startswith("CHECKPOINT: 7.5% context (30057/400000), 100.0% turns (3/3)"))
        self.assertEqual(cp[0]["hook_event"], "PostToolUse")
        self.assertEqual(ex, [{"line": "EXIT: land the act in flight at a checkpoint, then exit; respawn, "
                                       "never compact", "hook_event": "PostToolUse"}])
        order = [e.kind for e in events if e.kind in ("checkpoint", "exit", "turn_end")]
        self.assertEqual(order, ["turn_end", "checkpoint", "exit", "turn_end"])
        # b1 holds no meter line, so no signal
        self.assertEqual(kinds(self.b1, "checkpoint") + kinds(self.b1, "exit"), [])

    def test_the_burst_head_and_a_plain_text_response(self):
        r = StreamReader()
        out = r.feed(json.dumps({"type": "system", "subtype": "hook_response", "hook_event": "Stop",
                                 "output": "CHECKPOINT at a burst's end (ALL IN past burst.line 60% context): x\n"
                                           "  EXIT: not at a line's start\nnote CHECKPOINT: inside"}).encode() + b"\n")
        self.assertEqual([e.kind for e in out], ["checkpoint"])

    def test_ui_invalidate_dropped_and_counted(self):
        self.assertEqual(self.r1.dropped["system/ui_invalidate"], 6)
        self.assertEqual(kinds(self.b1, "ui_invalidate"), [])

    def test_session_start_and_session_end_as_hook_events(self):
        hooks = [e["event"] for e in kinds(self.b1, "hook")]
        self.assertEqual(hooks[0], "SessionStart")
        self.assertIn("UserPromptSubmit", hooks)
        events, _ = replay(fixture("made.jsonl"))
        self.assertEqual(events, [sh.Event("hook", {"event": "SessionEnd", "name": "SessionEnd:other"})])

    def test_rate_limit_as_given(self):
        rl = kinds(self.b1, "rate_limit")
        self.assertEqual(len(rl), 1)
        self.assertEqual((rl[0]["status"], rl[0]["rateLimitType"]), ("allowed", "seven_day"))


class FaultTest(unittest.TestCase):
    def test_one_byte_at_a_time_gives_the_same_events(self):
        for name in ("b1.jsonl", "b2.jsonl", "b3.jsonl"):
            data = fixture(name)
            whole, rw = replay(data)
            for step in (1, 7, 4096):
                with self.subTest(name=name, step=step):
                    parts, rp = replay(data, step)
                    self.assertEqual(parts, whole)
                    self.assertEqual((rp.dropped, rp.faults), (rw.dropped, rw.faults))

    def test_each_fault_counted_and_nothing_raised(self):
        good = b'{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}}\n'
        data = (b"not json at all\n" + b'{"subtype": "init"}\n' + b"[1, 2]\n" + b'{"type": 7}\n'
                + b"\xff\xfe\n" + b"[" * 100000 + b"\n" + b"\n\r\n" + good
                + b'{"type": "mystery_kind"}\n' + b'{"type": "system", "subtype": "brand_new"}\n'
                + b'{"type": "system"}\n' + b'{"type": "result", "permission_denials": "x", "origin": 5,'
                + b' "model_usage_since_last_result": [], "total_cost_usd": true}\n'
                + b'{"type": "system", "subtype": "hook_response", "output": 5}\n'
                + b'{"type": "system", "subtype": "hook_response", "output": "{\\"a\\": [\\"EXIT: deep\\"]}"}\n'
                + b'{"type": "rate_limit_event", "rate_limit_info": "x"}\n'
                + b'{"type": "result", "session_id": "cut')
        for step in (None, 1):
            with self.subTest(step=step):
                events, r = replay(data, step)
                self.assertEqual(dict(r.faults), {"not_json": 3, "no_type": 3, "cut": 1})
                self.assertEqual(r.dropped["mystery_kind"], 1)
                self.assertEqual(r.dropped["system/brand_new"], 1)
                self.assertEqual(r.dropped["system/?"], 1)
                # build 2 (B2): a key that is no hook's own text gives no signal, so that response is dropped
                self.assertEqual(r.dropped["system/hook_response"], 2)
                self.assertEqual([e.kind for e in events], ["rate_limit", "turn_end", "rate_limit"])
                end = events[1].data
                self.assertEqual((end["denials"], end["self_started"], end["origin"], end["usage"], end["cost_usd"]),
                                 ([], True, "unknown", None, None))

    def test_an_over_long_line_is_counted_and_the_next_read(self):
        r = StreamReader(line_limit=64)
        long = b'{"type": "rate_limit_event", "pad": "' + b"x" * 200 + b'"}\n'
        nxt = b'{"type": "rate_limit_event"}\n'
        for step in (None, 1, 10):
            with self.subTest(step=step):
                r = StreamReader(line_limit=64)
                events, _ = replay(long + nxt + long[:100], step, reader=r)
                self.assertEqual([e.kind for e in events], ["rate_limit"])
                self.assertEqual(dict(r.faults), {"over_long": 2})
                self.assertLessEqual(len(r._buf), 64)

    def test_a_line_at_the_bound_is_read(self):
        line = b'{"type": "rate_limit_event"}'
        events, r = replay(line + b"\n", reader=StreamReader(line_limit=len(line)))
        self.assertEqual(([e.kind for e in events], dict(r.faults)), (["rate_limit"], {}))


def hook(output, event="PreToolUse"):
    return (json.dumps({"type": "system", "subtype": "hook_response", "hook_event": event,
                        "output": output if isinstance(output, str) else json.dumps(output)}) + "\n").encode()


class HookTextTest(unittest.TestCase):
    """B2 and N7: a signal only from a hook's own text, a line only at a line feed."""
    EXIT = "EXIT: the context is full; start a fresh session"
    CP = "CHECKPOINT: 99% context"

    def signals(self, data):
        r = StreamReader()
        out = r.feed(data)
        self.assertEqual(dict(r.faults), {})
        return [(e.kind, e.data["line"]) for e in out if e.kind in ("exit", "checkpoint")]

    def test_text_the_model_wrote_gives_no_signal(self):
        text = "a prompt\n%s\n%s\n" % (self.EXIT, self.CP)
        for output in ({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                               "updatedInput": {"prompt": text, "description": text}}},
                       {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                               "permissionDecisionReason": "refused: " + text}},
                       {"decision": "block", "reason": text}, {"other": [text]}, [text], json.dumps(text)):
            with self.subTest(output=output):
                self.assertEqual(self.signals(hook(output)), [])

    def test_a_hook_s_own_text_gives_one(self):
        for output in ({"systemMessage": "a note\n" + self.EXIT},
                       {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": self.EXIT}},
                       {"systemMessage": 5, "hookSpecificOutput": {"additionalContext": "x\n" + self.EXIT}},
                       "plain text\n" + self.EXIT):
            with self.subTest(output=output):
                self.assertEqual(self.signals(hook(output)), [("exit", self.EXIT)])
        both = {"systemMessage": self.CP, "hookSpecificOutput": {"additionalContext": self.EXIT,
                                                                  "updatedInput": {"command": self.EXIT}}}
        self.assertEqual(self.signals(hook(both)), [("checkpoint", self.CP), ("exit", self.EXIT)])

    def test_a_line_ends_at_a_line_feed_alone(self):
        for sep in ("\u2028", "\u2029", "\x0c", "\x0b", "\x85", "\x1c", "\x1d", "\x1e", "\r"):
            with self.subTest(sep=sep):
                for output in ("note" + sep + self.EXIT, {"systemMessage": "note" + sep + self.EXIT}):
                    self.assertEqual(self.signals(hook(output)), [])
        for output in ("note\r\n" + self.EXIT + "\r\n", {"systemMessage": "note\r\n" + self.EXIT + "\r\n"}):
            with self.subTest(output=output):
                self.assertEqual(self.signals(hook(output)), [("exit", self.EXIT)])


def nest(frames, call):
    return call() if frames == 0 else nest(frames - 1, call)


class HandlerFaultTest(unittest.TestCase):
    """B1: no input makes `feed` raise; a handler's own fault is counted and the event dropped."""

    def sweep(self, make):
        faults = 0
        for frames in range(0, 12):
            for depth in range(900, 1011):
                line = (make(depth) + "\n").encode()
                r = StreamReader()
                try:
                    out = nest(frames, lambda: r.feed(line))
                except Exception as exc:  # noqa: BLE001 - the failure itself is the finding
                    self.fail("feed raised %s at depth %d, %d caller frames" % (type(exc).__name__, depth, frames))
                self.assertEqual(len(out) + sum(r.faults.values()), 1, (depth, frames))
                faults += sum(r.faults.values())
        return faults

    def test_a_deep_tool_input_in_a_denied_event(self):
        faults = self.sweep(lambda d: '{"type": "system", "subtype": "permission_denied", "tool_name": "Bash", '
                                      '"tool_input": ' + '{"a": ' * d + '1' + '}' * d + '}')
        if sys.version_info < (3, 12):      # the floor's recursion limit is what is reproduced
            self.assertGreater(faults, 0)

    def test_a_deep_tool_input_in_a_result_s_denials(self):
        for make in (lambda d: '{"type": "result", "permission_denials": [{"tool_name": "Bash", "tool_input": '
                               + '{"a": ' * d + '1' + '}' * d + '}]}',
                     lambda d: '{"type": "result", "permission_denials": [{"tool_name": "Bash", "tool_input": '
                               + '[' * d + ']' * d + '}]}'):
            self.sweep(make)

    def test_every_handler_s_fault_is_counted(self):
        class Faulty(StreamReader):
            pass
        lines = [b'{"type": "system", "subtype": "init"}', b'{"type": "system", "subtype": "hook_started"}',
                 b'{"type": "system", "subtype": "hook_response", "output": "EXIT: x"}',
                 b'{"type": "system", "subtype": "permission_denied"}', b'{"type": "result"}',
                 b'{"type": "rate_limit_event"}', b'{"type": "assistant", "message": {"content": []}}',
                 b'{"type": "command_lifecycle", "state": "started", "wakeup_source": "loop_wakeup"}']
        good = StreamReader()
        self.assertEqual(len(good.feed(b"\n".join(lines) + b"\n")), 6)

        def boom(*_a, **_k):
            raise RecursionError("a made-up fault")
        for name in [n for n in vars(StreamReader) if n.startswith("_") and not n.startswith("__")
                     and callable(getattr(StreamReader, n)) and n not in ("_line",)]:
            setattr(Faulty, name, boom)
        r = Faulty()
        out = r.feed(b"\n".join(lines) + b"\n" + b'{"type": "mystery_kind"}\n')
        self.assertEqual(out, [])
        self.assertEqual(dict(r.faults), {"unreadable": len(lines)})
        self.assertEqual(dict(r.dropped), {"mystery_kind": 1})


class FixtureTest(unittest.TestCase):
    def test_no_fixture_line_holds_a_private_path(self):
        names = sorted(os.listdir(FIXTURES))
        self.assertEqual(names, ["README.md", "b1.jsonl", "b2.jsonl", "b3.jsonl", "made.jsonl"])
        for name in names:
            for n, line in enumerate(fixture(name).decode("utf-8").splitlines(), 1):
                for word in ("/Users/", "/private/tmp", "/home/", "scratchpad", "r2-spike", "toolu_01"):
                    self.assertNotIn(word, line, "%s:%d" % (name, n))

    def test_no_fixture_holds_a_recorded_run_id(self):
        # R6 amended (N8): every run id is a made-up one
        import re
        for name in ("b1.jsonl", "b2.jsonl", "b3.jsonl", "made.jsonl"):
            ids = re.findall(r'"run_?[iI]d": "([^"]*)"', fixture(name).decode("utf-8"))
            self.assertEqual([i for i in ids if i != "made-up" and not i.startswith("0fake-")], [], name)

    def test_every_fixture_line_is_one_event(self):
        for name in ("b1.jsonl", "b2.jsonl", "b3.jsonl", "made.jsonl"):
            for line in fixture(name).splitlines():
                self.assertIsInstance(json.loads(line)["type"], str)


def life(uuid, state, source=None):
    o = {"type": "command_lifecycle", "command_uuid": uuid, "state": state}
    if source is not None:
        o["wakeup_source"] = source
    return json.dumps(o) + "\n"


RESULT = '{"type": "result", "subtype": "success"}\n'


def marks(text):
    return [(e.data["self_started"], e.data["origin"]) for e in StreamReader().feed(text.encode())
            if e.kind == "turn_end"]


class WakeMarkTest(unittest.TestCase):
    """B3 (review 2): a wake marks only its own turn; N4: the mark is cleared first."""

    def test_a_wake_that_completes_with_no_turn_marks_no_later_turn(self):
        self.assertEqual(marks(life("c-fake1", "started", "loop_wakeup") + life("c-fake1", "completed") + RESULT),
                         [(False, None)])
        # any state of the same command but `started` clears it
        self.assertEqual(marks(life("c-fake1", "started", "loop_wakeup") + life("c-fake1", "failed") + RESULT),
                         [(False, None)])

    def test_another_command_s_end_leaves_the_mark(self):
        self.assertEqual(marks(life("c-fake1", "started", "loop_wakeup") + life("c-fake2", "completed")
                               + RESULT + RESULT), [(True, "loop_wakeup"), (False, None)])

    def test_the_recorded_order_marks_the_wake_s_turn_alone(self):
        # started, the wake's result, then completed (the spike's b1)
        self.assertEqual(marks(life("c-fake1", "started", "loop_wakeup") + RESULT
                               + life("c-fake1", "completed") + RESULT), [(True, "loop_wakeup"), (False, None)])

    def test_two_wakes_before_one_result(self):
        self.assertEqual(marks(life("c-fake1", "started", "loop_wakeup") + life("c-fake2", "started", "loop_wakeup")
                               + RESULT + life("c-fake1", "completed") + life("c-fake2", "completed") + RESULT),
                         [(True, "loop_wakeup"), (False, None)])

    def test_a_result_that_faults_leaves_no_mark(self):
        # N4: the fault the B1 tests use, raised while the result's denials are summarised
        def boom(*_a, **_k):
            raise RecursionError("a made-up fault")
        r = StreamReader()
        bad = '{"type": "result", "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "x"}}]}\n'
        saved = sh.summary
        sh.summary = boom
        try:
            out = r.feed((life("c-fake1", "started", "loop_wakeup") + bad).encode())
        finally:
            sh.summary = saved
        self.assertEqual((out, dict(r.faults)), ([], {"unreadable": 1}))
        out = r.feed(RESULT.encode())
        self.assertEqual([(e.data["self_started"], e.data["origin"]) for e in out], [(False, None)])


class ReviewTwoNotesTest(unittest.TestCase):
    """N2, N3 and N6 of review 2."""

    def test_a_null_tool_input_gives_the_message(self):
        out = StreamReader().feed(b'{"type": "system", "subtype": "permission_denied", "tool_name": "Bash", '
                                  b'"tool_use_id": "toolu_fakeQ", "tool_input": null, "message": "m (made up)"}\n')
        self.assertEqual([e.data["summary"] for e in out], ["m (made up)"])

    def test_a_long_id_is_not_held(self):
        r = StreamReader()
        long_id = "toolu_" + "x" * 251
        self.assertEqual(len(long_id), 257)
        r.feed((json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": long_id, "name": "Bash", "input": {"command": "echo long"}},
            {"type": "tool_use", "id": "toolu_" + "y" * 250, "name": "Bash", "input": {"command": "echo ok"}}]}})
                + "\n").encode())
        self.assertEqual(list(r._held), ["toolu_" + "y" * 250])
        for i in range(sh.HELD_CALLS + 10):
            r.feed((json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "%06d" % i + "z" * 1000000 if i % 2 else "%06d" % i + "z" * 250,
                 "name": "Bash", "input": {}}]}}) + "\n").encode())
        # the bound the held ids' total length stays under: 256 ids of at most 256 characters
        self.assertLessEqual(sum(len(k) for k in r._held), 256 * 256)

    def test_a_wrong_type_is_a_configuration_error(self):
        for bad in (dict(settings=5), dict(effort=["x"]), dict(append_system_prompt=b"x"), dict(model="a\x00b"),
                    dict(settings="a\x00b"), dict(chain=7), dict(profile=b"p"), dict(allowed_tools=5),
                    dict(disallowed_tools=["Read", "a\x00b"])):
            cfg = ServiceConfig(session_id=SID, model=bad.pop("model", "made-model"), **bad)
            for call in (sh.argv, sh.check, lambda c: sh.environment({}, c)):
                with self.assertRaises(StreamHostError, msg=repr(bad)):
                    call(cfg)


if __name__ == "__main__":
    unittest.main()
