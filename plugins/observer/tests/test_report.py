"""The report (observer-r1 sections 3.5 and 7; criterion 3)."""
import json
import os
import shlex
import time
import unittest
from unittest import mock

from observer import report, verdict
from tests import kit

NOW = kit.NOW


def fake(n, name, why="", repo=None):
    sid = "%08d-0000-4000-8000-000000000000" % n
    return ({"sid": sid, "repo_name": repo or "repo%02d" % n},
            verdict.Verdict(name, why, "", [{"path": "p", "line": "l"}], []))


class TestReportCLI(kit.FixtureCase):
    def report(self, *extra):
        code, out, err = self.cli("report", *(list(extra) + self.hooks()))
        self.assertEqual(code, 0, err)
        return out.splitlines()

    def cursor_path(self):
        return os.path.join(self.observer_state, "last-look.json")

    def test_at_most_twelve_lines_the_you_line_second(self):
        lines = self.report("--peek")
        self.assertLessEqual(len([line for line in lines if not line.startswith(report.PASTE_INDENT)]), 12)
        self.assertTrue(lines[0].startswith("Observer 12:00 UTC: 13 sessions;"), lines[0])
        self.assertTrue(lines[1].startswith("You: "), lines[1])
        self.assertTrue(lines[-1].startswith("Tools: 1 sighting"), lines[-1])

    def test_the_headline_carries_the_zone_once(self):
        lines = self.report("--peek")
        self.assertEqual(lines[0].count("UTC"), 1, lines[0])
        _code, out, _err = self.cli("status", *self.hooks())
        self.assertIn("13 live of 15 known at 12:00 UTC;", out.splitlines()[-1])
        with mock.patch.dict(os.environ, {"TZ": "PST8PDT"}):
            time.tzset()
            try:
                self.assertEqual(report.clock(NOW), "05:00 PDT")
                self.assertTrue(report.headline([], {}, NOW).startswith("Observer 05:00 PDT: 0 sessions"))
            finally:
                os.environ["TZ"] = "UTC"
                time.tzset()

    def test_the_fold_line_points_at_report_json_which_holds_the_paste(self):
        moves = [{"rank": 3, "sid": None, "repo": "r%d" % n, "text": "question %d" % n, "paste": verdict.ASK}
                 for n in range(6)]
        you = report.you_lines(moves, paste=True)
        self.assertEqual(you[-1], "You: and 2 more; report --json has them")
        facts = report.render_json([], {}, moves, None, NOW)
        self.assertEqual(len(facts["you"]), 6)
        self.assertTrue(all(m["paste"] == verdict.ASK for m in facts["you"]))

    def test_seven_moves_keep_their_line_as_the_docs_say(self):
        # the refuter's F4: past four urgent moves, seven keep their You line beside the fold line when the
        # sessions pass one line, and the docs say so
        you = [line for line in self.report("--peek") if line.startswith("You: ")]
        self.assertEqual(len(you), 8, you)
        self.assertEqual(you[-1], "You: and 2 more; report --json has them")
        clause = "seven beside the fold line when the sessions pass one line"
        docs = [os.path.join(kit.ROOT, rel) for rel in ("design/readme/source.md", "README.md",
                                                         "plugin/skills/observer/SKILL.md")]
        for path in docs:
            with open(path, encoding="utf-8") as fh:
                self.assertIn(clause, " ".join(fh.read().split()), path)
        self.assertIn(clause, " ".join(report.__doc__.split()))

    def test_the_whole_you_line_is_cut_at_120_the_paste_whole(self):
        sessions, _meta = self.gather()
        session = sessions[kit.sid("stuck-respawn-stall")]
        session["chain_lines"][-1]["start_model"] = None
        session["process"]["launcher"] = None
        session["process"]["command"] = "claude --session-id %s" % session["sid"]
        session["repo"] = None
        session["cwd"] = "/opt/work/" + "a-long-folder-name/" * 6 + "alpha"
        move = verdict.moves(session, verdict.decide(session, NOW), now=NOW)[0]
        self.assertGreater(len("You: " + move["text"]), 160, move["text"])
        you = report.you_lines([move], paste=True)
        self.assertEqual(len(you[0]), report.YOU_CUT)
        self.assertTrue(you[0].endswith("…"), you[0])
        self.assertEqual(you[1], report.PASTE_INDENT + move["paste"])

    def test_report_moves_the_cursor(self):
        self.report()
        with open(self.cursor_path(), encoding="utf-8") as fh:
            cursor = json.load(fh)
        self.assertEqual(cursor["at"], NOW)
        self.assertEqual(len(cursor["sessions"]), 13)
        self.assertEqual(cursor["sessions"][kit.sid("busy")]["done"], 3)

    def test_peek_leaves_the_cursor(self):
        self.report("--peek")
        self.assertFalse(os.path.exists(self.cursor_path()))
        self.report()
        with open(self.cursor_path(), encoding="utf-8") as fh:
            before = fh.read()
        self.cli("report", "--peek", "--ps", self.ps_path, "--now", "2026-10-16T13:00:00Z")
        with open(self.cursor_path(), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)

    def test_json_gives_the_same_facts(self):
        code, out, err = self.cli("report", "--peek", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        facts = json.loads(out)
        self.assertEqual(facts["lines"], self.report("--peek"))
        self.assertEqual(len(facts["sessions"]), 13)
        self.assertEqual(facts["you"][0]["rank"], 0)
        self.assertTrue(any(verdict.ASK in move["text"] for move in facts["you"]))

    def test_report_prints_the_paste_line_under_its_you_line(self):
        lines = self.report("--peek")
        at = [n for n, line in enumerate(lines) if line.startswith("You: ") and "stalled at RESPAWN" in line]
        self.assertEqual(len(at), 1, lines)
        paste = lines[at[0] + 1]
        self.assertTrue(paste.startswith("  cd ") and " && agentik session run --chain alpha-orchestrator -- " in paste,
                        paste)
        self.assertGreater(len(paste), verdict.LOOP_CUT)
        self.assertTrue(shlex.split(paste)[-1].startswith("/loop ") and paste.endswith("and the act named.'"), paste)
        self.assertNotIn("\u2026", paste)

    def test_report_json_moves_carry_paste(self):
        code, out, err = self.cli("report", "--peek", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        moves = json.loads(out)["you"]
        self.assertTrue(all("paste" in move for move in moves), moves)
        pastes = [m["paste"] for m in moves if m["paste"]]
        self.assertIn(verdict.ASK, pastes)
        self.assertTrue(any(p.startswith("cd ") for p in pastes), pastes)
        self.assertTrue(any(p.startswith("/loop ") and len(p) > verdict.LOOP_CUT for p in pastes), pastes)
        code, out, err = self.cli("status", "--json", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertTrue(all("paste" not in move for move in json.loads(out)["moves"]))


class TestFolding(unittest.TestCase):
    def build(self, pairs, moves=()):
        sessions = [s for s, _v in pairs]
        verdicts = {s["sid"]: v for s, v in pairs}
        return report.lines(sessions, verdicts, list(moves), None, NOW)

    def test_twelve_busy_sessions_fold_into_one_line(self):
        pairs = [fake(n, "busy") for n in range(12)]
        lines = self.build(pairs)
        self.assertLessEqual(len(lines), 12)
        folded = [line for line in lines if line.startswith("busy: ")]
        self.assertEqual(len(folded), 1)
        self.assertEqual(folded[0].count("repo"), 12)
        self.assertEqual(lines[1], "You: nothing")

    def test_the_busy_fold_before_the_idle(self):
        pairs = [fake(n, "busy") for n in range(6)] + [fake(n, "idle") for n in range(6, 10)]
        lines = self.build(pairs)
        self.assertIn("busy: ", "\n".join(lines))
        self.assertFalse(any(line.startswith("idle: ") for line in lines), lines)
        self.assertLessEqual(len(lines), 12)

    def test_the_fifth_move_folds(self):
        moves = [{"rank": 3, "sid": None, "repo": None, "text": "move %d" % n} for n in range(6)]
        lines = self.build([fake(0, "busy")], moves)
        you = [line for line in lines if line.startswith("You: ")]
        self.assertEqual(len(you), 5)
        self.assertEqual(you[-1], "You: and 2 more; report --json has them")

    def test_a_waiting_move_never_folds_while_a_lower_one_can(self):
        moves = ([{"rank": 0, "sid": None, "repo": None, "text": "stuck %d" % n} for n in range(4)]
                 + [{"rank": 2, "sid": None, "repo": None, "text": "waiting %d" % n} for n in range(2)]
                 + [{"rank": 3, "sid": None, "repo": None, "text": "question 0"}])
        you = report.you_lines(moves)
        self.assertEqual(you[4:], ["You: waiting 0", "You: waiting 1", "You: and 1 more; report --json has them"])
        # past the cap the fold takes from the bottom of the rank, the stuck kept first
        many = moves[:4] + [{"rank": 2, "sid": None, "repo": None, "text": "waiting %d" % n} for n in range(10)]
        lines = self.build([fake(0, "busy")], many)
        you = [line for line in lines if line.startswith("You: ")]
        self.assertEqual(len(you), report.CAP - 3)
        self.assertEqual(you[:4], ["You: stuck %d" % n for n in range(4)])
        self.assertEqual(you[-1], "You: and %d more; report --json has them" % (14 - (report.CAP - 4)))
        self.assertEqual(len(lines), 12)
        self.assertTrue(lines[-1].startswith("Tools: "), lines[-1])

    def test_the_urgent_alone_past_the_cap_end_with_more(self):
        pairs = [fake(n, "stuck", "(b) a call") for n in range(14)]
        lines = self.build(pairs)
        self.assertEqual(len(lines), 12)
        self.assertEqual(lines[-2], "+6 more in status")
        self.assertEqual(len([line for line in lines if line.startswith("repo")]), 8)

    def test_a_loop_line_is_cut_at_120(self):
        session, v = fake(0, "waiting on you", "no loop armed since 11:00")
        session["process"] = {"loop": "/loop " + "x" * 300}
        session["turn_ended"] = {"at": NOW - 3600}
        moves = verdict.moves(session, v)
        loop = moves[0]["text"].split("terminal: ", 1)[1]
        self.assertEqual(len(loop), 120)
        self.assertTrue(loop.endswith("…"))

    def test_a_paste_line_is_whole_where_the_you_line_is_cut(self):
        session, v = fake(0, "waiting on you", "no loop armed since 11:00")
        session["process"] = {"loop": "/loop " + "x" * 300}
        session["turn_ended"] = {"at": NOW - 3600}
        moves = verdict.moves(session, v)
        you = report.you_lines(moves, paste=True)
        self.assertEqual(len(you), 2)
        self.assertTrue(you[0].startswith("You: ") and you[0].endswith("\u2026"), you[0])
        self.assertEqual(you[1], "  /loop " + "x" * 300)
        self.assertEqual(report.you_lines(moves), you[:1])

    def test_the_cap_counts_a_you_line_and_its_paste_as_one(self):
        pairs = [fake(n, "stuck", "(b) a call") for n in range(14)]
        moves = [{"rank": 0, "sid": None, "repo": None, "text": "move %d" % n, "paste": "line %d" % n} for n in range(4)]
        lines = self.build(pairs, moves)
        self.assertEqual(len(lines), 16)
        self.assertEqual(len([line for line in lines if not line.startswith("  ")]), 12)
        self.assertEqual(lines[1:3], ["You: move 0", "  line 0"])
        self.assertTrue(lines[-2].endswith("more in status"), lines[-2])

    def test_more_in_status_is_its_own_line_at_the_blocks_end(self):
        pairs = [fake(n, "waiting on you", "WAITING 3: a step") for n in range(12)]
        lines = self.build(pairs)
        self.assertEqual(lines[-2], "+4 more in status")
        self.assertTrue(all(line.startswith("repo") for line in lines[2:-2]), lines)
        self.assertEqual(sum(1 for line in lines if "more in status" in line), 1)

    def test_one_session_line_keeps_its_place_above_more_when_the_you_lines_fill_the_cap(self):
        pairs = [fake(n, "stuck", "(b) a call") for n in range(14)]
        moves = [{"rank": 0, "sid": None, "repo": None, "text": "stuck %d" % n} for n in range(14)]
        lines = self.build(pairs, moves)
        self.assertEqual(len(lines), 12)
        you = [line for line in lines if line.startswith("You: ")]
        self.assertEqual(len(you), report.CAP - 4)
        self.assertEqual(you[-1], "You: and %d more; report --json has them" % (14 - (report.CAP - 5)))
        self.assertTrue(lines[-3].startswith("repo"), lines)
        self.assertEqual(lines[-2], "+13 more in status")
        self.assertTrue(lines[-1].startswith("Tools: "), lines[-1])

    def test_tools_say_the_chain_and_respawn_once_one_line_per_distinct_sighting(self):
        stall = {"kind": "tool", "tool": "agentik-session", "what": "chain alpha-orchestrator stalled at RESPAWN: "
                 "RESPAWN written 11:20 (39 min), no restart of chain alpha-orchestrator"}
        night = {"kind": "tool", "tool": "agentik-relay", "what": "night 2026-10-15-9 stopped on lock-moved"}
        texts = report.tool_texts([stall, dict(stall), night])
        self.assertEqual(texts, ["chain alpha-orchestrator stalled at RESPAWN: written 11:20 (39 min), no restart",
                                 "night 2026-10-15-9 stopped on lock-moved"])
        for text in texts:
            self.assertLessEqual(text.count("RESPAWN"), 1)
            self.assertLessEqual(text.count("alpha-orchestrator"), 1)
        line = report.tools_line([stall, dict(stall)])
        self.assertEqual(line, "Tools: 1 sighting: " + texts[0])

    def test_the_table_cuts_sids_names_no_call_file_and_cuts_the_evidence(self):
        sid = "7f58567f-a995-432d-9840-ac3d9aa9966c"
        cases = (([{"path": "/s/ledger.jsonl", "line": "a row for %s ended 10:30 (90 min)" % sid}],
                  "ledger.jsonl: a row for 7f58567f ended 10:30 (90 min)"),
                 ([{"path": "/s/sessions/%s" % sid, "line": "no stamp"}], "7f58567f: no stamp"),
                 ([{"path": "/s/sessions/%s/calls/toolu_01AB" % sid, "line": "a helper: an open call since 11:57 (2 min)"}],
                  "a helper: an open call since 11:57 (2 min)"),
                 ([{"path": "/s/charter.md", "line": "WAITING 3: " + "x" * 200}], None))
        for evidence, want in cases:
            session, v = fake(0, "waiting on you", "WAITING 3: a step")
            v = v._replace(evidence=evidence)
            rows = report.table([session], {session["sid"]: v}, NOW, True)
            column = rows[1][rows[0].index("evidence"):]
            if want is None:
                self.assertEqual(len(column), verdict.WHY_CUT)
                self.assertTrue(column.startswith("charter.md: WAITING 3: x") and column.endswith("…"), column)
            else:
                self.assertEqual(column, want)

    def test_the_moves_order_stuck_limited_waiting_question(self):
        moves = [{"rank": r, "sid": None, "repo": None, "text": "rank %d" % r} for r in (3, 2, 1, 0)]
        you = report.you_lines(moves)
        self.assertEqual(you, ["You: rank 0", "You: rank 1", "You: rank 2", "You: rank 3"])



class TestReportHeadline(kit.FixtureCase):
    """band-r1 §2 and §6 line 3; F1: report writes headline.json on every run, and keeps a fresh file's fresh_s."""

    def path(self):
        return os.path.join(self.observer_state, "headline.json")

    def put(self, **facts):
        os.makedirs(self.observer_state, exist_ok=True)
        with open(self.path(), "w", encoding="utf-8") as fh:
            json.dump(dict({"v": 1, "line": "x", "waits": False}, **facts), fh)

    def fresh_s(self, *extra, at=None):
        hooks = self.hooks()
        if at is not None:
            hooks[hooks.index("--now") + 1] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))
        code, _out, err = self.cli("report", *(list(extra) + hooks))
        self.assertEqual(code, 0, err)
        with open(self.path(), encoding="utf-8") as fh:
            got = json.load(fh)
        self.assertEqual(got["writer"], "report")
        return got["fresh_s"]

    def test_report_json_writes_it_too(self):
        self.assertEqual(self.fresh_s("--json"), 300)

    def test_a_fresh_watch_file_keeps_its_fresh_s(self):
        self.put(at=kit.NOW - 10, fresh_s=1800, writer="watch")
        self.assertEqual(self.fresh_s("--peek"), 1800)

    def test_two_reports_20_s_apart_keep_a_fresh_watchs_fresh_s(self):
        """slice-5 review F2: a fresh file keeps its fresh_s whoever wrote it, so a report never makes a watch stale."""
        self.put(at=kit.NOW - 10, fresh_s=1800, writer="watch")
        self.assertEqual(self.fresh_s("--peek"), 1800)
        self.assertEqual(self.fresh_s("--peek", at=kit.NOW + 20), 1800)
        self.put(at=kit.NOW - 10, fresh_s=900, writer="report")
        self.assertEqual(self.fresh_s("--peek"), 900)

    def test_a_stale_file_or_a_short_fresh_s_gives_300(self):
        self.put(at=kit.NOW - 1800, fresh_s=900, writer="watch")
        self.assertEqual(self.fresh_s("--peek"), 300)
        self.put(at=kit.NOW - 1800, fresh_s=900, writer="report")
        self.assertEqual(self.fresh_s("--peek"), 300)
        self.put(at=kit.NOW - 10, fresh_s=120, writer="watch")
        self.assertEqual(self.fresh_s("--peek"), 300)


    def put_raw(self, text):
        os.makedirs(self.observer_state, exist_ok=True)
        with open(self.path(), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_a_non_finite_or_non_numeric_at_or_fresh_s_is_absent(self):
        """slice-5 review F3: valid JSON never crashes report; such a value counts as absent, so 300."""
        cases = {"1e400": "1e400", "null": "null", "a string": '"soon"', "true": "true", "10**400": "1" + "0" * 400}
        for key in ("at", "fresh_s"):
            for name, value in cases.items():
                with self.subTest(key=key, value=name):
                    facts = {"at": str(kit.NOW - 10), "fresh_s": "1800"}
                    facts[key] = value
                    self.put_raw('{"v": 1, "at": %(at)s, "fresh_s": %(fresh_s)s, "writer": "watch", '
                                 '"line": "x", "waits": false}' % facts)
                    self.assertEqual(self.fresh_s("--peek"), 300)
        self.put_raw("[" * 10 ** 6 + "]" * 10 ** 6)  # valid JSON past the parser's recursion limit
        self.assertEqual(self.fresh_s("--peek"), 300)


if __name__ == "__main__":
    unittest.main()
