"""An Auggie session asked for its handover at a tool call, then by reopening (design/73, part A).
Local fake hosts only. No account, service or real session is used."""
import os
import pty
import time
from unittest import mock

from agentik_harness import auggie_meter, auggie_session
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

    def test_every_event_names_the_workspace_in_one_way(self):
        sub = os.path.join(self.repo, "sub")
        os.makedirs(sub)
        for event in ("PromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
            self.say(event, cwd=sub, workspace_root=self.repo, user_prompt="one", tool_name="view")
        self.assertEqual(self.doc()["workspace"], os.path.realpath(self.repo))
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
        self.now += 5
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


FULL = 179999


class RequestAtAToolCallTest(LaunchCase):
    def setUp(self):
        super().setUp()
        _auggie_host.write_log(self.home, self.repo, FULL)

    def context(self, event="PostToolUse", **fields):
        reply = self.say(event, **dict(dict(tool_name="view"), **fields))
        self.assertTrue(reply["continue"])
        out = reply.get("hookSpecificOutput")
        if out is None:
            return None
        self.assertEqual(sorted(out), ["additionalContext", "hookEventName"])
        self.assertEqual(out["hookEventName"], event)
        return out["additionalContext"]

    def auto(self, setting):
        self.write(os.path.join(self.repo, ".agentik", "config.yaml"),
                   "context:\n  auto_handover_interactive: %s\n" % setting)

    def test_once_at_respawn(self):
        self.assertIsNone(self.context("PromptSubmit", user_prompt="one"))
        self.assertIsNone(self.context("PreToolUse"))
        self.assertNotIn("handover_requested", self.doc())
        text = self.context()
        self.assertIn("agentik harness respawn --handover FILE", text)
        self.assertIn("Wait for the next user request.", text)
        self.assertEqual(text, auggie_session.HANDOVER_REQUEST)
        self.assertEqual(self.doc()["handover_requested"], 1)
        self.assertIsNone(self.context())
        self.assertNotIn("hookSpecificOutput", self.say("Stop"))

    def test_below_respawn(self):
        _auggie_host.write_log(self.home, self.repo, 161999)
        self.assertIsNone(self.context())
        self.assertIn("reached CHECKPOINT", self.context("PromptSubmit", user_prompt="one"))
        _auggie_host.write_log(self.home, self.repo, FULL)
        self.assertEqual(self.context(), auggie_session.HANDOVER_REQUEST)

    def test_no_stop_blocks(self):
        for _ in range(3):
            self.now += 60
            reply = self.say("Stop")
            self.assertNotIn("hookSpecificOutput", reply)
            self.assertNotIn("decision", str(reply))
            self.assertNotIn("handover_requested", self.doc())

    def test_not_where_a_handover_is_recorded(self):
        self.say("SessionStart")
        patch_meter(self.adapter.key, {"handover_state": "completed"}, env=self.env, create=False)
        self.assertIsNone(self.context())

    def test_automatic_handover_off(self):
        self.auto("off")
        self.assertIsNone(self.context())
        for event in ("SessionStart", "PromptSubmit"):
            self.assertIn("automatic handover is off", self.context(event, user_prompt="one"))
        self.assertNotIn("handover_requested", self.doc())
        self.auto("on")
        self.assertEqual(self.context(), auggie_session.HANDOVER_REQUEST)

    def test_no_helper_and_no_other_conversation(self):
        self.say("SessionStart")
        for fields in ({"agent_id": "h"}, {"parent_session_id": "p"}, {"sid": "another"}):
            with self.subTest(fields=fields):
                self.assertIsNone(self.context(**fields))
        self.env["AGENTIK_ROLE"] = "worker"
        self.assertIsNone(self.context())
        self.assertNotIn("handover_requested", self.doc())

    def test_the_prompts_notice_stays_without_a_supervisor(self):
        for event in ("SessionStart", "PromptSubmit"):
            with self.subTest(event=event):
                self.assertIsNone(self.context(event, user_prompt="one"))
        for name, env in (("no launch", {"AGENTIK_AUGGIE_LAUNCH": None}),
                          ("the supervisor has ended", {"AGENTIK_SUPERVISOR_PID": "0"})):
            self.env.update(env)
            self.env = {k: v for k, v in self.env.items() if v is not None}
            for event in ("SessionStart", "PromptSubmit"):
                with self.subTest(name=name, event=event):
                    self.assertIn("respawn --handover FILE", self.context(event, user_prompt="one"))
            self.assertIsNone(self.context())


class MayReopenTest(LaunchCase):
    """design/73, section 5: the five conditions, each with its reason in words."""

    def setUp(self):
        super().setUp()
        self.log = _auggie_host.write_log(self.home, self.repo, FULL)
        self.say("PromptSubmit", user_prompt="one")
        self.say("Stop")
        self.now += 400
        self.key = self.now - 300
        self.still(300)

    def still(self, seconds):
        os.utime(self.log, (self.now - seconds, self.now - seconds))

    def refusal(self, child=None, **changes):
        doc = dict(self.doc(), **changes)
        log = auggie_meter.read_log(self.repo, SID, self.env)
        return auggie_session.reopen_refusal(doc, log, self.now, self.key, child)

    def refused(self, number, words, **changes):
        got = self.refusal(**changes)
        self.assertIsNotNone(got, words)
        self.assertEqual(got[0], number)
        self.assertIn(words, got[1])

    def test_all_five_hold(self):
        for child in (None, True):
            self.assertIsNone(self.refusal(child=child))

    def test_1_no_turn_is_open(self):
        self.refused(1, "a turn is open", turns=[[None, 1]])
        self.refused(1, "a tool call is open", tools=[["x", 1]])
        self.refused(1, "not known", unknown=True)
        self.refused(1, "in the background", background=True)
        for seconds in (299, 0, -60):
            self.still(seconds)
            self.refused(1, "its log")

    def test_2_no_key(self):
        for ago in (299, 0, -60):
            self.key = self.now - ago
            self.refused(2, "a key")
        self.key = None
        self.refused(2, "cannot be asked")

    def test_3_no_handover_and_no_rotation(self):
        self.refused(3, "a handover is recorded", handover_state="completed")
        self.refused(3, "a rotation is under way", closed=True)
        self.refused(3, "a rotation is under way", expected="x")
        self.refused(3, "a rotation is under way", expected="x", submitted=False, tool_observed=True)
        self.assertIsNone(self.refusal(expected="x", submitted=True))
        self.assertIsNone(self.refusal(expected="x", tool_observed=True))

    def test_4_the_log_where_the_reader_finds_it(self):
        other = _auggie_host.write_log(self.home, os.path.join(self.tmp, "b"), 1)
        aside = str(self.log) + ".aside"
        os.rename(self.log, aside)
        found = self.refusal()
        self.assertNotEqual((found or (0,))[0], 4, "one other folder holds the log")
        _auggie_host.write_log(self.home, os.path.join(self.tmp, "c"), 1)
        self.refused(4, "more than one session log")
        os.unlink(other)
        os.unlink(_auggie_host.folder(self.home, os.path.join(self.tmp, "c")) / (SID + ".jsonl"))
        self.refused(4, "missing session log")
        os.symlink(aside, self.log)
        self.refused(4, "session log")

    def test_5_the_supervisors_own_client(self):
        self.refused(5, "not this supervisor's own", child=False)
        self.refused(5, "not this supervisor's own", child=True, supervisor_pid="0")

    def test_a_call_that_starts_a_process_in_the_background(self):
        self.say("PreToolUse", tool_name="launch-process", tool_input={"command": "x", "wait": True})
        self.say("PostToolUse", tool_name="launch-process")
        self.now += 400
        self.key = self.now - 300
        self.assertIsNone(self.refusal())
        self.say("PreToolUse", tool_name="launch-process", tool_input={"command": "x", "wait": False})
        self.say("PostToolUse", tool_name="launch-process")
        self.refused(1, "in the background")

    def test_the_last_key_is_the_terminals_access_time(self):
        self.assertIsNone(auggie_session.last_key(None))
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        self.assertIsNone(auggie_session.last_key(r))
        master, tty = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, tty)
        os.utime(os.ttyname(tty), (1000, 1000))
        self.assertEqual(auggie_session.last_key(tty), 1000)
        os.write(master, b"k\n")
        os.read(tty, 2)
        self.assertGreater(auggie_session.last_key(tty), time.time() - 60)
