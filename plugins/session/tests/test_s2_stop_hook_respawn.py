"""Row s2-stop-hook-names-respawn: past the checkpoint line the Stop hook names the respawn
line, with a guard against an owner-question deadlock (rulings R1 to R5, R7, R8; review 1's
fix round R9 to R11).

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


def _stop(cwd):
    return hooks.stop({"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": False,
                       "cwd": str(cwd)}, os.environ)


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
def test_r1_no_chain_between_passes(home, mark):
    cwd, _ = home
    _at(BETWEEN)
    if mark:
        assert _checkpoint("--waiting-owner")[0] == 0
    assert _stop(cwd) == {}


@pytest.mark.parametrize("mark", [False, True])
def test_r1_no_chain_at_or_above_handover_blocks(home, mark):
    cwd, charter = home
    _at(ABOVE)
    if mark:
        assert _checkpoint("--waiting-owner")[0] == 0
    assert _blocks(_stop(cwd), charter)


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


# ---- R2: at most two blocks in a row ---------------------------------------------------------

def test_r2_three_stops_the_third_passes_with_the_warning(home, chained):
    cwd, charter = home
    _at(ABOVE)
    assert _blocks(_stop(cwd), charter)
    assert _blocks(_stop(cwd), charter)
    third = _stop(cwd)
    assert third.get("decision") is None, third
    warn = third.get("systemMessage") or ""
    assert "2" in warn and _line(charter) in warn, third
    assert _blocks(_stop(cwd), charter)                 # the pass reset the count


def test_r2_the_warning_is_printed_by_dispatch(home, chained, monkeypatch, capsys):
    cwd, charter = home
    _at(ABOVE)
    _stop(cwd), _stop(cwd)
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


# ---- R9 (review 1 F1): only a Stop that passes resets the count ------------------------------

@pytest.mark.parametrize("flags", [(), ("--waiting-owner",)])
def test_r9_checkpoints_between_stops_never_give_three_blocks_in_a_row(home, chained, flags):
    """F1's reproduction: at or above the handover line, six Stops each answered by a plain
    checkpoint or a `--waiting-owner` one (ignored there); the third of each run passes."""
    cwd, _ = home
    _at(ABOVE)
    got = []
    for _ in range(6):
        got.append(_stop(cwd).get("decision"))
        assert _checkpoint(*flags)[0] == 0
    assert got == ["block", "block", None] * 2, got


def test_r9_between_the_lines_the_marked_pass_resets_the_count(home, chained):
    cwd, charter = home
    _at(BETWEEN)
    assert _blocks(_stop(cwd), charter)
    assert _checkpoint("--waiting-owner")[0] == 0
    assert sessionconfig.load_overlay(SID).get(hooks.STOP_BLOCKS) == 1   # the mark keeps it
    assert _stop(cwd) == {}                                              # the mark's pass ...
    assert _blocks(_stop(cwd), charter)                                  # ... reset it
    assert _blocks(_stop(cwd), charter)


def test_r9_the_respawn_mark_resets_the_count(home, chained):
    cwd, charter = home
    _at(ABOVE)
    assert _blocks(_stop(cwd), charter)
    assert _blocks(_stop(cwd), charter)
    (_sdir() / hooks.MARKER).write_text("{}")
    assert _stop(cwd) == {}
    (_sdir() / hooks.MARKER).unlink()
    assert _blocks(_stop(cwd), charter)
    assert _blocks(_stop(cwd), charter)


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


@pytest.mark.parametrize("how", ["false", "raises"])
def test_r10_an_unsaveable_count_passes_with_the_warning(home, chained, monkeypatch, how):
    """Note 8: `save_overlay` returning False or raising: each Stop passes with the warning."""
    cwd, charter = home
    _at(ABOVE)

    def save(patch, sid=None):
        if how == "raises":
            raise OSError("no room")
        return False
    monkeypatch.setattr(sessionconfig, "save_overlay", save)
    for _ in range(3):
        out = _stop(cwd)
        assert out.get("decision") is None, out
        assert _line(charter) in (out.get("systemMessage") or ""), out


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
    assert not keys & {hooks.STOP_BLOCKS, hooks.WAITING_OWNER}, keys
    assert _checkpoint("--waiting-owner")[0] == 0
    before = sessionconfig.load_overlay(SID)
    writes = []
    real = sessionconfig.save_overlay
    monkeypatch.setattr(sessionconfig, "save_overlay",
                        lambda patch, sid=None: writes.append(patch) or real(patch, sid))
    assert _stop(cwd) == {}
    assert writes == [] and sessionconfig.load_overlay(SID) == before, writes
