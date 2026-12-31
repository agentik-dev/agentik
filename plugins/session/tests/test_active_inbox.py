# ruff: noqa: F811
"""An in-turn hint is never a receipt. All session and checkout data is temporary."""

import os
import pytest
from claude_session import codex_hooks, gate, hooks, lines
from test_in3_line import SID, ctx, results, send, start_payload, state, two  # noqa: F401
from test_lr3_standing import _codex_thread, listed, plain  # noqa: F401


@pytest.fixture
def active(two, tmp_path, monkeypatch, plain):
    a, _ = two
    _codex_thread(a, tmp_path, monkeypatch)
    monkeypatch.setenv("AGENTIK_CHAIN", "active-test")
    monkeypatch.setenv("AGENTIK_CHAIN_GEN", "2")
    monkeypatch.delenv("AGENTIK_CODEX_WORK", raising=False)
    monkeypatch.setattr(
        codex_hooks.codex_chain, "status", lambda *args: (dict(context=10), [], 0)
    )

    def call(event="PreToolUse", **attrs):
        payload = start_payload(
            a, hook_event_name=event, tool_name="Bash", tool_input={"command": "ls"}
        )
        return codex_hooks.handle(event, dict(payload, **attrs), os.environ)

    return call


@pytest.mark.parametrize("kind", ["request", "text", "reply"])
def test_changed_inbox_during_long_turn(active, two, kind):
    a, b = two
    assert "line inbox" not in ctx(active())
    if kind == "request":
        lid = send(b, a, "private words")
    elif kind == "text":
        lid = lines.send_text(state(), str(a), "private words")
    else:
        lid, _ = lines.close(state(), str(b), send(a, b), "done")
    job = gate.inbox_write(state(), SID, results(1)[0])
    assert not ctx(active("PostToolUse"))
    hint = ctx(active())
    assert "agentik session line inbox" in hint and "now" in hint
    assert all(s not in hint for s in ("private", lid, str(a), str(b)))
    assert not ctx(active()) and listed(a, lid)["state"] == "waiting" and job.exists()
    send(b, a)
    assert "line inbox" in ctx(active())
    assert not ctx(active())
    assert lid in ctx(active("UserPromptSubmit", prompt="go"))


@pytest.mark.parametrize(
    "case",
    ["helper", "agent", "private", "checkpoint", "exit", "denied", "unavailable"],
)
def test_skip_then_retry(active, two, monkeypatch, case):
    a, b = two
    lid = send(b, a)
    with monkeypatch.context() as m:
        fields = {}
        if case == "helper":
            m.setenv("CLAUDE_SESSION_HELPER", "1")
        if case == "private":
            m.setenv("AGENTIK_PRIVATE_ASSIGNMENT", "1")
        if case == "agent":
            fields["agent_id"] = "child"
        if case in ("checkpoint", "exit"):
            m.setattr(
                codex_hooks.codex_chain,
                "status",
                lambda *args: ({}, [case.upper() + " now"], 0),
            )
        if case == "denied":
            m.setitem(
                hooks.HANDLERS, "PreToolUse", lambda p: hooks._deny("refused", None)
            )
        if case == "unavailable":
            from claude_session import line_inbox

            def broken(*a, **kw):
                raise PermissionError()

            m.setattr(line_inbox, "snapshot", broken)
        out = active(**fields)
        assert "line inbox" not in ctx(out)
        if case == "denied":
            assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
        if case in ("checkpoint", "exit"):
            assert case.upper() in ctx(out)
    assert "line inbox" in ctx(active())
    assert listed(a, lid)["state"] == "waiting"


def test_removal_is_not_arrival(active, two, monkeypatch):
    a, b = two
    lid = send(b, a)
    send(b, a)
    assert "line inbox" in ctx(active())
    lines.close(state(), str(a), lid, "done")
    assert not ctx(active())
    monkeypatch.setenv("AGENTIK_CHAIN_GEN", "3")
    assert "line inbox" in ctx(active())


def test_self_and_empty(active, two):
    a, _ = two
    lines.send_text(state(), str(a), "private words", by=SID)
    assert not ctx(active())


def test_busy_hint_marker_defers_without_consuming(active, two, monkeypatch):
    import fcntl

    a, b = two
    lid = send(b, a)
    folder = hooks._session_dir(SID, os.environ, fallback=False)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "codex-inbox-hint.json.lock").open("w") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert "line inbox" not in ctx(active())
    assert "line inbox" in ctx(active())
    assert listed(a, lid)["state"] == "waiting"


def test_readiness_probe_keeps_its_own_context(active, two, monkeypatch):
    a, b = two
    lid = send(b, a)
    with monkeypatch.context() as m:
        m.setenv("AGENTIK_CODEX_WORK", "guarded launch")
        out = active()
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "line inbox" not in ctx(out)
    assert "line inbox" in ctx(active())
    assert listed(a, lid)["state"] == "waiting"


def test_protected_context_is_left_alone(active, two, monkeypatch):
    a, b = two
    send(b, a)
    with monkeypatch.context() as m:
        m.setitem(
            hooks.HANDLERS,
            "PreToolUse",
            lambda payload: {
                "hookSpecificOutput": {
                    "permissionDecision": "ask",
                    "permissionDecisionReason": "Ask first",
                }
            },
        )
        assert ctx(active()) == "Ask first"
    assert "line inbox" in ctx(active())
