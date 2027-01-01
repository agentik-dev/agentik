"""Run the Codex hook entry on the real meter parser with a disposable rollout."""

import io
import json
import os
import sys
import pytest
from claude_session import cli, codex_hooks, lines
from test_codex_chain import _record
from test_in3_line import SID, ctx, send, start_payload, state, two as _two
from test_lr3_standing import listed, plain as _plain

two, plain = _two, _plain


@pytest.mark.parametrize("kind", ["request", "reply", "text"])
@pytest.mark.parametrize("tokens", [50000, 170000])
def test_active_hook_entry(two, tmp_path, monkeypatch, capsys, plain, tokens, kind):
    a, b = two
    monkeypatch.chdir(a)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("AGENTIK_CODEX_WORK", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("CODEX_THREAD_ID", SID)
    monkeypatch.setenv("AGENTIK_HOST", "codex")
    monkeypatch.setenv("AGENTIK_CHAIN", "owner-codex")
    monkeypatch.setenv("AGENTIK_CHAIN_GEN", "2")
    _record({"env": os.environ, "crate": a}, tokens, tid=SID)

    def call(event):
        raw = start_payload(
            a, hook_event_name=event, tool_name="Bash", tool_input={"command": "ls"}
        )
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(raw)))
        capsys.readouterr()
        rc = codex_hooks.dispatch(event)
        out = capsys.readouterr()
        assert rc == 0, out.err
        return ctx(json.loads(out.out or "{}"))

    assert "line inbox" not in call("PreToolUse")
    if kind == "request":
        lid = send(b, a, "sample private request")
    elif kind == "reply":
        lid, _ = lines.close(state(), str(b), send(a, b), "done")
    else:
        lid = lines.send_text(state(), str(a), "sample private text")
    assert "line inbox" not in call("PostToolUse")
    first = call("PreToolUse")
    assert ("line inbox" in first) == (tokens == 50000), first
    assert ("CHECKPOINT" in first) == (tokens == 170000)
    assert lid not in first and "sample private" not in first
    assert "line inbox" not in call("PreToolUse")
    assert listed(a, lid)["state"] == "waiting"
    capsys.readouterr()
    assert cli.main(["line", "inbox"]) == 0
    assert lid in capsys.readouterr().out
    assert listed(a, lid)["state"] == "waiting"
