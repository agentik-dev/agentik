"""Row s2-spawn-payload-fail-closed: a guard that cannot judge a call denies it.

R1: a gating rule that raises on a spawn or a NotebookEdit call denies it, named, as on the four
tools of row s2-hook-fail-closed-on-error. R2: a PreToolUse payload that is no JSON object is
denied, by Session's dispatcher and on Codex's path; another event is as before. R4: a hook whose
tool cannot start says so at SessionStart and denies the calls the guards judge. Every case runs
under a temporary home and state folder, with made-up names.
"""
import io
import json
import os
import shutil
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


# ---- R4: a launcher that cannot start --------------------------------------------------------

CLOSED = ("Bash", "Edit", "Write", "MultiEdit", "Agent", "Task", "Workflow")      # the owner's list
CONF = ("lib", "agentik-tool.conf")
DOCTOR = "`agentik session doctor`"


def _conf(plugin, change):
    conf = plugin.joinpath(*CONF)
    conf.write_bytes(change(conf.read_bytes()))


# what breaks the plugin: (how, what the hook says of it, what the doctor says of it)
FAULTS = {
    "no launcher": (lambda p: (p / "bin/agentik-session").unlink(), "no launcher in this plugin",
                    "no file that runs at bin/agentik-session"),
    "a launcher no one may run": (lambda p: (p / "bin/agentik-session").chmod(0o644),
                                  "no launcher in this plugin",
                                  "no file that runs at bin/agentik-session"),
    "no conf": (lambda p: p.joinpath(*CONF).unlink(), "no names in this plugin",
                "cannot read lib/agentik-tool.conf"),
    "a conf no one may read": (lambda p: p.joinpath(*CONF).chmod(0), "no names in this plugin",
                               "cannot read lib/agentik-tool.conf"),
    "a conf with two runners": (lambda p: _conf(p, lambda b: b + b"runner=other\n"),
                                "no names in this plugin", "cannot read lib/agentik-tool.conf"),
    "a conf with whitespace": (lambda p: _conf(p, lambda b: b" " + b), "whitespace or a CR",
                               "whitespace or CR in lib/agentik-tool.conf"),
    "a conf with a CR": (lambda p: _conf(p, lambda b: b.replace(b"\n", b"\r\n")),
                         "whitespace or a CR", "whitespace or CR in lib/agentik-tool.conf"),
    "no runner": (lambda p: (p / "lib/agentik-session").unlink(), "no runner in this plugin",
                  "cannot read runner lib/agentik-session"),
}
faults = pytest.mark.parametrize("fault", FAULTS)
SHIM, TOOL = ("hooks/run",), ("bin/agentik-session", "hook")


@pytest.fixture
def copy(tmp_path):
    """A copy of the whole plugin, for a test to break."""
    return Path(shutil.copytree(str(PLUGIN), str(tmp_path / "plugin"),
                                ignore=shutil.ignore_patterns("__pycache__")))


def fire(plugin, event, payload, argv=SHIM, **env):
    """One hook as Claude Code runs it, with no PATH at all."""
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    r = subprocess.run([str(plugin / argv[0]), *argv[1:], event], input=raw, text=True,
                       capture_output=True, timeout=scaled(60), cwd=str(plugin.parent),
                       env={"HOME": str(plugin.parent / "h"), "CLAUDE_PLUGIN_ROOT": str(plugin),
                            **env})
    return r.returncode, r.stdout, r.stderr


def refused(got, tool, why):
    code, out, err = got
    verdict, reason = decided(json.loads(out))
    assert (code, err, verdict) == (0, "", "deny")
    assert reason.startswith(f"agentik-session: {tool} denied: the guards are not running ({why}")
    assert DOCTOR in reason and "fails closed" in reason


def _holds(plugin, why, argv, **env):
    """R4 whole, for one broken plugin reached by `argv`."""
    code, out, err = fire(plugin, "SessionStart", {"session_id": "s"}, argv, **env)
    said = json.loads(out)
    assert (code, err, list(said)) == (0, "", ["systemMessage"])
    assert said["systemMessage"].startswith("agentik-session: the guards are not running: " + why)
    assert DOCTOR in said["systemMessage"]
    for tool in CLOSED:
        refused(fire(plugin, "PreToolUse", call(plugin, tool), argv, **env), tool, why)
    for tool in ("Read", "NotebookEdit", "Grep", "mcp__made_up__tool"):
        assert fire(plugin, "PreToolUse", call(plugin, tool), argv, **env) == (0, "", ""), tool
    refused(fire(plugin, "PreToolUse", "", argv, **env), "a call whose tool cannot be read", why)
    for event in ("PostToolUse", "UserPromptSubmit", "Stop", "SubagentStart", "PreCompact",
                  "SessionEnd", "line-wait"):
        assert fire(plugin, event, {"session_id": "s", "tool_name": "Bash"}, argv, **env) \
            == (0, "", ""), event


@faults
def test_r4_a_broken_plugin_says_so_and_denies_through_the_shim(copy, fault):
    damage, why, _ = FAULTS[fault]
    damage(copy)
    _holds(copy, why, SHIM)


@pytest.mark.parametrize("fault", [f for f in FAULTS if "launcher" not in f])
def test_r4_the_launcher_alone_denies_too(copy, fault):
    damage, why, _ = FAULTS[fault]
    damage(copy)
    _holds(copy, why, TOOL)


def test_r4_an_empty_plugin_root_denies_by_the_shims_full_path(copy):
    _holds(copy, "CLAUDE_PLUGIN_ROOT is empty", SHIM, CLAUDE_PLUGIN_ROOT="")


@faults
@pytest.mark.parametrize("python", ["/nowhere/python3", "/usr/bin/grep"],
                         ids=["none", "one that does not start"])
def test_r4_no_python_exits_0_as_before(copy, tmp_path, fault, python):
    """The ruling of 2026-12-23: with no Python the doctor cannot run either."""
    FAULTS[fault][0](copy)
    (tmp_path / "empty").mkdir()
    env = {"AGENTIK_PYTHON": python, "PATH": str(tmp_path / "empty")}
    for tool in CLOSED:
        assert fire(copy, "PreToolUse", call(copy, tool), **env) == (0, "", ""), tool


def test_r4_a_whole_plugin_with_no_python_exits_0_as_before(copy, tmp_path):
    (tmp_path / "empty").mkdir()
    env = {"AGENTIK_PYTHON": "/nowhere/python3", "PATH": str(tmp_path / "empty")}
    assert fire(copy, "PreToolUse", call(copy, "Bash"), **env) == (0, "", "")
    assert "no python3" in json.loads(fire(copy, "SessionStart", {}, **env)[1])["systemMessage"]


J = json.dumps
QUOTES = 'say "x" \\ {[' * 20000
NAMED = {       # a payload, and whether its call passes as a tool outside the list does
    "read": (J({"cwd": "/a", "tool_name": "Read", "tool_input": {}}), True),
    "the input first": (J({"tool_input": {"tool_name": "Bash", "a": [1, {"b": "}"}]},
                           "tool_name": "Read"}), True),
    "the input first, Bash": (J({"tool_input": {"tool_name": "Read", "a": [1, {"b": "{"}]},
                                 "tool_name": "Bash"}), False),
    "a string that looks like it": (J({"cwd": '/a","tool_name":"Read', "tool_name": "Bash"}),
                                    False),
    "a value that is the key's word": (J({"cwd": "tool_name", "a": ["tool_name"],
                                          "tool_name": "Read"}), True),
    "a last backslash": (J({"cwd": "a\\", "tool_name": "Bash"}), False),
    "a last backslash and a quote": (J({"cwd": 'a\\"', "tool_name": "Read"}), True),
    "lines": (J({"tool_input": {"edits": [{"tool_name": "Bash"}]}, "tool_name": "Read"},
                indent=2), True),
    "lines, Bash": (J({"tool_input": {"a": [1]}, "tool_name": "Bash"}, indent=2) + "\n", False),
    "a glob": (J({"cwd": "*", "tool_name": "Read"}), True),
    "not ASCII": (J({"cwd": "/\u00e9", "tool_name": "Read"}, ensure_ascii=False), True),
    "a long input first": (J({"tool_input": {"content": QUOTES}, "tool_name": "Read"}), True),
    "a long input after": (J({"tool_name": "Write", "tool_input": {"content": QUOTES}}), False),
    "an escape in the name": ('{"tool_name": "Re\\u0061d"}', False),
    "an escape in the key": ('{"tool\\u005fname": "Read"}', False),
    "a number": ('{"tool_name": 3, "a": "Read"}', False),
    "null": ('{"tool_name": null, "a": "Read"}', False),
    "an object": ('{"tool_name": {"a": "Read"}}', False),
    "an empty name": ('{"tool_name": "", "a": "Read"}', False),
    "no name": ("{}", False), "words": ("not json{{", False),
    "a cut name": ('{"tool_name": "Read', False),
    "a list": ('[{"tool_name": "Read"}]', False), "deep": ("[" * 50000, False),
    "deep objects": ('{"a":' * 50000, False),
}


@pytest.mark.parametrize("shell", [s for s in ("/bin/sh", "/bin/dash", "/bin/ksh")
                                   if os.access(s, os.X_OK)])
@pytest.mark.parametrize("name", NAMED)
def test_r4_the_tools_name_is_read_with_no_path(tmp_path, shell, name):
    raw, passes = NAMED[name]
    r = subprocess.run([shell, str(PLUGIN / "hooks/unstarted"), "PreToolUse", "made up"], input=raw,
                       text=True, encoding="utf-8", env={"HOME": str(tmp_path)}, cwd=str(tmp_path),
                       capture_output=True, timeout=scaled(60))
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == "" if passes else decided(json.loads(r.stdout))[0] == "deny"


def test_r4_a_reason_no_json_string_holds_is_replaced(tmp_path):
    for why in ("", 'a "quote"', "a \\ backslash", "a\nline"):
        r = subprocess.run([str(PLUGIN / "hooks/unstarted"), "SessionStart", why], text=True,
                           env={}, capture_output=True, timeout=scaled(60), input="")
        assert "its plugin is damaged" in json.loads(r.stdout)["systemMessage"], why


@pytest.fixture(scope="module")
def machine(tmp_path_factory):
    """A home with the CLI installed by the plugin's own install-cli, and a `claude` that lists
    one plugin, at `t/plugin`."""
    t = tmp_path_factory.mktemp("s2gf")
    (t / "h").mkdir()
    (t / "bin").mkdir()
    env = {"HOME": str(t / "h"), "PATH": f"{t}/h/.local/bin:{t}/bin:/usr/bin:/bin"}
    r = subprocess.run([str(PLUGIN / "bin/agentik-session"), "install-cli"], env=env, cwd=str(t),
                       text=True, capture_output=True, timeout=scaled(60))
    assert r.returncode == 0, r.stderr
    listed = [{"id": "session@agentik", "version": "9.9.9", "enabled": True,
               "installPath": str(t / "plugin")}]
    (t / "list.json").write_text(json.dumps(listed))
    (t / "bin" / "claude").write_text(
        f'#!/bin/sh\n[ "$1" = plugin ] && exec /bin/cat {t}/list.json\n')
    (t / "bin" / "claude").chmod(0o755)
    return t, env


@pytest.mark.parametrize("fault", [None, *FAULTS, "no unstarted"])
def test_r4_the_installed_doctor_runs_and_names_the_fault(machine, fault):
    """The way out is open: the CLI in the terminal is another tree than the broken plugin."""
    t, env = machine
    plugin = t / "plugin"
    shutil.rmtree(str(plugin), ignore_errors=True)
    shutil.copytree(str(PLUGIN), str(plugin), ignore=shutil.ignore_patterns("__pycache__"))
    named = None
    if fault == "no unstarted":
        (plugin / "hooks/unstarted").unlink()
        named = "no file that runs at hooks/unstarted"
    elif fault:
        FAULTS[fault][0](plugin)
        named = FAULTS[fault][2]
    r = subprocess.run(["agentik", "session", "doctor", "--json"], env=env, cwd=str(t), text=True,
                       capture_output=True, timeout=scaled(90))
    rows = {c["name"]: c for c in json.loads(r.stdout)["checks"]}
    if fault is None:                                   # the control: a whole plugin has no row
        assert "hooks-start" not in rows
        return
    assert r.returncode == 1 and rows["hooks-start"]["status"] == "fail"
    assert named in rows["hooks-start"]["detail"] and "reinstall" in rows["hooks-start"]["detail"]
