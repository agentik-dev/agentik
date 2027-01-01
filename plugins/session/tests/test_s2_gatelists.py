"""Row s2-live-wiring-gate-lists: the three layers of edit-gate lists, the file tools' check and
`gates write` live in `gatelists`, a module that imports no shell parser.

R1: the move, `instructionguard` importing every moved name, so each caller keeps working.
R2 (O3-B4): with `instructionguard`, `shellreader` and `lineguard` blocked in a child process,
`gatelists.file_check` still reads the owner's list, a folder's list and a checkout's list.
R3: `instructionguard.check` answers a file tool's call by `gatelists.file_check`.
Q5 (the owner, update 19): a fault at any step of either denies Edit, Write, MultiEdit and Bash,
named, by the hook."""
from __future__ import annotations

import ast
import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from claude_session import gatelists, hooks, instructionguard
from test_g2b_gates import (TOOLS, _bash, _decision, _lists, _listed, _log, _payload,  # noqa: F401
                            box)

LIB = Path(__file__).resolve().parents[1] / "plugin" / "lib"
SRC = LIB / "claude_session" / "gatelists.py"
PARSERS = {"lineguard", "shellreader", "instructionguard"}
MOVED = (
    # the constants the lists, the file tools' check and the lane's write read
    "TOOLS", "FAILS_CLOSED", "SKILL", "REASON", "PLACE_REASON", "LIST", "REPO_LIST", "LIST_CAP", "OVER",
    "OVER_NOTE", "UNREAD_NOTE", "_PC_CASE_SENSITIVE", "_GLOB", "MAIN_LABEL", "FORCE_WALL",
    # the three layers' readers
    "user_dir", "_lines_of", "_read_list", "past_cap", "_relative", "_rel_lines", "repo_lines",
    "main_lines", "_user_raw", "user_lines", "_top", "_worktree_top", "_walk", "_tops", "_real",
    "_segments", "_match", "_inside", "_homes", "_in_home", "_same", "_holds_list", "_governed",
    "folder_lists", "_list_folders", "_folder_list_at", "_folder_list_of", "lists_out_of_force",
    # `gated` and its helpers, and what the file tools' check reads
    "_gated_form", "_case_blind", "_gate", "gated", "_over_note", "_places_git", "_target",
    # the lane's write, the listing and the count
    "_BEGIN", "_END", "_LINE_ENDS", "_control", "lane_hash", "_blocks", "_is_list", "_CONTROL",
    "_placed", "_list_kind", "_linked_part", "_refused_line", "_grammar", "_read_target",
    "gates_write", "listing", "count_here")


def _gatelists():
    return importlib.import_module("claude_session.gatelists")


# ---- R1: the move ---------------------------------------------------------------------------

def test_gatelists_imports_no_parser():
    tree = ast.parse(SRC.read_text())
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[-1] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            if n.module:
                mods.add(n.module.split(".")[-1])
            if n.level:                   # `from . import x`: each name is a module
                mods |= {a.name for a in n.names}
    assert not (PARSERS & mods), PARSERS & mods
    assert mods, "the scan read no import"


def test_moved_names_are_one_object():
    gl = _gatelists()
    for name in MOVED:
        assert getattr(instructionguard, name) is getattr(gl, name), name
    tree = ast.parse(SRC.read_text())
    defined = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    ig_tree = ast.parse(Path(instructionguard.__file__).read_text())
    left = {n.name for n in ig_tree.body if isinstance(n, ast.FunctionDef)}
    assert not (defined & left), defined & left      # each moved definition is in one file


def test_gatelists_keeps_the_guards_source_rules():
    """What `test_g2b_gates` holds of the guard's source holds of the moved code: no `ask`, no
    process, no knob read from the environment."""
    src = SRC.read_text()
    assert '"ask"' not in src and "'ask'" not in src
    tree = ast.parse(src)
    mods = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
            for a in n.names} | {n.module for n in ast.walk(tree)
                                 if isinstance(n, ast.ImportFrom) and n.module}
    assert not ({"subprocess", "ctypes", "harness"} & mods), mods
    caps = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
            and isinstance(n.value, str) and re.fullmatch(r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)*", n.value)}
    assert caps <= {"HOME", "CLAUDE_CONFIG_DIR"}, caps
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                and n.attr in ("environ", "environb")]


# ---- R2: O3-B4, the outer layers keep a reader with no parser loaded ------------------------

CHILD = """
import json, sys
for name in ("claude_session.instructionguard", "claude_session.shellreader",
             "claude_session.lineguard"):
    sys.modules[name] = None              # an import of it raises ImportError
from claude_session import gatelists
env, calls = json.loads(sys.argv[1])
out = [gatelists.file_check(p, env) for p in calls]
for name in ("claude_session.instructionguard", "claude_session.shellreader",
             "claude_session.lineguard"):
    assert sys.modules[name] is None, name
print(json.dumps(out))
"""


def _layers(tmp_path):
    """A fixture home with the owner's list, a folder's list inside it, and a checkout's list."""
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "edit-gates").write_text("~/.claude/CLAUDE.md\n~/.claude/settings.json\n")
    work = home / "work"
    (work / ".claude").mkdir(parents=True)
    (work / ".claude" / "edit-gates").write_text("CLAUDE.md\n")
    repo = tmp_path / "code" / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".claude").mkdir()
    (repo / ".claude" / "edit-gates").write_text("AGENTS.md\ndocs/**\n")
    env = {"HOME": str(home), "XDG_STATE_HOME": str(tmp_path / "state"), "PATH": "/usr/bin:/bin"}
    return home, work, repo, env


def _child(env, calls) -> list:
    run_env = {"HOME": env["HOME"], "PATH": "/usr/bin:/bin", "PYTHONPATH": str(LIB),
               "PYTHONDONTWRITEBYTECODE": "1"}
    got = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r)\n"
                          % str(LIB) + CHILD, json.dumps([env, calls])],
                         capture_output=True, text=True, timeout=60, env=run_env, cwd=env["HOME"])
    assert got.returncode == 0, got.stderr
    return json.loads(got.stdout)


def _denied(answer, path):
    h = answer.get("hookSpecificOutput") or {}
    assert h.get("permissionDecision") == "deny", (path, answer)
    assert "`" + os.path.normpath(str(path)) + "`" in h.get("permissionDecisionReason", "")


def test_owner_list_denies_without_parsers(tmp_path):
    home, _work, _repo, env = _layers(tmp_path)
    targets = [("Edit", home / ".claude" / "CLAUDE.md"),
               ("Write", home / ".claude" / "settings.json")]
    answers = _child(env, [_payload(tool, p) for tool, p in targets])
    for (_tool, p), answer in zip(targets, answers):
        _denied(answer, p)


def test_folder_list_denies_without_parsers(tmp_path):
    _home, work, _repo, env = _layers(tmp_path)
    targets = [("Edit", work / "CLAUDE.md"), ("Write", work / ".claude" / "edit-gates")]
    answers = _child(env, [_payload(tool, p) for tool, p in targets])
    for (_tool, p), answer in zip(targets, answers):
        _denied(answer, p)


def test_checkout_list_denies_without_parsers(tmp_path):
    _home, _work, repo, env = _layers(tmp_path)
    targets = [("Edit", repo / "AGENTS.md"), ("MultiEdit", repo / "docs" / "a.md"),
               ("NotebookEdit", repo / ".claude" / "edit-gates")]
    answers = _child(env, [_payload(tool, p) for tool, p in targets])
    for (_tool, p), answer in zip(targets, answers):
        _denied(answer, p)


def test_unlisted_file_allowed(tmp_path):
    home, work, repo, env = _layers(tmp_path)
    targets = [home / "notes.md", work / "README.md", repo / "README.md", home / ".claude" / "x.md"]
    assert _child(env, [_payload("Edit", p) for p in targets]) == [{}] * len(targets)


# ---- R3: `check` delegates a file tool's call -----------------------------------------------

def test_check_file_tool_equals_file_check(box, monkeypatch):
    gl = _gatelists()
    paths = _listed(box) + _lists(box) + [
        box.repo / "notes.md", box.tree / "escape.md", box.repo / "abs.md",
        box.wt / "AGENTS.md", box.home / "relative.md", box.tmp / "nowhere" / "CLAUDE.md",
        box.home / ".git" / "config",                     # eg1 R9: a listed folder's `.git`
        box.repo / "claude.MD"]                           # a case variant
    calls = [_payload(tool, p) for tool in TOOLS for p in paths]
    calls += [_payload("Edit", "CLAUDE.md", cwd=box.repo), _payload("Write", "x.md", cwd="rel")]
    for bad in (None, "", 7, ["a"], "x\0y"):
        p = _payload("Write", "/x")
        p["tool_input"]["file_path"] = bad
        calls.append(p)
    p = _payload("Edit", "/x")
    p["tool_input"] = "not a dict"
    calls.append(p)
    denied = 0
    for pay in calls:
        want = instructionguard.check(pay, box.env)
        assert gl.file_check(pay, box.env) == want, pay
        denied += bool(want)
    assert denied >= len(TOOLS) * (len(_listed(box)) + len(_lists(box)))
    (box.wt / ".claude" / "edit-gates").write_text("x\n" * (instructionguard.LIST_CAP // 2 + 1))
    for pay in (_payload("Edit", box.wt / "x.md"), _payload("Edit", box.wt / "y" / "z.md")):
        want = instructionguard.check(pay, box.env)
        assert "past the lists' cap" in want["hookSpecificOutput"]["permissionDecisionReason"]
        assert gl.file_check(pay, box.env) == want
    assert gl.file_check(_bash_payload(box), box.env) == {}      # a Bash call is no file tool's
    seen = []                             # the answer is file_check's, the log check's
    monkeypatch.setattr(instructionguard, "file_check",
                        lambda p, e, log=None: seen.append(log) or {"from": "file_check"})
    for tool in TOOLS:
        assert instructionguard.check(_payload(tool, box.repo / "x.md"), box.env) == {
            "from": "file_check"}
    assert instructionguard.check(_bash_payload(box), box.env)["hookSpecificOutput"]
    assert seen == [instructionguard.log] * len(TOOLS)


# ---- Q5 of update 19: a fault at any step denies the four tools, named ----------------------

class Planted(Exception):
    """The class a planted step raises, so the denial must name it."""


def _nth(real, n):
    """`real`, raising Planted at its call number `n` and answering as itself before it."""
    calls = []

    def step(*a, **k):
        calls.append(a)
        if len(calls) == n:
            raise Planted("planted")
        return real(*a, **k)
    step.calls = calls
    return step


class _Text:
    """A reason whose `format` raises."""

    def format(self, **k):
        raise Planted("planted")


FILE_STEPS = (("_target", 1), ("_places_git", 1), ("gated", 1), ("_places_git", 2),
              ("_over_note", 1))
BASH_STEPS = (("_bash_gated", 1), ("_places_git", 1), ("_over_note", 1))
FILE_TOOLS = ("Edit", "Write", "MultiEdit")


def _call(box, tool):
    """A call on a listed file: with no fault it is denied by the list, by its own reason."""
    return _bash_payload(box) if tool == "Bash" else _payload(tool, box.repo / "CLAUDE.md")


def _refused_by_name(out, tool):
    d, reason = _decision(out)
    assert d == "deny", out
    assert reason.startswith(f"agentik-session: {tool} denied: the guard instructionguard.check "
                             "failed (Planted) and fails closed."), reason


def test_q5_fails_closed_is_the_hooks_one_set():
    assert gatelists.FAILS_CLOSED is hooks.FAILS_CLOSED
    assert gatelists.FAILS_CLOSED == {*gatelists.TOOLS, *gatelists.SPAWNING_TOOLS}


@pytest.mark.parametrize("tool,name,n", [(t, *s) for t in FILE_TOOLS for s in FILE_STEPS]
                         + [("Bash", *s) for s in BASH_STEPS])
def test_q5_a_fault_at_each_step_denies_named(box, monkeypatch, tool, name, n):
    pay, mod = _call(box, tool), instructionguard if tool == "Bash" else gatelists
    assert "is gated" in _decision(hooks.pre_tool_use(pay, box.env))[1]       # the control
    before = len(_log(box))
    step = _nth(getattr(mod, name), n)
    monkeypatch.setattr(mod, name, step)
    _refused_by_name(hooks.pre_tool_use(pay, box.env), tool)
    assert len(step.calls) == n                                 # the planted call was reached
    rows = _log(box)[before:]
    assert [r["why"] for r in rows if r["decision"] == "open"] == ["Planted"], rows
    if tool != "Bash":                                          # and with no hook, no log
        step.calls.clear()
        with pytest.raises(Planted):
            gatelists.file_check(pay, box.env)


@pytest.mark.parametrize("tool", FILE_TOOLS + ("Bash",))
def test_q5_a_fault_in_the_reason_the_log_or_the_delegate_denies_named(box, monkeypatch, tool):
    pay, mod = _call(box, tool), instructionguard if tool == "Bash" else gatelists
    with monkeypatch.context() as m:
        m.setattr(mod, "REASON", _Text())
        _refused_by_name(hooks.pre_tool_use(pay, box.env), tool)
    with monkeypatch.context() as m:                            # the `deny` line, then the `open`
        m.setattr(instructionguard, "log", _nth(instructionguard.log, 1))
        _refused_by_name(hooks.pre_tool_use(pay, box.env), tool)
    if tool != "Bash":
        with monkeypatch.context() as m:                        # the line for no target
            m.setattr(instructionguard, "log", _nth(instructionguard.log, 1))
            _refused_by_name(hooks.pre_tool_use(_payload(tool, ""), box.env), tool)
        with monkeypatch.context() as m:
            m.setattr(instructionguard, "file_check", _nth(gatelists.file_check, 1))
            _refused_by_name(hooks.pre_tool_use(pay, box.env), tool)


@pytest.mark.parametrize("name,n", FILE_STEPS)
def test_q5_a_fault_on_notebookedit_denies_named(box, monkeypatch, name, n):
    pay = _payload("NotebookEdit", box.repo / "CLAUDE.md")
    assert "is gated" in _decision(hooks.pre_tool_use(pay, box.env))[1]
    monkeypatch.setattr(gatelists, name, _nth(getattr(gatelists, name), n))
    _refused_by_name(hooks.pre_tool_use(pay, box.env), "NotebookEdit")
    assert _log(box)[-1]["decision"] == "open" and _log(box)[-1]["why"] == "Planted"


def _bash_payload(box):
    return _bash("echo x >> CLAUDE.md", box.repo)
