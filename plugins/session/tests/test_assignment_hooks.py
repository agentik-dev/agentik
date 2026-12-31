"""Hook guidance for the disposable private assignment adapters."""

import json
import os

import pytest

from claude_session import codex_hooks, config, hooks, rules
from test_hook_meter import ctx, env as env, tool, transcript
from test_hook_session_start import env_for, payload_outside
from test_s2_stop_hook_respawn import (
    ABOVE, BETWEEN, SID, _at, _latch, _sdir, _stop, chained as chained, home as home,
)


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("event", ["SessionStart", "PreCompact"])
def test_private_start_and_compaction(tmp_path, host, event, monkeypatch):
    payload = dict(payload_outside(tmp_path), trigger="auto", hook_event_name=event)
    child = env_for(tmp_path, AGENTIK_HOST=host, AGENTIK_PRIVATE_ASSIGNMENT="1",
                    CLAUDE_SESSION_PROFILE="frontier")
    for key, value in child.items():
        monkeypatch.setenv(key, value)
    if host == "codex":
        out = codex_hooks.handle(event, payload, child)
    else:
        out = hooks.HANDLERS[event](payload)
    if event == "SessionStart":
        line = ctx(out)
        assert "frontier" in line and "resolved config" in line
        assert rules.PRIVATE_WORK in line
        assert "Next act" not in line and "charter open" not in line
    else:
        if host == "codex":
            assert out["continue"] is False
            line = out["stopReason"]
        else:
            assert out["decision"] == "block"
            line = out["reason"]
        assert hooks.pre_compact(dict(payload, trigger="manual"), child) == {}
    assert rules.PRIVATE_STEPS in line and "--respawn" not in line


@pytest.mark.usefixtures("frontier_home", "bare_opus")
@pytest.mark.parametrize("context", [144000, 180000])
def test_private_tool_meter_preserves_thresholds(tmp_path, env, context):
    env.update({config.PRIVATE_MARK: "1", hooks.CHAIN_VAR: "private-assignment"})
    out = tool(env, transcript(tmp_path, context))
    line = ctx(out)
    assert line.startswith("CHECKPOINT:") and str(context) in line
    assert ("EXIT" in line) == (context == 180000)
    assert rules.PRIVATE_STEPS in line and "--respawn" not in line
    assert len(json.dumps(out)) <= hooks.MAX_OUT


def test_private_cadence_and_stale_marker(home, chained, monkeypatch):
    cwd, charter = home
    monkeypatch.setenv(config.PRIVATE_MARK, "1")
    _at(BETWEEN, cadence=1)
    (_sdir() / hooks.MARKER).write_text(json.dumps(
        {"session": SID, "chain": os.environ[hooks.CHAIN_VAR], "charter": str(charter)}))
    line = ctx(hooks.user_prompt_submit({"session_id": SID, "prompt": "go", "cwd": str(cwd)}))
    assert rules.PRIVATE_STEPS in line
    assert "RESPAWN" not in line and "agentik-session checkpoint" not in line
    assert str(charter) not in line


def test_private_stop_ignores_parked_charter(home, chained, monkeypatch):
    cwd, _ = home
    _at(ABOVE)
    monkeypatch.setenv(config.PRIVATE_MARK, "1")
    assert _stop(cwd) == {}
    assert not _latch().exists()
    monkeypatch.delenv(config.PRIVATE_MARK)
    assert _stop(cwd)["decision"] == "block"


def test_private_tool_cannot_confirm_queue_restart(home, chained, monkeypatch):
    cwd, charter = home
    _at(ABOVE)
    marker = {"session": SID, "chain": os.environ[hooks.CHAIN_VAR], "written": 5,
              "charter": str(charter)}
    (_sdir() / hooks.MARKER).write_text(json.dumps(marker))
    (_sdir() / hooks.ACTIVITY).write_text(json.dumps({"at": 4}))
    payload = {"session_id": SID, "cwd": str(cwd), "tool_name": "Bash",
               "tool_input": {"command": "agentik session checkpoint --respawn --charter file"}}
    monkeypatch.setenv(config.PRIVATE_MARK, "1")
    hooks.post_tool_use(payload)
    assert not (_sdir() / hooks.CONFIRMED).exists()
    assert not (_sdir() / hooks.FIRST_MARK).exists()
    monkeypatch.delenv(config.PRIVATE_MARK)
    hooks.post_tool_use(payload)
    assert (_sdir() / hooks.CONFIRMED).exists()


def test_private_reserve_keeps_spawn_denial(home, monkeypatch):
    cwd, _ = home
    _at(97.0)
    path = _sdir() / "resolved.json"
    doc = json.loads(path.read_text())
    doc["session"].update(posture="deny", checkpoint={"reserve": 1})
    path.write_text(json.dumps(doc))
    monkeypatch.setenv(config.PRIVATE_MARK, "1")
    payload = {"session_id": SID, "cwd": str(cwd)}
    out = hooks.pre_tool_use(dict(payload, tool_name="Agent"))["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert rules.PRIVATE_STEPS in out["permissionDecisionReason"]
    line = ctx(hooks.user_prompt_submit(payload))
    assert line.count(rules.PRIVATE_STEPS) == 1
    assert "commit" not in line and "handoff" not in line
