"""Read-only attention list, including faulted and older evidence sources."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

from observer import attention, guard, headline, sources
from tests.kit import FixtureCase, NOW, NOW_ISO, call, sid

SID = "12345678-1234-1234-1234-123456789abc"
ARGV = ["agentik-session", "status", "--all", "--host", "codex", "--json"]


def sample(**changes):
    return dict({"session_id": SID, "at": NOW - 9, "zone": "notice", "host": "codex"}, **changes)


def answer(*rows):
    return guard.Result(0, json.dumps({"schema": "agentik.session.sittings/1", "ok": True,
                                      "sittings": rows}), "")


class Adapter(unittest.TestCase):
    def test_only_exact_read(self):
        self.assertEqual(guard.check(ARGV), ARGV)
        for bad in (ARGV[:-1], ARGV + ["--all"], ARGV[:3] + ["--json"], ARGV[:1] + ["run"],
                    ARGV[:4] + ["claude", "--json"]):
            with self.assertRaises(guard.GuardError):
                guard.check(bad)

    def test_unavailable_is_different_from_empty(self):
        for value in ("null", "{", "[]", '{"schema":"other","ok":true,"sittings":[]}',
                      '{"schema":"agentik.session.sittings/1","ok":1,"sittings":[]}'):
            with mock.patch.object(guard, "run", return_value=guard.Result(0, value, "")):
                self.assertEqual(attention.codex(NOW), ("invalid", []))
        with mock.patch.object(guard, "run", return_value=answer()) as read:
            self.assertEqual(attention.codex(NOW), ("ok", []))
            read.assert_called_once_with(ARGV, timeout=2)

    def test_keep_independent_records_without_trusting_bad_identity(self):
        for bad in (None, {}, sample(host="other"), sample(at=True), sample(at=float("inf")),
                    sample(session_id=SID + "\n"), sample(session_id="--all"), sample(zone=["clear"])):
            with mock.patch.object(guard, "run", return_value=answer(
                    bad, sample(session_id="a" + SID[1:], secret="hidden"))):
                state, rows = attention.codex(NOW)
                self.assertEqual(state, "partial")
                self.assertEqual(len(rows), 1)
                self.assertNotIn("hidden", str(rows))

    def test_ambiguous_thread_is_not_joined(self):
        with mock.patch.object(guard, "run", return_value=answer(sample(), sample(zone="clear"))):
            self.assertEqual(attention.codex(NOW), ("partial", []))

    def test_meter_is_never_a_verdict(self):
        for offset, state in ((9, "fresh"), (180, "stale"), (-10, "unknown")):
            with mock.patch.object(guard, "run", return_value=answer(sample(at=NOW - offset))):
                _, (row,) = attention.codex(NOW)
                self.assertEqual(row["state"], state)
                self.assertIsNone(row["decision"])
                self.assertNotIn("live", row)
                self.assertNotIn("paste", row)
                self.assertEqual(row["age_s"], offset if offset >= 0 else None)


class Status(FixtureCase):
    def probe(self, reply, ps=None, plain=False):
        run = guard.run
        calls = []

        def read(argv, **kw):
            calls.append(argv)
            if argv == ARGV:
                return reply
            if argv == sources.PS_ARGV:
                return guard.Result(0, self.ps_text, "") if ps is None else ps
            if argv[0] in ("ps", "lsof", "df", "agentik-spec"):
                return guard.Result(127, "", "")
            return run(argv, **kw)

        with mock.patch.object(guard, "run", side_effect=read), \
                mock.patch.object(guard, "write", side_effect=AssertionError), \
                mock.patch.object(guard, "append", side_effect=AssertionError), \
                mock.patch.object(guard, "make_dir", side_effect=AssertionError):
            code, text, err = call("status", "--attention", "--now", NOW_ISO, "--plain" if plain else "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([argv for argv in calls if argv[0] == ARGV[0]], [ARGV])
        return text if plain else json.loads(text)

    def test_limits_apply_while_the_child_is_alive(self):
        tool = Path(self.bin, "agentik-session")
        for program, expected in (("import time; time.sleep(5)", 124),
                                  ("print('a' * 4096)", 125),
                                  ("print('ok')", 0)):
            tool.write_text("#!%s\n%s\n" % (sys.executable, program))
            tool.chmod(0o700)
            with mock.patch.object(guard, "SESSION_CAP", 128):
                reply = guard.run(ARGV, timeout=1)
            self.assertEqual(reply.code, expected)
            self.assertEqual(reply.out, "" if expected else "ok\n")

    def test_timeout_preserves_hook_age_and_does_not_make_a_claude_decision(self):
        thread = sid("waiting-you-waiting3")
        activity = Path(self.session_root, "sessions", thread, "activity.json")
        activity.write_text(json.dumps({"at": NOW - 300, "host": "codex"}))
        data = self.probe(guard.Result(124, "", ""))
        self.assertEqual(data["sources"]["codex"], "timeout")
        row, = data["observations"]
        self.assertEqual((row["source"], row["age_s"], row["state"]), ("hook", 300, "stale"))
        self.assertNotIn(thread, str(data["attention"]))

    def test_header_only_ps_is_unavailable(self):
        ps = guard.Result(0, "PID PPID ELAPSED COMMAND\n", "")
        data = self.probe(answer(sample()), ps)
        self.assertEqual(data["sources"]["processes"], "unavailable")

    def test_report_and_future_headline_are_not_watch_activity(self):
        for age, state in ((-1, "unknown"), (299, "fresh"), (300, "stale")):
            headline.write(dict(v=1, at=NOW - age, writer="report", fresh_s=300,
                                waits=False, line="nothing"))
            source = attention._headline(NOW)
            self.assertEqual((source["writer"], source["state"]), ("report", state))

    def test_watch_stopped_and_adapter_timed_out(self):
        headline.write(dict(v=1, at=NOW - 180, writer="watch", fresh_s=180,
                            waits=True, line="old private text"))
        reply = guard.Result(124, "", "sensitive")
        data = self.probe(reply)
        self.assertEqual(data["sources"]["headline"]["state"], "stale")
        self.assertEqual(data["sources"]["headline"]["age_s"], 180)
        self.assertEqual(data["sources"]["codex"], "timeout")
        self.assertTrue(any(row["owner"] == "you" and row["inspect"] for row in data["attention"]))
        self.assertNotIn("old private text", str(data))
        self.assertNotIn("sensitive", str(data))
        text = self.probe(reply, plain=True)
        for word in ("stale", "timeout", "agentik observer inspect"):
            self.assertIn(word, text)

    def test_missing_process_list_retains_codex_without_liveness_claim(self):
        result = self.probe(answer(sample()), guard.Result(1, "ignored", ""))
        self.assertEqual(result["sources"]["processes"], "unavailable")
        self.assertEqual(result["sources"]["headline"]["state"], "unknown")
        self.assertTrue(any(row.get("sid") == SID for row in result["observations"]))
        self.assertNotIn("stuck", str(result["attention"]))

    def test_no_roots_still_reads_codex(self):
        with mock.patch("observer.cli._readable", return_value=False):
            result = self.probe(answer(sample()))
        self.assertEqual(result["sources"]["roots"], "unavailable")
        self.assertEqual(result["observations"][0]["age_s"], 9)

    def test_saved_processes_and_standard_status_do_not_read_codex(self):
        with mock.patch.object(attention, "codex", side_effect=AssertionError):
            for flags in ([], ["--attention"]):
                code, text, err = call("status", "--ps", self.ps_path, "--now", NOW_ISO, "--json", *flags)
                self.assertEqual((code, err), (0, ""))
                data = json.loads(text)
                if flags:
                    self.assertEqual(data["sources"]["codex"], "skipped")
                else:
                    self.assertNotIn("attention", data)

    def test_live_meter_is_separate_from_watch_or_approval(self):
        text = self.probe(answer(sample()), plain=True)
        self.assertIn("notice", text)
        self.assertIn("9s", text)
        self.assertIn("decision unknown", text)
        self.assertIn("agentik session status --all --host codex --json", text)
        self.assertFalse(os.path.exists(self.observer_state))

    def test_supervisor_review_uses_its_own_age(self):
        doc = dict(generation=4, at=NOW - 2, guard_at=NOW - 500, hold="restart cap")
        reply = answer(sample(at=NOW - 350, observation=doc))
        data = self.probe(reply)
        row, = data["observations"]
        self.assertEqual(row["state"], "stale")
        self.assertEqual(row["supervisor"]["guard_age_s"], 500)
        review, = [item for item in data["attention"] if item.get("sid") == SID]
        self.assertEqual(review["age_s"], 2)
        self.assertEqual(review["owner"], "you")
        self.assertIn("restart limit", review["decision"])
        text = self.probe(reply, plain=True)
        self.assertIn("generation 4", text)
        self.assertIn("guard 500s ago", text)

    def test_unknown_stale_and_malformed_holds_cannot_request_input(self):
        doc = dict(generation=4, at=NOW - 2, guard_at=None, hold="stop file")
        for change in ({"at": NOW - 7}, {"at": NOW + 1}, {"hold": "another turn"}, {"hold": None},
                       {"generation": True}, {"hold": "raw text"}, {"hold": []}, {"guard_at": NOW}):
            with mock.patch.object(guard, "run", return_value=answer(sample(observation={**doc, **change}))):
                _, (row,) = attention.codex(NOW)
                self.assertIsNone(row["decision"])
                self.assertNotIn("raw text", str(row))
