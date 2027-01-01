"""An Auggie session asked for its handover at a tool call, then by reopening (design/73, part A).
Local fake hosts only. No account, service or real session is used."""
import os
import time
from unittest import mock

from agentik_harness import auggie_session
from agentik_harness.auggie_session import AuggieAdapter
from agentik_harness.hooks import handle_auggie_hook_event
from agentik_harness.meter import patch_meter, read_meter
from agentik_harness.session_loop import SessionSupervisor
from tests import _auggie_host
from tests.test_harness import HarnessBase

SID = _auggie_host.SID


class LaunchCase(HarnessBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.now = time.time()
        clock = mock.patch.object(auggie_session, "_now", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.launch()

    def launch(self, flags=(), **kwargs):
        self.adapter = AuggieAdapter(list(flags))
        self.sup = SessionSupervisor([], adapter=self.adapter, auto_rotate=True, **kwargs)
        self.adapter.prepare(self.sup)
        self.env = self.sup.child_env()

    def say(self, event, cwd=None, sid=SID, **fields):
        """One hook of the client, as the host sends it."""
        payload = _auggie_host.payload(cwd or self.repo, sid, **fields)
        return handle_auggie_hook_event(event, payload, self.env)

    def doc(self):
        return read_meter(self.adapter.key, self.env) or {}

    def at_rest(self):
        return auggie_session.at_rest(self.doc())


class TurnsTest(LaunchCase):
    def test_a_late_stop_closes_the_turn_before(self):
        """The refuter's P1: the Stop of turn 1 lands after turn 2 has begun its tool."""
        self.say("PromptSubmit", user_prompt="one")
        self.say("PromptSubmit", user_prompt="two")
        self.say("PreToolUse", tool_name="launch-process", tool_input={"command": "make test"})
        self.say("Stop", agent_stop_cause="end_turn")
        self.assertFalse(self.at_rest())
        self.say("PostToolUse", tool_name="launch-process")
        self.assertFalse(self.at_rest(), "turn 2 is open, though its tool call has ended")
        self.now += 60
        self.say("Stop", agent_stop_cause="end_turn")
        self.assertTrue(self.at_rest())

    def test_a_refused_event_makes_the_state_unknown_until_the_next_stop(self):
        """The refuter's P2, and an event of another conversation in the same client."""
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        for name, fields in (("folder", dict(cwd=other)), ("conversation", dict(sid="another"))):
            for event in ("SessionStart", "PromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
                with self.subTest(name=name, event=event):
                    self.launch()
                    self.say("PromptSubmit", user_prompt="one")
                    self.say("Stop")
                    self.assertTrue(self.at_rest())
                    self.say(event, user_prompt="two", tool_name="view", **fields)
                    self.assertFalse(self.at_rest())
                    self.assertEqual(self.doc()["session_id"], SID)
                    self.now += 60
                    self.say("Stop")
                    self.assertTrue(self.at_rest())
        with self.subTest("a closed record"):
            self.launch()
            self.say("PromptSubmit", user_prompt="one")
            self.say("Stop")
            patch_meter(self.adapter.key, {"closed": True}, env=self.env, create=False)
            self.say("PromptSubmit", user_prompt="three")
            patch_meter(self.adapter.key, {"closed": None}, env=self.env, create=False)
            self.assertFalse(self.at_rest())
        with self.subTest("a helper's event is no event of the conversation"):
            self.launch()
            self.say("PromptSubmit", user_prompt="one")
            self.say("Stop")
            for mark in ({"agent_id": "h"}, {"parent_session_id": "p"}):
                self.say("PromptSubmit", sid="another", user_prompt="x", **mark)
            self.assertTrue(self.at_rest())

    def test_a_stop_that_comes_twice_closes_one_turn(self):
        for fields, later in ({}, 1), ({"turn_id": "t1"}, 3600):
            with self.subTest(fields=fields):
                self.launch()
                self.say("PromptSubmit", user_prompt="one")
                self.say("PromptSubmit", user_prompt="two")
                self.say("Stop", **fields)
                self.now += later
                self.say("Stop", **fields)
                self.assertFalse(self.at_rest())
                self.now += 60
                self.say("Stop", **dict(fields, turn_id="t2") if fields else {})
                self.assertTrue(self.at_rest())

    def test_a_prompt_that_comes_twice_opens_one_turn_where_it_has_an_id(self):
        for fields, rest in ({"turn_id": "t1"}, True), ({}, False):
            with self.subTest(fields=fields):
                self.launch()
                for _ in range(2):
                    self.say("PromptSubmit", user_prompt="go on", **fields)
                self.say("Stop")
                # Two equal prompts may be two turns, so without an id the second one stays open.
                self.assertEqual(self.at_rest(), rest)

    def test_a_stop_that_says_busy_closes_nothing(self):
        for fields in ({"agent_state": "working"}, {"running_subagents": 1},
                       {"tool_confirmation_pending": True}, {"error": "x"}):
            with self.subTest(fields=fields):
                self.launch()
                self.say("Stop", **fields)
                self.assertFalse(self.at_rest())
                self.say("Stop")
                self.assertTrue(self.at_rest())

    def test_a_tool_call_is_open_until_its_end(self):
        self.say("PromptSubmit", user_prompt="one")
        self.say("PreToolUse", tool_name="view")
        self.say("PreToolUse", tool_name="launch-process")
        self.say("Stop")
        self.assertFalse(self.at_rest())
        self.say("PostToolUse", tool_name="view")
        self.say("PostToolUse", tool_name="view")
        self.assertFalse(self.at_rest(), "the end of one tool closes no other tool's call")
        self.say("PostToolUse", tool_name="launch-process")
        self.assertTrue(self.at_rest())

    def test_a_denied_call_opens_nothing(self):
        self.write(os.path.join(self.repo, ".claude", "edit-gates"), "DECISIONS.md\n")
        reply = self.say("PreToolUse", tool_name="save-file", tool_input={"path": "DECISIONS.md"})
        self.assertIn("is protected by", str(reply))
        self.assertTrue(self.at_rest())
        self.assertEqual(self.doc()["session_id"], SID)

    def test_a_call_that_the_owner_refused_ends_with_the_next_turn(self):
        """A call that waits for an answer stays open whatever Stop says. Its end is never sent where
        the answer is no, so the end of a turn that began after it closes it."""
        self.say("PromptSubmit", user_prompt="one")
        self.say("PreToolUse", tool_name="launch-process")
        self.now += 60
        self.say("Stop")
        self.assertFalse(self.at_rest())
        self.now += 60
        self.say("PromptSubmit", user_prompt="two")
        self.now += 60
        self.say("Stop")
        self.assertTrue(self.at_rest())

    def test_the_handover_after_a_turn_that_never_stopped(self):
        """The turn that recorded the handover ended; an older one was interrupted and sent no Stop.
        The successor still starts, once the client has been still for five minutes."""
        def state():
            return self.adapter.successor(self.env)[2]["agent_state"]

        self.say("PromptSubmit", user_prompt="interrupted")
        self.say("PromptSubmit", user_prompt="write it")
        patch_meter(self.adapter.key, {"handover_state": "completed", "handed_over_at": self.now},
                    env=self.env, create=False)
        self.now += 301
        self.assertEqual(state(), "working", "no Stop has come since the handover")
        self.say("Stop")
        self.now += 299
        self.assertEqual(state(), "working")
        self.now += 2
        self.assertEqual(state(), "idle")
        self.say("PromptSubmit", user_prompt="one thing more")
        self.now += 301
        self.assertEqual(state(), "working")

    def test_the_lists_stay_short(self):
        for _ in range(300):
            self.say("PreToolUse", tool_name="view")
        self.assertLessEqual(len(self.doc()["tools"]), 100)
        self.assertFalse(self.at_rest())
