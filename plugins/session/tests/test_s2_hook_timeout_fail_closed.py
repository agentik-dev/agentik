"""Row s2-hook-timeout-fail-closed: a PreToolUse hook at its inner deadline denies the call.

Each case runs the plugin's own files, copied once into a temporary folder, through the real
`hooks/run` shim or through the launcher it execs, under a temporary home and state folder. The
copy's hooks.py ends with SLOW, which makes one guard, or the whole handler, slow on request; the
copy's hooks.json is what each case declares. The names are made up and nothing named is run.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from claude_session import cli, doctor, harness, resolver

ROOT = Path(__file__).resolve().parents[1]
FLOOR = "/usr/bin/python3"
SID = "sess-slow"
SLOW = '''

# --- the fixture's slow guard ---
def _fixture_slow(*a, **k):
    print("partial")                        # buffered: a cut must never print it
    time.sleep(float(os.environ["FIXTURE_SLEEP"]))
    return None


if os.environ.get("FIXTURE_SLOW") == "guard":
    lineguard.check = _fixture_slow
elif os.environ.get("FIXTURE_SLOW") == "handler":
    def _fixture_handler(payload, env=None):
        time.sleep(float(os.environ["FIXTURE_SLEEP"]))
        return {}
    HANDLERS.update({e: _fixture_handler for e in HANDLERS})
'''
LONG = "12"                 # seconds a slow guard sleeps: far past any deadline here

pytestmark = pytest.mark.skipif(not os.access(FLOOR, os.X_OK), reason="no %s here" % FLOOR)


class Box:
    def __init__(self, t):
        self.t = t
        self.plugin = t / "plugin"
        shutil.copytree(ROOT / "plugin", self.plugin,
                        ignore=shutil.ignore_patterns("__pycache__"))
        code = self.plugin / "lib" / "claude_session" / "hooks.py"
        code.write_text(code.read_text() + SLOW)
        self.declared = self.plugin / "hooks" / "hooks.json"
        self.as_shipped = self.declared.read_text()
        self.cwd = t / "w"
        self.cwd.mkdir()
        self.n = 0
        self.fresh()
        self.run("shim", "PreToolUse")      # compile once, so a later start is a short one

    def fresh(self):
        """The shipped declaration, and a home with no rows."""
        self.n += 1
        self.declared.write_text(self.as_shipped)
        self.home = self.t / ("h%d" % self.n)
        resolver.state_dir(self.env()).mkdir(parents=True)

    def env(self, **extra):
        return {"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                "XDG_CACHE_HOME": str(self.t / "cache"), "XDG_STATE_HOME": str(self.home / "state"),
                "CLAUDE_PLUGIN_ROOT": str(self.plugin), **extra}

    def declare(self, timeout, event="PreToolUse"):
        doc = json.loads(self.as_shipped)
        doc["hooks"][event][0]["hooks"][0]["timeout"] = timeout
        self.declared.write_text(json.dumps(doc))

    def argv(self, via, event):
        return ([str(self.plugin / "hooks" / "run"), event] if via == "shim"
                else [str(self.plugin / "bin" / "agentik-session"), "hook", event])

    def payload(self, event, tool="Bash"):
        return json.dumps({"session_id": SID, "cwd": str(self.cwd), "hook_event_name": event,
                           "tool_name": tool, "tool_input": {"command": "true"}})

    def run(self, via, event, slow=None, sleep=LONG, tool="Bash", t0=None, **extra):
        env = self.env(**extra)
        if slow:
            env.update(FIXTURE_SLOW=slow, FIXTURE_SLEEP=sleep)
        if via == "cli" and t0 is not None:
            env[harness.HOOK_T0] = t0() if callable(t0) else t0
        return subprocess.run(self.argv(via, event), input=self.payload(event, tool), text=True,
                              capture_output=True, cwd=self.cwd, env=env, timeout=60)

    def rows(self):
        f = Path(resolver.state_dir(self.env())) / harness.HOOKS
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    return Box(tmp_path_factory.mktemp("s2-hook-timeout"))


@pytest.fixture
def box(made):
    made.fresh()
    return made


def now():
    return str(time.time_ns())


def denied(r, tool, figure=None):
    """The call's one denial: exit 2, one JSON document on stdout, its reason on stderr."""
    assert r.returncode == 2, (r.returncode, r.stdout, r.stderr)
    assert len(r.stdout.splitlines()) == 1, r.stdout
    hso = json.loads(r.stdout)["hookSpecificOutput"]
    assert (hso["hookEventName"], hso["permissionDecision"]) == ("PreToolUse", "deny")
    reason = hso["permissionDecisionReason"]
    assert r.stderr == reason + "\n"
    assert f"agentik-session: {tool} denied:" in reason and "deadline" in reason, reason
    if figure is not None:
        assert f"({figure} s," in reason, reason
    return reason


def exits(box):
    return [(r["event"], r["exit"]) for r in box.rows()]


# ---- R1, R9: the deny, through the shim and the CLI

@pytest.mark.parametrize("via", ["shim", "cli"])
def test_r1_a_slow_guard_is_denied_at_the_deadline(box, via):
    box.declare(3)
    r = box.run(via, "PreToolUse", "guard", t0=now)
    denied(r, "Bash", "2.5")
    assert exits(box) == [("PreToolUse", 124)]
    assert box.rows()[0]["sid"] == SID


@pytest.mark.parametrize("shut,stdout,stderr", [(">&-", False, True), ("2>&-", True, False),
                                                (">&- 2>&-", False, False)])
def test_r9_a_deny_that_cannot_be_written_still_exits_2(box, shut, stdout, stderr):
    box.declare(2)
    env = box.env(FIXTURE_SLOW="handler", FIXTURE_SLEEP=LONG)
    r = subprocess.run(["/bin/sh", "-c", 'exec "$0" "$1" ' + shut, *box.argv("shim", "PreToolUse")],
                       input=box.payload("PreToolUse"), text=True, capture_output=True, env=env,
                       cwd=box.cwd, timeout=60)
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert (bool(r.stdout), bool(r.stderr)) == (stdout, stderr)


def test_r9_a_full_stdout_still_exits_2(box):
    """Nothing reads the pipe and it is full, so the write blocks: the hook leaves by itself."""
    box.declare(2)
    rd, wr = os.pipe()
    os.set_blocking(wr, False)
    try:
        while True:
            os.write(wr, b"x" * 1024)
    except BlockingIOError:
        pass
    os.set_blocking(wr, True)
    try:
        p = subprocess.Popen(box.argv("shim", "PreToolUse"), stdin=subprocess.DEVNULL, stdout=wr,
                             stderr=subprocess.DEVNULL, cwd=box.cwd,
                             env=box.env(FIXTURE_SLOW="handler", FIXTURE_SLEEP=LONG))
        try:
            assert p.wait(timeout=30) == 2
        finally:
            p.kill()
            p.wait()
    finally:
        os.close(rd)
        os.close(wr)


# ---- R7: every tool, and a payload not read yet

@pytest.mark.parametrize("tool", ["Read", "mcp__made_up__tool"])
def test_r7_a_slow_call_of_any_tool_is_denied(box, tool):
    box.declare(3)
    denied(box.run("shim", "PreToolUse", "handler", tool=tool), tool)
    assert exits(box) == [("PreToolUse", 124)]


def test_r7_a_deadline_before_the_payload_is_read_is_denied(box):
    box.declare(2)
    p = subprocess.Popen(box.argv("shim", "PreToolUse"), stdin=subprocess.PIPE, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=box.cwd, env=box.env())
    try:
        code = p.wait(timeout=30)           # stdin stays open and empty until the hook has left
        r = subprocess.CompletedProcess(p.args, code, p.stdout.read(), p.stderr.read())
    finally:
        p.kill()
        p.communicate()
    denied(r, "unknown tool")
    assert box.rows()[0]["exit"] == 124 and box.rows()[0]["sid"] is None


# ---- R8: no start, a malformed one, and the time a valid one has spent

@pytest.mark.parametrize("t0", [None, "", "17952401694580840N", "123"])
def test_r8_a_call_with_no_valid_start_is_denied_with_no_row(box, t0):
    box.declare(2)
    denied(box.run("cli", "PreToolUse", "handler", t0=t0), "Bash", "1.5")
    assert box.rows() == []


def test_r8_the_shim_with_no_date_is_denied_with_no_row(box):
    box.declare(2)
    fake = box.home / "bin"
    fake.mkdir()
    (fake / "date").write_text("#!/bin/sh\nexit 1\n")
    (fake / "date").chmod(0o755)
    denied(box.run("shim", "PreToolUse", "handler", PATH=f"{fake}:/usr/bin:/bin"), "Bash")
    assert box.rows() == []


def test_r8_the_time_since_the_shims_start_counts(box):
    """A hook of 1 s started 60 s ago is past its deadline; one started now is not."""
    box.declare(30)
    ago = str(time.time_ns() - 60 * 10**9)
    assert box.run("cli", "PreToolUse", "handler", sleep="1", t0=ago).returncode == 2
    r = box.run("cli", "PreToolUse", "handler", sleep="1", t0=now)
    assert (r.returncode, json.loads(r.stdout)) == (0, {})
    assert exits(box) == [("PreToolUse", 124), ("PreToolUse", 0)]


# ---- R2: the figure is the declaration's

def test_r2_the_declared_timeout_moves_the_deadline(box):
    """One hook of 3 s: denied where 2 s is declared, let through where 30 s is."""
    box.declare(2)
    denied(box.run("shim", "PreToolUse", "handler", sleep="3"), "Bash", "1.5")
    box.declare(30)
    r = box.run("shim", "PreToolUse", "handler", sleep="3")
    assert (r.returncode, json.loads(r.stdout)) == (0, {})


def test_r2_an_absent_declaration_still_denies(box):
    box.declared.unlink()
    denied(box.run("shim", "PreToolUse", "handler"), "Bash", "4.5")


READ = """import importlib, json, sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/_vendor"]
from claude_session import harness
out = []
for text in json.load(sys.stdin):
    open(sys.argv[2], "w").write(text)
    importlib.reload(harness)
    out.append([harness.HOOK_DEADLINE["PreToolUse"], harness.HOOK_DEADLINE["Stop"],
                harness.deadline("pre-tool-use")])
print(json.dumps(out))
"""


def test_r2_the_figure_read_from_each_declaration(box):
    def pre(*hooks):
        return json.dumps({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": list(hooks)}]}})
    cases = [(pre({"timeout": 2}), 1.5), (pre({"timeout": 20}), 19.5), (pre({"timeout": 7.5}), 7.0),
             (pre({"timeout": 9}, {"timeout": 6}), 5.5),        # the host's first cut
             (pre({}), 4.5), (pre({"timeout": 9}, {}), 4.5), (pre(), 4.5), ("", 4.5), ("[]", 4.5),
             ("{", 4.5), ("{}", 4.5), ("[" * 100000, 4.5), ('{"hooks": {"PreToolUse": 3}}', 4.5)]
    cases += [(pre({"timeout": bad}), 4.5)
              for bad in (True, "20", None, 0, -1, float("nan"), float("inf"), 1e300)]
    r = subprocess.run([sys.executable, "-c", READ, str(box.plugin / "lib"), str(box.declared)],
                       input=json.dumps([t for t, _ in cases]), text=True, capture_output=True,
                       env=box.env(), timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert [g[0] for g in got] == [want for _, want in cases]
    assert {g[1] for g in got} == {4.5}             # R5: another event's is not read from it
    assert all(g[0] == g[2] for g in got)           # the event's other spelling


# ---- R4: nothing turns it off, nothing moves it past the host's timeout

@pytest.mark.parametrize("extra", [
    {"AGENTIK_SESSION_HOOK_DEADLINE": "600", "AGENTIK_SESSION_HOOK_TIMEOUT": "600",
     "AGENTIK_SESSION_HOOK_WALL": "600", "CLAUDE_CODE_HOOK_TIMEOUT_MS": "600000"},
    {"AGENTIK_SESSION_HOOK_FAIL_OPEN": "1", "AGENTIK_SESSION_HOOKS": "off", "AGENTIK_OFF": "1"},
    {"CLAUDE_PLUGIN_ROOT": "/nonexistent"}, {"CLAUDE_SESSION_PROFILE": "starter"}],
    ids=["figures", "switches", "root", "profile"])
def test_r4_no_variable_moves_it(box, extra):
    box.declare(2)
    denied(box.run("cli", "PreToolUse", "handler", t0=now, **extra), "Bash", "1.5")


def test_r4_no_setting_moves_it(box):
    box.declare(2)
    text = ("session: {hooks: off, hook_timeout: 600}\nhooks: {deadline: 600, fail_open: true}\n")
    for d in (box.home / ".config" / "agentik", box.cwd / ".claude" / "agentik"):
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.yaml").write_text(text)
    try:
        denied(box.run("shim", "PreToolUse", "handler"), "Bash", "1.5")
    finally:
        shutil.rmtree(box.cwd / ".claude")


def test_r4_a_start_ahead_of_the_clock_gives_no_more_time(box):
    """A start 30 s ahead never lends its 30 s: a hook of 8 s is cut at its 1.5 s."""
    box.declare(2)
    ahead = str(time.time_ns() + 30 * 10**9)
    denied(box.run("cli", "PreToolUse", "handler", sleep="8", t0=ahead), "Bash", "1.5")


# ---- R5, R10: every other event at its deadline, and TERM, as at the base

CHILD = """import sys, time
from claude_session import cli, harness, hooks
event = sys.argv[1]
harness.HOOK_DEADLINE[event] = float(sys.argv[2])
def dispatch(event):
    print("partial")
    open(sys.argv[3], "w").close()
    time.sleep(float(sys.argv[4]))
    return 0
hooks.dispatch = dispatch
raise SystemExit(cli.main(["hook", event]))
"""
OTHERS = sorted(set(harness.HOOK_WALL) - {"PreToolUse"})


def child(box, event, deadline, sleep, t0):
    env = box.env(PYTHONPATH=os.pathsep.join(
        [str(ROOT / "plugin" / "lib"), str(ROOT / "plugin" / "lib" / "_vendor")]))
    if t0:
        env[harness.HOOK_T0] = now()
    return subprocess.Popen([sys.executable, "-B", "-c", CHILD, event, str(deadline),
                             str(box.home / "ready"), str(sleep)], env=env, text=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)


@pytest.mark.parametrize("event", OTHERS)
def test_r5_another_events_deadline_passes_and_prints_nothing(box, event):
    p = child(box, event, 0.2, LONG, True)
    out, err = p.communicate(timeout=30)
    assert (p.returncode, out, err) == (0, "", "")
    assert exits(box) == [(event, 124)]


@pytest.mark.parametrize("event", ["PostToolUse", "SessionEnd"])
def test_r5_another_event_with_no_start_arms_nothing(box, event):
    p = child(box, event, 0.1, 0.5, False)
    out, err = p.communicate(timeout=30)
    assert (p.returncode, out, err) == (0, "partial\n", "")
    assert box.rows() == []


@pytest.mark.parametrize("event,t0,code", [("PreToolUse", True, 143), ("SessionEnd", True, 143),
                                           ("PreToolUse", False, -signal.SIGTERM)])
def test_r10_term_is_the_bases(box, event, t0, code):
    p = child(box, event, 60, LONG, t0)
    end = time.monotonic() + 30
    while not (box.home / "ready").exists():
        assert p.poll() is None and time.monotonic() < end, p.communicate()
        time.sleep(0.01)
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=30)
    assert (p.returncode, out, err) == (code, "", "")
    assert exits(box) == ([(event, 143)] if t0 else [])


# ---- the doctor's words

def test_r1_the_doctor_says_which_cut_was_denied():
    state = Path(resolver.state_dir(os.environ))
    state.mkdir(parents=True, exist_ok=True)
    (state / harness.HOOKS).write_text("".join(
        json.dumps({"event": "PreToolUse", "ms": 4500, "exit": x}) + "\n" for x in (124, 124, 143)))
    row = doctor._check_hooks_cut(os.environ)
    assert row.ok and row.warn
    assert "2 at the deadline, exit 124, each call denied" in row.detail
    assert "1 by TERM, exit 143, its line passed unread" in row.detail
    assert cli.main(["report", "--hooks"]) == 0
