"""Dispatch keeps delivered context when the first Codex observation cannot be saved."""
import io
import json
import os
import sys

import pytest

from claude_session import codex_hooks, codex_ready, gate, lines, store
from test_in3_line import SID, ctx, results, send, start_payload, state, two  # noqa: F401
from test_lr3_standing import _codex_thread, listed, marks, plain  # noqa: F401


@pytest.fixture
def dispatch(two, tmp_path, monkeypatch, capsys, plain):
    recipient, _ = two
    _codex_thread(recipient, tmp_path, monkeypatch)
    monkeypatch.delenv("AGENTIK_CODEX_WORK", raising=False)

    def run(event, **fields):
        if event == "UserPromptSubmit":
            fields.setdefault("prompt", "check")
        payload = start_payload(recipient, hook_event_name=event, **fields)
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
        capsys.readouterr()
        rc = codex_hooks.dispatch(event)
        out = capsys.readouterr().out
        return rc, json.loads(out) if out else {}

    return run


@pytest.mark.parametrize("event", ["PreToolUse", "PreCompact", "PostToolUse"])
def test_oversize_uses_codex_input_failure_contract(event, monkeypatch, capsys):
    monkeypatch.setattr(codex_hooks.hooks, "MAX_PAYLOAD_BYTES", 1)
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    monkeypatch.setattr(codex_hooks, "handle", lambda *a: pytest.fail("unexpected callback"))
    rc = codex_hooks.dispatch(event)
    reply = capsys.readouterr()
    if event == "PreToolUse":
        assert rc == 0 and json.loads(reply.out)["hookSpecificOutput"]["permissionDecision"] == "deny"
    elif event == "PreCompact":
        assert rc == 0 and not json.loads(reply.out)["continue"]
    else:
        assert rc == 1 and not reply.out


def fail_writes(monkeypatch, path, error=PermissionError):
    original = store._write_private
    failures = []

    def write(target, text):
        if target == path:
            failures.append(target)
            raise error("simulated write failure")
        return original(target, text)

    monkeypatch.setattr(store, "_write_private", write)
    return failures


@pytest.mark.parametrize("event", ["SessionStart", "UserPromptSubmit"])
@pytest.mark.parametrize("kind", ["request", "text", "reply"])
@pytest.mark.parametrize("denied", [False, True])
def test_delivery_and_observation(two, dispatch, monkeypatch, event, kind, denied):
    recipient, sender = two
    if kind == "text":
        lid = lines.send_text(state(), str(recipient), "check the result")
    elif kind == "reply":
        lid, why = lines.close(state(), str(sender.resolve()), send(recipient, sender), "done")
        assert lid and why is None
    else:
        lid = send(sender, recipient)
    job = gate.inbox_write(state(), SID, results(1)[0])
    stamp = codex_hooks.stamp_path(os.environ)
    assert listed(recipient, lid)["state"] == "waiting" and not stamp.exists()
    with monkeypatch.context() as patch:
        failures = fail_writes(patch, stamp) if denied else []
        gate_turn = 1 if event == "SessionStart" else 0
        for index, name in enumerate((event, "UserPromptSubmit")):
            rc, out = dispatch(name)
            assert failures == [stamp] * (index + 1 if denied else 0)
            assert rc == 0 and out["hookSpecificOutput"]["hookEventName"] == name
            assert (lid in ctx(out)) == (index == 0)
            assert (job.stem in ctx(out)) == (index == gate_turn)
            assert job.exists() == (name == "SessionStart")
            if name == "UserPromptSubmit":
                assert "CHECKPOINT" in ctx(out)
            assert listed(recipient, lid)["state"] == ("taken" if kind == "request" else "printed")
            assert not marks(recipient)
            assert stamp.exists() == (not denied)
            assert bool(codex_hooks.observed(os.environ)) == (not denied)
            assert not codex_ready.observed(os.environ, 0)

    rc, retry = dispatch("UserPromptSubmit", prompt="again")
    assert rc == 0 and codex_hooks.observed(os.environ)["thread_id"] == SID
    assert not codex_ready.observed(os.environ, 0)
    assert lid not in ctx(retry) and job.stem not in ctx(retry) and not marks(recipient)


@pytest.mark.parametrize("event", ["PreToolUse", "PreCompact", "PostToolUse"])
def test_other_observation_failures_still_block(dispatch, monkeypatch, event):
    stamp = codex_hooks.stamp_path(os.environ)
    failures = fail_writes(monkeypatch, stamp)
    rc, out = dispatch(event, tool_name="Bash", tool_input={"command": "ls"})
    assert failures == [stamp] and not stamp.exists()
    assert not codex_ready.observed(os.environ, 0)
    if event == "PreToolUse":
        assert rc == 0 and out["hookSpecificOutput"]["permissionDecision"] == "deny"
    elif event == "PreCompact":
        assert rc == 0 and out["continue"] is False
    else:
        assert rc == 1 and not out


def test_meter_write_failure_precedes_delivery(two, dispatch, monkeypatch):
    recipient, sender = two
    lid = send(sender, recipient)
    meter = state() / "sessions" / SID / "meter.json"
    failures = fail_writes(monkeypatch, meter)
    assert dispatch("UserPromptSubmit", prompt="check") == (1, {})
    assert failures == [meter] and listed(recipient, lid)["state"] == "waiting"
    assert not codex_hooks.observed(os.environ)


def test_unexpected_observation_error_still_fails(dispatch, monkeypatch):
    stamp = codex_hooks.stamp_path(os.environ)
    failures = fail_writes(monkeypatch, stamp, ValueError)
    assert dispatch("SessionStart") == (1, {})
    assert failures == [stamp] and not stamp.exists()
