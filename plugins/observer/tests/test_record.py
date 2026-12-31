"""The record for agentik-hq (observer-r1 section 3.6; criterion 3)."""
import errno
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

from observer import guard, record, verdict
from tests import kit

SESSION_KEYS = {"ts", "kind", "session", "verdict", "why", "level", "evidence"}
TOOL_KEYS = {"ts", "kind", "tool", "what", "evidence"}


class TestRecord(kit.FixtureCase):
    def lines(self):
        with open(os.path.join(self.observer_state, "record.jsonl"), encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]

    def test_a_session_lines_keys(self):
        code, _out, err = self.cli("report", "--peek", *self.hooks())
        self.assertEqual(code, 0, err)
        sessions = [line for line in self.lines() if line["kind"] == "session"]
        self.assertEqual(len(sessions), 13)
        for line in sessions:
            self.assertEqual(set(line), SESSION_KEYS)
            self.assertEqual(set(line["session"]), {"sid", "chain", "repo"})
            self.assertIn(line["session"]["repo"], ("alpha", "beacon"))
            self.assertEqual(line["ts"], kit.NOW_ISO)
            for ev in line["evidence"]:
                self.assertEqual(set(ev), {"path", "line"})
        busy = next(line for line in sessions if line["session"]["sid"] == kit.sid("busy"))
        self.assertEqual((busy["verdict"], busy["session"]["chain"]), ("busy", "alpha-orchestrator"))

    def test_a_tool_lines_keys(self):
        self.cli("report", "--peek", *self.hooks())
        tools = [line for line in self.lines() if line["kind"] == "tool"]
        self.assertEqual(len(tools), 1)
        self.assertEqual(set(tools[0]), TOOL_KEYS)
        self.assertEqual(tools[0]["tool"], "agentik-session")
        self.assertIn("stalled at RESPAWN", tools[0]["what"])
        self.assertNotIn("level", tools[0])

    def test_status_writes_nothing(self):
        self.cli("status", *self.hooks())
        self.cli("status", "--json", *self.hooks())
        self.assertFalse(os.path.exists(os.path.join(self.observer_state, "record.jsonl")))

    def test_each_report_appends_no_deduplication(self):
        self.cli("report", "--peek", *self.hooks())
        self.cli("report", *self.hooks())
        lines = self.lines()
        self.assertEqual(sum(1 for line in lines if line["kind"] == "session"), 26)
        self.assertEqual(sum(1 for line in lines if line["kind"] == "tool"), 2)

    def test_findings_prints_the_tool_lines(self):
        self.cli("report", "--peek", *self.hooks())
        code, out, err = self.cli("findings")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("agentik-session: chain alpha-orchestrator stalled at RESPAWN", out)
        code, out, _err = self.cli("findings", "--json")
        self.assertEqual([row["kind"] for row in json.loads(out)], ["tool"])
        code, out, _err = self.cli("findings", "--since", "2099-01-01T00:00:00Z")
        self.assertIn("none", out)

    def test_the_sightings_the_sources_show(self):
        with open(os.path.join(self.session_dir("busy"), "turn-ended.json"), "w", encoding="utf-8") as fh:
            fh.write("[]")
        os.rename(self.session_dir("resumed"), self.session_dir("resumed") + ".moved")
        sessions, _meta = self.gather()
        verdicts = {sid: verdict.decide(s, kit.NOW) for sid, s in sessions.items()}
        whats = [line["what"] for line in record.sightings(list(sessions.values()), verdicts, kit.NOW)]
        self.assertTrue(any("turn-ended.json misshapen" in w for w in whats), whats)
        self.assertTrue(any("with no state directory" in w for w in whats), whats)


class TestRead(unittest.TestCase):
    def test_a_too_deeply_nested_line_is_an_unusable_line(self):
        # F4 of review 1: a line json cannot read for its depth is skipped, as a ValueError is.
        deep = "[" * 100000 + "]" * 100000
        text = "\n".join([json.dumps({"kind": "session", "n": 1}), deep, "{not json",
                          '{"kind": "tool", "n": ' + deep + "}", json.dumps({"kind": "tool", "n": 2})])
        with mock.patch.object(record, "_text", return_value=text):
            self.assertEqual(record.read(), [{"kind": "session", "n": 1}, {"kind": "tool", "n": 2}])
            self.assertEqual(record.read(kind="tool"), [{"kind": "tool", "n": 2}])


class TestAppend(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = os.path.join(tmp.name, "observer")
        env = mock.patch.dict(os.environ, {"AGENTIK_OBSERVER_STATE": self.state})
        env.start()
        self.addCleanup(env.stop)

    def rows(self):
        with open(record.path(), encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]

    def test_append_never_truncates(self):
        self.assertIsNone(record.append([]))
        record.append([{"n": 1}, {"n": 2}])
        with open(record.path(), "rb") as fh:
            old = fh.read()
        inode = os.stat(record.path()).st_ino
        with mock.patch.object(guard, "write", side_effect=AssertionError("rewrote the record")), \
                mock.patch.object(record, "_text", side_effect=AssertionError("read the record first")):
            record.append([{"n": 3}])
        with open(record.path(), "rb") as fh:
            now = fh.read()
        self.assertTrue(now.startswith(old))
        self.assertEqual(os.stat(record.path()).st_ino, inode)
        self.assertEqual([row["n"] for row in self.rows()], [1, 2, 3])

    def test_refused_path_does_not_mark_the_next_stream(self):
        with mock.patch.object(record, "path", return_value=self.state + "-outside"):
            with self.assertRaises(guard.GuardError):
                record.append([{"n": 1}])
        record.append([{"n": 2}])
        self.assertEqual(self.rows(), [{"n": 2}])

    def test_zero_progress_stops_without_a_separator(self):
        with mock.patch.object(guard.os, "write", side_effect=[0]) as write:
            with self.assertRaises(OSError):
                record.append([{"n": 1}])
        write.assert_called_once()
        record.append([{"n": 2}])
        self.assertEqual(self.rows(), [{"n": 2}])

    def test_fsync_failure_after_a_whole_line_needs_no_separator(self):
        with mock.patch.object(guard.os, "fsync", side_effect=OSError):
            with self.assertRaises(OSError):
                record.append([{"n": 1}])
        record.append([{"n": 2}])
        self.assertEqual(self.rows(), [{"n": 1}, {"n": 2}])

    def test_append_after_a_torn_write_loses_only_the_fragment(self):
        record.append([{"n": 1}])
        real_write = os.write
        calls = []

        def torn(fd, data):
            calls.append(len(data))
            if len(calls) == 1:
                return real_write(fd, bytes(data[:5]))
            raise OSError(errno.ENOSPC, "No space left on device")

        with mock.patch.object(guard.os, "write", side_effect=torn):
            with self.assertRaises(OSError):
                record.append([{"n": 2}])
        with mock.patch.dict(os.environ, {"AGENTIK_OBSERVER_STATE": self.state + "-other"}):
            record.append([{"n": 10}])
            other = record.path()
        record.append([{"n": 3}])
        record.append([{"n": 4}])
        self.assertEqual([row.get("n") for row in record.read()], [1, 3, 4])
        self.assertEqual(len(calls), 2)
        with open(other, encoding="utf-8") as fh:
            self.assertEqual([json.loads(line) for line in fh], [{"n": 10}])

    def test_replacement_of_equal_size_does_not_inherit_fragment(self):
        real_write = os.write

        def torn(fd, data):
            if len(data) > 8:
                return real_write(fd, data[:8])
            raise OSError(errno.ENOSPC, "disk full")

        with mock.patch.object(guard.os, "write", side_effect=torn):
            with self.assertRaises(OSError):
                record.append([{"n": 1234}])
        os.rename(record.path(), record.path() + ".old")
        record.append([{"n": 1}])
        self.assertEqual(self.rows(), [{"n": 1}])

    def test_failed_batch_at_line_boundary_keeps_whole_lines(self):
        real_write = os.write

        def one_row(fd, data):
            if len(data) > 9:
                return real_write(fd, data[:9])
            raise OSError(errno.ENOSPC, "disk full")

        with mock.patch.object(guard.os, "write", side_effect=one_row):
            with self.assertRaises(OSError):
                record.append([{"n": 1}, {"n": 2}])
        record.append([{"n": 3}])
        self.assertEqual(self.rows(), [{"n": 1}, {"n": 3}])

    def test_successful_raw_appends_preserve_exact_text(self):
        guard.append(record.path(), "first")
        guard.append(record.path(), "second")
        with open(record.path(), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "firstsecond")

    def test_append_two_threads_of_200_lose_no_line(self):
        def writer(name):
            for n in range(200):
                record.append([{"by": name, "n": n, "pad": "x" * 200}])

        threads = [threading.Thread(target=writer, args=(name,)) for name in ("watch", "report")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        rows = self.rows()
        self.assertEqual(len(rows), 400)
        for name in ("watch", "report"):
            self.assertEqual([row["n"] for row in rows if row["by"] == name], list(range(200)))


if __name__ == "__main__":
    unittest.main()
