"""Row s2-spawn-payload-fail-closed: a guard that cannot judge a call denies it.

R1: a gating rule that raises on a spawn or a NotebookEdit call denies it, named, as on the four
tools of row s2-hook-fail-closed-on-error. R2: a PreToolUse payload that is no JSON object is
denied, by Session's dispatcher and on Codex's path; another event is as before. Every case runs under a temporary home and state
folder, with made-up names.
"""
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from _timing import scaled
from claude_session import codex_hooks, gatelists, hooks, room

PLUGIN = Path(__file__).resolve().parents[1] / "plugin"

EIGHT = ("Bash", "Edit", "Write", "MultiEdit", "NotebookEdit", "Agent", "Task", "Workflow")
SPAWNS = ("Agent", "Task")
LINE = ("agentik-session: {tool} denied: the guard {rule} failed (Planted) and fails closed. "
        "Retry once; if it repeats, report this line.")


class Planted(Exception):
    """The class a planted fault raises, so the denial must name it."""


def boom(*a, **k):
    raise Planted("a planted fault")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A temporary home, state folder and working folder, the process's own too."""
    work = tmp_path / "w"
    work.mkdir()
    env = {"HOME": str(tmp_path / "h"), "XDG_STATE_HOME": str(tmp_path / "state"),
           "PATH": "/usr/bin:/bin"}
    (tmp_path / "h" / ".claude").mkdir(parents=True)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    return work, env


def call(work, tool, **more):
    target = os.path.join(str(work), "notes.txt")
    words = {"Bash": {"command": "ls -la"}, "NotebookEdit": {"notebook_path": target},
             "Workflow": {"name": "x"}, "Read": {"file_path": target}}
    ask = {"subagent_type": "general-purpose", "model": "opus", "prompt": "x", "description": "x"}
    given = words.get(tool) or (ask if tool in SPAWNS else {"file_path": target})
    return {"session_id": "s2gf-sess", "hook_event_name": "PreToolUse", "tool_name": tool,
            "tool_input": given, "tool_use_id": "toolu_1", "cwd": str(work), **more}


def decided(out):
    said = (out or {}).get("hookSpecificOutput") or {}
    return said.get("permissionDecision"), said.get("permissionDecisionReason")


# ---- R1: a rule that raises ------------------------------------------------------------------

def test_r1_one_set_names_the_eight_tools():
    assert gatelists.FAILS_CLOSED == set(EIGHT) and hooks.FAILS_CLOSED is gatelists.FAILS_CLOSED
    assert hooks.SPAWNING_TOOLS is gatelists.SPAWNING_TOOLS


@pytest.mark.parametrize("tool", EIGHT)
def test_r1_a_raise_in_the_first_rule_denies_named(home, monkeypatch, tool):
    work, env = home
    monkeypatch.setattr(hooks, "_helper_charter", boom)
    got = hooks.pre_tool_use(call(work, tool), env)
    assert decided(got) == ("deny", LINE.format(tool=tool, rule="_helper_charter"))


def test_r1_a_raise_in_the_first_rule_leaves_read_as_before(home, monkeypatch):
    work, env = home
    monkeypatch.setattr(hooks, "_helper_charter", boom)
    with pytest.raises(Planted) as e:                   # the dispatcher then prints {}
        hooks.pre_tool_use(call(work, "Read"), env)
    assert hooks._dispatch_failed("PreToolUse", call(work, "Read"), e.value) == {}


@pytest.mark.parametrize("tool", SPAWNS)
@pytest.mark.parametrize("owner,name,rule", [
    (hooks, "_role_rule", "_role_rule"), (hooks, "state", "_launch_check"),
    (room, "told_parts", "_launch_check")])
def test_r1_the_role_rule_and_the_launch_check_deny_named(home, monkeypatch, tool, owner, name,
                                                         rule):
    work, env = home
    assert decided(hooks.pre_tool_use(call(work, tool), env))[0] != "deny"      # the control
    monkeypatch.setattr(owner, name, boom)
    got = hooks.pre_tool_use(call(work, tool), env)
    assert decided(got) == ("deny", LINE.format(tool=tool, rule=rule))


@pytest.mark.parametrize("tool", SPAWNS)
def test_r1_the_spillover_advice_is_no_gate(home, monkeypatch, tool):
    work, env = home
    monkeypatch.setattr(hooks, "_apply_local_spillover", boom)
    assert decided(hooks.pre_tool_use(call(work, tool), env))[0] != "deny"


@pytest.mark.parametrize("tool", EIGHT)
def test_r1_a_raise_past_the_rules_denies_in_the_dispatcher(tool):
    got = hooks._dispatch_failed("PreToolUse", {"tool_name": tool}, Planted())
    assert decided(got) == ("deny", LINE.format(tool=tool, rule="pre_tool_use"))


# ---- R2: a payload that is no JSON object ----------------------------------------------------

CUT = ('{"session_id": "s2gf-sess", "tool_name": "Bash", '
       '"tool_input": {"command": "git add -A"}')             # the reader's: its last brace is gone
UNREAD = {"words": ("not json{{", "is not JSON"), "cut": (CUT, "is not JSON"),
          "blank": (" \n", "is not JSON"), "empty": ("", "is empty"),
          "deep": ('{"a":' * 100000, "is nested too deep"), "list": ("[]", "is no JSON object"),
          "null": ("null", "is no JSON object"), "string": ('"x"', "is no JSON object")}
unread = pytest.mark.parametrize("raw,why", UNREAD.values(), ids=UNREAD)


@unread
@pytest.mark.parametrize("event", ["PreToolUse", "pre-tool-use"])
def test_r2_a_payload_that_is_no_object_is_denied(event, raw, why, monkeypatch, capsys):
    got = []
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
    monkeypatch.setitem(hooks.HANDLERS, event, lambda p: got.append(p) or {})
    assert hooks.dispatch(event) == 0
    assert decided(json.loads(capsys.readouterr().out)) == (
        "deny", "agentik-session: hook input " + why) and got == []


@unread
@pytest.mark.parametrize("event,said", [("PostToolUse", "{}\n"), ("UserPromptSubmit", "{}\n"),
                                        ("SessionStart", "{}\n"), ("Stop", "")])
def test_r2_another_event_gets_the_empty_payload_as_before(event, said, raw, why, monkeypatch,
                                                          capsys):
    got = []
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
    monkeypatch.setitem(hooks.HANDLERS, event, lambda p: got.append(p) or {})
    assert hooks.dispatch(event) == 0
    assert got == [{}] and capsys.readouterr().out == said


@unread
def test_r2_codex_denies_it_on_its_own_path(raw, why, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
    assert codex_hooks.dispatch("PreToolUse") == 0
    verdict, reason = decided(json.loads(capsys.readouterr().out))
    assert verdict == "deny" and reason.startswith("Codex guard unavailable (")


@pytest.mark.parametrize("argv", [
    ("hooks/run", "PreToolUse"), ("bin/agentik-session", "hook", "--host", "codex", "PreToolUse")],
    ids=["claude", "codex"])
def test_r2_the_shipped_hook_denies_the_readers_payload(home, argv):
    work, env = home
    r = subprocess.run([str(PLUGIN / argv[0]), *argv[1:]], input=CUT, text=True, cwd=str(work),
                       env=dict(env, CLAUDE_PLUGIN_ROOT=str(PLUGIN), AGENTIK_PYTHON=sys.executable,
                                PYTHONDONTWRITEBYTECODE="1"),
                       capture_output=True, timeout=scaled(60))
    assert r.returncode == 0 and decided(json.loads(r.stdout))[0] == "deny", r.stderr
