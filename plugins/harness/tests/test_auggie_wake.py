"""A waiting message reopens an idle Auggie session in the same conversation (design/73, part B).
Local fake hosts and a stand-in for Session's `line wake` only. No account, service or real session."""
import json
import os

from agentik_harness import auggie_session
from agentik_harness.auggie_session import AuggieAdapter
from tests.test_auggie_reopen import SID, LaunchCase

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
        words = adapter.failure()
        self.assertIn("waiting message", words)
        self.assertNotIn("handover", words)
        self.assertTrue(words.endswith("agentik harness session --host auggie --reopen " + SID))
        # A handover that nobody asked for confirms no message; it confirms part A's request.
        self.assertTrue(adapter.unconfirmed({"handover_state": "completed"}))
        self.assertFalse(adapter.unconfirmed({"submitted": True}))
        adapter.reopen(SID, "/log.jsonl", {})
        self.assertIn("asked for its handover", adapter.failure())
        self.assertFalse(adapter.unconfirmed({"handover_state": "completed"}))

    def test_the_record_names_the_purpose(self):
        self.adapter.reopen(SID, "/log.jsonl", {"session_id": SID}, "message", TEXT)
        self.adapter.prepare(self.sup)
        self.assertEqual(self.doc()["purpose"], "message")
        self.assertEqual(self.doc()["expected"], auggie_session._digest(TEXT))
