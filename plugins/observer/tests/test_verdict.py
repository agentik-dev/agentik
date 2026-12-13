"""The verdicts (observer-r1 sections 3.3 and 7; criterion 2): one fixture and one test each."""
import json
import os
import shlex
import unittest

from observer import guard, record, sources, verdict
from tests import kit

NOW = kit.NOW


def without(ps_text, pid):
    return "\n".join(line for line in ps_text.splitlines() if line.split()[:1] != [str(pid)])


class TestVerdicts(kit.FixtureCase):
    def assertVerdict(self, label, name, why_start=None, **kwargs):
        v = self.decide(label, **kwargs)
        self.assertEqual(v.name, name, (label, v))
        if why_start is not None:
            self.assertTrue(v.why.startswith(why_start), (label, v.why))
        self.assertTrue(v.evidence, label)
        for ev in v.evidence:
            self.assertEqual(set(ev), {"path", "line"})
        return v

    def test_busy(self):
        v = self.assertVerdict("busy", "busy")
        self.assertIn("activity.json", v.evidence[0]["path"])
        self.assertEqual(v.level, "")

    def test_resumed_older_ledger_row_keeps_it_live(self):
        self.assertVerdict("resumed", "busy")

    def test_idle(self):
        self.assertVerdict("idle", "idle", "asleep since")

    def test_waiting_on_a_helper(self):
        self.assertVerdict("waiting-helper", "waiting on a helper", "1 open call")

    def test_a_null_helper_tool_prints_the_event(self):
        def batch(s):
            s["helper_activity"] = dict(s["helper_activity"], event="PostToolBatch", tool=None)
        v = self.assertVerdict("waiting-helper", "waiting on a helper", mutate=batch)
        lines = [e["line"] for e in v.evidence if e["path"].endswith("helper-activity.json")]
        self.assertTrue(lines and lines[0].startswith("helper PostToolBatch at "), lines)
        self.assertNotIn("None", " ".join(e["line"] for e in v.evidence))

    def test_a_question_in_the_selector_waits_on_you_at_once(self):
        def ask(s):
            s["activity"] = dict(s["activity"], tool="AskUserQuestion")
        v = self.assertVerdict("busy", "waiting on you", "a question in the selector (", mutate=ask)
        self.assertEqual(verdict.label(v), "waiting on you: a question in the selector (1 min)")
        self.assertIn("PreToolUse AskUserQuestion at ", v.evidence[0]["line"])
        # past the quiet window it still waits on you, never stuck (b)
        v = self.assertVerdict("stuck-open-call", "waiting on you", "a question in the selector (49 min)", mutate=ask)

    def test_a_question_in_the_selector_wins_over_the_checkpoint_zones(self):
        # the refuter's F1: past the quiet window at notice or wind-down, the selector reading, never stuck (c)
        for zone, pct in (("notice", 85.0), ("wind-down", 92.0)):
            def ask(s, zone=zone, pct=pct):
                s["activity"] = dict(s["activity"], tool="AskUserQuestion")
                s["meter"] = dict(s["meter"], zone=zone, pct_context=pct)
            v = self.assertVerdict("stuck-open-call", "waiting on you", mutate=ask)
            self.assertEqual(verdict.label(v), "waiting on you: a question in the selector (49 min)", zone)

    def test_a_later_helper_stamp_does_not_hide_the_question(self):
        # the refuter's F2: a helper's activity after the open call leaves the question in the selector
        for minutes in (1, 20, 35):
            def ask(s, minutes=minutes):
                s["activity"] = dict(s["activity"], tool="AskUserQuestion")
                s["helper_activity"] = {"at": NOW - minutes * 60, "event": "PostToolUse", "tool": "Bash"}
            v = self.assertVerdict("stuck-open-call", "waiting on you", mutate=ask)
            self.assertEqual(verdict.label(v), "waiting on you: a question in the selector (49 min)", minutes)

    def test_a_question_answered_reads_by_the_other_rules(self):
        def answered(s):
            s["activity"] = dict(s["activity"], tool="AskUserQuestion")
            s["turn_ended"] = {"at": s["activity"]["at"] + 1}
        v = self.decide("busy", mutate=answered)
        self.assertNotIn(verdict.SELECTOR, v.why)

    def test_a_helper_is_named_by_its_call_never_its_call_id(self):
        v = self.assertVerdict("waiting-helper", "waiting on a helper")
        self.assertTrue(v.evidence[0]["line"].startswith("a helper: an open call since "), v.evidence)
        calls = os.path.join(self.session_dir("waiting-helper"), "calls")
        name = os.listdir(calls)[0]
        with open(os.path.join(calls, name), "w", encoding="utf-8") as fh:
            json.dump({"at": NOW - 120, "tool_input": {"subagent_type": "general-purpose",
                                                       "description": "build the parser slice"}}, fh)
        session = self.gather()[0][kit.sid("waiting-helper")]
        self.assertEqual((session["calls"][0]["agent"], session["calls"][0]["description"]),
                         ("general-purpose", "build the parser slice"))
        v = verdict.decide(session, NOW)
        self.assertTrue(v.evidence[0]["line"].startswith("general-purpose: an open call since "), v.evidence)
        session["calls"][0]["agent"] = None
        self.assertEqual(verdict.helper_name(session["calls"][0]), "build the parser slice")
        code, out, err = self.cli("status", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertNotIn("toolu_", out)
        self.assertIn("general-purpose: an open call since", out)

    def test_waiting_on_you_waiting3(self):
        v = self.assertVerdict("waiting-you-waiting3", "waiting on you", "WAITING 3")
        self.assertEqual(v.level, "S2")

    def test_waiting_on_you_no_loop_armed(self):
        self.assertVerdict("waiting-you-noloop", "waiting on you", "no loop armed")

    def test_waiting_on_you_respawn_under_stop(self):
        v = self.assertVerdict("waiting-you-respawn-stop", "waiting on you", "RESPAWN under a STOP file")
        self.assertTrue(any(e["path"].endswith(os.path.join("respawn", "beacon", "STOP")) for e in v.evidence))

    def test_limited(self):
        v = self.assertVerdict("limited", "limited", "rate_limit")
        self.assertEqual(verdict.label(v), "limited: rate_limit")
        self.assertTrue(any("band.json" in e["path"] for e in v.evidence))

    def test_stuck_a_respawn_stall(self):
        self.assertVerdict("stuck-respawn-stall", "stuck", "(a)")

    def test_stuck_b_open_call(self):
        self.assertVerdict("stuck-open-call", "stuck", "(b) a Bash call open")

    def test_an_agent_call_open_past_the_quiet_window_with_a_fresh_helper_waits(self):
        # The slice-2 builder's filing: 15 min on, the Agent call is 40 min open and the helper
        # signed 18 min ago; rule (b) yields to the fresh helper.
        sessions, _meta = self.gather()
        v = verdict.decide(sessions[kit.sid("waiting-helper")], NOW + 15 * 60)
        self.assertEqual(v.name, "waiting on a helper", v)
        self.assertIn("open call", v.why)

    def test_an_agent_call_with_a_stale_helper_is_stuck_b(self):
        sessions, _meta = self.gather()
        stamp = dict(sessions[kit.sid("waiting-helper")]["helper_activity"])
        stamp["at"] = NOW - 40 * 60

        def stale(s):
            s["activity"]["tool"] = "Agent"
            s["helper_activity"] = stamp
            s["calls"] = []
        v = self.assertVerdict("stuck-open-call", "stuck", "(b) an Agent call", mutate=stale)
        self.assertEqual(v.level, verdict.S2)

    def test_stuck_c_wind_down(self):
        self.assertVerdict("stuck-winddown", "stuck", "(c) wind-down")

    def test_stuck_d_no_wake(self):
        self.assertVerdict("stuck-nowake", "stuck", "(d)")

    def test_a_stopped_loop_waits_on_you_not_stuck(self):
        def stopped(s):
            s["wake_stop"] = verdict._at(s["activity"])
        self.assertVerdict("stuck-nowake", "waiting on you", "no loop armed since", mutate=stopped)

    def test_a_stopped_loop_is_not_idle(self):
        def stopped(s):
            s["wake_stop"] = verdict._at(s["activity"])
        self.assertNotEqual(self.decide("idle", mutate=stopped).name, "idle")

    def test_stuck_f_running_night_dead_pid(self):
        self.assertVerdict("busy", "stuck", "(f) night 2026-10-16-1", ps_text=without(self.ps_text, 6001))

    def test_gone_by_ledger_row(self):
        v = self.assertVerdict("gone", "gone", "the ledger ended it")
        self.assertTrue(os.path.isdir(self.session_dir("gone")))
        self.assertIn("ledger.jsonl", v.evidence[0]["path"])

    def test_gone_without_stamps_or_process(self):
        self.assertVerdict("nostamps", "gone", "no process")

    def test_gone_unjoined_past_the_quiet_window(self):
        # The live proof of 16:21: no process carries the sid, its newest stamp 43 min old.
        v = self.assertVerdict("waiting-you-noloop", "gone", "no process carries the sid",
                               ps_text=without(self.ps_text, 5890))
        self.assertTrue(v.evidence[0]["path"].endswith("turn-ended.json"), v.evidence)
        self.assertEqual(v.evidence[0]["line"], "no process carries the sid; last stamp at 11:16 (43 min)")

    def test_unjoined_within_the_quiet_window_reads_by_the_rules(self):
        # It may be one of the claudes without a sid: a stamp 10 min old, no process, busy.
        with open(os.path.join(self.session_dir("waiting-you-noloop"), "activity.json"), "w",
                  encoding="utf-8") as fh:
            fh.write('{"event": "PostToolUse", "tool": "Bash", "at": %.5f}' % (NOW - 600))
        self.assertVerdict("waiting-you-noloop", "busy", "activity 10 min", ps_text=without(self.ps_text, 5890))

    def test_gone_with_a_process_and_no_stamp_within_the_horizon(self):
        def stale(s):
            s["activity"]["at"] = NOW - 7 * 3600
            s["turn_ended"]["at"] = NOW - 7 * 3600
        self.assertVerdict("busy", "gone", "no stamp within 6 h", mutate=stale)

    def test_unknown_misshapen_stamp(self):
        # The misshapen stamp reads as absent; with its night gone too no rule fires,
        # and unknown names the file.
        folder = self.session_dir("busy")
        with open(os.path.join(folder, "activity.json"), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        os.remove(os.path.join(folder, "turn-ended.json"))
        self.assertEqual(self.decide("busy").name, "busy")
        v = self.assertVerdict("busy", "unknown", "activity.json misshapen",
                               mutate=lambda s: s.update(night=None))
        self.assertIn("activity.json", v.evidence[0]["path"])

    def test_a_misshapen_file_no_rule_reads_keeps_the_verdict(self):
        # Review F1: a corrupt request.json leaves stuck (b), its level and its move,
        # and the record still gets its tool line.
        with open(os.path.join(self.session_dir("stuck-open-call"), "request.json"), "w", encoding="utf-8") as fh:
            fh.write("{\n")
        sessions, _meta = self.gather()
        session = sessions[kit.sid("stuck-open-call")]
        self.assertEqual([os.path.basename(e["path"]) for e in session["errors"]], ["request.json"])
        v = verdict.decide(session, NOW)
        self.assertEqual((v.name, v.level), ("stuck", verdict.S2), v)
        self.assertTrue(v.why.startswith("(b) a Bash call open"), v.why)
        self.assertEqual(len(verdict.moves(session, v)), 1)
        code, _out, err = self.cli("report", "--peek", *self.hooks())
        self.assertEqual(code, 0, err)
        rows = record.read()
        line = [r for r in rows if r["kind"] == "session" and r["session"]["sid"] == kit.sid("stuck-open-call")]
        self.assertEqual([(r["verdict"], r["level"]) for r in line], [("stuck", verdict.S2)])
        self.assertTrue(any(r["kind"] == "tool" and r["what"] == "request.json misshapen: not JSON" for r in rows), rows)

    def test_open_question_is_a_move_not_a_verdict(self):
        sessions, _meta = self.gather()
        session = sessions[kit.sid("waiting-you-question")]
        self.assertEqual(session["open_questions"], ["2. Where the served plan lives"])
        v = verdict.decide(session, NOW)
        self.assertEqual(v.name, "busy")
        self.assertEqual(verdict.moves(session, v), [])
        moves = verdict.question_moves([session])
        self.assertEqual(len(moves), 1)
        self.assertIn(verdict.ASK, moves[0]["text"])
        self.assertIn("open question 2. Where the served plan lives", moves[0]["text"])


def replace_line(ps_text, pid, command):
    out = []
    for line in ps_text.splitlines():
        if line.split()[:1] == [str(pid)]:
            line = " ".join(line.split()[:3] + [command])
        out.append(line)
    return "\n".join(out)


class TestMoves(kit.FixtureCase):
    """Slice 3 rulings 2 and 3: every move carries `paste`, the restart line from its three sources."""

    def move(self, label, ps_text=None, mutate=None):
        sessions, _meta = self.gather(ps_text)
        session = sessions[kit.sid(label)]
        if mutate:
            mutate(session)
        v = verdict.decide(session, NOW)
        moves = verdict.moves(session, v, now=NOW)
        self.assertEqual(len(moves), 1, (label, v))
        return session, moves[0]

    def words(self, session, *claude):
        """The restart line's words as a shell reads them (the refuter's F1)."""
        return ["cd", session["repo"], "&&", "agentik", "session", "run", "--chain", "alpha-orchestrator",
                "--"] + list(claude)

    def test_the_restart_line_reads_the_launcher_first(self):
        session, move = self.move("stuck-respawn-stall")
        self.assertEqual(verdict.restart_line(session), move["paste"])
        loop = session["process"]["loop"]
        self.assertTrue(loop.startswith("/loop ") and "*-orient.md" in loop and loop.endswith("and the act named."))
        self.assertEqual(session["process"]["launcher"]["args"], "--model fable " + loop)
        self.assertEqual(shlex.split(move["paste"]), self.words(session, "--model", "fable", loop))
        self.assertNotIn(verdict.NOT_ON_DISK, move["text"])

    def test_the_restart_line_reads_its_own_claude_line_without_the_launcher(self):
        session, move = self.move("stuck-respawn-stall", ps_text=without(self.ps_text, 5669))
        self.assertIsNone(session["process"]["launcher"])
        self.assertEqual(shlex.split(move["paste"]),
                         self.words(session, "--model", "fable", session["process"]["loop"]))
        self.assertNotIn("--session-id", move["paste"])
        self.assertNotIn(verdict.NOT_ON_DISK, move["text"])

    def test_own_args_drop_only_a_sid_shaped_word_after_a_sid_option(self):
        sid_ = kit.sid("stuck-respawn-stall")
        own = verdict._own_args
        self.assertEqual(own({"command": "claude --resume --session-id %s --model fable /loop go" % sid_}),
                         "--model fable /loop go")
        self.assertEqual(own({"command": "claude -r %s --model fable go" % sid_}), "--model fable go")
        self.assertEqual(own({"command": "claude --resume --model fable go"}), "--model fable go")
        self.assertEqual(own({"command": "claude --session-id=%s go" % sid_}), "go")
        self.assertIsNone(own({"command": "claude --resume"}))

    def test_the_restart_line_falls_to_the_chains_start_model(self):
        ps_text = replace_line(without(self.ps_text, 5669), 5670, "claude --session-id %s" % kit.sid("stuck-respawn-stall"))
        session, move = self.move("stuck-respawn-stall", ps_text=ps_text)
        self.assertEqual(shlex.split(move["paste"]), self.words(session, "--model", "fable"))
        self.assertTrue(move["text"].endswith("; " + verdict.NOT_ON_DISK), move["text"])

    def test_the_restart_line_never_cds_to_the_ledgers_repo_name(self):
        def nameless(s):
            s["repo"], s["cwd"] = None, None
        session, move = self.move("stuck-respawn-stall", mutate=nameless)
        self.assertEqual(verdict.last_restart(session)["repo"], "alpha")
        self.assertIsNone(move["paste"])
        self.assertIsNone(verdict.restart_line(session))
        self.assertTrue(move["text"].endswith("; its repo path is unknown"), move["text"])

        def named(s):
            s["repo"], s["cwd"] = "alpha", None
        session, move = self.move("stuck-respawn-stall", mutate=named)
        self.assertIsNone(move["paste"])
        self.assertTrue(move["text"].endswith("; " + verdict.NO_PATH), move["text"])

        def cwd_only(s):
            s["repo"], s["cwd"] = None, "/opt/elsewhere/alpha"
        session, move = self.move("stuck-respawn-stall", mutate=cwd_only)
        self.assertTrue(move["paste"].startswith("cd /opt/elsewhere/alpha && "), move["paste"])
        self.assertNotIn(verdict.NO_PATH, move["text"])

    def test_the_restart_line_quotes_a_path_with_a_space(self):
        session, _move = self.move("stuck-respawn-stall")
        session["repo"] = "/opt/my work/alpha"
        line = verdict.restart_line(session)
        self.assertTrue(line.startswith("cd '/opt/my work/alpha' && "), line)
        self.assertEqual(shlex.split(line)[:3], ["cd", "/opt/my work/alpha", "&&"])
        self.assertEqual(len(shlex.split(line)), len(self.words(session, "--model", "fable", "prompt")))

    def test_the_restart_line_keeps_a_prompt_with_a_quote_whole(self):
        session, _move = self.move("stuck-respawn-stall")
        session["process"]["launcher"]["args"] = "--dangerously-skip-permissions --model fable /loop it's a `glob` *.md $HOME"
        self.assertEqual(shlex.split(verdict.restart_line(session)),
                         self.words(session, "--dangerously-skip-permissions", "--model", "fable",
                                    "/loop it's a `glob` *.md $HOME"))

    def test_the_cap_names_the_cause(self):
        session, move = self.move("stuck-respawn-stall")
        self.assertEqual(verdict.cap_reached(session, NOW), (12, 12))
        self.assertIn("its launcher reached its cap of 12 restarts in 24 h", move["text"])
        self.assertNotIn("no restart of chain", move["text"])

        def under(s):
            for line in s["chain_lines"]:
                line["restarts_24h"] = 3
        session, move = self.move("stuck-respawn-stall", mutate=under)
        self.assertIsNone(verdict.cap_reached(session, NOW))
        self.assertIn("no restart of chain alpha-orchestrator; look at its launcher's terminal", move["text"])

    def test_the_cap_counts_only_this_sessions_row_under_24_h(self):
        session, _move = self.move("stuck-respawn-stall")
        row = verdict.last_restart(session)
        self.assertEqual(verdict.cap_reached(session, row["at"] + 24 * 3600 - 1), (12, 12))
        self.assertIsNone(verdict.cap_reached(session, row["at"] + 24 * 3600))

        def stale(s):
            for line in s["chain_lines"]:
                line["at"] -= 24 * 3600
        session, move = self.move("stuck-respawn-stall", mutate=stale)
        self.assertIsNone(verdict.cap_reached(session, NOW))
        self.assertIn("no restart of chain alpha-orchestrator; look at its launcher's terminal", move["text"])

        def other(s):
            for line in s["chain_lines"]:
                line["to_session"] = kit.sid("busy")
        session, move = self.move("stuck-respawn-stall", mutate=other)
        self.assertIsNone(verdict.cap_reached(session, NOW))
        self.assertNotIn("reached its cap", move["text"])

    def test_a_question_in_the_selector_is_a_you_line_without_paste(self):
        def ask(s):
            s["activity"] = dict(s["activity"], tool="AskUserQuestion")
        session, move = self.move("stuck-open-call", mutate=ask)
        self.assertEqual(move["rank"], verdict.RANK["waiting on you"])
        self.assertIsNone(move["paste"])
        self.assertTrue(move["text"].endswith("a question in the selector (49 min); answer it in its terminal"),
                        move["text"])

    def test_a_question_in_the_selector_at_notice_is_its_you_line(self):
        def ask(s):
            s["activity"] = dict(s["activity"], tool="AskUserQuestion")
            s["meter"] = dict(s["meter"], zone="notice", pct_context=85.0)
        _session, move = self.move("stuck-open-call", mutate=ask)
        self.assertEqual(move["rank"], verdict.RANK["waiting on you"])
        self.assertIsNone(move["paste"])
        self.assertTrue(move["text"].endswith("a question in the selector (49 min); answer it in its terminal"),
                        move["text"])

    def test_a_question_under_a_later_helper_stamp_is_its_you_line(self):
        def ask(s):
            s["activity"] = dict(s["activity"], tool="AskUserQuestion")
            s["helper_activity"] = {"at": NOW - 60, "event": "PostToolUse", "tool": "Bash"}
        _session, move = self.move("stuck-open-call", mutate=ask)
        self.assertEqual(move["rank"], verdict.RANK["waiting on you"])
        self.assertTrue(move["text"].endswith("a question in the selector (49 min); answer it in its terminal"),
                        move["text"])

    def test_every_move_carries_paste(self):
        _s, waiting = self.move("waiting-you-waiting3")
        self.assertTrue(waiting["paste"].startswith("/loop Continue"), waiting)
        self.assertTrue(len(waiting["paste"]) > verdict.LOOP_CUT and "\u2026" not in waiting["paste"])
        _s, stop = self.move("waiting-you-respawn-stop")
        self.assertTrue(stop["paste"].endswith(os.path.join("respawn", "beacon", "STOP")), stop)
        _s, call = self.move("stuck-open-call")
        self.assertIsNone(call["paste"])
        sessions, _meta = self.gather()
        asks = verdict.question_moves(list(sessions.values()))
        self.assertTrue(asks and all(m["paste"] == verdict.ASK for m in asks), asks)
        for s in sessions.values():
            for m in verdict.moves(s, verdict.decide(s, NOW)):
                self.assertEqual(set(m), {"rank", "sid", "repo", "text", "paste"})


class TestStuckE(kit.FixtureCase):
    RELAY = "relay-stopped"

    def test_a_stopped_night_pastes_the_relays_resume_line(self):
        sessions, _meta = self.gather()
        session = sessions[kit.sid("busy")]
        move = verdict.moves(session, verdict.decide(session, NOW))[0]
        self.assertEqual(move["paste"], "agentik relay resume q3")

    def test_stuck_e_night_stopped_after_the_sitting_started(self):
        v = self.decide("busy")
        self.assertEqual(v.name, "stuck")
        self.assertTrue(v.why.startswith("(e) night 2026-10-15-9 stopped:lock-moved"), v.why)

    def test_a_night_stopped_before_the_sitting_started_does_not_fire_e(self):
        self.assertEqual(self.decide("waiting-helper").name, "waiting on a helper")

    def test_the_stuck_keep_their_earlier_letter(self):
        for label, letter in (("stuck-respawn-stall", "(a)"), ("stuck-open-call", "(b)"),
                              ("stuck-winddown", "(c)"), ("stuck-nowake", "(d)")):
            v = self.decide(label)
            self.assertTrue(v.why.startswith(letter), (label, v.why))

    def test_owner_kill_is_not_stuck(self):
        status = os.path.join(self.relay_root, "nights", "2026-10-15-9", "status.json")
        with open(status, encoding="utf-8") as fh:
            text = fh.read()
        with open(status, "w", encoding="utf-8") as fh:
            fh.write(text.replace("stopped:lock-moved", "stopped:owner-kill").replace('"lock-moved"', '"owner-kill"'))
        at = kit.sources.parse_iso("2026-10-16T10:20:00+00:00")
        os.utime(status, (at, at))
        self.assertEqual(self.decide("busy").name, "busy")

    def test_usage_limit_night_is_limited_not_stuck(self):
        status = os.path.join(self.relay_root, "nights", "2026-10-15-9", "status.json")
        with open(status, encoding="utf-8") as fh:
            text = fh.read()
        with open(status, "w", encoding="utf-8") as fh:
            fh.write(text.replace("stopped:lock-moved", "stopped:usage-limit").replace('"lock-moved"', '"usage-limit"'))
        at = kit.sources.parse_iso("2026-10-16T10:20:00+00:00")
        os.utime(status, (at, at))
        v = self.decide("busy")
        self.assertEqual(verdict.label(v), "limited: usage-limit")


class WindowModeBase(kit.FixtureCase):
    """agentik-hq's ask of 2026-10-30: each session its own login's reset, and a `none` login's reading."""
    WEEK = "2026-10-22T13:00:00+00:00"
    NONE = {"P": None, "peak": None, "room": None, "P7": 62.0, "ceiling_7d": 97, "resetsAt": WEEK, "until": WEEK,
            "bound": "seven_day", "running": 3, "mode": "observe", "at": kit.NOW_ISO, "window": "none"}

    def put_band(self, value):
        with open(os.path.join(self.session_root, "admission", "band.json"), "w", encoding="utf-8") as fh:
            json.dump(value, fh)

    def put_none(self, **changes):
        entry = dict(self.NONE, **changes)
        self.put_band(dict(entry, accounts={"k-none": entry}, sessions={kit.sid("limited"): "k-none"}))

    def read(self, label="limited"):
        session = self.gather()[0][kit.sid(label)]
        v = verdict.decide(session, NOW)
        return v, verdict.moves(session, v, now=NOW)


class TestWindowMode(WindowModeBase):
    def test_each_session_reads_its_own_logins_reset(self):
        self.put_band({"resetsAt": "2026-10-16T13:00:00+00:00",
                       "accounts": {"a": {"resetsAt": "2026-10-16T13:00:00+00:00"},
                                    "b": {"resetsAt": "2026-10-16T15:30:00+00:00"}},
                       "sessions": {kit.sid("limited"): "b"}})
        v, moves = self.read()
        self.assertIn("(resets 15:30)", moves[0]["text"])
        self.assertIn("resetsAt 15:30", [e["line"] for e in v.evidence])

    def test_a_sparse_entry_shows_no_reset_and_never_the_top_levels(self):
        self.put_band({"resetsAt": "2026-10-16T13:00:00+00:00", "accounts": {"b": {"window": "five_hour"}},
                       "sessions": {kit.sid("limited"): "b"}})
        v, moves = self.read()
        self.assertTrue(moves[0]["text"].endswith("hit rate_limit; it waits on the reset or a model switch"))
        self.assertEqual(len(v.evidence), 1)

    def test_a_band_file_with_neither_reads_the_top_level(self):
        self.put_band({"resetsAt": "2026-10-16T13:00:00+00:00"})
        _v, moves = self.read()
        self.assertIn("(resets 13:00)", moves[0]["text"])

    def test_an_unmapped_session_reads_the_top_level(self):
        self.put_band({"resetsAt": "2026-10-16T13:00:00+00:00", "accounts": {"b": {"resetsAt": "2026-10-16T15:30:00+00:00"}},
                       "sessions": {"another": "b"}})
        _v, moves = self.read()
        self.assertIn("(resets 13:00)", moves[0]["text"])

    def test_none_reads_against_the_week(self):
        self.put_none()
        v, moves = self.read()
        self.assertEqual(verdict.label(v), "limited: rate_limit")
        self.assertTrue(moves[0]["text"].endswith(
            "hit rate_limit; it waits on the reset (week resets 13:00) or a model switch"))
        self.assertIn("week resets 13:00, 7d 62%", [e["line"] for e in v.evidence])

    def test_none_a_null_p_is_never_zero(self):
        self.put_none()
        v, moves = self.read()
        words = json.dumps([moves, v.evidence])
        self.assertNotIn("0%", words.replace("7d 62%", ""))
        self.assertNotIn("resetsAt", words)
        self.assertNotIn("5h", words)

    def test_a_figure_it_cannot_print_is_left_out(self):
        for p7 in (10 ** 400, float("nan"), float("inf"), True, "62"):
            self.put_none(P7=p7)
            v, _moves = self.read()
            self.assertIn("week resets 13:00", [e["line"] for e in v.evidence], p7)

    def test_none_with_no_reset_names_the_week(self):
        self.put_none(resetsAt=None, until=None, P7=None)
        v, moves = self.read()
        self.assertTrue(moves[0]["text"].endswith("hit rate_limit; it waits on the week's reset or a model switch"))
        self.assertEqual(len(v.evidence), 1)

    def test_none_a_server_error_is_no_meter_wait(self):
        self.put_none()
        path = os.path.join(self.session_root, "sessions", kit.sid("limited"), "limited.json")
        with open(path, encoding="utf-8") as fh:
            limited = json.load(fh)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(dict(limited, error="server_error"), fh)
        v, moves = self.read()
        self.assertEqual(verdict.label(v), "limited: server_error")
        self.assertIn("hit server_error, no usage limit; re-enter its loop", moves[0]["text"])
        self.assertNotIn("waits on", moves[0]["text"])


class TestWindowModeNoBandWords(WindowModeBase):
    """A `none` entry that still carries the session tool's old busy-hours `demand` prints no band words."""

    def test_an_old_demand_leaves_the_week_and_no_band(self):
        for demand in ({"band": "best", "until": "2026-10-16T20:00:00+00:00", "next": {}},
                       {"band": "good", "until": "2026-10-18T09:00:00+00:00"}):
            self.put_none(demand=demand)
            v, moves = self.read()
            self.assertTrue(moves[0]["text"].endswith(
                "hit rate_limit; it waits on the reset (week resets 13:00) or a model switch"), moves[0]["text"])
            self.assertIn("week resets 13:00, 7d 62%", [e["line"] for e in v.evidence])
            self.assertNotIn("band ", json.dumps([moves, v.evidence]))


class TestWindowModeNight(WindowModeBase):
    RELAY = "relay-stopped"

    def test_none_a_stopped_night_reads_against_the_week(self):
        status = os.path.join(self.relay_root, "nights", "2026-10-15-9", "status.json")
        with open(status, encoding="utf-8") as fh:
            text = fh.read()
        with open(status, "w", encoding="utf-8") as fh:
            fh.write(text.replace("stopped:lock-moved", "stopped:usage-limit").replace('"lock-moved"', '"usage-limit"'))
        at = sources.parse_iso("2026-10-16T10:20:00+00:00")
        os.utime(status, (at, at))
        entry = dict(self.NONE)
        self.put_band(dict(entry, accounts={"k-none": entry}, sessions={kit.sid("busy"): "k-none"}))
        v, moves = self.read("busy")
        self.assertEqual(verdict.label(v), "limited: usage-limit")
        self.assertIn("(week resets 13:00)", moves[0]["text"])
        self.assertIn("week resets 13:00, 7d 62%", [e["line"] for e in v.evidence])


class TestTail(kit.FixtureCase):
    TAIL = True

    def test_nostamps_busy_by_the_transcript_tail(self):
        v = self.decide("nostamps")
        self.assertEqual(v.name, "busy")
        self.assertIn(".jsonl", v.evidence[0]["path"])
        self.assertIn("(5 min)", v.evidence[0]["line"])


class TestWakePending(kit.FixtureCase):
    """A wake armed in an earlier turn and still due reads idle (sitting 9, tick 13, a reproduced misverdict).

    The live case on `waiting-you-noloop`'s stamps: its transcript, `transcript-wake.jsonl`, arms a
    53 min wake at 11:02 (due 11:55); the owner's prompt at 11:05 runs a Bash call, and the turn
    ends at 11:16 on text, with no wake call.
    """
    WAKE = sources.parse_iso("2026-10-16T11:02:00Z")
    DUE = WAKE + 3180

    def path(self):
        return os.path.join(self.repos, ".claude", "projects", "-opt-work-alpha",
                            kit.sid("waiting-you-noloop") + ".jsonl")

    def put_wake(self, pad=0, given=None):
        with open(os.path.join(kit.FIXTURES, "transcript-wake.jsonl"), encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh]
        wake = next(i for i, r in enumerate(rows) if '"ScheduleWakeup"' in json.dumps(r))
        if given is not None:
            rows[wake]["message"]["content"][0]["input"] = given
        # padding between the wake and the turn's end, timed inside the hour, as the live 688 KiB was
        rows[wake + 1:wake + 1] = [{"type": "assistant", "timestamp": "2026-10-16T11:10:00.000Z",
                                    "message": {"role": "assistant", "content": "x" * 1000}}] * pad
        path = self.path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        return path

    def ended(self):
        with open(os.path.join(self.session_dir("waiting-you-noloop"), "turn-ended.json"), encoding="utf-8") as fh:
            return json.load(fh)["at"]

    def read(self, at, decide_at=None):
        sessions, _meta = sources.gather(self.session_root, self.relay_root, self.ps_text, at)
        session = next(s for s in sessions if s["sid"] == kit.sid("waiting-you-noloop"))
        return verdict.decide(session, at if decide_at is None else decide_at)

    def test_a_wake_armed_before_a_later_owner_turn_reads_idle(self):
        path = self.put_wake()
        v = self.read(self.ended() + 31 * 60)
        self.assertEqual(v.name, "idle", v)
        self.assertEqual(v.why, "asleep since 11:02, wake due by 11:55")
        self.assertEqual(v.evidence[0]["path"], path)
        self.assertIn("ScheduleWakeup at 11:02", v.evidence[0]["line"])
        self.assertIn("turn ended at 11:16", v.evidence[1]["line"])

    def test_past_its_due_and_the_grace_it_is_stuck_d(self):
        # nice-1 ruling 5: the wake that did not come, as for an armed wake (it read no loop armed)
        self.put_wake()
        later = self.DUE + sources.WAKE_GRACE + 60
        for v in (self.read(later), self.read(self.ended() + 31 * 60, decide_at=later)):
            self.assertEqual(v.name, "stuck", v)
            self.assertEqual(v.why, "(d) the wake did not come: asleep since 11:02 (%s)" % verdict.age(later, self.WAKE))

    def test_a_wake_beyond_64_kib_from_the_end_is_found(self):
        path = self.put_wake(pad=700)
        self.assertGreater(os.path.getsize(path), 700 * 1000)
        self.assertFalse(any("ScheduleWakeup" in line for line in guard.read_tail(path)))
        self.assertIsNone(sources.wake_stopped(path))
        v = self.read(self.ended() + 31 * 60)
        self.assertEqual(v.name, "idle", v)
        self.assertEqual(v.why, "asleep since 11:02, wake due by 11:55")

    def test_a_stopped_newest_wake_reads_no_loop_armed(self):
        self.put_wake(given={"stop": True})
        v = self.read(self.ended() + 31 * 60)
        self.assertEqual(v.name, "waiting on you", v)
        self.assertEqual(v.why, "no loop armed since 11:16")

    def test_a_turn_inside_the_quiet_window_reads_idle(self):
        # nice-1 ruling 5: the wake holds from the turn's end, not only past the quiet window (it read busy)
        self.put_wake()
        v = self.read(self.ended() + 10 * 60)
        self.assertEqual((v.name, v.why), ("idle", "asleep since 11:02, wake due by 11:55"))

    def put_live(self, stop=False, spent=False):
        """The live shape of 2026-10-18 (sitting 11, tick 24) at `waiting-you-noloop`'s transcript: a
        30 min wake armed; an early turn on a background notice runs a command; the turn ends on the
        earlier wake about 4 min after it (40 min after it, the wake spent, when `spent`). With `stop`, a
        `stop: true` call follows the wake. Returns the wake's time as the transcript holds it."""
        wake = self.ended() - (40 * 60 if spent else 230)

        def row(kind, at, content):
            return {"type": kind, "timestamp": sources.iso(at), "message": {"role": kind, "content": content}}

        def use(ident, name, given):
            return [{"type": "tool_use", "id": ident, "name": name, "input": given}]
        rows = [row("assistant", wake, use("toolu_wake", "ScheduleWakeup", {"delaySeconds": 1800})),
                row("user", wake + 1, [{"type": "tool_result", "tool_use_id": "toolu_wake", "content": "armed"}]),
                row("user", wake + 30, "a background task finished"),
                row("assistant", wake + 60, use("toolu_cmd", "Bash", {"command": "true"})),
                row("user", wake + 90, [{"type": "tool_result", "tool_use_id": "toolu_cmd", "content": ""}])]
        if stop:
            rows.append(row("assistant", wake + 120, use("toolu_stop", "ScheduleWakeup", {"stop": True})))
        rows.append(row("assistant", wake + 200, [{"type": "text", "text": "done for now"}]))
        path = self.path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        return sources.parse_iso(sources.iso(wake))

    def test_the_live_shape_reads_idle_to_31_min_after_the_turn_end(self):
        wake = self.put_live()
        for later in (2 * 60, 31 * 60):
            v = self.read(self.ended() + later)
            self.assertEqual(v.name, "idle", (later, v))
            self.assertEqual(v.why, "asleep since %s, wake due by %s" % (verdict.hhmm(wake), verdict.hhmm(wake + 1800)))

    def test_the_live_shape_overdue_is_stuck_d(self):
        wake = self.put_live()
        later = self.ended() + 40 * 60
        v = self.read(later)
        self.assertEqual((v.name, v.why), ("stuck", "(d) the wake did not come: asleep since %s (%s)"
                                           % (verdict.hhmm(wake), verdict.age(later, wake))))

    def test_the_live_shape_with_a_stop_after_it_waits_on_you(self):
        self.put_live(stop=True)
        v = self.read(self.ended() + 31 * 60)
        self.assertEqual((v.name, v.why), ("waiting on you", "no loop armed since 11:16"))

    def test_a_wake_spent_before_the_turn_ended_waits_on_you_never_stuck(self):
        self.put_live(spent=True)
        for later in (31 * 60, 3 * 3600):
            v = self.read(self.ended() + later)
            self.assertEqual((v.name, v.why), ("waiting on you", "no loop armed since 11:16"), later)


def put_call(path, at, tool="Bash", returned=False, earlier=True):
    """A transcript at `path` whose newest `tool` call was written at `at`, its result after it when
    `returned`; an earlier call and its result before it when `earlier`."""
    def row(kind, when, content):
        return {"type": kind, "timestamp": sources.iso(when), "message": {"role": kind, "content": content}}
    rows = []
    if earlier:
        rows += [row("assistant", at - 3, [{"type": "tool_use", "id": "toolu_prev", "name": tool, "input": {}}]),
                 row("user", at - 1, [{"type": "tool_result", "tool_use_id": "toolu_prev", "content": "ok"}])]
    rows.append(row("assistant", at, [{"type": "text", "text": "next"},
                                      {"type": "tool_use", "id": "toolu_open", "name": tool, "input": {}}]))
    if returned:
        rows.append(row("user", at + 0.3, [{"type": "tool_result", "tool_use_id": "toolu_open", "content": "ok"}]))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(r) + "\n" for r in rows))
    return path


class TestOpenCallInTheBand(kit.FixtureCase):
    """nice-1 ruling 4: a main-thread call open past the quiet window with the meter within a second of
    its PreToolUse reads stuck (b), as it does with the meter further behind; the transcript tells it
    from a call that returned in that second. The live case, 2026-10-17 at 21:27: a command open 30 min,
    0.4 s after the meter, read `unknown: no rule fired`. On `stuck-open-call`'s stamps, its meter at 10:25."""
    TS = sources.parse_iso("2026-10-16T10:25:00+00:00")

    def put(self, returned=None):
        at = self.TS + 0.4
        with open(os.path.join(self.session_dir("stuck-open-call"), "activity.json"), "w", encoding="utf-8") as fh:
            json.dump({"event": "PreToolUse", "tool": "Bash", "at": at}, fh)
        if returned is not None:
            put_call(os.path.join(self.repos, ".claude", "projects", "-opt-work-alpha",
                                  kit.sid("stuck-open-call") + ".jsonl"), at - 0.2, returned=returned)
        return at

    def read(self, at):
        sessions, _meta = sources.gather(self.session_root, self.relay_root, self.ps_text, at)
        return verdict.decide(next(s for s in sessions if s["sid"] == kit.sid("stuck-open-call")), at)

    def test_open_0_4_s_after_the_meter_31_min_on_is_stuck_b(self):
        v = self.read(self.put(returned=False) + 31 * 60)
        self.assertEqual((v.name, v.why), ("stuck", "(b) a Bash call open since 10:25 (31 min)"))
        self.assertIn("no result for the Bash call in the transcript", v.evidence[-1]["line"])

    def test_the_same_call_returned_is_not_stuck_b(self):
        v = self.read(self.put(returned=True) + 31 * 60)
        self.assertFalse(v.name == "stuck" and v.why.startswith("(b)"), v)

    def test_no_transcript_reads_as_before(self):
        v = self.read(self.put() + 31 * 60)
        self.assertFalse(v.name == "stuck" and v.why.startswith("(b)"), v)

    def test_inside_the_quiet_window_it_is_not_stuck(self):
        v = self.read(self.put(returned=False) + 29 * 60)
        self.assertNotEqual(v.name, "stuck", v)


class TestAsleepWithAHelper(kit.FixtureCase):
    """nice-1 ruling 3: a sitting asleep on its wake while a helper stamped within the quiet window waits
    on the helper, the wake in its why; stuck (d) still comes first. The live case, 2026-10-17 at 18:05:
    two sleeping sittings with a helper busy read idle. On `idle`'s stamps: the wake at 11:20, the turn
    ended 11:21, so the wake is due by 12:26."""

    def put_helper(self, at):
        with open(os.path.join(self.session_dir("idle"), "helper-activity.json"), "w", encoding="utf-8") as fh:
            json.dump({"event": "PostToolUse", "tool": "Bash", "at": at}, fh)

    def read(self, at):
        sessions, _meta = sources.gather(self.session_root, self.relay_root, self.ps_text, at)
        return verdict.decide(next(s for s in sessions if s["sid"] == kit.sid("idle")), at)

    def test_a_helper_2_min_old_waits_on_it_with_the_wake(self):
        self.put_helper(NOW - 120)
        v = self.read(NOW)
        self.assertEqual(v.name, "waiting on a helper", v)
        self.assertEqual(v.why, "helper activity 2 min; wake due by 12:26")

    def test_helper_stamps_31_min_old_read_idle(self):
        self.put_helper(NOW - 31 * 60)
        v = self.read(NOW)
        self.assertEqual((v.name, v.why), ("idle", "asleep since 11:21, wake due by 12:26"))

    def test_a_wake_overdue_past_the_ceiling_is_stuck_d_whatever_the_helper(self):
        later = NOW + 30 * 60
        self.put_helper(later - 120)
        v = self.read(later)
        self.assertEqual(v.name, "stuck", v)
        self.assertTrue(v.why.startswith("(d) the wake did not come"), v.why)

    def test_the_order_puts_the_helper_before_idle(self):
        from observer import watch
        for order in (verdict.ORDER, watch.ORDER):
            self.assertLess(order.index("waiting on a helper"), order.index("idle"))


class TestStarting(kit.FixtureCase):
    """nice-1 ruling 2: a state directory with no stamp yet, younger than the quiet window, reads busy
    (starting), not unknown; older, the rules read it as before (unknown when a process carries the sid,
    gone when none does). The live case, 2026-10-17: a session under a minute old read unknown for a tick."""
    SID = "0a0b0c0d-0e0f-4a1b-8c2d-3e4f5a6b7c8d"

    def read(self, seconds, joined=True):
        folder = os.path.join(self.session_root, "sessions", self.SID)
        os.makedirs(folder)
        with open(os.path.join(folder, "request.json"), "w", encoding="utf-8") as fh:
            json.dump({"cwd": os.path.join(self.tmp, "scratch"), "profile": "builder"}, fh)
        at = NOW - seconds
        for path in (os.path.join(folder, "request.json"), folder):
            os.utime(path, (at, at))
        ps_text = self.ps_text
        if joined:
            etime = "%02d:%02d" % divmod(seconds, 60)
            ps_text += " 7001   913    %s claude --session-id %s --model opus\n" % (etime, self.SID)
        sessions, _meta = sources.gather(self.session_root, self.relay_root, ps_text, NOW)
        session = next(s for s in sessions if s["sid"] == self.SID)
        return verdict.decide(session, NOW)

    def test_a_stampless_dir_40_s_old_reads_busy_starting(self):
        v = self.read(40)
        self.assertEqual(v.name, "busy", v)
        self.assertEqual(v.why, "starting, no stamp yet (40 s)")
        self.assertEqual(verdict.label(v), "busy")

    def test_unjoined_and_40_s_old_it_is_read_not_gone(self):
        v = self.read(40, joined=False)
        self.assertEqual((v.name, v.why), ("busy", "starting, no stamp yet (40 s)"))

    def test_a_stampless_dir_31_min_old_reads_as_before(self):
        self.assertEqual(self.read(31 * 60).name, "unknown")

    def test_unjoined_and_31_min_old_it_is_gone(self):
        self.assertEqual(self.read(31 * 60, joined=False).name, "gone")

    def test_a_dir_with_a_stamp_is_not_starting(self):
        session = {"sid": self.SID, "born": NOW - 40, "started": NOW - 40,
                   "activity": {"event": "PreToolUse", "tool": "Bash", "at": NOW - 40}}
        self.assertIsNone(verdict.starting(session, NOW, verdict.config()))


class TestWakeStoppedPastTheTail(kit.FixtureCase):
    """A loop stopped on purpose reads no loop armed, its stop call however far from the end (sitting 10,
    tick 18, a reproduced misverdict).

    The live case on `idle`'s stamps (`kit.put_stop_shape`): the 11:20 ScheduleWakeup is `stop: true`,
    and a 70 KB `api-request` row, a text row, two hook attachments and three system rows follow it; the
    turn ends at 11:21. On the 64 KiB tail it read "idle: asleep since 11:20", then "stuck: (d)".
    """
    def ended(self):
        with open(os.path.join(self.session_dir("idle"), "turn-ended.json"), encoding="utf-8") as fh:
            return json.load(fh)["at"]

    def read(self, at):
        sessions, _meta = sources.gather(self.session_root, self.relay_root, self.ps_text, at)
        session = next(s for s in sessions if s["sid"] == kit.sid("idle"))
        return verdict.decide(session, at)

    def test_a_stop_behind_a_big_row_reads_no_loop_armed(self):
        path = self.put_stop_shape({"stop": True})
        self.assertFalse(any("ScheduleWakeup" in line for line in guard.read_tail(path)))
        for later in (31 * 60, 3 * 3600):
            v = self.read(self.ended() + later)
            self.assertEqual(v.name, "waiting on you", (later, v))
            self.assertEqual(v.why, "no loop armed since 11:21")

    def test_an_armed_delay_behind_a_big_row_still_reads_idle(self):
        path = self.put_stop_shape({"delaySeconds": 1800}, earlier={"stop": True})
        self.assertFalse(any("ScheduleWakeup" in line for line in guard.read_tail(path)))
        v = self.read(self.ended() + 31 * 60)
        self.assertEqual(v.name, "idle", v)
        self.assertEqual(v.why, "asleep since 11:21, wake due by 12:26")


class TestProofs(kit.FixtureCase):
    """observer-r1 section 7: each invariant one named test."""

    def test_order_the_earlier_rule_wins(self):
        sessions, _meta = self.gather()
        session = sessions[kit.sid("stuck-winddown")]
        cfg = verdict.config()
        self.assertIsNotNone(verdict.rule_waiting_on_you(session, NOW, cfg))
        self.assertIsNotNone(verdict.rule_stuck_c(session, NOW, cfg))
        self.assertEqual(verdict.decide(session, NOW).name, "stuck")

    def test_quiet_window_edge_29_and_31_minutes(self):
        def at(minutes):
            def mutate(s):
                s["activity"] = {"event": "PostToolUse", "tool": "Bash", "at": NOW - minutes * 60}
                s["turn_ended"] = None
                s["meter"]["ts_at"] = NOW - minutes * 60
                s["night"] = None
            return mutate
        self.assertEqual(self.decide("busy", mutate=at(29)).name, "busy")
        self.assertNotEqual(self.decide("busy", mutate=at(31)).name, "busy")

    def test_stop_file_older_than_the_sitting_holds_nothing(self):
        stop = os.path.join(self.session_root, "respawn", "beacon", "STOP")
        at = kit.sources.parse_iso("2026-10-16T11:00:00+00:00")
        os.utime(stop, (at, at))
        self.assertNotEqual(self.decide("waiting-you-respawn-stop").name, "waiting on you")

    def test_pretooluse_one_second_past_meter_does_not_fire_b(self):
        def one_second(s):
            s["activity"]["at"] = s["meter"]["ts_at"] + 1
        v = self.decide("stuck-open-call", mutate=one_second)
        self.assertFalse(v.name == "stuck" and v.why.startswith("(b)"), v)

        def turn_ended(s):
            s["turn_ended"] = {"at": s["activity"]["at"] + 5}
        v = self.decide("stuck-open-call", mutate=turn_ended)
        self.assertFalse(v.name == "stuck" and v.why.startswith("(b)"), v)

    def test_limited_older_than_the_next_turn_end_is_spent(self):
        def turn(s):
            s["turn_ended"] = {"at": s["limited"]["at"] + 30}
        self.assertNotEqual(self.decide("limited", mutate=turn).name, "limited")

    def test_ledger_row_newer_than_stamps_ends_a_live_state_dir(self):
        sessions, _meta = self.gather()
        session = sessions[kit.sid("gone")]
        self.assertTrue(session["exists"])
        self.assertEqual(verdict.decide(session, NOW).name, "gone")

    def test_respawn_thresholds_from_resolved(self):
        with open(os.path.join(self.session_dir("stuck-respawn-stall"), "resolved.json"), "w",
                  encoding="utf-8") as fh:
            fh.write('{"session": {"respawn": {"cap": 12, "floor": 3000, "settle": 60}}}\n')
        v = self.decide("stuck-respawn-stall")
        self.assertFalse(v.name == "stuck" and v.why.startswith("(a)"), v)

    def test_past_80_is_an_attribute(self):
        def fresh(s):
            s["activity"]["at"] = NOW - 60
            s["meter"]["ts_at"] = NOW - 60
        v = self.decide("stuck-winddown", mutate=fresh)
        self.assertEqual(v.name, "busy")
        self.assertIn("past 80%", v.attributes)


if __name__ == "__main__":
    unittest.main()
