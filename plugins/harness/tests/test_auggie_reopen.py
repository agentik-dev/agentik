"""An Auggie session asked for its handover at a tool call, then by reopening (design/73, part A).
Local fake hosts only. No account, service or real session is used."""
import io
import json
import os
from pathlib import Path
import pty
import shutil
import signal
import subprocess
import sys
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


def reopen_idle(case, word="on"):
    """The owner's own settings turn the idle reopening on: it is off where no file names it."""
    case.write(os.path.join(case.config, "agentik", "config.yaml"),
               "context:\n  auggie_reopen_idle: %s\n" % word)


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
        self.now += 60
        self.say("PromptSubmit", user_prompt="two")
        self.say("PreToolUse", tool_name="launch-process", tool_input={"command": "make test"})
        second = self.doc()["turns"][1]
        self.say("Stop", agent_stop_cause="end_turn")
        self.assertFalse(self.at_rest())
        self.assertEqual(self.doc()["turns"], [second])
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

    def test_a_late_stop_leaves_what_a_refused_event_made_unknown(self):
        """Review 4, F6. Turn 2 runs in another folder, so its events are refused, and then the late
        Stop of turn 1 lands."""
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        for event in ("PromptSubmit", "PreToolUse"):
            with self.subTest(event=event):
                self.launch()
                self.say("PromptSubmit", user_prompt="one")
                self.now += 60
                self.say(event, cwd=other, user_prompt="two", tool_name="view")
                self.say("Stop")
                self.assertEqual(self.doc()["turns"], [])
                self.assertFalse(self.at_rest())
                self.now += 400
                log = auggie_meter.Log(None, None, None, "/log", self.now - 300)
                self.assertEqual(auggie_session.reopen_refusal(self.doc(), log, self.now, 0)[0], 1)
                # A turn that began after the refused event, and its Stop, make the state known again.
                self.say("PromptSubmit", user_prompt="three")
                self.now += 60
                self.say("Stop")
                self.assertTrue(self.at_rest())
        with self.subTest("a Stop that says busy is over with the next one, and hides no refused event"):
            self.launch()
            self.say("PromptSubmit", user_prompt="one")
            self.now += 60
            self.say("Stop", agent_state="working")
            self.assertFalse(self.at_rest())
            self.now += 60
            self.say("Stop")
            self.assertTrue(self.at_rest())
            self.say("PromptSubmit", user_prompt="two")
            self.now += 60
            self.say("PreToolUse", cwd=other, tool_name="view")
            self.say("Stop", agent_state="working")
            self.now += 60
            self.say("Stop")
            self.assertFalse(self.at_rest())

    def test_a_refused_event_holds_the_handover_for_five_minutes_alone(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        self.say("PromptSubmit", user_prompt="write it")
        self.now += 5
        self.say("PreToolUse", cwd=other, tool_name="view")
        patch_meter(self.adapter.key, {"handover_state": "completed", "handed_over_at": self.now},
                    env=self.env, create=False)
        self.now += 5
        for busy, want in (True, "working"), (False, "idle"):
            self.say("Stop", **({"agent_state": "working"} if busy else {}))
            self.assertEqual(self.adapter.successor(self.env)[2]["agent_state"], "working")
            self.now += 301
            self.assertEqual(self.adapter.successor(self.env)[2]["agent_state"], want)
        self.say("PreToolUse", cwd=other, tool_name="view")
        self.now += 301
        self.assertEqual(self.adapter.successor(self.env)[2]["agent_state"], "working",
                         "no Stop has come since this event")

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
        self.say("PreToolUse", tool_name="launch-process")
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

    def test_a_call_without_an_end_and_the_handover(self):
        """Review 4, F2. The owner refused a call of the handover's own turn, before or after the
        handover. No turn is open and a Stop has come, so five still minutes end the wait for it."""
        def state():
            return self.adapter.successor(self.env)[2]["agent_state"]

        def handover():
            self.now += 5
            patch_meter(self.adapter.key, {"handover_state": "completed", "handed_over_at": self.now},
                        env=self.env, create=False)
            self.now += 5

        for first, second in ((handover, None), (None, handover)):
            with self.subTest("before" if second else "after"):
                self.launch()
                self.say("PromptSubmit", user_prompt="write it")
                if first:
                    first()
                self.say("PreToolUse", tool_name="launch-process")
                if second:
                    second()
                self.now += 301
                self.assertEqual(state(), "working", "its turn is open")
                self.say("Stop")
                self.now += 299
                self.assertEqual(state(), "working")
                self.now += 2
                self.assertEqual(state(), "idle")
                self.assertFalse(self.at_rest(), "a reopening still wants no call open")
                self.say("PreToolUse", tool_name="view")
                self.now += 301
                self.assertEqual(state(), "working", "no Stop has come since this call began")
        with self.subTest("a turn is still open"):
            self.launch()
            self.say("PromptSubmit", user_prompt="interrupted")
            self.say("PromptSubmit", user_prompt="write it")
            handover()
            self.say("PreToolUse", tool_name="view")
            self.say("Stop")
            self.now += 299
            self.assertEqual(state(), "working")
            self.now += 2
            self.assertEqual(state(), "idle", "the newest event is a Stop since the handover")

    def handed_over(self):
        """A turn that writes its handover at a call, and the end of that call and of that turn."""
        self.launch()
        self.say("PromptSubmit", user_prompt="write it")
        self.say("PreToolUse", tool_name="launch-process")
        self.now += 5
        patch_meter(self.adapter.key, {"handover_state": "completed", "handed_over_at": self.now},
                    env=self.env, create=False)
        self.now += 1
        self.say("PostToolUse", tool_name="launch-process")
        self.now += 1
        self.say("Stop", n=1)

    def states(self):
        """The state the supervisor reads 31 s, 301 s and a day after the last event."""
        start, said = self.now, []
        for wait in (31, 301, 86400):
            self.now = start + wait
            said.append(self.adapter.successor(self.env)[2]["agent_state"])
        self.now = start
        return said

    def test_after_the_handover_a_last_stop_ends_the_wait_for_all_that_is_open(self):
        """Review 5, F1. An Esc sends no Stop, so each later Stop closes the turn before its own. With a
        handover recorded, a Stop since it that is the newest event and five still minutes end the wait
        for all that is open, as main ends it after the quiet seconds."""
        def interrupted():
            self.now += 5
            self.say("PromptSubmit", user_prompt="interrupted")

        def with_a_call():
            interrupted()
            self.now += 1
            self.say("PreToolUse", tool_name="launch-process", tool_input={"command": "make test"})

        for name, opens in ("a turn interrupted", interrupted), ("an interrupted turn with a call", with_a_call):
            for twice in (False, True):
                with self.subTest(name, twice=twice):
                    self.handed_over()
                    opens()
                    self.now += 15
                    self.say("PromptSubmit", user_prompt="a whole turn")
                    self.now += 40
                    self.say("Stop", n=2)
                    if twice:
                        self.now += 2
                        self.say("Stop", n=2)
                    self.assertEqual(self.states(), ["working", "idle", "idle"])
                    self.assertFalse(self.at_rest(), "a reopening still wants nothing open")
        with self.subTest("a call begun after the handover beside an older turn that never stopped"):
            self.launch()
            self.say("PromptSubmit", user_prompt="interrupted")
            self.say("PromptSubmit", user_prompt="write it")
            self.now += 5
            patch_meter(self.adapter.key, {"handover_state": "completed", "handed_over_at": self.now},
                        env=self.env, create=False)
            self.now += 5
            self.say("PreToolUse", tool_name="view")
            self.now += 1
            self.say("Stop", n=1)
            self.now += 20
            self.say("PromptSubmit", user_prompt="a whole turn")
            self.now += 40
            self.say("Stop", n=2)
            self.assertEqual(self.states(), ["working", "idle", "idle"])

    def test_after_the_handover_what_came_since_the_last_stop_holds_the_wait(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        cases = (
            ("a turn open with one call running", [("PromptSubmit", dict(user_prompt="b")),
                                                   ("PreToolUse", dict(tool_name="launch-process"))]),
            ("a turn open with no call", [("PromptSubmit", dict(user_prompt="b"))]),
            ("a busy Stop", [("PromptSubmit", dict(user_prompt="c")), ("PromptSubmit", dict(user_prompt="d")),
                             ("Stop", dict(n=2, agent_state="working"))]),
            ("a refused event after the Stop", [("PromptSubmit", dict(user_prompt="c")),
                                                ("PromptSubmit", dict(user_prompt="d")),
                                                ("Stop", dict(n=2)),
                                                ("PreToolUse", dict(cwd=other, tool_name="view"))]),
        )
        for name, events in cases:
            with self.subTest(name):
                self.handed_over()
                for event, fields in events:
                    self.now += 20
                    self.say(event, **fields)
                self.assertEqual(self.states(), ["working"] * 3)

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
        reopen_idle(self)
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

    NOTICE = ("Agentik context meter reached RESPAWN (180k/180k tokens). "
              "Write a concise handover with ## Next act and run agentik harness respawn "
              "--handover FILE. When work is finished, write 'Wait for the next user request.' "
              "as the next act.")

    def settings(self):
        """Each way the idle reopening is off or on, and the notice that a prompt then gives."""
        owners = Path(self.config) / "agentik" / "config.yaml"
        repos = Path(self.repo) / ".agentik" / "config.yaml"
        on, bad = b"context:\n  auggie_reopen_idle: on\n", b"context:\n  a: \xff\n"
        for name, owner, repo, notice in (
                ("no settings file", None, None, self.NOTICE),
                ("off", on.replace(b"on\n", b"off\n"), None, self.NOTICE),
                ("the owner's file cannot be read", bad, None, self.NOTICE),
                ("the repository's file cannot be read", on, bad, self.NOTICE),
                ("on", on, None, None)):
            for path, raw in (owners, owner), (repos, repo):
                if path.exists():
                    path.unlink()
                if raw is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(raw)
            self.launch()
            yield name, notice

    def test_prompts_alone_past_respawn(self):
        """Batch 0101-4, review 2, F1: nothing else asks this session where no reopening follows."""
        for name, notice in self.settings():
            with self.subTest(name):
                self.assertEqual(self.context("SessionStart"), notice)
                for text in "one", "two", "three":
                    self.assertEqual(self.context("PromptSubmit", user_prompt=text), notice)
                    self.assertNotIn("hookSpecificOutput", self.say("Stop"))
                self.assertNotIn("handover_requested", self.doc())

    def test_prompts_after_a_request_that_is_not_followed(self):
        for name, notice in self.settings():
            with self.subTest(name):
                self.assertEqual(self.context("PromptSubmit", user_prompt="one"), notice)
                self.assertEqual(self.context(), auggie_session.HANDOVER_REQUEST)
                for text in "two", "three":
                    self.say("Stop")
                    self.assertEqual(self.context("PromptSubmit", user_prompt=text), notice)
                    self.assertIsNone(self.context(), "the request at a tool call is given once")

    def test_the_prompts_notice_stays_without_a_supervisor(self):
        reopen_idle(self)
        for event in ("SessionStart", "PromptSubmit"):
            with self.subTest(event=event):
                self.assertIsNone(self.context(event, user_prompt="one"))
        for name, env in (("no launch", {"AGENTIK_AUGGIE_LAUNCH": None}),
                          ("the supervisor has ended", {"AGENTIK_SUPERVISOR_PID": "0"})):
            self.launch()
            self.env.update(env)
            self.env = {k: v for k, v in self.env.items() if v is not None}
            for event in ("SessionStart", "PromptSubmit"):
                with self.subTest(name=name, event=event):
                    # Such a launch is not metered, so this reading is the payload's.
                    self.assertIn("respawn --handover FILE", self.context(
                        event, user_prompt="one", usage={"total_tokens": FULL}))
            self.assertIsNone(self.context())


class MayReopenTest(LaunchCase):
    """design/73, section 5: the five conditions, each with its reason in words."""

    def setUp(self):
        super().setUp()
        reopen_idle(self)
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

    def test_what_needs_no_file_is_asked_first(self):
        """The look comes once a second for as long as the client lives."""
        reads, words = [], []
        self.sup.child = mock.Mock(poll=lambda: None)
        real = dict(log=auggie_meter.read_log, settings=auggie_session.preferences_or_defaults)

        def count(name):
            return lambda *args, **kwargs: reads.append(name) or real[name](*args, **kwargs)

        for target, name, value in (
                (auggie_meter, "read_log", count("log")),
                (auggie_session, "preferences_or_defaults", count("settings")),
                (auggie_session, "last_key", lambda fd: self.key),
                (self.sup, "say", words.append)):
            patched = mock.patch.object(target, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        before = self.doc()
        for name, changes, key in (
                ("a turn", {"turns": [[None, 1]]}, 300), ("a call", {"tools": [["x", 1]]}, 300),
                ("unknown", {"unknown": 1}, 300), ("a background process", {"background": True}, 300),
                ("a handover", {"handover_state": "completed"}, 300),
                ("done", {"handover_reopened": True}, 300),
                ("a key", {}, 299), ("no terminal", {}, None)):
            with self.subTest(name=name):
                self.key = key and self.now - key
                patch_meter(self.adapter.key, changes, env=self.env)
                for _ in range(3):
                    self.assertFalse(self.adapter.signal(self.sup))
                self.assertEqual(reads, [])
                patch_meter(self.adapter.key, {name: before.get(name) for name in changes}, env=self.env)
        self.key = self.now - 300
        self.assertTrue(self.adapter.signal(self.sup))
        self.assertEqual(sorted(reads), ["log", "log", "settings", "settings"], "two looks")
        self.assertEqual(len(words), 1)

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


# A client in the shape of design/73, section 2. TEST_PLAN names what each start of it does.
CLIENT = r"""#!{python}
import json, os, signal, sys, time
from pathlib import Path
sys.path.insert(0, os.environ["TEST_ROOT"])
from agentik_harness.cli import main
from agentik_harness.hooks import handle_auggie_hook_event as hook
from tests import _auggie_host as host
calls = Path(os.environ["TEST_CALLS"])
turn = len(calls.read_text().splitlines()) if calls.exists() else 0
plan = json.loads(os.environ["TEST_PLAN"])[turn]
with calls.open("a") as f:
    f.write(json.dumps(dict(args=sys.argv[1:], at=time.time(), launch=os.environ["AGENTIK_LAUNCH_ID"])) + "\n")
sid, here = plan.get("sid", host.SID), os.getcwd()
def say(event, **fields):
    return hook(event, host.payload(here, sid, **fields))
def tool(name="view"):
    say("PreToolUse", tool_name=name)
    return say("PostToolUse", tool_name=name)
def ended(*_):
    if plan.get("prompt_at_the_end"):
        say("PromptSubmit", user_prompt="typed just before")
    if plan.get("stays"):
        say("PromptSubmit", user_prompt="still here")
        say("Stop")
        return
    time.sleep(plan.get("slow", 0))
    os._exit(plan.get("signal_exit", 0))
signal.signal(signal.SIGTERM, ended)
time.sleep(plan.get("waits", 0))
say("SessionStart")
time.sleep(plan.get("waits_before_prompt", 0))
if plan.get("prompt", True):
    last = [arg for arg in sys.argv[1:] if arg != "--"][-1:] or ["the owner's first"]
    say("PromptSubmit", user_prompt=last[0] + plan.get("added", ""))
for text in plan.get("turns", ()):
    say("Stop", turn_id=text)
    say("PromptSubmit", user_prompt=text, turn_id=text)
if plan.get("log", True):
    host.write_log(os.environ["HOME"], here, plan.get("total", 179999), sid)
for _ in range(plan.get("tools", 0)):
    reply = tool()
    with open(os.environ["TEST_CONTEXT"], "a") as f:
        f.write(json.dumps(reply.get("hookSpecificOutput")) + "\n")
if plan.get("handover"):
    say("PreToolUse", tool_name="launch-process")
    Path("handover.md").write_text("## Next act\nRun check %d.\n" % turn)
    assert main(["respawn", "--handover", "handover.md"]) == 0
    say("PostToolUse", tool_name="launch-process")
if plan.get("done"):
    assert main(["respawn", "--done"]) == 0
if plan.get("stop", True):
    say("Stop", turn_id="last")
name = "%s.jsonl" % sid
for other in plan.get("logs_in", ()):
    host.write_log(os.environ["HOME"], other, 179999, sid)
if "logs_in" in plan:
    (host.folder(os.environ["HOME"], here) / name).unlink()
end = time.time() + plan.get("lives", 20)
while time.time() < end:
    time.sleep(0.02)
sys.exit(plan.get("exit", 0))
"""


class ReopenTest(HarnessBase):
    def setUp(self):
        super().setUp()
        reopen_idle(self)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.calls = Path(self.tmp) / "calls"
        self.contexts = Path(self.tmp) / "contexts"
        host = Path(self.tmp) / "auggie"
        host.write_text(CLIENT.replace("{python}", sys.executable))
        host.chmod(0o755)
        root = str(Path(__file__).resolve().parents[1])
        os.environ.update(AUGGIE_BIN=str(host), TEST_CALLS=str(self.calls), TEST_ROOT=root,
                          TEST_CONTEXT=str(self.contexts), PYTHONPATH=root + "/plugin/lib")
        for name, value in (("IDLE_SECONDS", 0), ("last_key", lambda fd: 1000.0)):
            patched = mock.patch.object(auggie_session, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def run_host(self, *plan, flags=(), **kwargs):
        """One supervisor over clients that do as `plan` says. Returns its exit and its two outputs.
        No session log of an earlier run is left: beside a full one, and with no wait, a client is
        rightly reopened between its start and its first prompt."""
        if self.calls.exists():
            self.calls.unlink()
        shutil.rmtree(Path(self.home) / ".augment" / "sessions-v2", ignore_errors=True)
        os.environ["TEST_PLAN"] = json.dumps(plan)
        out, err = io.StringIO(), kwargs.pop("err", None) or io.StringIO()
        self.adapter = kwargs.pop("adapter", None) or AuggieAdapter(list(flags))
        self.sup = SessionSupervisor(kwargs.pop("args", list(flags)), agy_bin=os.environ["AUGGIE_BIN"],
                                     adapter=self.adapter, auto_rotate=True, out=out, err=err,
                                     **dict(dict(poll_interval=0.05, quiet_seconds=0), **kwargs))
        self.restored, restore = [], self.sup.restore_tty

        def count():
            self.restored.append(self.sup.child.returncode)
            restore()

        self.sup.restore_tty = count
        code = self.sup.run()
        return code, out.getvalue(), err.getvalue()

    def starts(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def records(self):
        return [read_meter("auggie-" + call["launch"], os.environ) for call in self.starts()]

    def log_path(self):
        return str(_auggie_host.folder(self.home, os.getcwd()) / (SID + ".jsonl"))

    def test_from_idle_to_a_new_session(self):
        code, _, err = self.run_host({"turns": ["a", "b"]}, {"handover": True},
                                     {"sid": "fresh", "total": 5, "lives": 0},
                                     flags=["--model", "m"])
        self.assertEqual(code, 0, err)
        first, second, third = self.starts()
        self.assertEqual(second["args"], ["--model", "m", "--session", self.log_path(),
                                          auggie_session.HANDOVER_REQUEST])
        self.assertEqual(third["args"][:2], ["--model", "m"])
        self.assertEqual(len(third["args"]), 3)
        self.assertIn("Run check 1.", third["args"][2])
        self.assertEqual(len({call["launch"] for call in self.starts()}), 3)
        self.assertEqual(err.count("reopened in the same conversation, to ask for its handover"), 1)
        self.assertEqual(len(self.sup.rotations), 1, "a reopening is no rotation")
        self.assertEqual(self.restored[:3], [0, 0, 0])
        old, new, _ = self.records()
        self.assertTrue(old["closed"])
        self.assertNotIn("reopening", old)
        self.assertEqual((new["session_id"], new["handover_requested"], new["handover_reopened"],
                          new["submitted"]), (SID, 1, True, True))
        self.assertEqual(new["owner_turn_ids"], old["owner_turn_ids"])
        self.assertEqual(new["user_turns"], 3)
        self.assertNotIn("turns", {k: v for k, v in new.items() if v})

    def test_asked_at_a_tool_call_then_by_reopening_and_never_again(self):
        code, _, err = self.run_host({"tools": 2}, {"tools": 2, "lives": 1})
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.starts()), 2)
        said = [json.loads(line) for line in self.contexts.read_text().splitlines()]
        self.assertEqual([bool(one) for one in said], [True, False, False, False])

    def test_only_at_respawn_and_with_the_setting_on(self):
        for name, plan, setting in (("below", {"total": 161999}, "on"), ("off", {}, "off"),
                                    ("a turn is open", {"stop": False, "waits_before_prompt": 0.5}, "on")):
            with self.subTest(name=name):
                self.write(os.path.join(self.repo, ".agentik", "config.yaml"),
                           "context:\n  auto_handover_interactive: %s\n" % setting)
                code, _, err = self.run_host(dict(plan, lives=0.6))
                self.assertEqual((code, err, len(self.starts())), (0, "", 1))

    def test_off_unless_its_own_setting_is_on(self):
        """Batch 0101-4, review 1, F1: the supervisor ends an idle client only where both are on."""
        settings = Path(self.config) / "agentik" / "config.yaml"
        for name, text, starts in (
                ("no settings file", None, 1),
                ("the old setting alone", "context:\n  auto_handover_interactive: on\n", 1),
                ("off", "context:\n  auggie_reopen_idle: off\n", 1),
                ("no word for on", "context:\n  auggie_reopen_idle: soon\n", 1),
                ("no value", "context:\n  auggie_reopen_idle:\n", 1),
                ("a list", "context:\n  auggie_reopen_idle: [on]\n", 1),
                ("no settings in it", "context: text\n", 1),
                ("on", "context:\n  auggie_reopen_idle: on\n", 2),
                ("true", "context:\n  auggie_reopen_idle: true\n", 2),
                ("on, and automatic handover off",
                 "context:\n  auggie_reopen_idle: on\n  auto_handover_interactive: off\n", 1)):
            with self.subTest(name=name):
                settings.unlink() if text is None else self.write(settings, text)
                code, _, err = self.run_host({"lives": 0.6 if starts == 1 else 20}, {"lives": 0})
                self.assertEqual((code, len(self.starts())), (0, starts), err)
                self.assertEqual("reopened in the same conversation" in err, starts == 2)

    def test_the_request_at_a_tool_call_needs_no_reopening(self):
        reopen_idle(self, "off")
        code, _, err = self.run_host({"tools": 2, "lives": 0.6})
        self.assertEqual((code, err, len(self.starts())), (0, "", 1))
        said = [json.loads(line) for line in self.contexts.read_text().splitlines()]
        self.assertEqual([one and one["additionalContext"] for one in said],
                         [auggie_session.HANDOVER_REQUEST, None])

    def test_settings_that_cannot_be_read_end_no_supervisor(self):
        path = Path(self.repo) / ".agentik" / "config.yaml"
        path.parent.mkdir()
        doc, log = {"workspace": self.repo}, auggie_meter.Log(FULL, None, None, "/log", 0)
        self.assertTrue(auggie_session._at_respawn(doc, log, os.environ))
        # A file with no settings in it leaves the owner's; one that is no text leaves the defaults alone,
        # and the reopening is off there.
        for raw, asked in ((b"context:\n  respawn_pct: none of it\n", False), (b"context: text\n", True),
                           (b"context:\n  a: \xff\n", False)):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                self.assertEqual(auggie_session._at_respawn(doc, log, os.environ), asked)

    def test_a_launchs_own_flags(self):
        for flags, before, after in (
                (["--session", "/old.jsonl", "--model", "m"], ["--model", "m"], []),
                (["--session=/old.jsonl"], [], []), (["--resume", "old", "-c"], [], []),
                (["--model", "m", "--", "--do it"], ["--model", "m"], ["--"]), (["do it"], [], [])):
            with self.subTest(flags=flags):
                adapter = AuggieAdapter(flags, allow_prompt=True)
                self.assertEqual(adapter.reopen(SID, "/new.jsonl"), before + [
                    "--session", "/new.jsonl", auggie_session.HANDOVER_REQUEST] + after)
                note = Path(self.repo) / "note.md"
                note.write_text("## Next act\nx\n")
                args = adapter.seed(note)
                self.assertEqual(args[:-1], before + after)
        with self.assertRaisesRegex(ValueError, "requires a value"):
            AuggieAdapter(["--session"])

    def test_a_client_that_ends_long_after_the_signal(self):
        code, _, err = self.run_host({"slow": 1.5}, {"handover": True},
                                     {"sid": "fresh", "total": 5, "lives": 0}, kill_grace=0.1)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.starts()), 3)
        first, second, _ = self.starts()
        self.assertGreater(second["at"] - first["at"], 1.5)

    def test_sigterm_alone(self):
        sent = []
        real = subprocess.Popen.send_signal

        def note(child, number):
            sent.append(number)
            real(child, number)

        with mock.patch.object(subprocess.Popen, "send_signal", note):
            self.run_host({"slow": 1}, {"lives": 0.3}, kill_grace=0.1)
        self.assertEqual(sent, [signal.SIGTERM])

    def test_a_client_that_goes_on_gets_no_second_signal(self):
        # It ends after the signal is outlived: within OUTLIVED_SECONDS it would be reopened.
        with mock.patch.object(auggie_session, "OUTLIVED_SECONDS", 0.5):
            code, _, err = self.run_host({"stays": True, "lives": 2})
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.starts()), 1)
        self.assertEqual(err.count("went on after the signal"), 1)
        self.assertEqual(err.count("is now reopened"), 1)
        self.assertIn("--reopen " + SID, err)

    def test_a_prompt_just_before_the_signal(self):
        """Its event takes the mark away, and the client still ends within OUTLIVED_SECONDS of the
        signal: the reopening goes on (design/73 section 6 step 1, refute-73b F3). Until batch 0101-4
        this test claimed that the client ended and none was started, and the conversation was named."""
        code, _, err = self.run_host({"prompt_at_the_end": True, "slow": 0.3}, {"lives": 0})
        self.assertEqual(code, 0, err)
        first, second = self.starts()
        self.assertEqual(second["args"][-1], auggie_session.HANDOVER_REQUEST)
        self.assertEqual(err.count("went on after the signal"), 1)
        self.assertNotIn("--reopen", err)
        self.assertEqual(self.records()[1]["submitted"], True)

    def test_an_event_between_the_two_looks(self):
        self.sup = None
        said = []

        def event(supervisor, words):
            said.append(words)
            if "is now reopened" in words and len(said) == 1:
                handle_auggie_hook_event("PromptSubmit", _auggie_host.payload(os.getcwd(), user_prompt="x"),
                                         supervisor.child_env())

        with mock.patch.object(SessionSupervisor, "say", event):
            code, _, err = self.run_host({"lives": 1.2})
        self.assertEqual((code, len(self.starts())), (0, 1))
        self.assertEqual(said[1:], ["It is not reopened: a turn is open."])
        self.assertNotIn("handover_reopened", self.records()[0])

    def test_the_text_confirms_and_nothing_else(self):
        def doc(**fields):
            return dict(dict(session_id=SID), **fields)

        adapter = AuggieAdapter([])
        adapter.reopen(SID, "/log")
        for fields, unconfirmed in (({}, True), ({"tool_observed": True}, True), ({"submitted": False}, True),
                                    ({"submitted": True}, False), ({"handover_state": "completed"}, False)):
            with self.subTest(fields=fields):
                self.assertEqual(adapter.unconfirmed(doc(**fields)), unconfirmed)

    def test_the_two_clocks(self):
        now = [10000.0]
        sup = SessionSupervisor([], adapter=AuggieAdapter([]), auto_rotate=True, clock=lambda: now[0])
        with mock.patch("subprocess.Popen") as client:
            client.return_value.pid = 999999999
            sup.spawn()
            now[0] += 590
            sup.adapter.reopen(SID, "/log")
            sup.spawn()
            self.assertEqual((sup.hop_started, sup.confirm_started), (10000.0, 10590.0))
            sup.rotations = [10000.0]
            self.assertFalse(sup.may_rotate(True, {"user_turns": 1})[0])
            now[0] += 10
            self.assertTrue(sup.may_rotate(True, {"user_turns": 1})[0])
            sup.adapter.seed(self.note())
            sup.spawn()
            self.assertEqual(sup.hop_started, 10600.0)

    def note(self):
        note = Path(self.repo) / "note.md"
        note.write_text("## Next act\nx\n")
        return note

    # design/73, section 7, row by row.

    def test_row_1_the_log_is_not_found_or_two_are(self):
        for logs, words in ([], "missing session log"), (["/a", "/b"], "more than one session log"):
            with self.subTest(words=words):
                code, _, err = self.run_host({"logs_in": logs, "lives": 0.8})
                self.assertEqual((code, len(self.starts())), (0, 1))
                self.assertEqual(err.count(words), 1)
                self.assertEqual(len(err.splitlines()), 1)

    def line_to_type(self, err):
        self.assertEqual(err.splitlines()[-1], "agentik harness session --host auggie --reopen " + SID)
        self.assertEqual(err.count("--reopen"), 1)
        self.assertNotIn("auggie --session", err)

    def test_row_2_the_reopened_client_ends_with_an_error_or_unconfirmed(self):
        for name, plan, want in (
                ("an error", {"lives": 0.3, "exit": 3}, 3), ("unconfirmed", {"prompt": False, "lives": 0.3}, 2),
                ("an error and unconfirmed", {"prompt": False, "lives": 0.3, "exit": 3}, 3),
                ("another text", {"added": " ", "lives": 0.3}, 2),
                ("another conversation", {"sid": "another", "lives": 0.3}, 2)):
            with self.subTest(name=name):
                code, _, err = self.run_host({}, plan)
                self.assertEqual(code, want, err)
                self.assertEqual(len(self.starts()), 2, "no second try")
                self.line_to_type(err)
        with self.subTest("it does not start"):
            spawn = subprocess.Popen

            def once(argv, **kwargs):
                if "--session" in argv:
                    raise OSError("no such program")
                return spawn(argv, **kwargs)

            with mock.patch.object(subprocess, "Popen", once):
                code, _, err = self.run_host({})
            self.assertEqual(code, 127)
            self.assertIn("agentik harness session --host auggie --reopen " + SID, err.splitlines())

    def test_a_recorded_handover_and_an_end_with_an_error(self):
        """Review 4, F3. No session follows it, so its file is named, with the line that does."""
        ends = {"handover": True, "lives": 0, "exit": 3}
        first = {"sid": "first", "total": 5, "lives": 0}
        # After a hop, the successor's own handover is named, and not the one that it was started with.
        for name, plan, hops in (("a first session", [dict(ends, total=5)], 0),
                                 ("a reopened one", [{}, ends], 0),
                                 ("a successor", [dict(first, handover=True), dict(ends, total=5)], 1)):
            with self.subTest(name=name):
                # The quiet time is long, so each client ends by itself and is not ended.
                code, _, err = self.run_host(*plan, quiet_seconds=30)
                self.assertEqual((code, len(self.starts()), len(self.sup.rotations)), (3, len(plan), hops))
                path = os.path.join(os.getcwd(), "handover.md")
                self.assertEqual(err.splitlines()[-1],
                                 "agentik harness session --host auggie --handover " + path)
                self.assertEqual(err.count("ended with an error"), 1)
                self.assertEqual(err.count("--handover"), 1)
                self.assertNotIn("--reopen", err)
        with self.subTest("no pending work"):
            code, _, err = self.run_host({"done": True, "lives": 0, "exit": 3, "total": 5})
            self.assertEqual((code, err), (3, ""))

    def test_a_signal_to_the_supervisor(self):
        """It names no prompt as unconfirmed where the prompt was confirmed."""
        for name, plan, words in (("confirmed", {"total": 5}, ""),
                                  ("unconfirmed", {"total": 5, "prompt": False}, "did not confirm")):
            with self.subTest(name=name):
                adapter = AuggieAdapter([])
                args, sent = adapter.seed(str(self.note())), []

                def look(poll=SessionSupervisor.successor):
                    got = poll(self.sup)
                    if got[2].get("last_stop") and not sent:
                        sent.append(os.kill(os.getpid(), signal.SIGTERM))
                    return got

                self.err = io.StringIO()
                with mock.patch.object(SessionSupervisor, "successor", lambda _: look()), \
                        self.assertRaises(SystemExit) as end:
                    self.run_host(plan, adapter=adapter, args=args, err=self.err)
                self.assertEqual(end.exception.code, 128 + signal.SIGTERM)
                self.assertEqual(len(sent), 1)
                if words:
                    self.assertIn(words, self.err.getvalue())
                else:
                    self.assertEqual(self.err.getvalue(), "")

    def test_row_3_it_lives_and_nothing_is_confirmed(self):
        with mock.patch.object(auggie_session, "START_TIMEOUT", 0.4):
            code, _, err = self.run_host({}, {"prompt": False, "lives": 1.5})
            words = [line for line in err.splitlines() if "is not confirmed" in line]
            self.assertEqual(len(words), 1)
            self.assertNotIn("agentik harness", words[0])
            self.assertLess(err.index(words[0]), err.index("--reopen"), "the line comes at its end alone")
            with self.subTest("the text comes late, and the session goes on as one that was confirmed"):
                code, _, err = self.run_host({}, {"waits": 1, "handover": True, "lives": 9, "exit": 9},
                                             {"sid": "fresh", "total": 5, "lives": 0})
                self.assertEqual((code, len(self.starts())), (0, 3), err)
                self.assertEqual(err.count("is not confirmed"), 1)
                self.assertNotIn("--reopen", err)

    def test_the_confirmations_clock_starts_with_the_reopened_client(self):
        with mock.patch.object(auggie_session, "START_TIMEOUT", 2):
            code, _, err = self.run_host({"waits": 2.2}, {"waits": 0.3, "lives": 1})
        self.assertEqual((code, len(self.starts())), (0, 2))
        self.assertNotIn("is not confirmed", err)

    def test_the_text_confirms_after_another_prompt(self):
        adapter = AuggieAdapter([])
        sup = SessionSupervisor([], adapter=adapter, auto_rotate=True)
        adapter.reopen(SID, "/log")
        adapter.prepare(sup)
        for text, unconfirmed in (("typed first", True), (auggie_session.HANDOVER_REQUEST, False)):
            handle_auggie_hook_event("PromptSubmit", _auggie_host.payload(self.repo, user_prompt=text),
                                     sup.child_env())
            self.assertEqual(adapter.unconfirmed(read_meter(adapter.key, sup.env)), unconfirmed)

    def test_row_5_the_reopened_turn_ends_with_no_handover(self):
        code, _, err = self.run_host({}, {"lives": 1, "turns": ["more"]})
        self.assertEqual((code, len(self.starts())), (0, 2))
        self.assertEqual(len(err.splitlines()), 1)

    def test_row_7_the_supervisor_dies_between_the_signal_and_the_start(self):
        def dead(name, sid, **fields):
            doc = dict(session_id=sid, workspace=os.path.realpath(self.repo), supervisor_pid="999999999",
                       reopening={"purpose": "handover", "conversation": sid, "signalled_at": 5})
            patch_meter("auggie-" + name, dict(doc, **fields), env=os.environ)

        dead("one", SID)
        dead("two", "elsewhere", workspace=self.tmp)
        dead("three", "lives", supervisor_pid=str(os.getpid()))
        dead("four", "unsignalled", reopening={"purpose": "handover", "conversation": "unsignalled"})
        os.environ["TEST_PLAN"] = json.dumps([{"lives": 0, "total": 5}] * 3)
        sub = os.path.join(self.repo, "sub")
        os.makedirs(sub)
        os.chdir(sub)
        code, _, err = self.run_cli("session", "--host", "auggie", "--auto-rotate")
        self.assertEqual(code, 0)
        self.line_to_type(err)
        for name in ("elsewhere", "lives", "unsignalled"):
            self.assertNotIn(name, err)
        self.assertEqual(self.run_cli("session", "--host", "auggie", "--auto-rotate")[2], "", "named once")
        os.chdir(self.repo)
        dead("one", SID)
        dead("older", SID)
        _auggie_host.write_log(self.home, os.getcwd(), FULL)
        os.environ["TEST_PLAN"] = json.dumps([{}, {}, {"handover": True},
                                              {"sid": "fresh", "total": 5, "lives": 0}])
        code, _, err = self.run_cli("session", "--host", "auggie", "--quiet-seconds", "0", "--reopen", SID)
        self.assertEqual((code, err), (0, ""))
        for name in ("one", "older"):
            self.assertNotIn("reopening", read_meter("auggie-" + name, os.environ))

    def test_reopen_starts_a_supervisor_on_the_conversation(self):
        for word in ("on", "off"):
            with self.subTest(auggie_reopen_idle=word):
                reopen_idle(self, word)
                self.typed_reopen()

    def typed_reopen(self):
        for path in (self.calls, self.contexts):
            if path.exists():
                path.unlink()
        _auggie_host.write_log(self.home, os.getcwd(), FULL)
        os.environ["TEST_PLAN"] = json.dumps([{"tools": 1, "handover": True},
                                              {"sid": "fresh", "total": 5, "lives": 0}])
        code, _, err = self.run_cli("session", "--host", "auggie", "--quiet-seconds", "0", "-m", "m",
                                    "--reopen", SID)
        self.assertEqual((code, err), (0, ""))
        first, second = self.starts()
        self.assertEqual(first["args"], ["--model", "m", "--session", self.log_path(),
                                         auggie_session.HANDOVER_REQUEST])
        self.assertIn("Run check 0.", second["args"][-1])
        self.assertNotIn("--session", second["args"])
        self.assertEqual(json.loads(self.contexts.read_text()), None, "the request is made once")
        doc = self.records()[0]
        self.assertEqual((doc["session_id"], doc["submitted"]), (SID, True))

    def test_reopen_beside_a_start_prompt(self):
        """`agentik session run` sets `run.prompt` for every start; the reopening's text goes alone."""
        _auggie_host.write_log(self.home, os.getcwd(), FULL)
        os.environ["TEST_PLAN"] = json.dumps([{"done": True, "lives": 0}])
        os.environ["AGENTIK_START_PROMPT"] = "Read the newest charter."
        code, _, err = self.run_cli("session", "--host", "auggie", "--reopen", SID)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([call["args"] for call in self.starts()],
                         [["--session", self.log_path(), auggie_session.HANDOVER_REQUEST]])

    def test_reopen_that_is_not_confirmed(self):
        _auggie_host.write_log(self.home, os.getcwd(), FULL)
        os.environ["TEST_PLAN"] = json.dumps([{"prompt": False, "lives": 0}])
        code, _, err = self.run_cli("session", "--host", "auggie", "--reopen", SID)
        self.assertEqual(code, 2)
        self.assertIn("--reopen " + SID, err)

    # Review 4, F1 and F5: one client for one conversation, in whatever folder.

    def process(self):
        """A process of this test alone, which lives until the test ends, and its start."""
        child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL)
        self.addCleanup(child.wait)
        self.addCleanup(child.stdin.close)
        return child.pid, auggie_session._began(child.pid)

    def holds(self, name="other", **fields):
        """The record of another supervisor of this conversation, in another checkout."""
        doc = dict(session_id=SID, workspace="/made/up/checkout", supervisor_pid="999999999")
        patch_meter("auggie-" + name, dict(doc, **fields), env=os.environ)
        return os.path.join(self.state, "agentik-harness", "sessions", "auggie-" + name, "meter.json")

    def reopen(self):
        code, out, err = self.run_cli("session", "--host", "auggie", "--quiet-seconds", "0", "--reopen", SID)
        return code, " ".join((out + err).split())

    def test_reopen_while_another_session_of_the_conversation_lives(self):
        _auggie_host.write_log(self.home, os.getcwd(), FULL)
        os.environ["TEST_PLAN"] = json.dumps([{"lives": 0, "total": 5}] * 9)
        pid, began = self.process()
        self.assertAlmostEqual(began, time.time(), delta=60)
        mark = {"purpose": "handover", "conversation": SID, "signalled_at": 5}
        here = os.path.realpath(self.repo)
        for name, fields, words in (
                ("its supervisor lives", dict(supervisor_pid=str(pid), supervisor_began=began),
                 "another session of it lives in /made/up/checkout"),
                ("a record of before the start times", dict(supervisor_pid=str(pid)), "another session of it"),
                ("its client alone", dict(client_pid=pid, client_began=began, workspace=here, reopening=mark),
                 "is still ending. The same line may be typed again later")):
            with self.subTest(name=name):
                path = self.holds(**fields)
                code, said = self.reopen()
                self.assertEqual(code, 2)
                self.assertIn(words, said)
                self.assertNotIn(str(pid), said)
                self.assertFalse(self.calls.exists())
                self.assertEqual(read_meter("auggie-other", os.environ).get("reopening"),
                                 fields.get("reopening"), "the conversation is still to be named")
                os.unlink(path)

    def test_reopen_where_no_other_session_of_the_conversation_lives(self):
        _auggie_host.write_log(self.home, os.getcwd(), FULL)
        os.environ["TEST_PLAN"] = json.dumps([{"lives": 0, "total": 5}] * 9)
        pid, began = self.process()
        both = dict(supervisor_pid=str(pid), supervisor_began=began, client_pid=pid, client_began=began)
        for name, fields, written in (
                ("closed", dict(both, closed=True), 0),
                ("another conversation", dict(both, session_id="another"), 0),
                ("both have ended", dict(client_pid=999999999), 0),
                ("the ids are other programs'", dict(both, supervisor_began=began - 60,
                                                     client_began=began - 60), 0),
                ("a record of before the start times", dict(supervisor_pid=str(pid)), began - 60)):
            with self.subTest(name=name):
                path = self.holds(**fields)
                if written:
                    os.utime(path, (written, written))
                self.assertEqual(self.reopen(), (0, ""))
                os.unlink(path)

    def test_a_conversation_is_named_though_the_supervisors_id_is_another_programs(self):
        pid, began = self.process()
        self.holds(supervisor_pid=str(pid), supervisor_began=began - 60,
                   workspace=os.path.realpath(self.repo), reopening={"signalled_at": 5})
        os.environ["TEST_PLAN"] = json.dumps([{"lives": 0, "total": 5}])
        self.line_to_type(self.run_cli("session", "--host", "auggie", "--auto-rotate")[2])

    def test_a_supervisor_reopens_no_conversation_that_another_holds(self):
        pid, _ = self.process()
        for fields, words in ((dict(supervisor_pid=str(pid)), "another session of it lives in /made/up"),
                              (dict(client_pid=pid), "its client in /made/up/checkout is still ending")):
            with self.subTest(words=words):
                path = self.holds(**fields)
                code, _, err = self.run_host({"lives": 1}, {"lives": 0})
                self.assertEqual((code, len(self.starts())), (0, 1))
                self.assertEqual((len(err.splitlines()), err.count(words)), (1, 1), err)
                self.assertNotIn(str(pid), err)
                self.assertNotIn("reopening", self.records()[0])
                os.unlink(path)

    def test_another_takes_the_conversation_while_the_client_ends(self):
        pid, _ = self.process()
        wait = SessionSupervisor._wait_for_the_end

        def taken(supervisor, child):
            self.holds(supervisor_pid=str(pid))
            return wait(supervisor, child)

        with mock.patch.object(SessionSupervisor, "_wait_for_the_end", taken):
            code, _, err = self.run_host({}, {"lives": 0})
        self.assertEqual((code, len(self.starts())), (2, 1))
        self.assertIn("another session of it lives in /made/up/checkout", " ".join(err.split()))
        self.assertNotIn("--reopen", err)
        self.assertTrue(read_meter(self.adapter.key, os.environ)["closed"])

    def test_the_record_names_the_client(self):
        self.run_host({"total": 5, "lives": 1})
        doc = self.records()[0]
        self.assertEqual(doc["client_pid"], self.sup.child.pid)
        self.assertEqual(doc["supervisor_began"], auggie_session._began(os.getpid()))
        self.assertAlmostEqual(doc["client_began"], self.starts()[0]["at"], delta=30)

    def test_reopen_is_refused(self):
        def refused(words, *args):
            code, out, err = self.run_cli("session", *args)
            self.assertEqual(code, 2, (out, err))
            self.assertIn(words, " ".join((out + err).split()))
            self.assertFalse(self.calls.exists())

        mine = ("--host", "auggie", "--reopen", SID)
        refused("missing session log", *mine)
        _auggie_host.write_log(self.home, os.getcwd(), FULL)
        refused("requires --host auggie", "--host", "agy", "--reopen", SID)
        refused("requires --host auggie", "--host", "claude", "--reopen", SID)
        refused("not a conversation id", "--host", "auggie", "--reopen", "../x")
        for more in (["-i", "x"], ["--handover", "x"], ["--exec"], ["--headless"]):
            refused("--reopen takes no", *(mine + tuple(more)))
        from agentik_core import checkout_writer
        with checkout_writer.hold(os.curdir):
            refused("already locked", *mine)
