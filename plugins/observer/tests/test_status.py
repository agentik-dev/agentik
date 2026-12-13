"""`status` (observer-r1 sections 3.1 and 6; criterion 1)."""
import json
import os
import unittest

from observer import report, verdict
from tests import kit


class TestStatus(kit.FixtureCase):
    def status_json(self, *extra):
        code, out, err = self.cli("status", "--json", *(list(extra) + self.hooks()))
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_one_busy_session(self):
        facts = self.status_json()
        rows = {row["sid"]: row for row in facts["sessions"]}
        row = rows[kit.sid("busy")]
        self.assertEqual(row["repo"], "alpha")
        self.assertEqual(row["model"], "claude-fable-5-1")
        self.assertEqual(row["zone"], "clear")
        self.assertEqual(row["verdict"], "busy")
        self.assertTrue(row["evidence"][0]["path"].endswith("activity.json"))
        self.assertIn("(1 min)", row["evidence"][0]["line"])
        self.assertEqual(row["pid"], 5121)
        self.assertEqual(row["chain"], "alpha-orchestrator")

    def test_the_live_count_and_each_verdict(self):
        facts = self.status_json()
        rows = {row["sid"]: row for row in facts["sessions"]}
        want = {s["sid"]: s["verdict"] for s in kit.MAP["sessions"].values()
                if s["verdict"] != "gone" and s["sid"] != kit.sid("nostamps")}
        self.assertEqual(len(rows), 13)
        self.assertEqual({sid: rows[sid]["name"] for sid in want}, want)
        self.assertEqual(facts["known"], 15)
        self.assertEqual(facts["anonymous_claudes"], 1)

    def test_all_shows_the_gone_too(self):
        facts = self.status_json("--all")
        self.assertEqual(len(facts["sessions"]), 15)

    def test_the_table_and_helpers_under_their_seat(self):
        code, out, err = self.cli("status", *self.hooks())
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("sid"))
        seat = next(i for i, line in enumerate(lines) if line.startswith(kit.sid("waiting-helper")[:8]))
        self.assertTrue(lines[seat + 1].startswith("  children: 1 working, 1 completed"))
        badge = report.format_badge({"host": "claude"}, unicode_ok=report.unicode_ok())
        conn = report.tree_conn(True, unicode_ok=report.unicode_ok())
        self.assertIn("%s %s  build the parser slice (a320d34d)" % (conn, badge), lines[seat + 2])
        self.assertIn("13 live of 15 known", lines[-1])

    def test_the_evidence_column_cuts_sids_to_8(self):
        code, out, err = self.cli("status", "--all", *self.hooks())
        self.assertEqual(code, 0, err)
        gone = next(line for line in out.splitlines() if line.startswith(kit.sid("gone")[:8]))
        self.assertIn("a row for %s ended" % kit.sid("gone")[:8], gone)
        self.assertNotIn(kit.sid("gone"), gone)
        for sid in (s["sid"] for s in kit.MAP["sessions"].values()):
            self.assertNotIn(sid, out)
        facts = self.status_json("--all")
        rows = {row["sid"]: row for row in facts["sessions"]}
        self.assertIn(kit.sid("gone"), rows[kit.sid("gone")]["evidence"][0]["line"])

    def test_the_evidence_column_is_cut_as_the_verdict_column_is(self):
        code, out, err = self.cli("status", *self.hooks())
        self.assertEqual(code, 0, err)
        header = out.splitlines()[0]
        at = header.index("evidence")
        row = next(line for line in out.splitlines() if line.startswith(kit.sid("waiting-you-waiting3")[:8]))
        evidence = row[at:]
        self.assertEqual(len(evidence), verdict.WHY_CUT, evidence)
        self.assertTrue(evidence.endswith("…"), evidence)
        rows = {r["sid"]: r for r in self.status_json()["sessions"]}
        whole = rows[kit.sid("waiting-you-waiting3")]
        self.assertEqual(whole["evidence"][0]["line"], whole["charter"]["next_act"])
        self.assertGreater(len(whole["evidence"][0]["line"]), verdict.WHY_CUT)

    def test_status_writes_nothing(self):
        self.cli("status", *self.hooks())
        self.cli("status", "--json", *self.hooks())
        self.assertFalse(os.path.exists(self.observer_state))

    def test_an_unreadable_session_root_exits_3(self):
        os.environ["AGENTIK_SESSION_STATE"] = os.path.join(self.tmp, "absent")
        code, out, err = self.cli("status", *self.hooks())
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIn("not readable", err)

    def test_a_bad_now_is_usage(self):
        code, _out, err = self.cli("status", "--ps", self.ps_path, "--now", "noon")
        self.assertEqual(code, 2)
        self.assertIn("--now", err)

    def test_the_hooks_are_named_as_test_hooks(self):
        for verb in ("status", "report"):
            _code, out, _err = self.cli(verb, "--help")
            self.assertEqual(out.count("test hook"), 2, verb)


if __name__ == "__main__":
    unittest.main()
