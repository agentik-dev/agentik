"""Packet bs4a-burst-line: a hand-back's prompt says the helpers still out, or `ALL IN: none
out`, and a Stop says ALL IN once where the last hand-back came inside a turn (rulings L1 to
L7).

The admission ledger's `spawn`, `done` and `resume` lines, the `parked/`, `ended/` and `jobs/`
records and a `meter.json` are written in the test's own temp state root, as
`tests/test_hw4_run_is_a_helper.py` does, with made-up values. No test starts a `claude` or a
`make`."""
import io
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from claude_session import admission, hooks, resolver, room, sessionconfig, store

ROOT = Path(__file__).resolve().parents[1]
SHIM = ROOT / "plugin" / "hooks" / "run"
UTC = timezone.utc
SID = "bs4a-session-0001"
M = timedelta(minutes=1)
BURST = "burst.json"                # L4: the stamp, under the session's folder
NOW = datetime.fromtimestamp(int(time.time()), UTC)
SEEDS = {"build": {"median": 29.1, "p90": 55.4}, "fix": {"median": 26.2, "p90": 57.6},
         "phase": {"median": 16.9, "p90": 48.0}, "review": {"median": 9.5, "p90": 18.3},
         "refute": {"median": 9.7, "p90": 17.3},
         "general-purpose": {"median": 14.9, "p90": 64.3}, "scribe": {"median": 0.4, "p90": 0.9}}
LAUNCH = {"back": 2.5, "narrow": {"points": 10, "alone": 15}, "kinds": SEEDS}
NOTICE = ("<task-notification>\n<task-id>bg-x</task-id>\n<status>completed</status>\n"
          "<summary>a helper handed back</summary>\n</task-notification>")


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    monkeypatch.setattr(room, "_now", lambda: NOW)
    monkeypatch.setattr(room, "TZ", UTC)


def _sdir():
    return resolver.session_dir(resolver.state_dir(os.environ), SID)


def _session(posture="signal", discipline=True):
    sdir = _sdir()
    sdir.mkdir(parents=True, exist_ok=True)
    s = {"profile": "frontier", "posture": posture, "checkpoint_at": 0.8, "launch": LAUNCH,
         "charter": {"dir": "history/sittings", "required": True, "discipline": discipline}}
    (sdir / "resolved.json").write_text(json.dumps({"session": s}))
    (sdir / "model.json").write_text(json.dumps({"model": "opus"}))
    (sdir / "meter.json").write_text(json.dumps(
        {"session_id": SID, "pct_context": 51.0, "pct_turns": 4.0, "checkpoint_at": 0.8}))
    return sdir


def _iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds")


def _spawn(t, aid, desc, typ="relay:builder"):
    return {"ts": _iso(t), "session": SID, "kind": "spawn", "subagentType": typ,
            "model": "opus", "parentModel": "claude-opus-5-5", "description": desc,
            "tool_use_id": f"toolu_{aid}", "agentId": aid}


def _done(t, aid, mins):
    return {"ts": _iso(t), "session": SID, "kind": "done", "agentId": aid, "tool_use_id": None,
            "durationMs": int(mins * 60000), "swept": False}


def _resume(t, aid):
    return {"ts": _iso(t), "session": SID, "kind": "resume", "to": aid}


def _ledger(rows):
    d = admission.directory(os.environ)
    d.mkdir(parents=True, exist_ok=True)
    (d / admission.LEDGER).write_text("".join(json.dumps(r) + "\n" for r in rows))


def _park(aid, task="bg-001"):
    store._write_private(_sdir() / "parked" / f"{aid}.json", json.dumps(
        {"at": 1.0, "task": task, "tasks": [task], "command": "make widgets"}))


def _ended(aid, t):
    store._write_private(_sdir() / hooks.ENDED / f"{aid}.json", json.dumps({"at": t.timestamp()}))


def _job(name, t, watcher=False):
    rec = {"at": t.timestamp(), "task": f"task-{name}"}
    if watcher:
        rec["watcher"] = True
    store._write_private(_sdir() / hooks.JOBS / name, json.dumps(rec))


def _prompt(prompt=NOTICE, agent=None, sid=SID):
    sessionconfig.save_overlay({hooks.COUNTER: 0})
    p = {"session_id": sid, "hook_event_name": "UserPromptSubmit", "prompt": prompt}
    if agent:
        p["agent_id"] = agent
    return hooks.user_prompt_submit(p)


def _ctx(out):
    return (out.get("hookSpecificOutput") or {}).get("additionalContext") or ""


def _two_out():
    """Two helpers out, the second parked after its done; a third handed back."""
    _session()
    _ledger([_spawn(NOW - 40 * M, "agent-a", "build 1 of row-a"),
             _spawn(NOW - 30 * M, "agent-b", "review 1 of row-b", "relay:adversary"),
             _done(NOW - 20 * M, "agent-b", 10),
             _spawn(NOW - 25 * M, "agent-c", "build 1 of row-c"), _done(NOW - 5 * M, "agent-c", 20)])
    _park("agent-b")
    _ended("agent-c", NOW - 5 * M)


# ---- L1, L2: who is out, and the line ---------------------------------------------------------

def test_l2_out_names_the_helpers_still_out():
    _two_out()
    ctx = _ctx(_prompt())
    assert ctx.endswith("burst: 2 out (build 1 of row-a, review 1 of row-b); not the last"), ctx
    assert not (_sdir() / BURST).exists()


def test_l2_all_in_at_the_last_hand_back_and_the_stamp():
    _session()
    _ledger([_spawn(NOW - 30 * M, "agent-a", "build 1 of row-a"), _done(NOW - 2 * M, "agent-a", 28)])
    _ended("agent-a", NOW - 2 * M)
    before = time.time()
    ctx = _ctx(_prompt())
    assert ctx.endswith("ALL IN: none out"), ctx
    at = json.loads((_sdir() / BURST).read_text())["at"]
    assert before <= at <= time.time()


def test_l1_ended_counts_in_and_an_older_end_than_the_resume_stays_out():
    _session()
    _ledger([_spawn(NOW - 30 * M, "agent-a", "build 1 of row-a"),          # no done, ended
             _spawn(NOW - 30 * M, "agent-b", "fix of review 1"),
             _done(NOW - 20 * M, "agent-b", 10), _resume(NOW - 10 * M, "agent-b")])
    _ended("agent-a", NOW - 1 * M)
    _ended("agent-b", NOW - 15 * M)                    # older than its resume: still out
    assert room.burst_out(SID, os.environ) == ["fix of review 1"]
    assert _ctx(_prompt()).endswith("burst: 1 out (fix of review 1); not the last")


def test_l1_a_fault_is_no_line(monkeypatch):
    _two_out()
    (_sdir() / "meter.json").write_text("not json")
    assert room.burst_out(SID, os.environ) is None
    assert "burst:" not in _ctx(_prompt()) and "ALL IN" not in _ctx(_prompt())


def test_l2_cap_names_five_then_the_count():
    _session()
    _ledger([_spawn(NOW - (40 - i) * M, f"agent-{i}", f"build 1 of row-{i}") for i in range(6)])
    ctx = _ctx(_prompt())
    names = ", ".join(f"build 1 of row-{i}" for i in range(5))
    assert ctx.endswith(f"burst: 6 out ({names} and 1 more); not the last"), ctx


# ---- L2, L6: where it is silent ---------------------------------------------------------------

def _pin(monkeypatch, **kw):
    """The output with the row's line taken out: the pin's, for the same state."""
    with monkeypatch.context() as mp:
        mp.setattr(hooks, "_burst_line", lambda *a, **k: None, raising=False)
        return _prompt(**kw)


@pytest.mark.parametrize("case", ["no notice", "waiver", "off", "helper"])
def test_l2_quiet_where_the_line_has_no_place(case, monkeypatch):
    _two_out()
    monkeypatch.setattr(hooks, "_meter", lambda *a, **k: None)
    kw = {"no notice": {"prompt": "go on"}, "helper": {"agent": "agent-a"}}.get(case, {})
    if case == "waiver":
        _session(discipline=False)
    if case == "off":
        _session(posture="off")
    pin = _pin(monkeypatch, **kw)
    out = _prompt(**kw)
    assert out == pin
    assert "burst:" not in json.dumps(out) and "ALL IN" not in json.dumps(out)
    assert not (_sdir() / BURST).exists()


# ---- L3: background jobs ----------------------------------------------------------------------

def test_l3_jobs_ride_the_line_and_a_watcher_adds_nothing():
    _session()
    _ledger([])
    _job("toolu_job_1", NOW - 7 * M)
    _job("toolu_job_2", NOW - 3 * M, watcher=True)
    ctx = _ctx(_prompt())
    hm = (NOW - 7 * M).astimezone().strftime("%H:%M")
    assert ctx.endswith(f"ALL IN: none out; 1 background job not known to have ended "
                        f"(started {hm})"), ctx
    _job("toolu_job_3", NOW - 1 * M)
    hm2 = (NOW - 1 * M).astimezone().strftime("%H:%M")
    assert _ctx(_prompt()).endswith(
        f"ALL IN: none out; 2 background jobs not known to have ended (started {hm}, {hm2})")


# ---- L5: Stop holds a turn once a burst -------------------------------------------------------

def _stop_p(active=False, agent=None):
    p = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": active}
    if agent:
        p["agent_id"] = agent
    return p


def _all_in_state():
    _session()
    _ledger([_spawn(NOW - 30 * M, "agent-a", "build 1 of row-a"), _done(NOW - 2 * M, "agent-a", 28)])
    store._write_private(_sdir() / BURST, json.dumps({"at": (NOW - 60 * M).timestamp()}))
    _ended("agent-a", NOW - 2 * M)


def test_l5_stop_says_all_in_once():
    _all_in_state()
    out = hooks.stop(_stop_p(), os.environ)
    assert out == {"decision": "block", "reason": "ALL IN: none out"}
    assert hooks.stop(_stop_p(), os.environ) == {}
    assert (_sdir() / hooks.TURN_ENDED).exists()


def test_l5_stop_with_no_stamp_yet_says_it_and_carries_the_jobs():
    _all_in_state()
    (_sdir() / BURST).unlink()
    _job("toolu_job_1", NOW - 7 * M)
    hm = (NOW - 7 * M).astimezone().strftime("%H:%M")
    assert hooks.stop(_stop_p(), os.environ)["reason"] == (
        f"ALL IN: none out; 1 background job not known to have ended (started {hm})")


@pytest.mark.parametrize("case", ["active", "out", "no ended", "waiver", "off", "helper",
                                  "stamped after"])
def test_l5_stop_holds_nothing_otherwise(case):
    _all_in_state()
    if case == "out":
        _ledger([_spawn(NOW - 30 * M, "agent-a", "build 1 of row-a"),
                 _done(NOW - 2 * M, "agent-a", 28), _spawn(NOW - 1 * M, "agent-z", "build 2")])
    if case == "no ended":
        (_sdir() / hooks.ENDED / "agent-a.json").unlink()
    if case == "waiver":
        _session(discipline=False)
    if case == "off":
        _session(posture="off")
    if case == "stamped after":
        store._write_private(_sdir() / BURST, json.dumps({"at": (NOW - 1 * M).timestamp()}))
    p = _stop_p(active=case == "active", agent="agent-a" if case == "helper" else None)
    assert hooks.stop(p, os.environ) == {}


def test_l5_stop_dispatch_prints_the_block_alone(monkeypatch, capsys):
    _all_in_state()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_stop_p())))
    assert hooks.dispatch("Stop") == 0
    assert json.loads(capsys.readouterr().out) == {"decision": "block",
                                                   "reason": "ALL IN: none out"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_stop_p())))
    assert hooks.dispatch("Stop") == 0
    assert capsys.readouterr().out == ""


# ---- L5, L7: the shim -------------------------------------------------------------------------

BLOCK = '{"decision": "block", "reason": "ALL IN: none out"}'


def _exe(p, body):
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(0o755)


def _shim(tmp_path, event, body):
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    _exe(bin_ / "agentik-session", body)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path / "home"), "CLAUDE_PLUGIN_ROOT": str(tmp_path)}
    return subprocess.run([str(SHIM), event], env=env, text=True, input='{"session_id": "s"}',
                          capture_output=True)


@pytest.mark.parametrize("event", ["Stop"])
def test_l5_shim_passes_stop_s_stdout_and_drops_its_exit_and_stderr(tmp_path, event):
    r = _shim(tmp_path, event, f"cat >/dev/null; echo '{BLOCK}'\n")
    assert (r.returncode, r.stdout) == (0, BLOCK + "\n")
    r = _shim(tmp_path, event, 'cat >/dev/null; echo "invalid choice: $2" >&2; exit 2\n')
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    r = _shim(tmp_path, event, f"cat >/dev/null; echo '{BLOCK}'; echo \"invalid choice: $2\" >&2; exit 2\n")
    assert (r.returncode, r.stdout, r.stderr) == (0, BLOCK + "\n", "")


def test_l7_shim_passes_subagent_stop_s_stdout_and_drops_its_exit_and_stderr(tmp_path):
    test_l5_shim_passes_stop_s_stdout_and_drops_its_exit_and_stderr(tmp_path, "SubagentStop")


# ---- L6: the launch and status lines, unchanged -----------------------------------------------

def test_l6_room_lines_are_the_pin_s():
    _two_out()
    launch = hooks.pre_tool_use({"session_id": SID, "tool_name": "Agent", "tool_use_id": "tu-new",
                                 "tool_input": {"prompt": "the brief", "description": "review 1",
                                                "subagent_type": "relay:adversary"}}, os.environ)
    assert launch["hookSpecificOutput"]["additionalContext"] == LAUNCH_PIN
    end = room._hm(room.ends(NOW - 40 * M, NOW, 29.1, 55.4), UTC)    # the builder's end, by NOW
    assert room.status_for(SID, os.environ) == STATUS_PIN.format(end)
    assert room.waits_line(["build 1 of row-a", "review 1 of row-b"]) == WAITS_PIN


# Measured at the pin, `8185c3d3`, for `_two_out`'s ledger.
LAUNCH_PIN = ("launch: room 24.0 to the line, 2 out; this review (about 10 min, 2.5) fits, wide; "
              "parked on shell bg-001")
STATUS_PIN = "launch: room 24.0 to the line, 2 out: a builder about {}, a review parked on shell bg-001"
WAITS_PIN = ('respawn marked; the restart waits on 2 helpers out: "build 1 of row-a", '
             '"review 1 of row-b"; the launcher restarts this sitting once they are quiet and '
             'this turn has ended')


# ---- fix of review 1: one burst, one hold, whatever the session's folder holds ----------------

HOUR = 3600.0


def _raw(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _holds(n=3, between=None):
    """n main-thread Stops in a row, no helper's end between them: the answers."""
    got = []
    for i in range(n):
        got.append(hooks.stop(_stop_p(), os.environ))
        if between:
            between(i)
    return got


def _later_ended(text):
    _all_in_state()
    _raw(_sdir() / hooks.ENDED / "agent-a.json", '{"at": %s}' % text)


def _later_burst(text):
    _all_in_state()
    _raw(_sdir() / BURST, text)


def _install(turn_mins, ended_mins):
    _session()
    _ledger([_spawn(NOW - (ended_mins + 30) * M, "agent-a", "build 1 of row-a"),
             _done(NOW - ended_mins * M, "agent-a", 30)])
    _ended("agent-a", NOW - ended_mins * M)
    store._write_private(_sdir() / hooks.TURN_ENDED,
                         json.dumps({"at": (NOW - turn_mins * M).timestamp()}))


BOUND = {   # case: (the folder's state, the holds three Stops in a row owe)
    "F1 an engine's agent alone, no spawn": (
        lambda: (_session(), _ledger([]), _ended("agent-engine9", NOW - 1 * M)), 0),
    "F1 an engine's agent beside the helper": (
        lambda: (_all_in_state(), _ended("agent-engine9", NOW - 1 * M)), 1),
    "F2 ended Infinity": (lambda: _later_ended("Infinity"), 0),
    "F2 ended -Infinity": (lambda: _later_ended("-Infinity"), 0),
    "F2 ended NaN": (lambda: _later_ended("NaN"), 0),
    "F2 ended negative": (lambda: _later_ended("-5"), 0),
    "F2 ended a string": (lambda: _later_ended('"x"'), 0),
    "F2 ended a bool": (lambda: _later_ended("true"), 0),
    "F2 ended past a float": (lambda: _later_ended("1" + "0" * 400), 0),
    "F2 ended an hour ahead": (lambda: _later_ended(repr(time.time() + HOUR)), 1),
    "F2 burst Infinity": (lambda: _later_burst('{"at": Infinity}'), 1),
    "F2 burst NaN": (lambda: _later_burst('{"at": NaN}'), 1),
    "F2 burst a string": (lambda: _later_burst('{"at": "x"}'), 1),
    "F2 burst a bool": (lambda: _later_burst('{"at": true}'), 1),
    "F2 burst a list": (lambda: _later_burst("[1]"), 1),
    "F2 burst not JSON": (lambda: _later_burst("nope"), 1),
    "F2 burst empty": (lambda: _later_burst(""), 1),
    "F2 burst an hour ahead": (lambda: _later_burst('{"at": %r}' % (time.time() + HOUR)), 0),
    "F2 burst unreadable": (lambda: (_all_in_state(), os.chmod(_sdir() / BURST, 0)), 1),
    "F2 burst a folder": (lambda: (_all_in_state(), (_sdir() / BURST).unlink(),
                                   (_sdir() / BURST).mkdir()), 0),
    "F5 installed, the end before the turn": (lambda: _install(1, 20 * 60), 0),
    "F5 installed, the end inside the turn": (lambda: _install(10, 2), 1),
}


@pytest.mark.parametrize("case", sorted(BOUND))
def test_fix1_no_folder_holds_two_stops_in_a_row(case):
    BOUND[case][0]()
    got = _holds()
    assert sum(1 for g in got if g) == BOUND[case][1], got
    assert all(g in ({}, {"decision": "block", "reason": "ALL IN: none out"}) for g in got)
    assert got[1:] == [{}, {}]


def test_fix1_f2_the_stamp_is_the_newest_end_s_at():
    ahead = float(int(time.time() + HOUR))
    _later_ended(repr(ahead))
    assert _holds() == [{"decision": "block", "reason": "ALL IN: none out"}, {}, {}]
    assert json.loads((_sdir() / BURST).read_text()) == {"at": ahead}


def test_fix1_f2_an_unwritable_folder_holds_nothing():
    _all_in_state()
    os.chmod(_sdir(), 0o500)
    try:
        assert _holds() == [{}, {}, {}]
    finally:
        os.chmod(_sdir(), 0o700)


def test_fix1_f3_a_frozen_clock_at_the_end_s_at_holds_once(monkeypatch):
    _all_in_state()
    (_sdir() / BURST).unlink()
    _ended("agent-engine9", NOW - 2 * M)                # two records of one `at` (probe P07)
    monkeypatch.setattr(time, "time", lambda: (NOW - 2 * M).timestamp())
    assert _holds() == [{"decision": "block", "reason": "ALL IN: none out"}, {}, {}]


def test_fix1_f2_a_clock_stepping_back_after_the_hold_holds_nothing(monkeypatch):
    _all_in_state()
    real = time.time
    back = lambda i: monkeypatch.setattr(time, "time", lambda: real() - HOUR * (i + 1))
    assert _holds(between=back) == [{"decision": "block", "reason": "ALL IN: none out"}, {}, {}]


def test_fix1_f1_an_engine_s_agent_ending_after_the_hold_holds_nothing():
    _all_in_state()
    assert hooks.stop(_stop_p(), os.environ)["decision"] == "block"
    assert hooks.subagent_stop({"session_id": SID, "agent_id": "agent-engine9",
                                "hook_event_name": "SubagentStop"}, os.environ) == {}
    assert (_sdir() / hooks.ENDED / "agent-engine9.json").exists()
    assert _holds() == [{}, {}, {}]


def test_fix1_f2_the_prompt_s_all_in_stamps_past_a_future_end():
    _later_ended(repr(time.time() + HOUR))
    assert "ALL IN: none out" in _ctx(_prompt())
    assert _holds() == [{}, {}, {}]


def test_fix1_f1_an_engine_s_end_moves_no_prompt_line():
    _two_out()
    line = lambda: [ln for ln in _ctx(_prompt()).splitlines() if ln.startswith("burst:")]
    before = line()
    _ended("agent-engine9", NOW - 1 * M)
    assert line() == before == [
        "burst: 2 out (build 1 of row-a, review 1 of row-b); not the last"]


def test_fix1_f4_an_end_at_its_run_s_start_counts_in():
    _session()
    _ledger([_spawn(NOW - 30 * M, "agent-a", "build 1 of row-a")])
    _ended("agent-a", NOW - 30 * M)
    assert room.burst_out(SID, os.environ) == []
    _ended("agent-a", NOW - 30 * M - timedelta(seconds=1))
    assert room.burst_out(SID, os.environ) == ["build 1 of row-a"]


def test_fix1_f6_a_stop_with_no_new_end_reads_no_ledger(monkeypatch):
    _all_in_state()
    calls = []
    real = room.burst_out
    monkeypatch.setattr(room, "burst_out", lambda *a: calls.append(a) or real(*a))
    assert _holds() == [{"decision": "block", "reason": "ALL IN: none out"}, {}, {}]
    assert len(calls) == 1
