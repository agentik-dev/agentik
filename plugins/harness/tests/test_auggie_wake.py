"""A waiting message reopens an idle Auggie session in the same conversation (design/73, part B).
Local fake hosts and a stand-in for Session's `line wake` only. No account, service or real session."""
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from unittest import mock

from agentik_harness import auggie_session
from agentik_harness.auggie_session import AuggieAdapter
from agentik_harness.meter import patch_meter, read_meter
from tests import _auggie_host
from tests.test_auggie_reopen import FULL, SID, LaunchCase, ReopenTest, reopen_idle

TEXT = "A message waits: run agentik session line show m1."


class PurposeTest(LaunchCase):
    """Item 1: the purpose is a field of the record and of the adapter."""

    def test_a_message_keeps_part_as_requests_as_they_stood(self):
        adapter = AuggieAdapter(["--model", "m", "--"])
        args = adapter.reopen(SID, "/log.jsonl", {"session_id": SID, "user_turns": 2}, "message", TEXT)
        self.assertEqual(args, ["--model", "m", "--session", "/log.jsonl", TEXT, "--"])
        self.assertEqual((adapter.purpose, adapter.text), ("message", TEXT))
        self.assertEqual(adapter.expected, auggie_session._digest(TEXT))
        self.assertEqual(adapter.carried, {"session_id": SID, "user_turns": 2, "reopened": True,
                                           "purpose": "message"})
        asked = adapter.reopen(SID, "/log.jsonl", {"handover_requested": 1}, "message", TEXT)
        self.assertEqual(asked[-2], TEXT)
        self.assertEqual((adapter.carried["handover_requested"], "handover_reopened" in adapter.carried),
                         (1, False))
        adapter.reopen(SID, "/log.jsonl", {})
        self.assertEqual((adapter.carried["purpose"], adapter.carried["handover_requested"],
                          adapter.carried["handover_reopened"]), ("handover", 1, True))

    def test_the_words_go_by_the_purpose(self):
        adapter = AuggieAdapter([])
        adapter.reopen(SID, "/log.jsonl", {}, "message", TEXT)
        words = adapter.failure(os.environ)
        self.assertIn("waiting message", words)
        self.assertNotIn("handover", words)
        # With no record to read, it says neither that the message was taken nor given back.
        self.assertIn("it is not known whether it took the message", words)
        self.assertNotIn("given back", words)
        self.assertTrue(words.endswith("agentik harness session --host auggie --reopen " + SID))
        # A handover that nobody asked for confirms no message; it confirms part A's request.
        self.assertTrue(adapter.unconfirmed({"handover_state": "completed"}))
        self.assertFalse(adapter.unconfirmed({"submitted": True}))
        adapter.reopen(SID, "/log.jsonl", {})
        self.assertIn("asked for its handover", adapter.failure(os.environ))
        self.assertFalse(adapter.unconfirmed({"handover_state": "completed"}))

    def test_a_wake_signalled_after_a_confirmed_handover_reopening(self):
        # Review 2 of batch 0102-1, observation 1: the record confirms the handover request, not the
        # message of the wake that was signalled since.
        self.adapter.reopen(SID, "/log.jsonl", {"session_id": SID})
        self.adapter.prepare(self.sup)
        patch_meter(self.adapter.key, {"submitted": True}, env=self.sup.env, create=False)
        self.assertEqual(self.doc()["submitted"], True)
        self.adapter.purpose, self.adapter.text, self.adapter.signalled = "message", TEXT, True
        words = self.adapter.failure(self.sup.env)
        self.assertIn("which it has not taken; the message is given back.", words)
        self.assertNotIn("took it", words)
        self.assertTrue(words.endswith("agentik harness session --host auggie --reopen " + SID))

    def test_the_record_names_the_purpose(self):
        self.adapter.reopen(SID, "/log.jsonl", {"session_id": SID}, "message", TEXT)
        self.adapter.prepare(self.sup)
        self.assertEqual(self.doc()["purpose"], "message")
        self.assertEqual(self.doc()["expected"], auggie_session._digest(TEXT))


# A stand-in for Session's `line wake`, in the words of brief A1's interface. TEST_WAKE names the
# answer of each act in turn: due, a `why`, exit2, fail, late, torn or other; then none, or ok.
STANDIN = r"""#!{python}
import json, os, sys, time
from pathlib import Path
calls, args = Path(os.environ["TEST_WAKE_CALLS"]), sys.argv[1:]
before = [json.loads(line)["args"] for line in calls.read_text().splitlines()] if calls.exists() else []
with calls.open("a") as f:
    f.write(json.dumps(dict(args=args, at=time.time())) + "\n")
if args[:2] != ["line", "wake"] or args[2:3] not in (["take"], ["return"]):
    sys.exit(2)
plan = json.loads(os.environ.get("TEST_WAKE", "{}")).get(args[2], [])
n = sum(1 for one in before if one[2] == args[2])
answer = plan[n] if n < len(plan) else ("none" if args[2] == "take" else "ok")
form, text = "agentik.line-wake/1", os.environ["TEST_TEXT"]
if answer == "exit2":
    sys.exit(2)
if answer == "fail":
    sys.stderr.write("the record could not be written\n")
    sys.exit(1)
if answer == "late":
    time.sleep(2)
if answer == "torn":
    sys.stdout.write('{"form": "agentik.line-wake/1", "due": tr')
elif answer == "other":
    print(json.dumps({"form": "agentik.line-wake/2", "due": True, "ids": ["m1"], "text": text}))
elif answer in ("due", "late"):
    print(json.dumps({"form": form, "due": True, "ids": ["m1"], "text": text}))
elif answer == "ok":
    print(json.dumps({"form": form, "returned": ["m1"]}))
else:
    print(json.dumps({"form": form, "due": False, "why": answer}))
"""


def standin(case):
    path = Path(case.tmp) / "agentik-session"
    path.write_text(STANDIN.replace("{python}", sys.executable))
    path.chmod(0o755)
    case.wake_calls = Path(case.tmp) / "wake-calls"
    os.environ.update(TEST_WAKE_CALLS=str(case.wake_calls), TEST_TEXT=TEXT, TEST_WAKE="{}",
                      AGENTIK_SESSION_BIN=str(path))
    limit = mock.patch.object(auggie_session, "WAKE_LIMIT", 1)
    limit.start()
    case.addCleanup(limit.stop)
    return str(path)


def acts(case, verb=None):
    if not case.wake_calls.exists():
        return []
    got = [json.loads(line)["args"] for line in case.wake_calls.read_text().splitlines()]
    return [one for one in got if verb is None or one[2] == verb]


class Child:
    def __init__(self):
        self.sent = []

    def poll(self):
        return None

    def send_signal(self, number):
        self.sent.append(number)


class WakeLookTest(LaunchCase):
    """Item 3, one look at a time: the conditions, the order, the answers and their limits."""

    def setUp(self):
        super().setUp()
        self.adapter.session_bin = standin(self)
        self.env.update(os.environ)
        self.sup.env.update(os.environ)
        self.log = _auggie_host.write_log(self.home, self.repo, 5)
        self.say("PromptSubmit", user_prompt="one")
        self.say("Stop")
        self.now += 400
        self.key = self.now - 300
        os.utime(self.log, (self.now - 300, self.now - 300))
        self.sup.child, self.sup.clock, self.said = Child(), lambda: self.now, []
        self.sup.say = self.said.append
        for name, value in (("last_key", lambda fd: self.key),):
            patched = mock.patch.object(auggie_session, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def answers(self, **plan):
        os.environ["TEST_WAKE"] = json.dumps(plan)
        self.env["TEST_WAKE"] = self.sup.env["TEST_WAKE"] = os.environ["TEST_WAKE"]

    def test_woken_in_the_order_of_item_6(self):
        self.answers(take=["due"])
        self.assertTrue(self.adapter.signal(self.sup))
        self.assertEqual(self.sup.child.sent, [signal.SIGTERM])
        take, = acts(self)
        doc = self.doc()
        wake = doc["wake"]["id"]
        self.assertEqual(take, ["line", "wake", "take", "--host", "auggie", "--dir", self.repo,
                                "--conversation", SID, "--supervisor", str(os.getpid()),
                                "--began", str(doc["supervisor_began"]), "--wake", wake])
        self.assertEqual(doc["reopening"], {"purpose": "message", "conversation": SID, "wake": wake,
                                            "digest": auggie_session._digest(TEXT),
                                            "signalled_at": round(self.now, 3)})
        self.assertNotIn("handover_reopened", doc)
        self.assertEqual(self.said, ["The idle session is now reopened in the same conversation, "
                                     "to show it a waiting message."])
        self.assertFalse(self.adapter.signal(self.sup), "one signal")
        args = self.adapter.reopen(SID, "/log", doc, self.adapter.purpose, self.adapter.text)
        self.assertEqual(args, ["--session", "/log", TEXT])
        self.assertEqual(self.adapter.carried["wake"], doc["wake"])

    def test_the_profile_of_the_launch(self):
        self.adapter.profile = "night"
        self.adapter.signal(self.sup)
        self.assertEqual(acts(self)[0][-2:], ["--profile", "night"])

    def test_no_wake_and_no_process(self):
        cases = (
            ("the owner's key", lambda: setattr(self, "key", self.now - 10)),
            ("an open turn", lambda: self.say("PromptSubmit", user_prompt="two")),
            ("a tool call", lambda: self.say("PreToolUse", tool_name="view")),
            ("a background process", lambda: (
                self.say("PreToolUse", tool_name="launch-process", tool_input={"command": "x", "wait": False}),
                self.say("PostToolUse", tool_name="launch-process"), self.say("Stop"))),
            ("RESPAWN with part A off", lambda: _auggie_host.write_log(self.home, self.repo, FULL)),
            ("RESPAWN with part A on", lambda: (reopen_idle(self), self.handover_done(),
                                                _auggie_host.write_log(self.home, self.repo, FULL))),
            ("a recorded handover", lambda: patch_meter(self.adapter.key, {"handover_state": "completed"},
                                                        env=self.env)),
            ("a log that grows", lambda: os.utime(self.log, (self.now, self.now))),
            ("another session of it", lambda: patch_meter("auggie-other", dict(
                session_id=SID, client_pid=str(os.getpid()), workspace=self.repo), env=self.env)))
        for name, change in cases:
            with self.subTest(name=name):
                self.setUp()
                os.utime(self.log, (self.now - 300, self.now - 300))
                change()
                if "RESPAWN" in name:
                    os.utime(_auggie_host.folder(self.home, self.repo) / (SID + ".jsonl"),
                             (self.now - 300, self.now - 300))
                self.answers(take=["due"])
                self.assertFalse(self.adapter.signal(self.sup))
                self.assertEqual((acts(self), self.sup.child.sent), ([], []))
                self.assertNotIn("reopening", self.doc())

    def handover_done(self):
        patch_meter(self.adapter.key, {"handover_reopened": True}, env=self.env)

    def test_at_most_once_in_30_seconds_and_before_any_file_is_read(self):
        # Part A's own look reads the log once a second, as at the base; this is the message's look.
        part_a = mock.patch.object(AuggieAdapter, "_ask_handover", lambda adapter, supervisor: False)
        part_a.start()
        self.addCleanup(part_a.stop)
        self.answers(take=["due"])
        self.say("PromptSubmit", user_prompt="two")
        with mock.patch.object(auggie_meter_reader(), "read_log", side_effect=AssertionError) as read:
            self.assertFalse(self.adapter.signal(self.sup))
        self.say("Stop")
        with mock.patch.object(auggie_meter_reader(), "read_log", side_effect=AssertionError):
            self.now += 29
            self.assertFalse(self.adapter.signal(self.sup), "the whole look waits")
        self.assertEqual(read.call_count, 0)
        self.now += 1.01
        self.assertTrue(self.adapter.signal(self.sup))
        self.assertEqual(len(acts(self, "take")), 1)

    def test_off_or_an_old_session_waits_ten_minutes_and_says_nothing(self):
        for answer in ("off", "exit2"):
            with self.subTest(answer=answer):
                self.setUp()
                self.answers(take=[answer])
                self.assertFalse(self.adapter.signal(self.sup))
                for step in (30, 569):
                    self.now += step
                    self.assertFalse(self.adapter.signal(self.sup))
                self.assertEqual(len(acts(self, "take")), 1)
                self.assertEqual((acts(self, "return"), self.said), ([], []))
                self.assertNotIn("wake", self.doc())
                self.now += 1
                self.adapter.signal(self.sup)
                self.assertEqual(len(acts(self, "take")), 2)

    def test_a_late_torn_or_other_answer_is_no_wake_and_is_given_back(self):
        for answer in ("late", "torn", "other"):
            with self.subTest(answer=answer):
                self.setUp()
                self.answers(take=[answer, answer])
                if answer == "late":
                    mock.patch.object(auggie_session, "WAKE_LIMIT", 0.5).start()
                self.assertFalse(self.adapter.signal(self.sup))
                take, back = acts(self)
                self.assertEqual(back, ["line", "wake", "return", "--dir", self.repo,
                                        "--wake", take[-1]])
                self.assertEqual(self.sup.child.sent, [])
                self.assertNotIn("wake", self.doc())
                self.now += 30
                self.assertFalse(self.adapter.signal(self.sup))
                self.assertEqual(len(self.said), 1, "a reason is said once in a launch")
                mock.patch.stopall()

    def test_busy_is_given_back_as_a_late_answer_and_says_nothing(self):
        # Batch 0102-1 item 4: Session's take answers busy when its 3.5 seconds run out, which can
        # fall after its record is written; the wake is given back by its name, with no line said.
        self.answers(take=["busy", "busy"])
        self.assertFalse(self.adapter.signal(self.sup))
        take, back = acts(self)
        self.assertEqual(back, ["line", "wake", "return", "--dir", self.repo, "--wake", take[-1]])
        self.assertEqual((self.sup.child.sent, self.said), ([], []))
        self.assertNotIn("wake", self.doc())
        self.now += 30
        self.assertFalse(self.adapter.signal(self.sup))
        self.assertEqual((len(acts(self, "take")), len(acts(self, "return")), self.said), (2, 2, []))

    def test_a_return_that_fails_is_tried_again(self):
        self.answers(take=["torn", "none"], **{"return": ["fail"]})
        self.assertFalse(self.adapter.signal(self.sup))
        named = self.doc()["wake"]["id"]
        self.assertIn("could not be given back", self.said[-1])
        self.now += 30
        self.assertFalse(self.adapter.signal(self.sup))
        self.assertEqual([one[-1] for one in acts(self, "return")], [named, named])
        self.assertNotIn("wake", self.doc())

    def test_the_last_look_refuses(self):
        """The owner types between the announcement and the signal: the wake is given back."""
        self.answers(take=["due"])
        self.sup.say = lambda words: (self.said.append(words), setattr(self, "key", self.now))
        self.assertFalse(self.adapter.signal(self.sup))
        self.assertEqual(self.sup.child.sent, [])
        self.assertEqual(acts(self, "return")[0][-1], acts(self, "take")[0][-1])
        self.assertIn("It is not reopened: a key was typed", self.said[-1])
        self.assertNotIn("reopening", self.doc())


def auggie_meter_reader():
    return auggie_session.auggie_meter


class WakeRunTest(ReopenTest):
    """Item 3 on part A's fake client: whole launches."""

    def setUp(self):
        super().setUp()
        reopen_idle(self, "off")
        self.bin = standin(self)
        every = mock.patch.object(auggie_session, "WAKE_EVERY", 0.3)
        every.start()
        self.addCleanup(every.stop)

    def wake_host(self, *plan, wake=None, flags=(), **kwargs):
        os.environ["TEST_WAKE"] = json.dumps(wake or {"take": ["due"]})
        adapter = AuggieAdapter(list(flags))
        adapter.session_bin = self.bin
        return self.run_host(*plan, flags=flags, adapter=adapter, **kwargs)

    def test_an_idle_session_with_a_message_is_woken_once(self):
        code, _, err = self.wake_host({"total": 5}, {"total": 5, "lives": 0}, flags=["--model", "m"])
        self.assertEqual(code, 0, err)
        first, second = self.starts()
        self.assertEqual(second["args"], ["--model", "m", "--session", self.log_path(), TEXT])
        old, new = self.records()
        self.assertEqual((new["session_id"], new["purpose"], new["submitted"]), (SID, "message", True))
        self.assertNotIn("handover_requested", new)
        self.assertNotIn("wake", new)
        self.assertNotIn("wake", old)
        self.assertEqual(err.count("to show it a waiting message"), 1)
        self.assertEqual(len(acts(self, "take")), 1)
        self.assertEqual(acts(self, "return"), [])
        self.assertEqual(len(self.sup.rotations), 0)

    def test_with_the_switch_off_every_path_is_as_at_the_base(self):
        code, _, err = self.wake_host({"total": 5, "lives": 1}, wake={"take": ["off"]})
        self.assertEqual((code, err, len(self.starts())), (0, "", 1))
        self.assertEqual(len(acts(self)), 1)

    def test_enter_pressed_beside_the_signal(self):
        code, _, err = self.wake_host({"prompt_at_the_end": True, "slow": 0.3, "total": 5},
                                      {"total": 5, "lives": 0})
        self.assertEqual(code, 0, err)
        self.assertEqual(self.starts()[1]["args"][-1], TEXT)
        self.assertEqual(acts(self, "return"), [])

    def test_a_client_that_outlives_the_signal_gives_the_wake_back(self):
        with mock.patch.object(auggie_session, "OUTLIVED_SECONDS", 0.5):
            code, _, err = self.wake_host({"stays": True, "total": 5, "lives": 2},
                                          wake={"take": ["due", "none"]})
        self.assertEqual((code, len(self.starts())), (0, 1), err)
        self.assertEqual(len(acts(self, "return")), 1)
        self.assertNotIn("--reopen", err)

    def test_the_next_client_does_not_start(self):
        spawn = subprocess.Popen

        def once(argv, **kwargs):
            if "--session" in argv:
                raise OSError("no such program")
            return spawn(argv, **kwargs)

        with mock.patch.object(subprocess, "Popen", once):
            code, _, err = self.wake_host({"total": 5})
        self.assertEqual(code, 127)
        self.assertEqual(acts(self, "return")[0][-1], acts(self, "take")[0][-1])
        self.assertIn("waiting message", err)
        self.assertIn("agentik harness session --host auggie --reopen " + SID, err.splitlines())
        self.assertNotIn("wake", self.records()[0])

    def test_the_next_client_ends_before_it_is_confirmed(self):
        for name, plan, want in (("unconfirmed", {"prompt": False, "lives": 0.3}, 2),
                                 ("an error", {"prompt": False, "lives": 0.3, "exit": 3}, 3)):
            with self.subTest(name=name):
                if self.wake_calls.exists():
                    self.wake_calls.unlink()
                code, _, err = self.wake_host({"total": 5}, dict(plan, total=5))
                self.assertEqual(code, want, err)
                self.assertEqual(len(acts(self, "return")), 1)
                self.assertEqual(err.splitlines()[-1], "agentik harness session --host auggie --reopen " + SID)
                self.assertNotIn("handover", err.splitlines()[-2])
                self.assertEqual([one.get("wake") for one in self.records()], [None, None])

    def test_a_client_that_took_the_message_and_then_ended_with_an_error(self):
        # Review 1 of batch 0102-1, F1: the words follow the record, not the purpose alone.
        for name, prompt, returns in (("confirmed", True, 0), ("not confirmed", False, 1)):
            with self.subTest(name=name):
                if self.wake_calls.exists():
                    self.wake_calls.unlink()
                code, _, err = self.wake_host({"total": 5},
                                              {"prompt": prompt, "total": 5, "lives": 0.3, "exit": 3})
                self.assertEqual(code, 3, err)
                self.assertEqual(len(acts(self, "return")), returns)
                self.assertEqual(self.records()[1].get("submitted") is True, prompt)
                self.assertEqual(err.splitlines()[-1], "agentik harness session --host auggie --reopen " + SID)
                said = err.splitlines()[-2]
                if prompt:
                    self.assertIn("was reopened for a waiting message and took it; its client then "
                                  "ended with an error.", said)
                    self.assertNotIn("given back", said)
                else:
                    self.assertIn("which it has not taken; the message is given back.", said)
                self.assertNotIn("handover", said)

    def test_a_second_wake_signalled_and_the_supervisor_stopped_before_the_reopening(self):
        # Review 2 of batch 0102-1, F1: the record is the earlier launch's, which took message 1;
        # message 2 is given back, and the words say so.
        real = AuggieAdapter.signal
        count = [0]

        def signal_then_stop(adapter, supervisor):
            got = real(adapter, supervisor)
            if got:
                count[0] += 1
                if count[0] == 2:
                    # What the supervisor's own handler does at a SIGTERM.
                    supervisor.stop_signal = signal.SIGTERM
            return got

        err = io.StringIO()
        with mock.patch.object(AuggieAdapter, "signal", signal_then_stop):
            with self.assertRaises(SystemExit) as stopped:
                self.wake_host({"total": 5}, {"total": 5}, {"total": 5, "lives": 0},
                               wake={"take": ["due", "due"]}, err=err)
        self.assertEqual((stopped.exception.code, count[0]), (143, 2))
        self.assertEqual(len(acts(self, "return")), 1)
        self.assertEqual([one.get("submitted") for one in self.records()][-1], True)
        said = err.getvalue().splitlines()
        self.assertEqual(said[-1], "agentik harness session --host auggie --reopen " + SID)
        self.assertIn("was reopened for a waiting message, which it has not taken; the message is "
                      "given back.", said[-2])
        self.assertNotIn("took it", err.getvalue())

    def test_it_lives_unconfirmed(self):
        with mock.patch.object(auggie_session, "START_TIMEOUT", 0.3):
            code, _, err = self.wake_host({"total": 5}, {"prompt": False, "total": 5, "lives": 1})
        self.assertIn("is not confirmed. The session is left as it is.", err)
        returned = acts(self, "return")
        self.assertEqual(len(returned), 1, "given back once its client has ended")
        self.assertEqual(code, 2)

    def test_two_wakes_then_part_as_handover_in_one_conversation(self):
        reopen_idle(self, "on")
        code, _, err = self.wake_host({"total": 5}, {"total": 5, "lives": 1.5}, {"total": FULL},
                                      {"handover": True}, {"sid": "fresh", "total": 5, "lives": 0},
                                      wake={"take": ["due", "due"]})
        self.assertEqual(code, 0, err)
        last = [(call["args"] or [None])[-1] for call in self.starts()]
        self.assertEqual(last[1:4], [TEXT, TEXT, auggie_session.HANDOVER_REQUEST])
        self.assertIn("Run check 3.", last[4])
        docs = self.records()
        self.assertEqual([doc["session_id"] for doc in docs[:4]], [SID] * 4)
        self.assertEqual([doc.get("purpose") for doc in docs[:4]], [None, "message", "message", "handover"])
        self.assertEqual(len(self.sup.rotations), 1)
        self.assertEqual(acts(self, "return"), [])


def load_tests(loader, tests, pattern):
    """The tests of this file alone: the cases it borrows from part A's file run there."""
    import unittest
    suite = unittest.TestSuite()
    for case in (PurposeTest, WakeLookTest, WakeRunTest, WakeGivenBackTest):
        suite.addTests(case(name) for name in sorted(vars(case)) if name.startswith("test"))
    return suite


class WakeGivenBackTest(WakeRunTest):
    """Item 4: `--reopen` after a message's reopening, and a wake whose supervisor has ended."""

    def record(self, name, **fields):
        doc = dict(session_id=SID, workspace=os.path.realpath(self.repo), supervisor_pid="999999999")
        patch_meter("auggie-" + name, dict(doc, **fields), env=os.environ)

    def test_reopen_after_a_message_sends_no_handover_request(self):
        reopen_idle(self, "on")
        self.record("old", purpose="message", closed=True)
        _auggie_host.write_log(self.home, os.getcwd(), 5)
        os.environ["TEST_PLAN"] = json.dumps([{"prompt": False, "total": 5, "lives": 0}])
        code, _, err = self.run_cli("session", "--host", "auggie", "--reopen", SID)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts()[0]["args"], ["--session", self.log_path()])
        self.assertEqual(self.records()[0]["purpose"], "message")

    def test_reopen_after_a_handover_asks_for_it_as_at_the_base(self):
        self.record("old", purpose="handover", closed=True)
        _auggie_host.write_log(self.home, os.getcwd(), 5)
        os.environ["TEST_PLAN"] = json.dumps([{"total": 5, "lives": 0}])
        code, _, err = self.run_cli("session", "--host", "auggie", "--reopen", SID)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts()[0]["args"][-1], auggie_session.HANDOVER_REQUEST)

    def test_a_start_in_the_checkout_and_reopen_give_back_a_named_wake(self):
        self.record("dead", wake={"id": "w1", "dir": self.repo})
        self.record("alive", wake={"id": "w2", "dir": self.repo}, supervisor_pid=str(os.getpid()))
        self.record("elsewhere", session_id="other", workspace=self.tmp, wake={"id": "w3", "dir": self.tmp})
        os.environ["TEST_PLAN"] = json.dumps([{"total": 5, "lives": 0}] * 3)
        sub = os.path.join(self.repo, "sub")
        os.makedirs(sub)
        os.chdir(sub)
        code, _, err = self.run_cli("session", "--host", "auggie", "--auto-rotate")
        self.assertEqual(code, 0, err)
        self.assertEqual([one[-1] for one in acts(self, "return")], ["w1"])
        self.assertNotIn("wake", read_meter("auggie-dead", os.environ))
        self.assertEqual(read_meter("auggie-alive", os.environ)["wake"]["id"], "w2")
        os.chdir(self.tmp)
        self.record("there", session_id="other", workspace=self.tmp, wake={"id": "w4", "dir": self.tmp},
                    closed=True)
        os.chdir(self.repo)
        _auggie_host.write_log(self.home, os.getcwd(), 5, "other")
        self.record("elsewhere", session_id="other", workspace=self.tmp, wake={"id": "w3", "dir": self.tmp})
        os.environ["TEST_PLAN"] = json.dumps([{"sid": "other", "total": 5, "lives": 0}])
        self.calls.unlink()
        code, _, err = self.run_cli("session", "--host", "auggie", "--quiet-seconds", "0", "--reopen", "other")
        self.assertEqual(code, 0, err)
        self.assertEqual([one[-1] for one in acts(self, "return")][1:], ["w3", "w4"])
        for name in ("elsewhere", "there"):
            self.assertNotIn("wake", read_meter("auggie-" + name, os.environ))
