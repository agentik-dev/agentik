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

from _timing import scaled
from claude_session import cli, doctor, guardproc, harness, resolver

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


def _fixture_note(*pids):
    with open(os.environ["FIXTURE_PIDS"] + ".new", "w") as f:
        f.write(" ".join(str(p) for p in pids))
    os.rename(os.environ["FIXTURE_PIDS"] + ".new", os.environ["FIXTURE_PIDS"])


def _fixture_busy(*a, **k):
    """One call of the interpreter's own that no signal handler interrupts."""
    _fixture_note(os.getpid())
    sum(range(10 ** 11))


def _fixture_kids(*a, **k):
    from . import records
    own = records._start(["/bin/sleep", "40"])
    other = subprocess.Popen(["/bin/sleep", "40"], stdin=subprocess.DEVNULL)
    _fixture_note(os.getpid(), own.pid, other.pid)
    sum(range(10 ** 11))


def _fixture_said(*a, **k):
    """More than a stream's buffer holds is printed, and the deadline comes after it."""
    print("y" * 60000)
    time.sleep(float(os.environ["FIXTURE_SLEEP"]))


def _fixture_big(payload, env=None):
    return {"systemMessage": "z" * 200000}


def _fixture_half(payload, env=None):
    real = os.write

    def write(fd, data):
        if len(data) <= 4096:
            return real(fd, data)
        real(fd, bytes(data[:4096]))
        os.kill(os.getpid(), 9)
    os.write = write
    return _fixture_big(payload)


if os.environ.get("FIXTURE_SLOW") in ("busy", "kids", "said"):
    lineguard.check = globals()["_fixture_" + os.environ["FIXTURE_SLOW"]]
elif os.environ.get("FIXTURE_SLOW") in ("big", "half"):
    HANDLERS["PreToolUse"] = globals()["_fixture_" + os.environ["FIXTURE_SLOW"]]
'''
TERM = '''
# --- the fixture's TERM: the process that holds the deadline, as it reads this module ---
if os.environ.get("FIXTURE_TERM") == "%s" and not guardproc.held():
    import signal
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(0.01)
    if os.environ.get("FIXTURE_BROKEN"):
        raise ImportError("made up")
'''
LONG = "60"                 # seconds a slow guard sleeps: far past any deadline here
# A declared timeout, whole as hooks.json holds it, and the hook's own deadline inside it as the
# denial prints it.
WALL = int(scaled(3))
FIGURE = "%g" % (WALL - 0.5)

pytestmark = pytest.mark.skipif(not os.access(FLOOR, os.X_OK), reason="no %s here" % FLOOR)


class Box:
    def __init__(self, t):
        self.t = t
        self.plugin = t / "plugin"
        shutil.copytree(ROOT / "plugin", self.plugin,
                        ignore=shutil.ignore_patterns("__pycache__"))
        code = self.plugin / "lib" / "claude_session" / "hooks.py"
        code.write_text(code.read_text() + SLOW)
        code = self.plugin / "lib" / "claude_session" / "harness.py"
        early, mark, late = code.read_text().partition("\nROW: dict = {}\n")
        assert mark
        code.write_text(early + TERM % "early" + mark + late + TERM % "late")
        self.declared = self.plugin / "hooks" / "hooks.json"
        self.as_shipped = self.declared.read_text()
        self.cwd = t / "w"
        self.cwd.mkdir()
        self.n = 0
        self.fresh()
        for _ in range(3):                  # compile once, so a later start is a short one
            self.run("shim", "PostToolUse")         # a PreToolUse hook writes no bytecode
            warm = self.run("shim", "PreToolUse")
            if warm.returncode == 0:
                break
        assert warm.returncode == 0, (warm.returncode, warm.stdout, warm.stderr)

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

    def payload(self, event, tool="Bash", command="true"):
        return json.dumps({"session_id": SID, "cwd": str(self.cwd), "hook_event_name": event,
                           "tool_name": tool, "tool_input": {"command": command}})

    def run(self, via, event, slow=None, sleep=LONG, tool="Bash", t0=None, **extra):
        env = self.env(**extra)
        if slow:
            env.update(FIXTURE_SLOW=slow, FIXTURE_SLEEP=sleep)
        if via == "cli" and t0 is not None:
            env[harness.HOOK_T0] = t0() if callable(t0) else t0
        return subprocess.run(self.argv(via, event), input=self.payload(event, tool), text=True,
                              capture_output=True, cwd=self.cwd, env=env, timeout=scaled(60))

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
    box.declare(WALL)
    r = box.run(via, "PreToolUse", "guard", t0=now)
    denied(r, "Bash", FIGURE)
    assert exits(box) == [("PreToolUse", 124)]
    assert box.rows()[0]["sid"] == SID


@pytest.mark.parametrize("shut,stdout,stderr", [(">&-", False, True), ("2>&-", True, False),
                                                (">&- 2>&-", False, False)])
def test_r9_a_deny_that_cannot_be_written_still_exits_2(box, shut, stdout, stderr):
    box.declare(2)
    env = box.env(FIXTURE_SLOW="handler", FIXTURE_SLEEP=LONG)
    r = subprocess.run(["/bin/sh", "-c", 'exec "$0" "$1" ' + shut, *box.argv("shim", "PreToolUse")],
                       input=box.payload("PreToolUse"), text=True, capture_output=True, env=env,
                       cwd=box.cwd, timeout=scaled(60))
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
        p = subprocess.Popen(box.argv("shim", "PreToolUse"), stdin=subprocess.PIPE, stdout=wr,
                             stderr=subprocess.DEVNULL, cwd=box.cwd,
                             env=box.env(FIXTURE_SLOW="handler", FIXTURE_SLEEP=LONG))
        p.stdin.write(b"{}")
        p.stdin.close()
        try:
            assert p.wait(timeout=scaled(30)) == 2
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
        code = p.wait(timeout=scaled(30))           # stdin stays open and empty until the hook has left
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


def test_r8_with_no_valid_start_the_runners_own_counts():
    """A runner that began 60 s ago is past its deadline; one that began now is not."""
    child = ("import sys, time\nfrom claude_session import pretool\n"
             "pretool.main(time.monotonic() - float(sys.argv.pop(1)), lambda: time.sleep(1))\n")
    for ago, want in (("60", 2), ("0", 0)):
        r = subprocess.run([sys.executable, "-c", child, ago, "hook", "PreToolUse"], text=True,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        assert r.returncode == want, r.stderr
    assert "began = time.monotonic()" in (ROOT / "plugin/lib/agentik-session").read_text()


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


@pytest.mark.parametrize("extra,rows", [
    ({"FIXTURE_TERM": "early"}, [("PreToolUse", 143)]),
    ({"FIXTURE_TERM": "late"}, [("PreToolUse", 143)]),
    ({"FIXTURE_TERM": "early", "FIXTURE_BROKEN": "1"}, [])], ids=["early", "late", "no-row"])
def test_r20_a_term_while_the_rows_module_is_read_is_143(box, extra, rows):
    """Half way through the module, at its end, and where it cannot be read at all."""
    r = box.run("shim", "PreToolUse", **extra)
    assert (r.returncode, r.stdout, r.stderr) == (143, "", "")
    assert exits(box) == rows


def test_r20_the_signals_held_off_are_put_back(monkeypatch):
    """In the guard, and in the process that holds the deadline, whatever the row's module does."""
    ends = {signal.SIGTERM, signal.SIGINT, signal.SIGHUP}
    before, seen = signal.pthread_sigmask(signal.SIG_BLOCK, []), []
    assert not before & ends

    def warm():
        seen.append(signal.pthread_sigmask(signal.SIG_BLOCK, []) & ends)
        raise kind("made up")

    def guard():
        return 5 if signal.pthread_sigmask(signal.SIG_BLOCK, []) & ends else 0
    for kind in (ImportError, SystemExit):
        try:
            assert guardproc.run(guard, time.monotonic() + 20, lambda note, why: ("", "", 2),
                                 warm=warm) == 0
        except SystemExit:
            assert kind is SystemExit
        assert signal.pthread_sigmask(signal.SIG_BLOCK, []) == before
    monkeypatch.setattr(guardproc.os, "fork", lambda: (_ for _ in ()).throw(OSError("made up")))
    assert guardproc.run(guard, time.monotonic() + 20, lambda note, why: ("", "", 2), warm=warm) == 2
    assert signal.pthread_sigmask(signal.SIG_BLOCK, []) == before
    assert seen == [ends, ends]


# ---- R13: the deadline is held by a process that does not run the guard

HOST = 5                    # the shipped declaration, held equal by test_hk1_a4
HOSTED = int(scaled(HOST))


def hosted(box, slow=None, command="true", wall=HOST, argv=None, **kw):
    """The hook as the host runs it: killed `wall` seconds after its start, exit None then."""
    env = box.env(FIXTURE_PIDS=str(box.home / "pids"), FIXTURE_SLEEP=LONG)
    if slow:
        env["FIXTURE_SLOW"] = slow
    p = subprocess.Popen(argv or box.argv("shim", "PreToolUse"), stdin=subprocess.PIPE, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=box.cwd, env=env, **kw)
    try:
        out, err = p.communicate(box.payload("PreToolUse", command=command), timeout=wall)
        return subprocess.CompletedProcess(p.args, p.returncode, out, err)
    except subprocess.TimeoutExpired:
        for pid in pids(box):
            end(pid)
        p.kill()
        out, err = p.communicate()
        return subprocess.CompletedProcess(p.args, None, out, err)


def pids(box):
    f = box.home / "pids"
    return [int(x) for x in f.read_text().split()] if f.exists() else []


def end(pid):
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def left_running(box, within=3.0):
    """The fixture's processes still there `within` seconds on; each is then ended."""
    def there(pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
    until = time.monotonic() + within
    while any(map(there, pids(box))) and time.monotonic() < until:
        time.sleep(0.02)
    left = [pid for pid in pids(box) if there(pid)]
    for pid in left:
        end(pid)
    return left


def long_line(unit, head="", size=250000):
    return head + unit * ((size - len(head)) // len(unit))


OPEN = "$" + "{" + "a" + ":" + "?"


def test_r13_a_pattern_that_is_slow_on_a_long_line_never_passes_the_call(box):
    """The shipped declaration under the tests' factor, the real guard, a line inside its own
    size bound."""
    box.declare(HOSTED)
    r = hosted(box, wall=HOSTED, command=long_line(OPEN, "rm -r" + "f "))
    assert r.returncode is not None, "the host cut the hook with no answer"
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_r13_a_guard_no_signal_interrupts_is_denied_at_the_deadline(box):
    box.declare(WALL)
    r = hosted(box, "busy", wall=WALL)
    denied(r, "Bash", FIGURE)
    assert exits(box) == [("PreToolUse", 124)] and box.rows()[0]["sid"] == SID
    assert pids(box) and left_running(box) == []


def test_r13_the_guards_own_children_end_with_it(box):
    box.declare(WALL)
    denied(hosted(box, "kids", wall=WALL), "Bash", FIGURE)
    assert len(pids(box)) == 3 and left_running(box) == []


def test_r13_a_guard_that_dies_half_way_through_its_answer_is_denied(box):
    box.declare(HOSTED)
    r = hosted(box, "half", wall=HOSTED)
    assert r.returncode == 2, (r.returncode, r.stdout[:300], r.stderr[:300])
    hso = json.loads(r.stdout)["hookSpecificOutput"]
    assert hso["permissionDecision"] == "deny" and r.stderr == hso["permissionDecisionReason"] + "\n"
    assert "ended with no whole answer" in r.stderr
    assert exits(box) == [("PreToolUse", 2)]


@pytest.mark.parametrize("via,code", [("shim", 143), ("cli", -signal.SIGTERM)])
def test_r13_term_ends_the_hook_and_the_guard(box, via, code):
    """With the shim's start, and with none."""
    box.declare(60)
    p = subprocess.Popen(box.argv(via, "PreToolUse"), stdin=subprocess.PIPE, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=box.cwd,
                         env=box.env(FIXTURE_SLOW="kids", FIXTURE_PIDS=str(box.home / "pids")))
    try:
        p.stdin.write(box.payload("PreToolUse"))
        p.stdin.close()
        p.stdin = None
        until = time.monotonic() + 30
        while not pids(box):
            assert p.poll() is None and time.monotonic() < until
            time.sleep(0.01)
        p.send_signal(signal.SIGTERM)
        try:
            out, err = p.communicate(timeout=scaled(3))
        except subprocess.TimeoutExpired:
            pytest.fail("the hook outlived its TERM")
        assert (p.returncode, out, err) == (code, "", "")
        assert left_running(box) == []
        assert exits(box) == ([("PreToolUse", 143)] if code == 143 else [])
    finally:
        left_running(box, 0)
        p.kill()
        p.communicate()


def test_r13_a_blocked_timer_signal_does_not_hold_the_deadline(box):
    box.declare(WALL)
    block = ("import os, signal, sys; signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGALRM]); "
             "os.execv(sys.argv[1], sys.argv[1:])")
    denied(hosted(box, "guard", wall=WALL, argv=[sys.executable, "-c", block,
                                                 *box.argv("shim", "PreToolUse")]), "Bash", FIGURE)


def test_r13_a_group_the_system_will_not_set_costs_no_call(monkeypatch):
    """The kernel refused a guard its group now and then where it led it already."""
    real = os.setpgid

    def refused(pid, group):
        real(pid, group)
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(guardproc.os, "setpgid", refused)
    seen = []
    code = guardproc.run(lambda: 0, time.monotonic() + 20, lambda note, why: ("", "", 2),
                         lambda *a: seen.append(a))
    assert (code, seen) == (0, [(0, {}, False)])


def test_r13_the_two_components_hold_it_by_the_same_bytes():
    theirs = ROOT.parent / "harness" / "plugin" / "lib" / "agentik_harness" / "guardproc.py"
    if not theirs.parent.is_dir():
        pytest.skip("no harness component beside this one")
    assert theirs.read_bytes() == (ROOT / "plugin/lib/claude_session/guardproc.py").read_bytes()


# ---- R14: one answer, one writer

def test_r14_what_the_guard_had_said_never_goes_with_the_denial(box):
    box.declare(WALL)
    denied(hosted(box, "said", wall=WALL), "Bash", FIGURE)


def test_r14_an_answer_longer_than_a_pipe_holds_is_whole(box):
    box.declare(HOSTED)
    r = hosted(box, "big", wall=HOSTED)
    assert (r.returncode, r.stderr) == (0, "")
    assert json.loads(r.stdout) == {"systemMessage": "z" * 200000}
    assert exits(box) == [("PreToolUse", 0)]


def test_r14_a_full_stdout_leaves_the_reason_on_stderr(box):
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
        # an object, not an empty stdin, which is denied before any handler (the payload's row)
        r = subprocess.run(box.argv("shim", "PreToolUse"), input="{}", stdout=wr,
                           stderr=subprocess.PIPE, text=True, cwd=box.cwd, timeout=scaled(30),
                           env=box.env(FIXTURE_SLOW="handler", FIXTURE_SLEEP=LONG))
    finally:
        os.close(rd)
        os.close(wr)
    assert r.returncode == 2 and "denied: the PreToolUse hook reached its deadline" in r.stderr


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
