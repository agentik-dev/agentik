"""Row s2-stop-hook-names-respawn: past the checkpoint line the Stop hook names the respawn
line, with a guard against an owner-question deadlock (rulings R1, R3 to R5, R7, R8; review
1's fix round R10, R11; R13's single-shot handover latch, which replaces R2's count and R9;
R14's supervisor test).

R7: the row's `checkpoint_at` is the profile's `burst.line` (0.5 here); its `handover_at` is the
profile's `checkpoint_at` (0.8 here). The state is a session folder in the test's own temp
state root (conftest), with made-up values; the chain variable is set in the test's own
environment. No test starts a `claude`, a `make` or a launcher."""
import io
import json
import os
import time
from contextlib import redirect_stderr, redirect_stdout

import pytest

from claude_session import admission, cli, config, hooks, resolver, room, sessionconfig
from test_bs4a_burst_line import LAUNCH, NOW, M, _iso, fixed_now  # noqa: F401

SID = "s2srh-session-0001"
CHAIN = "s2srh-chain"
BELOW_LINE, BETWEEN, ABOVE = 40.0, 60.0, 85.0       # under 0.5; 0.5 to 0.8; at or past 0.8


def _sdir():
    return resolver.session_dir(resolver.state_dir(os.environ), SID)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A sitting's cwd with a recorded charter; the session id in the environment."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.delenv("CLAUDE_SESSION_CONFIG", raising=False)
    monkeypatch.delenv(hooks.CHAIN_VAR, raising=False)
    config.ensure_dirs()
    cwd = tmp_path / "repo"
    (cwd / "history" / "sittings").mkdir(parents=True)
    charter = cwd / "history" / "sittings" / "2026-12-18-1.md"
    charter.write_text("# Sitting\n")
    sdir = _sdir()
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / hooks.CHARTER_REC).write_text(json.dumps({"path": str(charter)}))
    monkeypatch.chdir(cwd)
    return cwd, charter


@pytest.fixture
def chained(monkeypatch):
    monkeypatch.setenv(hooks.CHAIN_VAR, CHAIN)


def _at(pct, cadence=None):
    s = {"profile": "frontier", "posture": "signal", "checkpoint_at": 0.8, "launch": LAUNCH,
         "burst": {"line": 0.5}, "charter": {"dir": "history/sittings", "required": True}}
    if cadence:
        s["checkpoint"] = {"clear": cadence, "notice": cadence}
    (_sdir() / "resolved.json").write_text(json.dumps({"session": s}))
    (_sdir() / "meter.json").write_text(json.dumps(
        {"session_id": SID, "pct_context": pct, "pct_turns": 4.0, "checkpoint_at": 0.8,
         "turns": 16}))


def _stop(cwd, active=False):
    return hooks.stop({"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": active,
                       "cwd": str(cwd)}, os.environ)


def _warns(out, charter):
    """R13: the Stop passes (no decision) with a warning naming the respawn line."""
    assert out.get("decision") is None, out
    assert _line(charter) in (out.get("systemMessage") or ""), out
    return True


def _latch():
    return _sdir() / hooks.HANDOVER


def _checkpoint(*flags):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main(["checkpoint", *flags])
    return rc, out.getvalue()


def _line(charter):
    return f"agentik session checkpoint --respawn --charter {charter}"


def _blocks(out, charter):
    assert out.get("decision") == "block", out
    assert _line(charter) in out["reason"], out
    return True


# ---- R1, R8: the four cells, with and without the --waiting-owner mark ------------------------

@pytest.mark.parametrize("mark", [False, True])
def test_r1_chain_between_blocks_unless_marked(home, chained, mark):
    cwd, charter = home
    _at(BETWEEN)
    if mark:
        assert _checkpoint("--waiting-owner")[0] == 0
        assert _stop(cwd) == {}
    else:
        assert _blocks(_stop(cwd), charter)


@pytest.mark.parametrize("mark", [False, True])
def test_r1_chain_at_or_above_handover_blocks_and_ignores_the_mark(home, chained, mark):
    cwd, charter = home
    _at(ABOVE)
    if mark:
        assert _checkpoint("--waiting-owner")[0] == 0
    assert _blocks(_stop(cwd), charter)


@pytest.mark.parametrize("mark", [False, True])
def test_r13_no_supervisor_between_warns_and_the_mark_passes_quietly(home, mark):
    cwd, charter = home
    _at(BETWEEN)
    if mark:
        assert _checkpoint("--waiting-owner")[0] == 0
        assert _stop(cwd) == {}
    else:
        assert _warns(_stop(cwd), charter)
    assert not _latch().exists()


@pytest.mark.parametrize("mark", [False, True])
def test_r13_no_supervisor_at_90_never_blocks(home, mark):
    cwd, charter = home
    _at(90.0)
    if mark:
        assert _checkpoint("--waiting-owner")[0] == 0
    for _ in range(3):
        assert _warns(_stop(cwd), charter)
    assert not _latch().exists()


def test_r1_a_respawn_mark_passes(home, chained):
    cwd, _ = home
    _at(ABOVE)
    (_sdir() / hooks.MARKER).write_text("{}")
    assert _stop(cwd) == {}


def test_r1_a_job_out_passes(home, chained):
    cwd, _ = home
    _at(ABOVE)
    (_sdir() / hooks.JOBS).mkdir()
    (_sdir() / hooks.JOBS / "toolu_1.json").write_text(json.dumps({"at": 1.0}))
    assert _stop(cwd) == {}


# ---- R13: the single-shot handover latch (replaces R2's count and R9's reset) ----------------

def test_r13_the_latch_blocks_once_then_every_stop_passes_with_the_warning(home, chained):
    cwd, charter = home
    _at(ABOVE)
    assert _blocks(_stop(cwd), charter)
    assert json.loads(_latch().read_text()).get("handover_requested") == 1
    for _ in range(4):
        assert _warns(_stop(cwd), charter)


@pytest.mark.parametrize("flags", [(), ("--waiting-owner",)])
def test_r13_checkpoints_between_stops_give_one_block_only(home, chained, flags):
    """F1's reproduction: at or above the handover line, six Stops each answered by a plain
    checkpoint or a `--waiting-owner` one (ignored there): one block, then passes."""
    cwd, _ = home
    _at(ABOVE)
    got = []
    for _ in range(6):
        got.append(_stop(cwd).get("decision"))
        assert _checkpoint(*flags)[0] == 0
    assert got == ["block"] + [None] * 5, got


def test_r13_the_marked_pass_between_the_lines_sets_no_latch(home, chained):
    cwd, charter = home
    _at(BETWEEN)
    assert _checkpoint("--waiting-owner")[0] == 0
    assert _stop(cwd) == {}
    assert not _latch().exists()
    assert _blocks(_stop(cwd), charter)


def test_r13_the_respawn_mark_clears_the_latch(home, chained):
    cwd, charter = home
    _at(ABOVE)
    assert _blocks(_stop(cwd), charter)
    (_sdir() / hooks.MARKER).write_text("{}")
    assert _stop(cwd) == {}
    assert not _latch().exists()
    (_sdir() / hooks.MARKER).unlink()
    assert _blocks(_stop(cwd), charter)


def test_r13_the_latch_is_read_from_state_alone(home, chained):
    """The session's own state sets the latch; the host's `stop_hook_active` plays no part."""
    cwd, charter = home
    _at(ABOVE)
    assert _blocks(_stop(cwd, active=True), charter)    # no latch: a host's flag never passes
    _latch().unlink()
    _latch().write_text(json.dumps({"handover_requested": 1}))
    assert _warns(_stop(cwd, active=False), charter)


# ---- R14: the supervisor test reads unattended mode, not the chain variable alone ------------

def test_r14_an_unattended_sitting_with_no_chain_blocks_once(home, monkeypatch):
    """A supervisor holds the sitting (`CLAUDE_SESSION_SERVICE` names its own id, rs1 R1) and
    no chain variable is set: the latch's one block, then the warning."""
    from claude_session import lines
    cwd, charter = home
    monkeypatch.setenv(lines.SERVICE_VAR, SID)
    _at(ABOVE)
    assert _blocks(_stop(cwd), charter)
    assert _warns(_stop(cwd), charter)


def test_r14_a_service_mark_naming_another_session_is_no_supervisor(home, monkeypatch):
    from claude_session import lines
    cwd, charter = home
    monkeypatch.setenv(lines.SERVICE_VAR, "another-session-0002")
    _at(ABOVE)
    assert _warns(_stop(cwd), charter)
    assert not _latch().exists()


def test_r13_the_warning_is_printed_by_dispatch(home, chained, monkeypatch, capsys):
    cwd, charter = home
    _at(ABOVE)
    _stop(cwd)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(
        {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": True,
         "cwd": str(cwd)})))
    assert hooks.dispatch("Stop") == 0
    printed = json.loads(capsys.readouterr().out)
    assert "decision" not in printed and _line(charter) in printed["systemMessage"]

# ---- R3: a plain checkpoint past the line prints the respawn line ---------------------------

def test_r3_plain_checkpoint_past_the_line_prints_the_respawn_line(home):
    _, charter = home
    _at(BETWEEN)
    rc, out = _checkpoint()
    assert rc == 0 and _line(charter) in out, out


# ---- R4: the cadence reminder names the respawn form past the line --------------------------

def test_r4_cadence_reminder_names_the_respawn_form(home):
    cwd, charter = home
    _at(BETWEEN, cadence=1)
    out = hooks.user_prompt_submit({"session_id": SID, "prompt": "go on", "cwd": str(cwd)})
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "prompts since the last checkpoint" in ctx and _line(charter) in ctx, ctx


# ---- R5: below the line nothing moves --------------------------------------------------------

@pytest.mark.parametrize("chain", [False, True])
def test_r5_below_the_line_stop_passes_and_writes_nothing(home, monkeypatch, chain):
    cwd, _ = home
    if chain:
        monkeypatch.setenv(hooks.CHAIN_VAR, CHAIN)
    _at(BELOW_LINE)
    before = sessionconfig.load_overlay(SID)
    assert _stop(cwd) == {}
    assert sessionconfig.load_overlay(SID) == before


def test_r5_below_the_line_checkpoint_and_cadence_unchanged(home):
    cwd, _ = home
    _at(BELOW_LINE, cadence=1)
    rc, out = _checkpoint()
    assert rc == 0 and "--respawn" not in out, out
    ctx = hooks.user_prompt_submit({"session_id": SID, "prompt": "go on", "cwd": str(cwd)})[
        "hookSpecificOutput"]["additionalContext"]
    assert "then run `agentik-session checkpoint`, so this session can be handed off" in ctx
    assert "--respawn" not in ctx, ctx


# ---- R10 (review 1 notes 1, 4, 8) ------------------------------------------------------------

def test_r10_a_helper_out_passes(home, chained):
    """Note 1: kills mutant m1 (`room.burst_out(...) != []` dropped from the Stop's guard)."""
    cwd, _ = home
    _at(ABOVE)
    d = admission.directory(os.environ)
    d.mkdir(parents=True, exist_ok=True)
    (d / admission.LEDGER).write_text(json.dumps(
        {"ts": _iso(NOW - 5 * M), "session": SID, "kind": "spawn",
         "subagentType": "relay:builder", "model": "opus", "parentModel": "claude-opus-5-5",
         "description": "build 1 of row-a", "tool_use_id": "toolu_agent-a",
         "agentId": "agent-a"}) + "\n")
    assert room.burst_out(SID, os.environ) == ["build 1 of row-a"]
    assert _stop(cwd) == {}


def _wake(cwd, delay):
    hooks.post_tool_use({"session_id": SID, "hook_event_name": "PostToolUse",
                         "tool_name": "ScheduleWakeup", "tool_use_id": "toolu_wake1",
                         "tool_input": {"delaySeconds": delay, "prompt": "go on",
                                        "reason": "a job runs"},
                         "tool_response": {}, "cwd": str(cwd)})


def test_r10_a_scheduled_wake_pending_passes_until_its_time(home, chained):
    """Note 4: a ScheduleWakeup seen by post_tool_use is a wait until its time."""
    cwd, charter = home
    _at(ABOVE)
    _wake(cwd, 600)
    assert _stop(cwd) == {}
    assert _stop(cwd) == {}
    rec = _sdir() / hooks.WAKE
    rec.write_text(json.dumps({"until": time.time() - 1}))
    assert _blocks(_stop(cwd), charter)


@pytest.mark.parametrize("how", ["unread", "raises"])
def test_r10_an_unsaveable_latch_passes_with_the_warning(home, chained, monkeypatch, how):
    """Note 8, under R13: a latch that cannot be written (the write raises) or does not read
    back (the write did nothing): each Stop passes with the warning, never a block."""
    cwd, charter = home
    _at(ABOVE)
    if how == "raises":
        _latch().mkdir()
    else:
        from claude_session import store
        monkeypatch.setattr(store, "_write_private", lambda path, text: None)
    for _ in range(3):
        assert _warns(_stop(cwd), charter)

# ---- R11 (review 1 notes 6, 7): below the line nothing moves ---------------------------------

def test_r11_an_infinite_pct_context_reads_past_the_line_as_at_main():
    m = {"pct_context": float("inf"), "pct_turns": 4.0, "checkpoint_at": 0.8}
    assert hooks._past_checkpoint(m) is True
    assert hooks._past_checkpoint({**m, "pct_context": float("nan")}) is False


def test_r11_below_the_line_no_overlay_write_and_no_new_keys(home, chained, monkeypatch):
    cwd, _ = home
    _at(BELOW_LINE)
    assert _checkpoint()[0] == 0
    keys = set(sessionconfig.load_overlay(SID))
    assert hooks.WAITING_OWNER not in keys and not _latch().exists(), keys
    assert _checkpoint("--waiting-owner")[0] == 0
    before = sessionconfig.load_overlay(SID)
    writes = []
    real = sessionconfig.save_overlay
    monkeypatch.setattr(sessionconfig, "save_overlay",
                        lambda patch, sid=None: writes.append(patch) or real(patch, sid))
    assert _stop(cwd) == {}
    assert writes == [] and sessionconfig.load_overlay(SID) == before, writes
    assert not _latch().exists()


# ---- R16 (review 2 F1): a Monitor out is a wait, until it ends --------------------------------

MON, MON_TASK = "toolu_mon1", "bmon1"
STARTED = {"taskId": MON_TASK, "timeoutMs": 1800000, "persistent": False}  # the host's own shape


def _monitor(cwd, resp, **ti):
    hooks.post_tool_use({"session_id": SID, "hook_event_name": "PostToolUse",
                         "tool_name": "Monitor", "tool_use_id": MON,
                         "tool_input": {"command": "until test -e done; do sleep 5; done",
                                        "description": "the build", **ti},
                         "tool_response": resp, "cwd": str(cwd)})


def _notice(event, status=None):
    """A Monitor's notice as the host writes it: an event's names the task alone; the last one
    carries the call's id and a status."""
    end = (f"<tool-use-id>{MON}</tool-use-id>\n<status>{status}</status>\n" if status else "")
    return (f"<task-notification>\n<task-id>{MON_TASK}</task-id>\n{end}"
            f"<summary>Monitor \"the build\"</summary>\n<event>{event}</event>\n"
            "</task-notification>")


def _prompt(cwd, text):
    hooks.user_prompt_submit({"session_id": SID, "prompt": text, "cwd": str(cwd)})


@pytest.mark.parametrize("resp", [STARTED, {"taskId": MON_TASK, "backgroundTaskId": MON_TASK},
                                  {}, "Monitor started"])
def test_r16_a_monitor_out_passes_and_sets_no_latch(home, chained, resp):
    """Review 2's P10, with and without a task id in the response."""
    cwd, _ = home
    _at(ABOVE)
    _monitor(cwd, resp)
    for _ in range(2):
        assert _stop(cwd) == {}
    assert not _latch().exists()


@pytest.mark.parametrize("how", ["prompt", "in-turn", "TaskStop"])
def test_r16_a_monitor_that_ended_holds_no_stop(home, chained, tmp_path, how):
    """Its end seen by the plugin: the last notice at a prompt, the same inside a turn (the
    transcript alone holds it), or the main thread's TaskStop, which brings no notice."""
    cwd, charter = home
    _at(ABOVE)
    _monitor(cwd, STARTED)
    assert _stop(cwd) == {}
    payload = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": False,
               "cwd": str(cwd)}
    if how == "prompt":
        _prompt(cwd, _notice("done", "completed"))
    elif how == "in-turn":
        log = tmp_path / "transcript.jsonl"
        log.write_text(json.dumps({"type": "queue-operation", "operation": "enqueue",
                                   "content": _notice("done", "completed")}) + "\n")
        payload["transcript_path"] = str(log)
    else:
        hooks.post_tool_use({"session_id": SID, "hook_event_name": "PostToolUse",
                             "tool_name": "TaskStop", "tool_use_id": "toolu_stop1",
                             "tool_input": {"task_id": MON_TASK}, "tool_response": {},
                             "cwd": str(cwd)})
    assert _blocks(hooks.stop(payload, os.environ), charter)
    assert _warns(_stop(cwd), charter)


def test_r16_a_monitors_event_does_not_end_it(home, chained):
    """An event's notice has no status, whatever words the event itself holds."""
    cwd, _ = home
    _at(ABOVE)
    _monitor(cwd, STARTED)
    for event in ("step 1 of 3", "<status>completed</status>"):
        _prompt(cwd, _notice(event))
        assert _stop(cwd) == {}
    assert not _latch().exists()


@pytest.mark.parametrize("resp, ti, secs", [
    (STARTED, {}, 1800), ({}, {"timeout_ms": 420000}, 420), ({}, {}, 300),
    ({"taskId": MON_TASK, "timeoutMs": 0, "persistent": True}, {}, 3600),
    ({"taskId": MON_TASK, "timeoutMs": float("inf")}, {}, 3600)])
def test_r16_a_monitor_with_no_end_seen_holds_until_its_timeout(home, chained, monkeypatch,
                                                                resp, ti, secs):
    """No record holds the guard off for the sitting: the declared timeout ends it, the host's
    default where none is declared, an hour at the most (a persistent one too)."""
    cwd, charter = home
    _at(ABOVE)
    t0 = time.time()
    _monitor(cwd, resp, **ti)
    monkeypatch.setattr(hooks.time, "time", lambda: t0 + secs - 5)
    assert _stop(cwd) == {}
    monkeypatch.setattr(hooks.time, "time", lambda: t0 + secs + 5)
    assert _blocks(_stop(cwd), charter)
    assert _warns(_stop(cwd), charter)


def test_r16_the_other_readers_of_jobs_leave_a_monitor_aside(home, chained):
    """It holds the Stop past the line and nothing else: the close's refusal and ALL IN's
    clause name no job for it, as before."""
    cwd, charter = home
    _at(ABOVE)
    _monitor(cwd, STARTED)
    assert _stop(cwd) == {}
    close = {"session_id": SID, "tool_name": "Bash", "tool_input": {"command": _line(charter)}}
    assert hooks._jobs_out_line(close, os.environ) is None
    assert hooks._jobs_clause(_sdir()) == ""


# ---- R17 (review 2 F2): a mark set below the line says nothing past it ------------------------

def test_r17_a_mark_set_below_the_line_never_passes_a_stop_past_it(home, chained):
    """Review 2's P1: set at 40%, turns end, then the first Stop at 60% with nothing out
    blocks; a mark set past the line still passes the next Stop."""
    cwd, charter = home
    _at(BELOW_LINE)
    rc, out = _checkpoint("--waiting-owner")
    assert rc == 0
    for _ in range(3):
        assert _stop(cwd) == {}
    _at(BETWEEN)
    assert _blocks(_stop(cwd), charter)
    assert "the next Stop below" not in out, out
    assert _checkpoint("--waiting-owner")[0] == 0
    assert _stop(cwd) == {}


def test_respawn_advice_includes_checked_optional_state(home, chained):
    from claude_session import state
    cwd, charter = home
    _at(BETWEEN, cadence=1)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        assert cli.main(["checkpoint"]) == 0
    assert _line(charter) in out.getvalue() and "# State for" not in out.getvalue()
    prompt = hooks.user_prompt_submit({"session_id": SID, "prompt": "go on", "cwd": str(cwd)})
    for text in (err.getvalue(), prompt["hookSpecificOutput"]["additionalContext"],
                 _stop(cwd)["reason"], _stop(cwd)["systemMessage"]):
        assert "--state" in text and "optional" in text
        assert state.check(text[text.index("# State for the successor of "):]) == []
