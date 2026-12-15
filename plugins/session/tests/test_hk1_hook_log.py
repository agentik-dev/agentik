"""Row hk1-hook-log: each `hooks.jsonl` row names its session (`sid`, null where the payload has
none) and a helper's its `agent`; a PreCompact row its `trigger` and whether it `blocked`. The
file's place, its rotation and the hook's reply do not move, and the readers take old and new
rows alike."""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from claude_session import config, doctor, harness, resolver

ROOT = Path(__file__).resolve().parents[1]
SHIM = ROOT / "plugin" / "hooks" / "run"
SID = "hk1-log-sess"


def _exe(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return path


@pytest.fixture
def real(tmp_path):
    """A state root that exists and the real CLI on PATH behind the real shim."""
    (tmp_path / "xdg" / config.APP).mkdir(parents=True)
    (tmp_path / "home").mkdir()
    _exe(tmp_path / "bin" / "agentik-session",
         f'PYTHONPATH="{ROOT}/plugin/lib:{ROOT}/plugin/lib/_vendor" exec "{sys.executable}" -B -m claude_session.cli "$@"\n')
    return tmp_path


def _env(box):
    return {"PATH": f"{box / 'bin'}:/usr/bin:/bin", "HOME": str(box / "home"),
            "XDG_STATE_HOME": str(box / "xdg"), "CLAUDE_PLUGIN_ROOT": str(box)}


def _shim(box, event, payload):
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([str(SHIM), event], env=_env(box), text=True, input=stdin,
                          capture_output=True, timeout=30)


def _rows(box):
    p = box / "xdg" / config.APP / harness.HOOKS
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


# ---- 1: a PreToolUse row names its session, a helper's its agent too

def test_hk1log_1_a_main_threads_pretooluse_logs_its_sid(real):
    r = _shim(real, "PreToolUse", {"session_id": SID, "tool_name": "Read",
                                   "tool_input": {"file_path": "/nowhere"}})
    assert r.returncode == 0
    [row] = _rows(real)
    assert list(row) == ["event", "ms", "exit", "sid"]
    assert (row["event"], row["exit"], row["sid"]) == ("PreToolUse", 0, SID)


def test_hk1log_1_a_helpers_pretooluse_logs_its_agent_too(real):
    _shim(real, "PreToolUse", {"session_id": SID, "agent_id": "a1b2c3", "tool_name": "Read",
                               "tool_input": {"file_path": "/nowhere"}})
    [row] = _rows(real)
    assert list(row) == ["event", "ms", "exit", "sid", "agent"]
    assert (row["sid"], row["agent"]) == (SID, "a1b2c3")


# ---- 2: PreCompact's trigger and decision

def test_hk1log_2_an_auto_compaction_under_the_discipline_logs_blocked(real):
    r = _shim(real, "PreCompact", {"session_id": SID, "trigger": "auto"})
    assert json.loads(r.stdout)["decision"] == "block"         # the reply as before
    [row] = _rows(real)
    assert list(row) == ["event", "ms", "exit", "sid", "trigger", "blocked"]
    assert (row["sid"], row["trigger"], row["blocked"]) == (SID, "auto", True)


def test_hk1log_2_a_manual_compaction_logs_not_blocked(real):
    r = _shim(real, "PreCompact", {"session_id": SID, "trigger": "manual"})
    assert (r.returncode, r.stdout) == (0, "")                  # QUIET_PASS: nothing printed
    [row] = _rows(real)
    assert (row["trigger"], row["blocked"]) == ("manual", False)


def test_hk1log_2_a_waived_auto_compaction_logs_not_blocked(real):
    """`charter.discipline` false (the starter's) waives the block: the row says so."""
    sdir = resolver.session_dir(resolver.state_dir(_env(real)), SID)
    sdir.mkdir(parents=True)
    (sdir / "resolved.json").write_text(json.dumps(
        {"session": {"charter": {"discipline": False}}}))
    r = _shim(real, "PreCompact", {"session_id": SID, "trigger": "auto"})
    assert r.stdout == ""
    [row] = _rows(real)
    assert (row["trigger"], row["blocked"]) == ("auto", False)


def test_hk1log_2_a_trigger_not_id_shaped_logs_null(real):
    _shim(real, "PreCompact", {"session_id": SID, "trigger": "auto\nx"})
    [row] = _rows(real)
    assert (row["trigger"], row["blocked"]) == (None, False)


# ---- 3: no session_id, or one no folder is named by

@pytest.mark.parametrize("payload", ["{}", "not json", "[]",
                                     {"session_id": None}, {"session_id": 7},
                                     {"session_id": "../up"}, {"session_id": "a\n"}])
def test_hk1log_3_no_id_shaped_session_id_logs_sid_null(real, payload):
    _shim(real, "PreToolUse", payload)
    [row] = _rows(real)
    assert row["sid"] is None and "agent" not in row


def test_hk1log_3_another_event_carries_no_trigger(real):
    _shim(real, "Stop", {"session_id": SID, "trigger": "auto"})
    [row] = _rows(real)
    assert list(row) == ["event", "ms", "exit", "sid"]


# ---- the note is one call's, and a cut row never claims a block

def test_hk1log_a_row_takes_no_note_from_the_call_before(tmp_path):
    env = {"XDG_STATE_HOME": str(tmp_path / "xdg"), "HOME": str(tmp_path)}
    state = Path(config.state_dir(env))
    state.mkdir(parents=True)
    harness.note_call("PreCompact", {"session_id": SID, "agent_id": "a9", "trigger": "auto"})
    harness.note_blocked()
    harness.record_hook(str(time.time_ns()), "PreCompact", 0, env)
    harness.record_hook(str(time.time_ns()), "PreToolUse", 0, env)
    rows = [json.loads(x) for x in (state / harness.HOOKS).read_text().splitlines()]
    assert rows[0] == {**rows[0], "sid": SID, "agent": "a9", "trigger": "auto", "blocked": True}
    assert list(rows[1]) == ["event", "ms", "exit", "sid"] and rows[1]["sid"] is None


def test_hk1log_a_cut_row_reads_not_blocked(tmp_path):
    env = {"XDG_STATE_HOME": str(tmp_path / "xdg"), "HOME": str(tmp_path)}
    state = Path(config.state_dir(env))
    state.mkdir(parents=True)
    harness.note_call("PreCompact", {"session_id": SID, "trigger": "auto"})
    harness.note_blocked()
    harness.record_hook(str(time.time_ns()), "PreCompact", harness.CUT_DEADLINE, env,
                        flush=False)
    [row] = [json.loads(x) for x in (state / harness.HOOKS).read_text().splitlines()]
    assert (row["exit"], row["blocked"]) == (124, False)


def test_hk1log_note_never_raises():
    class Bad(dict):
        def get(self, *a):
            raise RuntimeError
    harness.note_call("PreCompact", Bad())
    harness.ROW.clear()


# ---- 4: the readers take old rows and new alike

def test_hk1log_4_the_readers_take_old_and_new_rows(tmp_path):
    (tmp_path / "hooks.jsonl.1").write_text('{"event":"PreToolUse","ms":40,"exit":124}\n')
    (tmp_path / "hooks.jsonl").write_text(
        '{"event":"PreToolUse","ms":50,"exit":0,"sid":"s1","agent":"a1"}\n'
        '{"event":"PreCompact","ms":9,"exit":0,"sid":null,"trigger":"auto","blocked":true}\n')
    rows = harness.read_hooks(tmp_path)
    assert rows == [{"event": "PreToolUse", "ms": 40, "exit": 124},
                    {"event": "PreToolUse", "ms": 50, "exit": 0},
                    {"event": "PreCompact", "ms": 9, "exit": 0}]
    stats = harness.hook_stats(rows)
    assert stats["PreToolUse"]["count"] == 2 and stats["PreCompact"]["count"] == 1
    assert harness.cut_stats(rows) == {"PreToolUse": {"124": 1, "143": 0}}


def test_hk1log_4_doctors_hooks_row_reads_new_rows(real):
    state = real / "xdg" / config.APP
    (state / "hooks.jsonl").write_text(
        '{"event":"PreToolUse","ms":4500,"exit":124,"sid":"s1"}\n')
    env = {"XDG_STATE_HOME": str(real / "xdg"), "HOME": str(real / "home")}
    row = doctor._check_hooks_cut(env)
    assert row is not None and row.warn and row.detail.startswith("1 PreToolUse cut")
