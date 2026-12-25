"""Row s2-pretool-cold-cache: a PreToolUse hook writes no bytecode, and every other event does.

Writing a cold cache took a PreToolUse hook past its deadline, so the call was denied. Each case
runs a copy of the plugin's own files through the real `hooks/run` shim, with an empty cache
folder, under a temporary home and state folder. No case asserts a time: the copy's hooks.json
declares a timeout no load reaches, and the cases read the answer and the cache folder.

The interpreter caches its own startup modules before the runner's first line, which no runner can
stop, so "nothing written" is: nothing but what the same interpreter writes for `pass`.
"""
import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CODEX = ROOT.parent / "harness" / "plugin" / "lib" / "agentik_harness" / "codex.py"
FLOOR = "/usr/bin/python3"
WALL = 600                  # seconds: the copy's declared timeout, far past any run here
GATED = "GATED.md"
# The copy's runner logs, as JSON lines: each `.pyc` opened to be written, each process started,
# and each import with the process it is in. The forked guard inherits the hook.
TRACE = '''import os, sys
def _trace(event, args):
    row = None
    if event == "open" and isinstance(args[0], str) and ".pyc" in args[0] and (args[2] or 0) & os.O_CREAT:
        row = ["wrote", os.getpid(), args[0]]
    elif event in ("subprocess.Popen", "os.exec", "os.posix_spawn"):
        row = ["started", os.getpid(), [os.fsdecode(a) for a in args[1]]]
    elif event == "os.system":
        row = ["started", os.getpid(), ["sh", str(args[0])]]
    elif event == "import":
        row = ["import", os.getpid(), args[0]]
    if row:
        os.write(_log, (json.dumps(row) + "\\n").encode())
if "FIXTURE_LOG" in os.environ:
    import json
    _log = os.open(os.environ["FIXTURE_LOG"], os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    sys.addaudithook(_trace)
'''
# One guard of the copy starts a Python process on request: what the trace must be able to see.
CHILD = '''

if os.environ.get("FIXTURE_CHILD"):
    def _fixture_child(*a, **k):
        subprocess.run([sys.executable, "-I", "-c", "pass"], stdin=subprocess.DEVNULL)
    lineguard.check = _fixture_child
'''

pytestmark = pytest.mark.skipif(not os.access(FLOOR, os.X_OK), reason="no %s here" % FLOOR)


@pytest.fixture(scope="module")
def plugin(tmp_path_factory):
    to = tmp_path_factory.mktemp("s2-pretool-cold-cache") / "plugin"
    shutil.copytree(ROOT / "plugin", to, ignore=shutil.ignore_patterns("__pycache__"))
    declared = to / "hooks" / "hooks.json"
    doc = json.loads(declared.read_text())
    for groups in doc["hooks"].values():
        for group in groups:
            for hook in group["hooks"]:
                hook["timeout"] = WALL
    declared.write_text(json.dumps(doc))
    runner = to / "lib" / "agentik-session"
    runner.write_text(TRACE + runner.read_text())
    code = to / "lib" / "claude_session" / "hooks.py"
    code.write_text(code.read_text() + CHILD)
    return to


class Box:
    def __init__(self, t, plugin):
        self.t, self.plugin, self.log = t, plugin, t / "log"
        self.cache = t / "cache"
        self.repo = t / "repo"
        (t / "home").mkdir()
        (self.repo / ".claude").mkdir(parents=True)
        (self.repo / ".claude" / "edit-gates").write_text(GATED + "\n")
        (self.repo / GATED).write_text("x\n")
        subprocess.run(["git", "init", "-q", str(self.repo)], env=self.env(), check=True)

    def env(self, cache=None, **extra):
        return {"HOME": str(self.t / "home"), "PATH": "/usr/bin:/bin",
                "XDG_CACHE_HOME": str(cache or self.cache), "XDG_STATE_HOME": str(self.t / "state"),
                "XDG_CONFIG_HOME": str(self.t / "config"), "GIT_CONFIG_NOSYSTEM": "1",
                "CLAUDE_PLUGIN_ROOT": str(self.plugin), **extra}

    def hook(self, event, tool="Read", given=None, **extra):
        payload = {"session_id": "sess-cold", "cwd": str(self.repo), "hook_event_name": event}
        if event != "SessionStart":
            payload.update(tool_name=tool, tool_use_id="t1",
                           tool_input=given or {"file_path": str(self.repo / "a.txt")})
        return subprocess.run([str(self.plugin / "hooks" / "run"), event], text=True,
                              input=json.dumps(payload), capture_output=True, cwd=self.repo,
                              env=self.env(**extra), timeout=WALL)

    def codex(self, event, tool="Bash", given=None, **extra):
        """The hook as the Codex host starts it: the command text harness renders, by a shell."""
        text = runpy.run_path(str(CODEX))["command"](self.plugin / "bin" / "agentik-session", event)
        return self.start(["/bin/sh", "-c", text], event, tool, given or {"command": "true"}, **extra)

    def launch(self, words, tool, given, **extra):
        """A PreToolUse hook by the plugin's launcher, `words` its command line."""
        return self.start([str(self.plugin / "bin" / "agentik-session"), *words], "PreToolUse",
                          tool, given, **extra)

    def start(self, argv, event, tool, given, **extra):
        payload = {"session_id": "sess-cold", "cwd": str(self.repo), "hook_event_name": event}
        if event != "SessionStart":
            payload.update(tool_name=tool, tool_use_id="t1", tool_input=given)
        return subprocess.run(argv, text=True, input=json.dumps(payload), capture_output=True,
                              cwd=self.repo, env=self.env(**extra), timeout=WALL)

    def cached(self, cache=None):
        """{path under the cache folder: (bytes, mtime)} of every file there."""
        top = cache or self.cache
        return {str(p.relative_to(top)): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in top.rglob("*") if p.is_file()}

    def startup(self, py):
        """What `py` caches before a script's first line, asked of it with the launcher's flags."""
        cache = self.t / "startup"
        subprocess.run([py, "-I", "-X", "pycache_prefix=%s/agentik/pycache" % cache, "-c", "pass"],
                       env=self.env(cache), check=True)
        return set(self.cached(cache))

    def traced(self):
        rows = [json.loads(x) for x in self.log.read_text().splitlines()]
        return {kind: [r[1:] for r in rows if r[0] == kind] for kind in ("wrote", "started", "import")}


@pytest.fixture
def box(tmp_path, plugin):
    return Box(tmp_path, plugin)


def of_the_plugin(names):
    return [n for n in names if "claude_session" in n.split(os.sep)]


CALLS = {
    "read": ("Read", None, None),
    "edit of a gated file": ("Edit", {"file_path": GATED, "old_string": "x", "new_string": "y"},
                             "is gated"),
    "workflow": ("Workflow", {"name": "x"}, "Workflow denied: this suite runs no workflows"),
}


@pytest.mark.parametrize("py", sorted({FLOOR, sys.executable}))
@pytest.mark.parametrize("call", sorted(CALLS))
def test_a1_a_cold_pretooluse_gives_the_guards_answer_and_writes_no_bytecode(box, call, py):
    tool, given, words = CALLS[call]
    r = box.hook("PreToolUse", tool, given, AGENTIK_PYTHON=py)
    assert "deadline" not in r.stdout + r.stderr
    if words is None:
        assert (r.returncode, r.stdout, r.stderr) == (0, "{}\n", "")
    else:
        hso = json.loads(r.stdout)["hookSpecificOutput"]
        assert hso["permissionDecision"] == "deny"
        assert words in hso["permissionDecisionReason"]
    assert set(box.cached()) - box.startup(py) == set()


def test_a2_session_start_warms_the_cache_and_a_pretooluse_leaves_it_as_it_is(box):
    assert box.hook("SessionStart").returncode == 0
    warm = box.cached()
    assert of_the_plugin(warm)
    assert box.hook("PreToolUse", "Bash", {"command": "true"}).returncode == 0
    assert box.cached() == warm


def test_a2_a_posttooluse_and_a_verb_still_write_the_cache(box):
    assert box.hook("PostToolUse").returncode == 0
    assert of_the_plugin(box.cached())
    shutil.rmtree(box.cache)
    subprocess.run([str(box.plugin / "bin" / "agentik-session"), "--version"], env=box.env(),
                   cwd=box.repo, check=True, capture_output=True)
    assert of_the_plugin(box.cached())


def pythons(started):
    """The Python processes among `started` that may write bytecode."""
    return [argv for _, argv in started
            if os.path.basename(argv[0]).lower().startswith(("python", "agentik")) and "-B" not in argv]


def test_a3_no_python_process_of_a_pretooluse_writes_bytecode(box):
    """The runner's process and the forked guard write none; and no other Python process is
    started for these calls, unless it is told `-B`."""
    for tool, given in [("Bash", {"command": c}) for c in (
            "true", "git push origin main", "git worktree add ../w", "make check")] + [
            ("Agent", {"prompt": "x", "subagent_type": "Explore", "model": "opus"}),
            ("Edit", CALLS["edit of a gated file"][1])]:
        shutil.rmtree(box.cache, ignore_errors=True)
        box.hook("PreToolUse", tool, given, FIXTURE_LOG=str(box.log))
        got = box.traced()
        assert len({pid for pid, _ in got["import"]}) == 2, "the runner's process and its guard"
        assert got["wrote"] == []
        assert pythons(got["started"]) == []
        box.log.unlink()


def test_a3_the_trace_sees_a_write_and_a_python_child(box):
    """The control of the case above."""
    box.hook("PostToolUse", FIXTURE_LOG=str(box.log))
    assert of_the_plugin(p for _, p in box.traced()["wrote"])
    box.log.unlink()
    box.hook("PreToolUse", "Bash", {"command": "true"}, FIXTURE_LOG=str(box.log), FIXTURE_CHILD="1")
    assert len(pythons(box.traced()["started"])) == 1


ALLOWED = ("Bash", {"command": "true"})
EDIT = ("Edit", CALLS["edit of a gated file"][1])
PATCH = ("apply_patch", {"command": "*** Begin Patch\n*** Update File: %s\n@@\n-x\n+y\n"
                                    "*** End Patch" % GATED})
# The other command lines of a PreToolUse hook, each with a call the guards deny and what an
# allowed call prints. The first is the text harness renders for the Codex host.
RENDERED = "the Codex host's"
LINES = {
    RENDERED: (PATCH, ""),
    "hook --host codex PreToolUse": (PATCH, ""),
    "hook --host codex pre-tool-use": (PATCH, ""),
    "hook PreToolUse --host codex": (PATCH, ""),
    "hook pre-tool-use --host=codex": (PATCH, ""),
    "hook --host=codex PreToolUse": (PATCH, ""),
    "hook --host claude PreToolUse": (EDIT, "{}\n"),
    "hook pre-tool-use": (EDIT, "{}\n"),
}


@pytest.mark.parametrize("py", sorted({FLOOR, sys.executable}))
@pytest.mark.parametrize("line", sorted(LINES))
def test_a7_a8_every_command_line_of_a_cold_pretooluse_writes_no_bytecode(box, line, py):
    denied, nothing = LINES[line]
    for call in (ALLOWED, denied):
        shutil.rmtree(box.cache, ignore_errors=True)
        if line == RENDERED:
            r = box.codex("PreToolUse", *call, AGENTIK_PYTHON=py)
        else:
            r = box.launch(line.split(), *call, AGENTIK_PYTHON=py)
        assert (r.returncode, r.stderr) == (0, "")
        if call is ALLOWED:
            assert r.stdout == nothing
        else:
            hso = json.loads(r.stdout)["hookSpecificOutput"]
            assert hso["permissionDecision"] == "deny"
            assert CALLS["edit of a gated file"][2] in hso["permissionDecisionReason"]
        assert set(box.cached()) - box.startup(py) == set()


def test_a7_no_python_process_of_a_codex_pretooluse_writes_bytecode(box):
    for call in (ALLOWED, PATCH):
        shutil.rmtree(box.cache, ignore_errors=True)
        box.codex("PreToolUse", *call, FIXTURE_LOG=str(box.log))
        got = box.traced()
        assert len({pid for pid, _ in got["import"]}) == 2, "the runner's process and its guard"
        assert got["wrote"] == []
        assert pythons(got["started"]) == []
        box.log.unlink()


@pytest.mark.parametrize("event", ["SessionStart", "PostToolUse"])
def test_a9_another_codex_event_warms_the_cache_and_a_pretooluse_leaves_it_as_it_is(box, event):
    assert box.codex(event).returncode == 0
    warm = box.cached()
    assert of_the_plugin(warm)
    assert box.codex("PreToolUse").returncode == 0
    assert box.cached() == warm
