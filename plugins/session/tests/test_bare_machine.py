"""Packet sc2: the plugin on a bare machine, the switch, state across versions, mixed versions.

Each test takes `git archive HEAD plugin`, the whole plugin, into a temp home, and runs it with
the env exactly HOME, PATH=/usr/bin:/bin, CLAUDE_PLUGIN_ROOT and CLAUDE_PLUGIN_DATA. The previous
tree is PIN, alpha.37, read from git. Nothing here reaches the real home: HOME is always $T.
"""
import ast
import importlib
import importlib.machinery
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "plugin" / "lib"
PROOF = ROOT / "scripts" / "bare-proof"
FLOOR = "/usr/bin/python3"
PIN = "970fff9"
EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
          "PostToolBatch", "PreCompact", "Stop", "StopFailure", "SessionEnd")
SWALLOWED = ("Stop", "StopFailure", "PostToolUseFailure", "PostToolBatch")
RUNS_P = sys.version_info >= (3, 11)    # the previous launcher's -P; sc3 moved the new one off it
SWITCH = (".config", "agentik", "hooks-follow-launcher")
LAUNCHER = (".local", "bin", "agentik-session")
FUTURE = "zz_future"

pytestmark = pytest.mark.skipif(not os.access(FLOOR, os.X_OK), reason="no %s here" % FLOOR)


def _git(*argv, **kw):
    return subprocess.run(["git", *argv], cwd=ROOT, check=True, capture_output=True, **kw)


def _archive(rev, tree, dest, strip=0):
    # Run from the git top: from ROOT git narrows the archive to ROOT's folder, which an old
    # commit lacks. The component's root in `rev` is ROOT's folder where `rev` holds it (HEAD),
    # else `rev`'s top (an old commit, before the component moved one level down).
    dest.mkdir(parents=True, exist_ok=True)
    top = _git("rev-parse", "--show-toplevel", text=True).stdout.strip()
    prefix = _git("rev-parse", "--show-prefix", text=True).stdout.strip().rstrip("/")
    here = prefix and subprocess.run(["git", "cat-file", "-e", "%s:%s" % (rev, prefix)],
                                     cwd=top, capture_output=True).returncode == 0
    tar = subprocess.run(["git", "archive", "%s:%s" % (rev, prefix) if here else rev, tree],
                         cwd=top, check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "--strip-components", str(strip), "-C", str(dest)], input=tar,
                   check=True)


def _exe(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


class Box:
    """A temp home holding the plugin as a marketplace would, and a temp git repo as the cwd."""

    def __init__(self, t):
        self.t = t
        self.plugin = t / ".claude" / "plugins" / "cache" / "agentik" / "session" / "v"
        _archive("HEAD", "plugin", self.plugin, 1)
        self.data = t / ".claude" / "plugins" / "data" / "session-agentik"
        self.data.mkdir(parents=True)
        self.repo = t / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True, env=self.env())
        self.switch = t.joinpath(*SWITCH)
        self.launcher = t.joinpath(*LAUNCHER)
        self.marker = t / "marker"
        self.script = t / "transcript.jsonl"
        self.script.write_bytes((ROOT / "tests/fixtures/meter/under-80.jsonl").read_bytes())

    def env(self, **extra):
        return {"HOME": str(self.t), "PATH": "/usr/bin:/bin", "CLAUDE_PLUGIN_ROOT": str(self.plugin),
                "CLAUDE_PLUGIN_DATA": str(self.data), **extra}

    def payload(self, event, sid="sess-bare", **over):
        return {"session_id": sid, "transcript_path": str(self.script), "cwd": str(self.repo),
                "hook_event_name": event, "permission_mode": "default", "tool_name": "Bash",
                "tool_input": {"command": "true"}, "tool_use_id": "t1", **over}

    def hook(self, event, shim=None, env=None, **over):
        return subprocess.run([str(shim or self.plugin / "hooks" / "run"), event],
                              input=json.dumps(self.payload(event, **over)), text=True,
                              capture_output=True, cwd=self.repo, env=env or self.env(), timeout=60)

    def tool(self, *argv, stdin="", env=None):
        return subprocess.run([str(self.plugin / "bin" / "agentik-session"), *argv], input=stdin,
                              text=True, capture_output=True, cwd=self.repo, env=env or self.env(),
                              timeout=60)

    def decoy(self):
        _exe(self.launcher, '#!/bin/sh\ncat >/dev/null\necho "$2" >> "%s"\necho "{}"\nexit 2\n'
             % self.marker)

    def marks(self):
        return self.marker.read_text().split() if self.marker.exists() else []

    def on(self):
        self.switch.parent.mkdir(parents=True, exist_ok=True)
        self.switch.write_text("")


@pytest.fixture
def box(tmp_path):
    t = tmp_path / "t"
    t.mkdir()
    return Box(t)


# ---- the proof, in the suite (ruling 8) ------------------------------------------------

@pytest.mark.skipif(sys.version_info < (3, 10), reason="one run, under .venv: the proof runs the floor itself")
def test_the_bare_machine_proof_on_the_moved_tree(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    argv = [str(PROOF), "--transcript", str(ROOT / "tests/fixtures/meter/under-80.jsonl")]
    r = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    fails = [ln for ln in r.stdout.splitlines() if ln.startswith("FAIL")]
    if fails and all(ln.split()[1] == "latency" for ln in fails):
        # A load on this shared Mac, or the bar? Once more; twice is a stop (design/04 §8).
        r = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and r.stdout.splitlines()[-1] == "bare-proof: go", r.stdout + r.stderr


def test_the_shipped_runner_order_and_archive_bits(box):
    # Design/04's runner now handles failure of the very first package import.
    # Test its order and the bundle path directly. test_s2_pretool_startup covers failure.
    text = (box.plugin / "lib" / "agentik-session").read_text()
    steps = ("began = time.monotonic()", "sys.dont_write_bytecode",
             "sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))",
             "from claude_session import pretool", "pretool.main(began)",
             'sys.path.insert(1, os.path.join(sys.path[0], "_vendor"))',
             "from claude_session.entry import main", "raise SystemExit(main())")
    positions = [text.index(step) for step in steps]
    assert positions == sorted(positions)
    for rel in ("hooks/run", "bin/agentik-session", "bin/agentik", "scripts/record"):
        assert (box.plugin / rel).stat().st_mode & stat.S_IXUSR, rel
    assert (box.plugin / "bin" / "agentik").read_bytes() == (ROOT / "scripts" / "agentik").read_bytes()
    assert (box.plugin / "scripts" / "record").read_text().startswith("#!/usr/bin/python3\n")
    assert box.tool("--version").stdout.split()[-1] == \
        json.loads((box.plugin / ".claude-plugin" / "plugin.json").read_text())["version"]


def test_no_python_a_hook_exits_0_and_says_so_at_start_other_verbs_exit_3(box, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    gone = box.env(AGENTIK_PYTHON="/nowhere/python3", PATH=str(empty))
    argv = ["/bin/sh", str(box.plugin / "bin" / "agentik-session")]
    run = lambda *a: subprocess.run([*argv, *a], env=gone, capture_output=True, text=True,
                                    timeout=20)
    assert "no python3" in json.loads(run("hook", "SessionStart").stdout)["systemMessage"]
    assert (run("hook", "PostToolUse").returncode, run("hook", "PostToolUse").stdout) == (0, "")
    for event in ("PreToolUse", "pre-tool-use"):
        r = run("hook", event)
        assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert run("status").returncode == 3


def _damage(box, how):
    runner = box.plugin / "lib" / "agentik-session"
    if how == "no runner":
        runner.unlink()
    elif how == "no lib":
        shutil.rmtree(str(box.plugin / "lib"))
    elif how == "a directory at the runner":
        runner.unlink()
        runner.mkdir()
    else:
        runner.chmod(0)


DAMAGES = ("no runner", "no lib", "a directory at the runner", "an unreadable runner")


@pytest.mark.parametrize("how", DAMAGES)
def test_a_damaged_plugin_denies_a_guarded_call_and_says_so(box, how):
    """Python's "can't open file" exits 2, a block from PreToolUse, on every tool call. The
    launcher answers before that: a guarded tool's call alone is denied, at exit 0, and no other
    event has an exit of its own (row s2-spawn-payload-fail-closed R4)."""
    _damage(box, how)
    for event in EVENTS:
        r = box.tool("hook", event, stdin=json.dumps(box.payload(event)))
        assert (r.returncode, r.stderr) == (0, ""), (event, r.stderr)
        if event == "SessionStart":
            said = "no names" if how == "no lib" else "no runner"
            assert said in json.loads(r.stdout)["systemMessage"]
        elif event == "PreToolUse":
            assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
            passed = box.hook(event, tool_name="Read", tool_input={"file_path": "x"})
            assert (passed.returncode, passed.stdout, passed.stderr) == (0, "", "")
        else:
            assert r.stdout == "", event
        s = box.hook(event)
        assert (s.returncode, s.stderr) == (0, ""), (event, s.stderr)
        assert s.stdout == (r.stdout if event not in SWALLOWED else ""), event


@pytest.mark.parametrize("how", DAMAGES)
@pytest.mark.parametrize("verb", (("status",), ("--version",), ("doctor",), ("gate", "status")))
def test_a_damaged_plugin_other_verbs_exit_3_with_recovery(box, how, verb):
    _damage(box, how)
    r = box.tool(*verb)
    assert (r.returncode, r.stdout) == (3, "")
    missing = "lib/agentik-tool.conf" if how == "no lib" else "runner lib/agentik-session"
    assert r.stderr.splitlines() == [
        f"x agentik-session     cannot read {missing}",
        "  changed     nothing ran",
        "  next        reinstall the plugin",
    ]


def _not_python(box, kind):
    if kind == "exits 2":
        path = box.t / "bad" / "python3"
        _exe(path, "#!/bin/sh\nexit 2\n")
    elif kind == "no interpreter it can start":
        path = box.t / "bad" / "python3"
        _exe(path, "#!/nowhere/python\n")
    else:
        path = kind
    return box.env(AGENTIK_PYTHON=str(path))


def test_a_directory_at_the_plugins_launcher_is_no_launcher(box):
    launcher = box.plugin / "bin" / "agentik-session"
    launcher.unlink()
    launcher.mkdir()
    for event in EVENTS:
        assert box.hook(event).returncode == 0, event


@pytest.mark.parametrize("kind", ["/usr/bin/grep", "exits 2", "no interpreter it can start"])
def test_a_bad_interpreter_never_blocks_a_hook(box, kind):
    env = _not_python(box, kind)
    for event in EVENTS:
        r = box.hook(event, env=env)
        assert r.returncode == 0, (event, r.stderr)
        if event == "SessionStart":
            assert "no python3 that starts" in json.loads(r.stdout)["systemMessage"]
        else:
            assert r.stdout == "", event


def test_a_directory_as_the_interpreter_falls_to_the_one_on_path(box):
    env = box.env(AGENTIK_PYTHON="/usr")
    for event in EVENTS:
        assert box.hook(event, env=env).returncode == 0, event
    assert box.tool("--version", env=env).returncode == 0


def test_an_empty_path_and_a_directory_as_the_interpreter_is_no_python(box, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    env = box.env(AGENTIK_PYTHON="/usr", PATH=str(empty))
    assert "no python3" in json.loads(box.tool("hook", "SessionStart", env=env).stdout)["systemMessage"]
    assert box.tool("hook", "PreToolUse", env=env).returncode == 0
    assert box.tool("status", env=env).returncode == 3


def test_a_real_pythons_own_exit_2_stands_under_another_interpreter(box):
    r = box.tool("hook", "NoSuchEvent", env=box.env(AGENTIK_PYTHON=sys.executable))
    assert r.returncode == 2, r.stderr
    assert "invalid choice" in r.stderr


def test_a_verbs_non_zero_exit_reaches_the_caller_through_the_shipped_runner(box):
    """`main()`'s return, never only an argparse exit: a runner dropping it passes all else."""
    r = box.tool("admission", "record", "--session", "sess-bare", stdin="not json\n")
    assert r.returncode == 2 and r.stderr.startswith("agentik-session: "), (r.returncode, r.stderr)


def test_a_root_with_a_space_runs(tmp_path):
    t = tmp_path / "t with a space"
    t.mkdir()
    b = Box(t)
    assert b.tool("--version").returncode == 0
    assert b.hook("PostToolUse").returncode == 0


# ---- the switch (design/04 §3, both states) --------------------------------------------

def _off(box, events=EVENTS, env=None):
    """No marker, and the plugin's own code ran: an exit 0 alone is also a shim that found nothing."""
    rows = box.t / ".local" / "state" / "agentik-session" / "hooks.jsonl"
    before = len(rows.read_text().splitlines()) if rows.exists() else 0
    for event in events:
        r = box.hook(event, env=env)
        assert r.returncode == 0, (event, r.stderr)
    assert box.marks() == []
    assert len(rows.read_text().splitlines()) == before + len(events)


def test_switch_off_ten_events_no_marker_with_the_decoy_first_on_path_and_xdg_holding_the_file(box):
    box.decoy()
    xdg = box.t / "xdg-config"
    (xdg / "agentik").mkdir(parents=True)
    (xdg / "agentik" / "hooks-follow-launcher").write_text("")
    _off(box, env=box.env(PATH="%s:/usr/bin:/bin" % box.launcher.parent, XDG_CONFIG_HOME=str(xdg),
                          AGENTIK_HOOKS_FOLLOW_LAUNCHER="1"))


def test_switch_on_a_marker_per_event_the_shims_exits_and_after_rm_none(box):
    box.decoy()
    box.on()
    for i, event in enumerate(EVENTS, 1):
        r = box.hook(event)
        assert box.marks()[-1:] == [event] and len(box.marks()) == i
        if event in ("PreCompact", "Stop"):     # bs4a L5: the shim keeps Stop's stdout, as PreCompact's
            assert (r.returncode, r.stdout) == (0, "{}\n"), event
        elif event in SWALLOWED:
            assert (r.returncode, r.stdout) == (0, ""), event
        else:
            assert (r.returncode, r.stdout) == (2, "{}\n"), event
    box.switch.unlink()
    box.marker.unlink()
    _off(box)


def test_switch_on_the_target_is_the_fixed_path_never_one_on_path(box):
    box.decoy()
    box.on()
    other = box.t / "other" / "agentik-session"
    _exe(other, '#!/bin/sh\ncat >/dev/null\necho "$2" >> "%s.other"\nexit 0\n' % box.marker)
    box.hook("Stop", env=box.env(PATH="%s:/usr/bin:/bin" % other.parent))
    assert box.marks() == ["Stop"] and not Path(str(box.marker) + ".other").exists()


def _doctor_reads(box):
    r = subprocess.run(["/usr/bin/python3", "-I", "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); sys.path.insert(1, sys.argv[1] + '/_vendor')\n"
                        "from claude_session import hooks\n"
                        "print(hooks.follow_launcher_on({'HOME': sys.argv[2]}))",
                        str(box.plugin / "lib"), str(box.t)], capture_output=True, text=True,
                       env=box.env(), timeout=20)
    return r.stdout.strip() + r.stderr


def _aged(path, seconds):
    then = time.time() - seconds
    os.utime(str(path), (then, then))


@pytest.mark.parametrize("state", ["no launcher", "symlink", "dangling symlink", "directory", "25 h",
                                   "24 h 5 m", "a directory at the launcher", "the year 2099",
                                   "two minutes ahead"])
def test_switch_still_off(box, state):
    box.decoy()
    box.on()
    if state == "no launcher":
        box.launcher.unlink()
    elif state in ("symlink", "dangling symlink"):
        box.switch.unlink()
        real = box.t / "elsewhere"
        if state == "symlink":
            real.write_text("")
        box.switch.symlink_to(real)
    elif state == "directory":
        box.switch.unlink()
        box.switch.mkdir()
    elif state == "25 h":
        _aged(box.switch, 25 * 3600)
    elif state == "24 h 5 m":      # the bound itself: `-mmin -1499` would still be on
        _aged(box.switch, (24 * 60 + 5) * 60)
    elif state == "a directory at the launcher":
        box.launcher.unlink()
        box.launcher.mkdir()
    elif state == "the year 2099":
        _aged(box.switch, time.time() - time.mktime((2099, 1, 1, 0, 0, 0, 0, 0, -1)))
    else:
        _aged(box.switch, -120)
    _off(box, ("PreToolUse", "Stop"))
    assert _doctor_reads(box) == "False"    # the doctor reads what the shim reads


def test_switch_on_inside_the_bound(box):
    box.decoy()
    box.on()
    _aged(box.switch, (24 * 60 - 5) * 60)
    assert box.hook("Stop").returncode == 0
    assert box.marks() == ["Stop"] and _doctor_reads(box) == "True"


@pytest.mark.parametrize("age", [25 * 3600, -120], ids=["25 h", "two minutes ahead"])
def test_switch_no_path_entry_can_select_the_launcher(box, age):
    """A find on PATH that prints anything would turn the switch on for a lapsed file."""
    box.decoy()
    box.on()
    _aged(box.switch, age)
    called = box.t / "find-called"
    planted = box.t / "planted" / "find"
    _exe(planted, '#!/bin/sh\ntouch "%s"\necho anything\n' % called)
    _off(box, ("PreToolUse", "Stop"), env=box.env(PATH="%s:/usr/bin:/bin" % planted.parent))
    assert not called.exists()
    box.switch.unlink()
    _off(box, ("PreToolUse",), env=box.env(PATH="%s:/usr/bin:/bin" % planted.parent))
    assert not called.exists()


def _through(box):
    """A launcher at the switch's path that is this plugin's own, so its lines can be read."""
    _exe(box.launcher, '#!/bin/sh\nexec "%s" "$@"\n' % (box.plugin / "bin" / "agentik-session"))


def test_doctor_warns_and_session_start_says_so_only_while_on(box):
    _through(box)
    said = lambda: json.loads(box.hook("SessionStart").stdout)
    doctor = lambda: box.tool("doctor").stdout
    assert "systemMessage" not in said() and "hooks-follow-launcher" not in doctor()
    box.on()
    assert "hooks-follow-launcher" in said()["systemMessage"]
    assert re.search(r"warn.*hooks-follow-launcher|hooks-follow-launcher.*\bon\b", doctor())
    old = time.time() - 25 * 3600
    os.utime(box.switch, (old, old))
    assert "systemMessage" not in said() and "hooks-follow-launcher" not in doctor()
    box.switch.unlink()
    assert "systemMessage" not in said() and "hooks-follow-launcher" not in doctor()


def test_the_switch_is_on_when_the_handler_fails_too(monkeypatch, tmp_path):
    from claude_session import hooks, resolver
    home = tmp_path / "home"
    _exe(home.joinpath(*LAUNCHER), "#!/bin/sh\n")
    home.joinpath(*SWITCH).parent.mkdir(parents=True)
    home.joinpath(*SWITCH).write_text("")
    monkeypatch.setattr(resolver, "resolve", lambda *a, **k: 1 / 0)
    out = hooks.session_start({"session_id": "s", "cwd": str(tmp_path)}, {"HOME": str(home)})
    assert set(out) == {"systemMessage"}


# ---- state across versions (ruling 10) -------------------------------------------------

def _future_text(path):
    """The file with an unknown key in every JSON object it holds, a line or the whole."""
    def more(doc):
        return dict(doc, **{FUTURE: {"a": 1}}) if isinstance(doc, dict) else doc
    text = path.read_text(errors="strict")
    try:
        return json.dumps(more(json.loads(text)))
    except ValueError:
        pass
    out = []
    for ln in text.splitlines():
        try:
            out.append(json.dumps(more(json.loads(ln))))
        except ValueError:
            out.append(ln)
    return "\n".join(out) + "\n"


def _seed_state(box, old):
    """What the previous tree writes, by the previous tree: every event, then its other writers."""
    env = box.env(PYTHONPATH=str(old))
    run = lambda *a, stdin="{}": subprocess.run([sys.executable, "-B", "-m", "claude_session", *a],
                                                input=stdin, text=True, capture_output=True,
                                                cwd=box.repo, env=env, timeout=60)
    for event in EVENTS:
        assert run("hook", event, stdin=json.dumps(box.payload(event))).returncode == 0, event
    run("mod", "start", "--session", "sess-bare")
    run("admission", "record", "--session", "sess-bare",
        stdin=json.dumps({"kind": "start", "interactive": True}))
    run("measure", "record", "--session", "sess-bare",
        stdin=json.dumps({"context": {"window": 200000}}))
    return env


def _readers_run(box):
    """The ten events again, then every verb that reads state, under the watch."""
    for event in EVENTS:
        r = box.hook(event)
        assert r.returncode == 0 and "Traceback" not in r.stderr, (event, r.stderr)
    said = {}
    for argv, stdin in ((("status", "--json"), ""), (("report",), ""),
                        (("report", "--hooks"), ""), (("doctor",), ""), (("rules",), ""),
                        (("budget",), ""), (("gate", "status"), ""),
                        (("mod", "start", "--session", "sess-bare"), ""),
                        (("admission", "record", "--session", "sess-bare"),
                         json.dumps({"kind": "start", "interactive": True})),
                        (("measure", "record", "--session", "sess-bare"),
                         json.dumps({"context": {"window": 200000}}))):
        r = box.tool(*argv, stdin=stdin, env=box.env(CLAUDE_CODE_SESSION_ID="sess-bare"))
        assert "Traceback" not in r.stderr, (argv, r.stderr)
        # Rows add up between runs, and figures move: a line's shape and the exit are what hold.
        keep = (lambda ln: ln.split()[0]) if argv == ("report", "--hooks") else (
            lambda ln: " ".join(re.sub(r"\d+", "N", ln).split()).rstrip(","))
        said[argv] = (r.returncode, {keep(ln) for ln in r.stdout.splitlines()
                                     if ln.strip() and FUTURE not in ln and '"a":' not in ln})
    return said


@pytest.mark.skipif(not subprocess.run(["git", "cat-file", "-e", PIN], cwd=ROOT).returncode == 0,
                    reason="no previous tree in this clone's history")
def test_old_format_and_unknown_key_state_through_the_tools_verbs(box, tmp_path):
    proof = importlib.machinery.SourceFileLoader("bare_proof", str(PROOF)).load_module()
    watch = box.t / ".watch"
    (box.plugin / "lib" / "agentik-session").write_text(proof.RUNNER % {"log": str(watch)})
    old = tmp_path / "old"
    _archive(PIN, "claude_session", old)
    _seed_state(box, old)
    state = box.t / ".local" / "state"
    assert list(state.rglob("meter.json")) and list(state.rglob("resolved.json"))
    first = _readers_run(box)                       # the old format, read by this version
    assert not watch.exists(), watch.read_text()
    # The first pass's writers run after its `status`: `admission record` rewrites the old
    # band.json, `demand` and all. The rule is set by a pass that reads what they wrote.
    plain = _readers_run(box)
    assert {k: v[0] for k, v in first.items()} == {k: v[0] for k, v in plain.items()}
    for path in sorted(state.rglob("*")):
        if path.is_file() and path.suffix in (".json", ".jsonl"):
            path.write_text(_future_text(path))
    future = _readers_run(box)                      # and with keys it has never heard of
    assert not watch.exists(), watch.read_text()
    moved = {k: (plain[k][0], future[k][0], plain[k][1] ^ future[k][1]) for k in plain
             if plain[k] != future[k]}
    assert not moved


def _written(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


# Every function of the package that reads a JSON file of the state it keeps, with an old-format
# file and how to read it. `test_the_table_names_every_reader` holds the list to the code.
S = "sess-bare"
RESOLVED = {"session": {"profile": "p", "window": 200000, "ceilings": {"context": 1, "turns": 2},
                        "checkpoint_at": 0.8}, "git": {}, "session_id": S}
NOW_TS = "2026-10-30T10:00:00+00:00"
SETTINGS = {"model": "opus", "env": {"ANTHROPIC_MODEL": "m"}}


def _modules():
    return {n: importlib.import_module("claude_session." + n) for n in (
        "admission", "assignment", "chain", "cli", "doctor", "gate", "harness", "hooks", "instructionguard",
        "instructions", "ledger",
        "measure",
        "meter", "mod", "models", "unattended", "policystore", "resolver", "rules", "sessionconfig", "state", "tiers",
        "fill", "lines", "line_inbox", "line_wake", "waiter", "codex_record", "codex_wake", "headroom", "recovery",
        "store", "shown")}


def _state_env(d):
    return {"HOME": str(d / "home"), "XDG_STATE_HOME": str(d / "state")}


FILL_V = {"word": "opus", "until": "2026-10-30T18:00:00+00:00",
          "week": "2026-11-01T18:00:00+00:00", "set": NOW_TS}


def _fill_now():
    from datetime import datetime
    return datetime.fromisoformat(NOW_TS)


def _waited(m, d, name):
    """lr5: `d`'s document, put at `name` in the box of the checkout `d`; (checkout, session)."""
    _written(m["lines"].box(d, str(d)) / name, (d / "w.json").read_text())
    return str(d), "s"


def _holder(m, d):
    import fcntl
    t, _ = _waited(m, d, m["waiter"].LOCK)
    with open(m["lines"].box(d, t) / m["waiter"].LOCK) as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        return m["waiter"]._held(d, t)


def _alerts(m, d):
    path = d / "alerts.json"
    path.chmod(0o600)                       # the reader takes an owner-only file alone
    return m["headroom"]._read(path)["alerts"]


def _accepted(m, d):
    """What a supervisor leaves for its child: the checkout, the brief, the binding and the
    marker whose lock it holds. `d`'s document is the binding, less what names the checkout."""
    import fcntl
    import hashlib
    a, env, name = m["assignment"], _state_env(d), "a" * 32
    repo, brief = d / "repo", b"Check the fixture.\n"
    _written(repo / ".git" / "HEAD", "ref: refs/heads/main\n")
    root = m["resolver"].state_dir(env)
    own = root / "assignments" / name
    own.mkdir(parents=True)
    for folder in (own.parent, own):
        folder.chmod(0o700)
    checkout = a._identity(repo)
    binding = dict(json.loads((d / "binding.json").read_text()), id=name, checkout=list(checkout),
                   job_path=a._job_path(repo), revision=hashlib.sha256(brief).hexdigest())
    marker = own.parent / ("active-%d-%d" % checkout)
    for path, data in ((own / "brief", brief), (own / "binding.json", json.dumps(binding).encode()),
                       (marker, name.encode())):
        path.write_bytes(data)
        path.chmod(0o600)
    env.update(AGENTIK_HOST="claude", AGENTIK_CHAIN_GEN="1")
    with open(marker) as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        accepted = a.accepts_job(root, repo, env, "private-" + name)
    assert accepted is True                 # two refusals would be equal too
    return accepted


READERS = {
    ("codex_record", "_parse_meta"): (
        "meta.json", {"type": "session_meta",
                      "payload": {"id": S, "cwd": "/w", "timestamp": NOW_TS}},
        lambda m, d: m["codex_record"]._parse_meta((d / "meta.json").read_bytes())),
    ("assignment", "accepts_job"): (
        "binding.json", {"schema": "agentik.assignment/1", "host": "claude", "generation": 1,
                         "on_finish": "pause", "status": "acknowledged", "progress": None},
        _accepted),
    ("headroom", "_read"): ("alerts.json", {"schema": 1, "at": 1, "alerts": ["disk_low"]}, _alerts),
    ("ledger", "_row"): ("row.json", {"session": S, "ended": NOW_TS},
                         lambda m, d: m["ledger"]._row((d / "row.json").read_text())["session"]),
    ("recovery", "_read"): (
        "report.json", {"handoff": "h", "action": "a" * 64, "events": {"acknowledged": 1.0}},
        lambda m, d: m["recovery"]._read(d / "report.json", "h")),
    ("codex_wake", "read_json"): ("idle-turn.json", {"thread": "t", "turn": "turn-1"},
                                  lambda m, d: m["codex_wake"].read_json(d / "idle-turn.json")),
    ("line_inbox", "_read"): ("message.json", {"id": "0123456789ab"},
                             lambda m, d: m["line_inbox"]._read(d / "message.json")),
    ("admission", "_rows"): ("l.jsonl", {"ts": NOW_TS, "kind": "spawn"},
                             lambda m, d: m["admission"]._rows(d / "l.jsonl")),
    ("admission", "_dated"): ("l.jsonl", {"ts": NOW_TS},
                              lambda m, d: m["admission"]._dated((d / "l.jsonl").read_text().strip())),
    ("admission", "_session_config"): (
        "state/agentik-session/sessions/%s/resolved.json" % S, RESOLVED,
        lambda m, d: m["admission"]._session_config(_state_env(d), S)),
    ("admission", "read_band"): (
        "state/agentik-session/admission/band.json", {"line": "x"},
        lambda m, d: m["admission"].read_band(_state_env(d))),
    ("admission", "_load_carry"): (                      # packet S53 F2: the mix's carry
        "state/agentik-session/admission/mix.json", {"k": {}},
        lambda m, d: m["admission"]._load_carry(d / "state/agentik-session/admission")),
    ("chain", "saved_start"): (
        "respawn/c1/start.json",                         # rj1 A1
        {"format": 1, "launched": 5.0, "cwd": "/r", "argv": ["a"], "argv_again": ["a"],
         "args": [], "args_again": [], "names": {}, "profile": None, "config_dir": None,
         "flags": {}}, lambda m, d: m["chain"].saved_start(d, "c1")),
    ("chain", "_json"): ("c.json", {"a": 1}, lambda m, d: m["chain"]._json(d / "c.json")),
    ("cli", "_session_section"): (
        "state/agentik-session/sessions/%s/resolved.json" % S, RESOLVED, None),
    ("doctor", "_check_resolved"): (
        "state/agentik-session/sessions/%s/resolved.json" % S, RESOLVED,
        lambda m, d: m["doctor"]._check_resolved(_state_env(d)).ok),
    ("fill", "overlay"): ("overlays/%s.json" % S, {"fill": FILL_V, "_prompts": 3},   # FW1b R9
                          lambda m, d: m["fill"].overlay(d, S)),
    ("fill", "hand"): ("fill.json", {"session": "p", "fill": FILL_V},        # packet FW1b R9
                       lambda m, d: m["fill"].hand(d, d, "p", S, _fill_now())),
    ("gate", "_load"): ("g.json", {"id": "1", "repo": "/r"}, lambda m, d: m["gate"]._load(d / "g.json")),
    ("harness", "read_hooks"): ("hooks.jsonl", {"event": "Stop", "ms": 1, "exit": 0},
                                lambda m, d: m["harness"].read_hooks(d)),
    ("hooks", "_load_json"): ("h.json", {"at": 1.0}, lambda m, d: m["hooks"]._load_json(d / "h.json")),
    ("hooks", "_small_json"): ("activity.json", {"at": 1.0},          # packet su4, R3
                               lambda m, d: m["hooks"]._small_json(d / "activity.json")),
    ("store", "small_json"): ("activity.json", {"at": 1.0},          # the shared body of hooks._small_json
                              lambda m, d: m["store"].small_json(d / "activity.json")),
    ("hooks", "_regular_json"): ("resolved.json", RESOLVED,           # packet nw3, brief 2 R2
                                 lambda m, d: m["hooks"]._regular_json(d / "resolved.json")),
    ("hooks", "_i3_read_bounded_json"): (                             # row s2-sessionstart-drift-spools, R3
        "handover.json", {"handover_state": "completed", "successor_cid": "s"},
        lambda m, d: m["hooks"]._i3_read_bounded_json(d / "handover.json")),
    ("hooks", "_heavy_telling"): (                                    # packet hw9, review 1 G5
        "l.jsonl", {"at": 1.0, "tree": "/t", "session": S, "agent": "a", "entries": ["make *"],
                    "line": "make check", "cwd": "/t", "act": "told"},
        lambda m, d: m["hooks"]._heavy_telling((d / "l.jsonl").read_text().strip(), "/t",
                                               ["make *"])),
    ("hooks", "_unconfirmed_line"): (                                 # packet rc1, R2
        "state/agentik-session/sessions/%s/respawn.json" % S,
        {"session": S, "charter": "/w/c.md", "charter_sha256": "0" * 64, "written": 1.0,
         "chain": "net"},
        lambda m, d: m["hooks"]._unconfirmed_line({"session_id": S}, _state_env(d))),
    ("instructions", "read_log"): ("instructions.jsonl", {"at": 1.0, "file_path": "/x/CLAUDE.md"},
                                   lambda m, d: m["instructions"].read_log(d)),     # packet g1
    ("instructionguard", "_logged"): (                      # packets g2 and g9: both its callers
        "guard.jsonl", {"at": 1.0, "decision": "deny", "path": "/x/CLAUDE.md"},
        lambda m, d: (m["instructionguard"].counts(d), m["instructionguard"].refusals(d))),
    ("instructionguard", "_compare"): (                               # packet gc1, R2
        "t1.json", {"at": 1.0, "cwd": "/w", "files": [["/nonexistent/gc1/CLAUDE.md", ["absent"]]]},
        lambda m, d: m["instructionguard"]._compare({"session_id": S, "tool_use_id": "t1"},
                                                    _state_env(d), d / "t1.json")),
    ("instructionguard", "_entry"): ("x.said", {"paths": ["/w/CLAUDE.md"]},   # gc1 brief 3 H2
                                     lambda m, d: m["instructionguard"]._entry(
                                         d / "x.said", {"session_id": S}, _state_env(d))),
    ("land", "_regular_record"): ("check.json", {"id": "1", "exit": 0},   # nw5 brief 2 R6
                                  lambda m, d: importlib.import_module(
                                      "claude_session.land")._regular_record(d / "check.json")),
    ("ledger", "read"): ("ledger.jsonl", {"session": S, "ended": NOW_TS},
                         lambda m, d: m["ledger"].read(d)),
    ("ledger", "lines"): ("ledger.jsonl", {"session": S, "ended": NOW_TS},   # packet S54 R4
                          lambda m, d: m["ledger"].lines(d)),
    ("measure", "load"): ("measure.json", {"context": {"window": 200000}, "at": 1.0},
                          lambda m, d: m["measure"].load(d)),
    ("meter", "_load"): ("meter.json", {"turns": 3, "context": 9}, lambda m, d: m["meter"]._load(d / "meter.json")),
    ("mod", "age"): ("mod.json", {"at": NOW_TS, "version": "2.0.0a37"},
                     lambda m, d: m["mod"].age(d)[0]),
    ("mod", "_at"): ("x.json", {"at": 5.0}, lambda m, d: m["mod"]._at((d / "x.json").read_text())),
    ("mod", "limit_note"): ("x.json", {"at": 5.0, "model": "opus"},
                            lambda m, d: m["mod"].limit_note((d / "x.json").read_text(), None)),
    ("models", "engine_window"): ("measure.json", {"context": {"window": 1000000}},
                                  lambda m, d: m["models"].engine_window(d)),
    ("models", "configured"): ("home/.claude/settings.json", SETTINGS,
                               lambda m, d: m["models"].configured(_state_env(d), d)),
    ("unattended", "read_ledger"): ("ledger.jsonl", {"ts": NOW_TS, "kind": "stop", "reason": "queue-spent"},
                               lambda m, d: m["unattended"].read_ledger(d / "ledger.jsonl")),
    ("policystore", "load_policy"): ("policy.json", {"reserve_pct": 7.0}, None),
    ("room", "_regular_rows"): ("l.jsonl", {"ts": NOW_TS, "kind": "spawn"},   # nw4 brief 2 R1
                                lambda m, d: importlib.import_module(
                                    "claude_session.room")._regular_rows(d / "l.jsonl")),
    ("resolver", "load_request"):("request.json", {"cwd": "/r", "profile": None},
                                   lambda m, d: m["resolver"].load_request(d)),
    ("resolver", "rewindow"): ("resolved.json", RESOLVED, lambda m, d: m["resolver"].rewindow(d, 200000)),
    ("rules", "_settings"): ("home/.claude/settings.json", SETTINGS,
                             lambda m, d: m["rules"]._settings(_state_env(d), d)),
    ("sessionconfig", "stored"): ("configs.json", {"mine": {"name": "mine"}}, None),
    ("sessionconfig", "load_overlay"): ("o.json", {"a": 1}, None),
    ("sessionconfig", "last_started"): ("l.json", {"name": "mine"}, None),
    ("tiers", "hand"): ("cap.json", {"session": "p", "cap": {"model": "opus",
                                                             "until": "2999-01-01T00:00:00+00:00"}},
                        lambda m, d: m["tiers"].hand(d, d, "p", "s", __import__("datetime").datetime(
                            2026, 11, 12, tzinfo=__import__("datetime").timezone.utc))),
    ("state", "hand"): ("state.json", {"from_session": "p", "at": 1.0},
                        lambda m, d: m["state"].hand(d, "p", "s")),
    ("state", "handed"): ("state.json", {"from_session": "p", "to_session": "s", "at": 1.0},
                          lambda m, d: m["state"].handed(d, "s")[0]),
    ("waiter", "_wakes"): ("w.json", {"session": "s", "at": [1.0], "ids": ["0123456789ab"]},
                           lambda m, d: m["waiter"]._wakes(d, *_waited(m, d, "wakes/s.json"))),
    ("line_wake", "_load"): ("w.json", {"session": "auggie-1-1", "host": "auggie", "pid": 1,
                                        "began": "1", "at": [1.0], "ids": ["0123456789ab"],
                                        "wakes": [{"wake": "w", "ids": ["0123456789ab"]}]},
                             lambda m, d: m["line_wake"]._load(
                                 d, _waited(m, d, "wakes/auggie-1-1.json")[0], "auggie-1-1")),
    ("waiter", "_held"): ("w.json", {"session": "s", "pid": 1}, lambda m, d: _holder(m, d)),
    ("shown", "_doc"): ("showing/0123456789ab.json", {"folder": "taken", "at": 1.0, "pid": None},
                        lambda m, d: m["shown"].read(d, "0123456789ab").folder),
}
# What reads JSON that is not this tool's state between versions, or reads it by name in a verb
# the test above drives: a stdin, a transcript, Claude Code's files, this package's manifest.
NOT_STATE = {("codex_ready", "configured"), ("codex_ready", "policy_active"),
             ("codex_ready", "settings"), ("codex_hooks", "dispatch"), ("__init__", "_pin"), ("admission", "decode"), ("chain", "file_checks"), ("cli", "_coerce"),
             ("doctor", "_plugin_list"), ("doctor", "_check_plugin"), ("doctor", "_check_meter_hook"),
             ("doctor", "hooks_of"), ("hooks", "_with_gate"), ("hooks", "dispatch"), ("hooks", "_confirm"),
             ("ledger", "read_chains"), ("ledger", "restarts_in"), ("meter", "_scan"), ("unattended", "_parse"),
             ("resolver", "resolve"), ("yamlsubset", "_scalar"),
             ("instructionguard", "gates_write"),   # g2b: a `.json` draft checked, no state
             ("gatelists", "checked_draft"),        # row s2-gates-batch-approval: g2b's, for both verbs
             ("gatesbatch", "read_manifest"),       # and a batch's manifest, an input, no state
             ("deliver", "_doc"),                   # in1 R17: a file of the repository at S, no state
             ("doctor", "_missed_call"),            # ss5 R1: a transcript's tail, no state
             ("doctor", "_suite_sources"),          # fk3 R1: the suite's answer, no state
             ("hooks", "_with_changed"),            # gc1 R3: a copy of the output, no state
             ("records", "_read"),                  # rr5a R2: the resolver child's answer, no state
             ("admission", "_api_count"),           # al5-band: the API lane's record, not this tool's
             ("codex_record", "meta"),              # s2-codex-respawn: Codex's own record, not this tool's
             ("codex_record", "read"),              # and its lines, read by Reader.read
             ("codex_record", "tagged"),            # and its first prompt, for the chain's tag (B2)
             ("codex_record", "_cwd_hint"),         # and its first line's folder, unparsed (C2)
             ("codex_statusline", "serve"),         # s2-codex-respawn: Codex's JSON-RPC requests on stdin, no state file
             ("admission", "spend_part"),           # sb1-band-dollars: the lane's spend.json, not this tool's
             ("schedule", "_rows"),                 # sq3 S5: another tool's printed rows, no state
             ("security", "_line_model"),           # sr1b G2: a helper's transcript line, no state
             ("pretool", "declared_wall"),          # s2-hook-timeout: this plugin's hooks.json, no state
             ("guardproc", "_read_note"),           # s2-hook-timeout: its own child's note, no state
             ("hooks", "_burst_stop"),              # sw11a n630: the harness's transcript lines, no state
             ("limit_warnings", "_answer"),        # build order output, no state file
             ("cli", "_line_wait"),                 # lr5 A2: a hook's payload on stdin, no state
             ("land", "screen_require")}            # rows 236 and 260: the settle child's answer, no state


def test_the_table_names_every_reader():
    found = set()
    for path in (LIB / "claude_session").glob("*.py"):
        tree = ast.parse(path.read_text())
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and any(
                    isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                    and c.func.attr in ("load", "loads")
                    and getattr(c.func.value, "id", "") == "json" for c in ast.walk(fn)):
                found.add((path.stem, fn.name))
    assert found - set(READERS) - NOT_STATE == set(), "a new reader joins READERS"


def _strip(x):
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if k != FUTURE}
    if isinstance(x, (list, tuple)):
        return [_strip(v) for v in x]
    return x


@pytest.mark.parametrize("key", sorted(k for k, v in READERS.items() if v[2]), ids="-".join)
def test_each_reader_ignores_a_key_it_does_not_know(key, tmp_path):
    rel, doc, read = READERS[key]
    m = _modules()
    results = []
    for name, doc_now in (("old", doc), ("future", dict(doc, **{FUTURE: {"a": 1}}))):
        d = tmp_path / name
        _written(d / rel, json.dumps(doc_now) + ("\n" if rel.endswith("l") else ""))
        results.append(_strip(read(m, d)))
    assert repr(results[0]).replace("/old", "/D") == repr(results[1]).replace("/future", "/D")


@pytest.mark.parametrize("rel,doc,call", [
    ("policy.json", {"reserve_pct": 7.0}, lambda m, env: m["policystore"].load_policy(env).reserve_pct),
    ("configs.json", {"mine": {"description": "d"}},
     lambda m, env: repr(m["sessionconfig"].stored(env)["mine"])),
])
def test_the_stores_ignore_a_key_they_do_not_know(rel, doc, call, tmp_path):
    from claude_session import config

    m = _modules()
    results = []
    # A config file's top level is names, so its unknown key goes a level down.
    more = {"mine": dict(doc["mine"], **{FUTURE: 1})} if "mine" in doc else dict(doc, **{FUTURE: 1})
    for tag, d in (("old", doc), ("future", more)):
        env = _state_env(tmp_path / tag)
        _written(config.state_dir(env) / rel, json.dumps(d))
        results.append(call(m, env))
    if rel == "policy.json":
        assert results[0] == 7.0
    assert results[0] == results[1]


# ---- mixed versions (design/04 §5 step 1) ----------------------------------------------

def _frozen(box, rev, tree, strip, name):
    code = box.t / ".local" / "share" / "agentik-session" / name
    _archive(rev, tree, code, strip)
    wrapper = _git("show", "%s:install-wrapper.sh" % rev, text=True).stdout
    return code, wrapper.replace("__CODE__", str(code)).replace("__PYTHON__", sys.executable)


@pytest.mark.skipif(not RUNS_P, reason="the old launcher's -P is 3.11")
@pytest.mark.skipif(not subprocess.run(["git", "cat-file", "-e", PIN], cwd=ROOT).returncode == 0,
                    reason="no previous tree in this clone's history")
def test_the_new_plugin_with_the_previous_trees_launcher(box):
    _, text = _frozen(box, PIN, "claude_session", 0, "old")
    _exe(box.launcher, text)
    box.on()
    for event in EVENTS:
        r = box.hook(event)
        assert r.returncode == 0 and "Traceback" not in r.stderr, (event, r.stderr)
    assert list((box.t / ".local" / "state").rglob("meter.json"))
    # The session it leaves is read by the plugin's own code, on one state root.
    box.switch.unlink()
    r = box.hook("SessionStart")
    assert "hookSpecificOutput" in json.loads(r.stdout)
    assert box.tool("report").returncode == 0 and "sess-bar" in box.tool("report").stdout


def _in_history(rev):
    return subprocess.run(["git", "cat-file", "-e", rev], cwd=ROOT).returncode == 0


LAST_OLD = "7bd8981"    # alpha.39, the last tree `install-wrapper.sh` froze (sc3)


@pytest.mark.skipif(not RUNS_P, reason="the old launcher's -P is 3.11")
@pytest.mark.skipif(not _in_history(LAST_OLD), reason="no previous tree in this clone's history")
def test_the_new_plugin_with_the_last_old_launcher_and_no_version_line(box):
    # sc3's first install has not run yet: the wrapper has no VERSION=, so it is left alone.
    _, text = _frozen(box, LAST_OLD, "plugin/lib", 2, "old39")
    _exe(box.launcher, text)
    before = box.launcher.read_bytes()
    for event in EVENTS:
        r = box.hook(event)
        assert r.returncode == 0 and "Traceback" not in r.stderr, (event, r.stderr)
    box.on()
    for event in EVENTS:
        r = box.hook(event)
        assert r.returncode == 0 and "Traceback" not in r.stderr, (event, r.stderr)
    assert box.launcher.read_bytes() == before


@pytest.mark.parametrize("rev,follows", ((PIN, False), (LAST_OLD, True)))
def test_the_previous_plugin_with_the_new_launcher(box, tmp_path, rev, follows):
    # PIN's shim runs `agentik-session` off PATH; alpha.39's runs its own, or the launcher with
    # the switch on: both reach what install-cli wrote.
    if not _in_history(rev):
        pytest.skip("no previous tree in this clone's history")
    old_plugin = tmp_path / "old-plugin"
    _archive(rev, "plugin", old_plugin, 1)
    r = box.tool("install-cli")
    assert r.returncode == 0, r.stderr
    if follows:
        box.on()
    env = box.env(PATH="%s:/usr/bin:/bin" % box.launcher.parent, CLAUDE_PLUGIN_ROOT=str(old_plugin))
    for event in EVENTS:
        r = box.hook(event, shim=old_plugin / "hooks" / "run", env=env)
        assert r.returncode == 0 and "Traceback" not in r.stderr, (event, r.stderr)
    assert list((box.t / ".local" / "state").rglob("meter.json"))
    version = json.loads((box.plugin / ".claude-plugin" / "plugin.json").read_text())["version"]
    r = subprocess.run([str(box.launcher), "--version"], capture_output=True, text=True, env=env)
    assert r.stdout.split()[-1] == version


# ---- the floor in `make test` (ruling 9) -----------------------------------------------

@pytest.mark.parametrize("floor,said", [(False, "floor: absent"), (True, "floor-suite")])
def test_make_test_runs_the_floor_or_says_it_is_absent(tmp_path, floor, said):
    (tmp_path / "Makefile").write_bytes((ROOT / "Makefile").read_bytes())
    _exe(tmp_path / ".venv" / "bin" / "python", "#!/bin/sh\necho main-suite\n")
    if floor:
        _exe(tmp_path / ".venv-floor" / "bin" / "python", "#!/bin/sh\necho floor-suite \"$@\"\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MAKE", "MFLAGS"))}
    r = subprocess.run(["make", "-s", "test"], cwd=tmp_path, env=env, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0 and "main-suite" in r.stdout and said in r.stdout, r.stdout + r.stderr
    if floor:
        assert "--ignore=tests/test_bounded.py" in r.stdout
