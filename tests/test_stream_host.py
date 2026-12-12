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
                            disallowed_tools="AskUserQuestion", settings="/work/demo/settings.json",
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
                   {"disallowed_tools": ("-p",)}, {"allowed_tools": "-x"}):
            with self.subTest(kw=kw):
                self.refused("'-", **kw)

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
               "PATH": "/usr/bin:/bin", "DEMO_VAR": "kept", "CLAUDE_CONFIG_DIR": "/work/cfg"}

    def test_the_starter_s_session_is_dropped_and_the_mark_set(self):
        env = sh.environment(dict(self.STARTER), ServiceConfig(session_id=SID, model="demo-model"))
        for name in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION",
                     "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDECODE", "CLAUDE_PID", "CLAUDE_SESSION_HELPER",
                     "CLAUDE_SESSION_DEPTH", "CLAUDE_SESSION_PROFILE", "CLAUDE_SESSION_CONFIG",
                     "CLAUDE_EFFORT", "CLAUDE_SESSION_CHAIN"):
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
        self.assertEqual([e["origin"] for e in started], ["task-notification"])
        self.assertEqual(self.r1.dropped["system/task_notification"], 2)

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
            self.assertLess(events.index(next(e for e in events if e.kind == "denied")),
                            events.index(next(e for e in events if e.kind == "turn_end" and e.data["denials"])))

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
                self.assertEqual(r.dropped["system/hook_response"], 1)
                self.assertEqual([e.kind for e in events], ["rate_limit", "turn_end", "exit", "rate_limit"])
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


class FixtureTest(unittest.TestCase):
    def test_no_fixture_line_holds_a_private_path(self):
        names = sorted(os.listdir(FIXTURES))
        self.assertEqual(names, ["README.md", "b1.jsonl", "b2.jsonl", "b3.jsonl", "made.jsonl"])
        for name in names:
            for n, line in enumerate(fixture(name).decode("utf-8").splitlines(), 1):
                for word in ("/Users/", "/private/tmp", "/home/", "scratchpad", "r2-spike", "toolu_01"):
                    self.assertNotIn(word, line, "%s:%d" % (name, n))

    def test_every_fixture_line_is_one_event(self):
        for name in ("b1.jsonl", "b2.jsonl", "b3.jsonl", "made.jsonl"):
            for line in fixture(name).splitlines():
                self.assertIsInstance(json.loads(line)["type"], str)


if __name__ == "__main__":
    unittest.main()
