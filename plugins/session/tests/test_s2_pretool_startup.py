"""Exercise hook startup only on a private copy with its own home and bytecode."""
import json
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def plugin(tmp_path):
    return shutil.copytree(Path(__file__).resolve().parents[1] / "plugin", tmp_path / "plugin",
                           ignore=shutil.ignore_patterns("__pycache__"))


CLAUDE = ("PreToolUse",)
CODEX = ("hook", "--host", "codex", "PreToolUse")
ALIAS = ("hook", "pre-tool-use", "--host=codex")


def launch(plugin, args, data=None):
    home = plugin.parent
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "XDG_STATE_HOME": str(home / "state"),
           "XDG_CACHE_HOME": str(home / "fixture's cache"), "AGENTIK_PYTHON": sys.executable,
           "CLAUDE_PLUGIN_ROOT": str(plugin)}
    if data is None:
        data = json.dumps({"session_id": "sample", "tool_name": "Read", "cwd": str(home),
                           "tool_input": {"file_path": "payload-private"}})
    exe = "hooks/run" if args == CLAUDE else "bin/agentik-session"
    return subprocess.run([str(plugin / exe), *args], input=data, env=env, cwd=home, text=True,
                          timeout=20, capture_output=True)


def denial(result):
    assert result.returncode == 2
    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse"
    assert out["permissionDecision"] == "deny"
    why = out["permissionDecisionReason"]
    assert "PreToolUse" in why and "denied" in why
    assert result.stderr == why + "\n"
    for word in ("Traceback", "payload-private", "exception-private"):
        assert word not in result.stdout + result.stderr
    return why


def test_manifest_blocks_only_pretooluse(plugin):
    hooks = json.loads((plugin / "hooks/hooks.json").read_text())["hooks"]
    assert hooks["PreToolUse"] == [{"matcher": "*", "hooks": [{
        "type": "command", "command": '"${CLAUDE_PLUGIN_ROOT}/hooks/run" PreToolUse',
        "timeout": 5, "onFailure": "block"}]}]
    for event, groups in hooks.items():
        if event != "PreToolUse":
            assert all("onFailure" not in h for g in groups for h in g["hooks"])


@pytest.mark.parametrize("args", [CLAUDE, CODEX, ALIAS])
def test_first_import_cache_failure(plugin, args):
    assert launch(plugin, ("--version",)).returncode == 0
    cache = plugin.parent / "fixture's cache"
    pyc, = cache.rglob("claude_session/pretool.*.pyc")
    header = pyc.read_bytes()[:16]
    pyc.write_bytes(header)
    reason = denial(launch(plugin, args))
    assert reason.endswith("rm -- " + shlex.quote(str(pyc)))
    assert pyc.read_bytes() == header


@pytest.mark.parametrize("module,args", [
    ("__init__", CLAUDE), ("pretool", CODEX), ("guardproc", ALIAS),
    ("cli", CLAUDE), ("hooks", CODEX), ("harness", CLAUDE), ("codex_hooks", ALIAS)])
def test_import_failure_is_private_and_does_not_guess_a_cache(plugin, module, args):
    (plugin / "lib/claude_session" / (module + ".py")).write_text(
        'raise EOFError("exception-private")\n')
    why = denial(launch(plugin, args))
    assert "cache" not in why and "rm " not in why


def test_startup_denial_needs_no_json_import(plugin):
    (plugin / "lib/json.py").write_text('raise ImportError("exception-private")\n')
    assert "cache" not in denial(launch(plugin, CLAUDE))


def test_other_commands_keep_their_errors(plugin):
    (plugin / "lib/claude_session/pretool.py").write_text('raise ImportError("fixture")\n')
    for args in (("--version",), ("hook", "PostToolUse"), ("hook", "--help", "PreToolUse")):
        r = launch(plugin, args)
        assert (r.returncode, r.stdout) == (1, "")
        assert "ImportError: fixture" in r.stderr


def test_help_and_resume_inspection(plugin):
    assert "usage:" in launch(plugin, ("hook", "--host", "codex", "--help")).stdout
    (plugin / "lib/claude_session/cli.py").write_text('raise AssertionError("unexpected CLI")\n')
    inspected = launch(plugin, ("resume", "--inspect", "--json"))
    assert not inspected.stderr and json.loads(inspected.stdout)["ok"] is True


@pytest.mark.parametrize("args", [CODEX, ALIAS])
def test_codex_guard_and_malformed_input(plugin, args):
    r = launch(plugin, args, "{")
    assert r.returncode == 0 and not r.stderr
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    handler = plugin / "lib/claude_session/codex_hooks.py"
    handler.write_text("""from . import guardproc, pretool
def dispatch(event):
    assert event == "PreToolUse" and guardproc.held() and pretool.END
    return 0
""")
    r = launch(plugin, args)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
