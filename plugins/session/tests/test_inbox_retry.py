"""An unsuccessful guard must leave the first inbox reminder available."""

import io
import json
import os
import sys

import pytest

from claude_session import codex_hooks, lines
from test_codex_chain import _record
from test_in3_line import SID, ctx, send, start_payload, state, two as _two
from test_lr3_standing import listed, plain as _plain

two, plain = _two, _plain


@pytest.mark.parametrize("failure", [PermissionError, BlockingIOError])
@pytest.mark.parametrize("kind", ["request", "text", "reply"])
def test_retry_after_guard_failure(
    two, tmp_path, monkeypatch, capsys, plain, failure, kind
):
    a, b = two
    monkeypatch.chdir(a)
    monkeypatch.delenv("AGENTIK_CODEX_WORK", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("CODEX_THREAD_ID", SID)
    monkeypatch.setenv("AGENTIK_HOST", "codex")
    monkeypatch.setenv("AGENTIK_CHAIN", "owner-codex")
    monkeypatch.setenv("AGENTIK_CHAIN_GEN", "2")
    _record({"env": os.environ, "crate": a}, 50000, tid=SID)

    def call():
        raw = start_payload(
            a,
            hook_event_name="PreToolUse",
            tool_name="Bash",
            tool_input={"command": "ls"},
        )
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(raw)))
        capsys.readouterr()
        assert codex_hooks.dispatch("PreToolUse") == 0
        return json.loads(capsys.readouterr().out or "{}")

    def unavailable(env):
        raise failure()

    if kind == "request":
        lid = send(b, a)
    elif kind == "reply":
        lid, _ = lines.close(state(), str(b), send(a, b), "done")
    else:
        lid = lines.send_text(state(), str(a), "private text")
    with monkeypatch.context() as m:
        m.setattr(codex_hooks, "stamp_path", unavailable)
        denied = call()
        assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "line inbox" not in ctx(denied)
    assert "line inbox" in ctx(call())
    assert "line inbox" not in ctx(call())
    assert listed(a, lid)["state"] == "waiting"
