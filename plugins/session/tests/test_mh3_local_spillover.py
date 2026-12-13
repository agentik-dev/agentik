"""Step mh3: quota-aware local-lane spillover in PreToolUse for Agent/Task spawns."""
import json
import os

import pytest

from claude_session import config, hooks, resolver

SID = "mh3-sess-0000-1111-2222"


@pytest.fixture(autouse=True)
def clean_spillover_env(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.delenv("AGENTIK_LOCAL_SPILLOVER", raising=False)
    monkeypatch.delenv("CLAUDE_SESSION_CONFIG", raising=False)


def _write_band(p5=None, p7=None):
    adir = config.state_dir(os.environ) / "admission"
    adir.mkdir(parents=True, exist_ok=True)
    body = {"window": "five_hour", "at": "2026-12-07T04:00:00+00:00"}
    if p5 is not None:
        body["P"] = p5
    if p7 is not None:
        body["P7"] = p7
    (adir / "band.json").write_text(json.dumps(body), encoding="utf-8")


def _write_measure(p5=None, p7=None, sid=SID):
    sdir = resolver.session_dir(config.state_dir(os.environ), sid)
    sdir.mkdir(parents=True, exist_ok=True)
    limits = []
    if p5 is not None:
        limits.append({"kind": "five_hour", "percentUsed": p5})
    if p7 is not None:
        limits.append({"kind": "seven_day", "percentUsed": p7})
    body = {
        "at": "2026-12-07T04:05:00+00:00",
        "context": {"window": 200000, "tokens": 20000, "percent": 10},
        "rateLimits": limits,
        "cost": None,
        "changed": ["rateLimits"],
    }
    (sdir / "measure.json").write_text(json.dumps(body), encoding="utf-8")


def _spawn(subagent_type, tool="Agent", extra=None):
    ti = {"subagent_type": subagent_type, "prompt": "find files"}
    if extra:
        ti.update(extra)
    return {"session_id": SID, "tool_name": tool, "tool_input": ti}


def test_below_threshold_or_absent_adds_no_spillover():
    out_absent = hooks.pre_tool_use(_spawn("Explore"))
    assert "local-lane spillover" not in json.dumps(out_absent)

    _write_band(p5=40, p7=50)
    out_low = hooks.pre_tool_use(_spawn("Explore"))
    assert "local-lane spillover" not in json.dumps(out_low)


@pytest.mark.parametrize("p7,expected_band", [(88, "conserve"), (97, "reserve")])
def test_conserve_and_reserve_emit_guidance_only_for_read_only_lookup(p7, expected_band):
    _write_band(p5=40, p7=p7)

    out_explore = hooks.pre_tool_use(_spawn("Explore"))
    ctx = out_explore["hookSpecificOutput"]["additionalContext"]
    assert f"local-lane spillover ({expected_band}:" in ctx
    assert "agents:local-explore" in ctx
    assert "agents:local-summarize" in ctx
    assert "updatedInput" not in out_explore["hookSpecificOutput"]

    out_lookup = hooks.pre_tool_use(_spawn("Lookup", tool="Task"))
    assert f"local-lane spillover ({expected_band}:" in (
        out_lookup["hookSpecificOutput"]["additionalContext"]
    )

    for untouched in ("agents:local-explore", "local-explore", "general-purpose", "builder"):
        out_other = hooks.pre_tool_use(_spawn(untouched))
        assert "local-lane spillover" not in json.dumps(out_other)
        assert "updatedInput" not in out_other.get("hookSpecificOutput", {})


def test_five_hour_pressure_from_measure_json_triggers_spillover():
    _write_measure(p5=82.0, p7=20.0)
    out = hooks.pre_tool_use(_spawn("Explore"))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "local-lane spillover (conserve: 5h 82%, 7d 20%)" in ctx


def test_rewrite_mode_updates_input_subagent_type(monkeypatch):
    _write_band(p5=40, p7=97)
    monkeypatch.setenv("AGENTIK_LOCAL_SPILLOVER", "rewrite")

    out = hooks.pre_tool_use(_spawn("Explore", extra={"description": "scan repo"}))
    hso = out["hookSpecificOutput"]
    assert "local-lane spillover (reserve:" in hso["additionalContext"]
    assert hso["updatedInput"]["subagent_type"] == "agents:local-explore"
    assert hso["updatedInput"]["description"] == "scan repo"
    assert hso["updatedInput"]["prompt"] == "find files"


def test_off_mode_suppresses_guidance_and_rewrite(monkeypatch):
    _write_band(p5=95, p7=97)
    monkeypatch.setenv("AGENTIK_LOCAL_SPILLOVER", "off")

    out = hooks.pre_tool_use(_spawn("Explore"))
    assert "local-lane spillover" not in json.dumps(out)
    assert "updatedInput" not in out.get("hookSpecificOutput", {})


def test_denied_spawn_gets_no_spillover_or_rewrite(monkeypatch):
    from claude_session import sessionconfig

    _write_band(p5=95, p7=97)
    cfgs = sessionconfig.load_configs()
    cfgs["deny_test"] = sessionconfig.SessionConfig(name="deny_test", posture="deny")
    sessionconfig.save_configs(cfgs)
    monkeypatch.setenv("CLAUDE_SESSION_CONFIG", "deny_test")
    monkeypatch.setenv("AGENTIK_LOCAL_SPILLOVER", "rewrite")
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)

    out = hooks.pre_tool_use(_spawn("Explore"))
    hso = out["hookSpecificOutput"]
    assert hso["permissionDecision"] == "deny"
    assert "additionalContext" not in hso
    assert "updatedInput" not in hso
