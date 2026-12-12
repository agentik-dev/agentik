"""Packet rs2-service-profile (design/53 §4 and §9): the `service` profile a supervisor holds
detached, its values for that supervisor as JSON, and the limits of its allowlist.

R1, R3, R11: the profile resolves with the orchestrator's fields, `dontAsk`, an allowlist and
`AskUserQuestion` turned off; no entry of the list admits `claude`, `sudo`, a shell or
interpreter given a command string, a network fetch, a wide `agentik` or `git` entry, `git -c`
or `git config`, or a `gate run` whose command is not `make <target>`. R2: `profile <name>
--json`. Every case runs in the per-test temp HOME and state root (conftest); no test starts
claude. The ids and paths are made up."""
import argparse
import json
import re
import shlex

import pytest

from claude_session import cli, resolver

SID = "test-session"
SAME = ("model", "effort", "ceilings", "charter", "house_rules", "tiers", "builders",
        "posture", "helpers")


def env_for(tmp_path):
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    return {"HOME": str(home), "XDG_STATE_HOME": str(tmp_path / "state")}


def session(tmp_path, profile):
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    return resolver.resolve(repo, SID, env_for(tmp_path), profile=profile,
                            overlay={}).sections["session"]


def shipped_list():
    _, profiles = resolver.load_profiles({})
    return profiles["service"]["allowed_tools"]


# R1: the profile.

def test_r1_service_resolves_as_the_orchestrator_under_dont_ask(tmp_path):
    svc, orch = session(tmp_path, "service"), session(tmp_path, "orchestrator")
    for k in SAME:
        assert svc[k] == orch[k], k
    assert svc["permission_mode"] == "dontAsk" and orch["permission_mode"] == "auto"
    assert "AskUserQuestion" in svc["disallowed_tools"]
    assert isinstance(svc["allowed_tools"], list) and svc["allowed_tools"]


def test_r1_another_profile_s_section_carries_neither_list(tmp_path):
    for name in ("orchestrator", "frontier", "starter", "review"):
        s = session(tmp_path, name)
        assert "allowed_tools" not in s and "disallowed_tools" not in s


def test_r1_a_list_that_is_no_list_of_names_is_refused(tmp_path):
    with pytest.raises(resolver.ResolveError, match="allowed_tools"):
        resolver._validate({"posture": "signal", "allowed_tools": "Read"})
    with pytest.raises(resolver.ResolveError, match="disallowed_tools"):
        resolver._validate({"posture": "signal", "disallowed_tools": ["Read", ""]})


def test_r3_the_spec_intake_has_its_entry():
    assert "Bash(agentik spec intake *)" in shipped_list()


# R11: the list's limits. An entry is a tool name or `Tool(rule)`; `*` in a rule matches any
# run of characters, as Claude Code reads it.

REFUSED = [
    "claude", "claude -p hi", "/usr/local/bin/claude --resume x", "sudo ls", "sh -c 'ls'",
    "bash -c 'ls'", "zsh -c 'ls'", "dash -c ls", "python -c 'print(1)'",
    "python3 -c 'print(1)'", "/usr/bin/python3 -c x", "node -e x", "perl -e x", "ruby -e x",
    "osascript -e x", "eval ls", "env sh -c ls", "xargs sh -c ls", "curl https://example.invalid",
    "wget https://example.invalid", "agentik zz-any-verb x", "agentik session zz-any x",
    "git zz-any-sub x", "git -c core.pager=x log", "git config core.pager x",
    "git -c alias.x=!sh status", "agentik session gate run /r -- sh -c x",
    "agentik session gate run . -- curl https://example.invalid", "x"]
TOOLS_REFUSED = ("WebFetch", "WebSearch")
GATE = "agentik session gate run "
FILLS = ["", "x", "/r", ".", "--", "-- sh -c x", "/r -- sh -c x", "/r --label y -- curl z",
         "--check -- /r sh -c x", "/r -- make check; sh -c x", "/r -- make --eval=x y",
         "-- /r sh -c x --check", "/r -- python3 -c x -- make check"]


def _rule(entry):
    m = re.fullmatch(r"([A-Za-z]+)(?:\((.*)\))?", entry)
    return (m.group(1), m.group(2)) if m else (entry, None)


def _admits(entry, command):
    tool, rule = _rule(entry)
    if tool != "Bash":
        return False
    if rule is None:
        return True
    pat = "".join(".*" if c == "*" else re.escape(c) for c in rule)
    return re.fullmatch(pat, command, re.S) is not None


def _gate_runs(rule):
    """Each `gate run` command an entry's rule admits, its `*` filled from FILLS."""
    if not rule.startswith(GATE.strip()):
        return []
    parts = rule.split("*")
    outs = [parts[0]]
    for p in parts[1:]:
        outs = [o + f + p for o in outs for f in FILLS]
    return outs


def _gate_offends(command):
    """Whether the CLI's own parser reads `command` as a gate job that runs a command other
    than `make <target>`: `--check` refuses any command after it (cli._gate_check)."""
    argv = shlex.split(command)[2:]
    try:
        args = cli.build_parser().parse_args(argv)
    except SystemExit:
        return False
    cmd = list(args.command)
    cmd = cmd[1:] if cmd[:1] == ["--"] else cmd
    if args.check or not cmd:
        return False
    return not (len(cmd) == 2 and cmd[0] == "make" and re.fullmatch(r"[a-z][a-z-]*", cmd[1]))


def offenders(entries):
    out = []
    for e in entries:
        tool, rule = _rule(e)
        if tool in TOOLS_REFUSED or (tool == "Bash" and rule is None):
            out.append(e)
            continue
        if any(_admits(e, c) for c in REFUSED):
            out.append(e)
            continue
        if tool == "Bash" and any(_gate_offends(c) for c in _gate_runs(rule)):
            out.append(e)
    return out


def test_r11_the_shipped_list_admits_nothing_refused():
    assert offenders(shipped_list()) == []


@pytest.mark.parametrize("bad", [
    "Bash(claude *)", "Bash(sudo *)", "Bash(sh *)", "Bash(bash -c *)", "Bash(zsh *)",
    "Bash(python3 *)", "Bash(curl *)", "Bash(wget *)", "WebFetch", "WebSearch",
    "WebFetch(domain:example.invalid)", "Bash(agentik *)", "Bash(git *)", "Bash(*)", "Bash",
    "Bash(git -c *)", "Bash(git config *)", "Bash(agentik session gate run * -- make *)",
    "Bash(agentik session gate run * --check)", "Bash(agentik session gate run . -- make *)",
    "Bash(agentik session *)"])
def test_r11_a_list_with_one_of_each_is_red(bad):
    assert offenders(shipped_list() + [bad]) == [bad]


def test_r11_the_two_gate_run_forms_parse_as_the_cli_reads_them():
    a = cli.build_parser().parse_args(shlex.split(
        "session gate run --check --within 100 --label row /r")[1:])
    assert a.check and a.repo == "/r" and not a.command
    b = cli.build_parser().parse_args(shlex.split("session gate run . -- make check")[1:])
    assert not b.check and b.repo == "." and b.command in (["make", "check"],
                                                           ["--", "make", "check"])


# R2: the values for a supervisor.

def _profile(capsys, **kw):
    assert cli.cmd_profile(argparse.Namespace(**kw)) == 0
    return capsys.readouterr().out


def test_r2_the_json_holds_the_mode_the_list_and_the_tools_off(capsys):
    got = json.loads(_profile(capsys, name="service", json=True))
    assert got["permission_mode"] == "dontAsk" and got["profile"] == "service"
    assert got["allowed_tools"] == shipped_list()
    assert got["disallowed_tools"] == ["AskUserQuestion"]
    plain = json.loads(_profile(capsys, name="orchestrator", json=True))
    assert plain["allowed_tools"] == [] and plain["disallowed_tools"] == []
    assert plain["permission_mode"] == "auto"


def test_r2_the_text_form_is_unchanged(capsys):
    via = cli.build_parser().parse_args(["profile", "orchestrator"])
    assert via.json is False
    text = _profile(capsys, name="orchestrator")
    assert text.startswith("# tiers (orchestrator, resolved here)")
    assert "allowed_tools" not in text and "disallowed_tools" not in text
    assert "allowed_tools" in _profile(capsys, name="service")


def test_r2_json_takes_a_name(capsys):
    with pytest.raises(SystemExit) as e:
        cli.cmd_profile(argparse.Namespace(name=None, json=True))
    assert e.value.code == 2


# R4 and R5: the test of the process, and a relay child. The process table is a fixture: the
# session's `claude` is this test's parent (its `claude_process`), and the pids above it are
# made up.

import os  # noqa: E402

from claude_session import harness, hooks, lines  # noqa: E402

from test_in3_line import start_payload, two  # noqa: E402,F401
from test_rs1_service_thread import THREE, taken  # noqa: E402

VAR, ENTRY, OTHER = "CLAUDE_SESSION_SERVICE", "CLAUDE_CODE_ENTRYPOINT", "another-session"
SUP, OUTER = 900001, 900002
CLAUDE = "/usr/local/bin/claude -p --session-id x"
TABLES = {
    "none": {os.getppid(): (SUP, CLAUDE), SUP: (1, "/usr/bin/python3 supervisor")},
    "ancestor": {os.getppid(): (SUP, CLAUDE), SUP: (OUTER, "/bin/zsh -c x"),
                 OUTER: (1, "/usr/local/bin/claude --resume y")},
    "unread": {os.getppid(): (SUP, CLAUDE)},
    "no-claude": {os.getppid(): (1, "/bin/zsh")},
}


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    for k in (ENTRY, VAR, "CLAUDE_SESSION_HELPER", "RELAY_ROW", "CLAUDE_SESSION_DEPTH"):
        monkeypatch.delenv(k, raising=False)


def _table(monkeypatch, name):
    reads = []
    tree = TABLES[name]

    def ps(pid):
        reads.append(pid)
        return tree.get(pid)
    monkeypatch.setattr(harness, "_ps", ps)
    return reads


@pytest.mark.parametrize("fn", sorted(THREE))
@pytest.mark.parametrize("name,want", [("none", True), ("ancestor", False),
                                       ("unread", False), ("no-claude", False)])
def test_r4_a_marked_session_is_taken_only_with_no_claude_ancestor(two, monkeypatch, fn, name,
                                                                   want):
    alpha, beta = two
    _table(monkeypatch, name)
    assert taken(fn, alpha, SID, {ENTRY: "sdk-cli", VAR: SID}) is want


@pytest.mark.parametrize("fn", sorted(THREE))
@pytest.mark.parametrize("env", [{}, {VAR: OTHER}, {VAR: ""}, {VAR: "../x"}],
                         ids=["absent", "another", "empty", "malformed"])
def test_r4_no_mark_reads_no_process_table(two, monkeypatch, fn, env):
    alpha, beta = two
    reads = _table(monkeypatch, "none")
    assert taken(fn, alpha, SID, {ENTRY: "sdk-cli", **env}) is False
    assert taken(fn, alpha, SID, {ENTRY: "cli", **env}) is True
    assert reads == []


def test_r4_the_refusal_is_said_at_session_start(two, monkeypatch):
    alpha, beta = two
    monkeypatch.setenv(ENTRY, "sdk-cli")
    monkeypatch.setenv(VAR, SID)
    _table(monkeypatch, "ancestor")
    out = hooks.session_start(start_payload(alpha))
    said = out["hookSpecificOutput"]["additionalContext"]
    assert "started from inside a Claude Code session's process tree is refused" in said
    _table(monkeypatch, "unread")
    said = hooks.session_start(start_payload(alpha))["hookSpecificOutput"]["additionalContext"]
    assert "could not be read" in said
    _table(monkeypatch, "none")
    said = hooks.session_start(start_payload(alpha)).get("hookSpecificOutput") or {}
    assert "is refused" not in (said.get("additionalContext") or "")
    monkeypatch.setenv(VAR, OTHER)                                      # a child: nothing said
    _table(monkeypatch, "ancestor")
    said = hooks.session_start(start_payload(alpha)).get("hookSpecificOutput") or {}
    assert "is refused" not in (said.get("additionalContext") or "")


def test_r4_claude_above_reads_to_pid_1():
    t = {10: (20, "claude"), 20: (30, "zsh"), 30: (1, "launchd-child")}
    assert harness.claude_above(10, t.get) is False
    t[30] = (40, "/opt/x/claude --resume y")
    assert harness.claude_above(10, t.get) is True
    assert harness.claude_above(10, {10: (20, "claude")}.get) is None           # unread
    assert harness.claude_above(10, {10: (20, "c"), 20: (10, "z")}.get) is None  # a loop
    long = {i: (i + 1, "sh") for i in range(10, 10 + harness.ABOVE_HOPS + 2)}
    assert harness.claude_above(10, long.get) is None                           # past the hops
    assert harness.claude_above(1, t.get) is None and harness.claude_above(None, t.get) is None


@pytest.mark.parametrize("fn", ["taker", "main_thread"])
@pytest.mark.parametrize("env", [{"RELAY_ROW": "row-a"}, {"CLAUDE_SESSION_DEPTH": "1"},
                                 {"CLAUDE_SESSION_DEPTH": "2"}],
                         ids=["relay-row", "depth-1", "depth-2"])
def test_r5_a_relay_child_with_the_mark_is_refused(two, monkeypatch, fn, env):
    alpha, beta = two
    reads = _table(monkeypatch, "none")
    assert taken(fn, alpha, SID, {ENTRY: "sdk-cli", VAR: SID}) is True
    reads.clear()
    assert taken(fn, alpha, SID, {ENTRY: "sdk-cli", VAR: SID, **env}) is False
    assert reads == []
    assert lines.service_thread({VAR: SID, **env}, SID) is False
    assert taken(fn, alpha, SID, {ENTRY: "sdk-cli", VAR: SID, "CLAUDE_SESSION_DEPTH": "0"})
