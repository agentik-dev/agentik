"""Row s2-codex-respawn: `agentik session run --host codex`, a Codex sitting that restarts
from its charter (K1 to K5), and the band (K7 a, b). No test starts a real `codex`: a stub
of this file's own, first on a made-up PATH under a made-up CODEX_HOME, writes a record of
the form 0.179.0 writes (made-up lines, one of each kind the reader takes) and acts as the
case needs. Every test runs under its own temp home, state root and repo (`crate`).
"""
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "plugin" / "lib"), str(ROOT / "plugin" / "lib" / "_vendor")]

from _timing import scaled  # noqa: E402
from claude_session import codex_chain, codex_record, ledger  # noqa: E402

BARE = "/usr/bin:/bin"
MODEL = "made-up-model"
NOW = time.time()


def _iso(t):
    """Milliseconds, as Codex writes its times."""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % int((t % 1) * 1000)


# One made-up line of each kind the reader takes (Step 0's sample, never a real line).
def meta_line(sid, cwd, t):
    return {"timestamp": _iso(t), "type": "session_meta",
            "payload": {"id": sid, "timestamp": _iso(t), "cwd": str(cwd),
                        "originator": "codex_cli_rs", "cli_version": "0.179.0",
                        "source": "cli", "model_provider": "openai"}}


def turn_context(t):
    return {"timestamp": _iso(t), "type": "turn_context",
            "payload": {"turn_id": "turn-1", "cwd": "/made/up", "model": MODEL,
                        "effort": "high"}}


def task_started(t):
    return {"timestamp": _iso(t), "type": "event_msg",
            "payload": {"type": "task_started", "turn_id": "turn-1",
                        "model_context_window": 200000}}


def token_count(t, tokens=50000, limits=True):
    return {"timestamp": _iso(t), "type": "event_msg",
            "payload": {"type": "token_count",
                        "info": {"total_token_usage": {"total_tokens": tokens * 3},
                                 "last_token_usage": {"input_tokens": tokens - 1000,
                                                      "output_tokens": 1000,
                                                      "total_tokens": tokens},
                                 "model_context_window": 200000},
                        "rate_limits": ({"limit_id": "codex",
                                         "primary": {"used_percent": 12.0,
                                                     "window_minutes": 300,
                                                     "resets_at": int(t) + 3600},
                                         "secondary": {"used_percent": 34.0,
                                                       "window_minutes": 10080,
                                                       "resets_at": int(t) + 3 * 86400},
                                         "plan_type": "made-up"} if limits else None)}}


def user_message(t, text):
    """The person's prompt as Codex's own event (codex-rs protocol `EventMsg::UserMessage`,
    `{type: user_message, message}`); the launcher's start prompt is the first."""
    return {"timestamp": _iso(t), "type": "event_msg",
            "payload": {"type": "user_message", "message": text, "images": []}}


def task_complete(t):
    return {"timestamp": _iso(t), "type": "event_msg",
            "payload": {"type": "task_complete", "turn_id": "turn-1",
                        "last_agent_message": "made-up"}}


NOTE = "history/sittings/2026-12-20-1.md"


def checkpoint():
    from claude_session import cli
    assert os.environ["AGENTIK_HOST"] == "codex"
    assert os.environ["AGENTIK_CHAIN"] == os.environ["AGENTIK_CODEX_CHAIN"]
    assert int(os.environ["AGENTIK_CHAIN_GEN"]) > 0
    with open(NOTE, "a") as f:
        f.write("Generation " + os.environ["AGENTIK_CHAIN_GEN"] + "\n")
    assert cli.main(["checkpoint", "--commit", NOTE]) == 0


STUB = r'''#!{python}
import json, os, signal, sys, time, pathlib
sys.path.insert(0, {tests!r})
from test_codex_chain import meta_line, turn_context, task_started, token_count, task_complete
from test_codex_chain import user_message, checkpoint, follow
home = pathlib.Path(os.environ["CODEX_HOME"]); log = pathlib.Path(os.environ["STUB_LOG"])
def mark(s):
    with open(log, "a") as f:
        f.write(s + "\n")
n = 1 + sum(1 for l in (log.read_text().splitlines() if log.exists() else []) if l.startswith("start"))
mark("start %d %s" % (n, json.dumps(sys.argv[1:])))
plan = os.environ.get("STUB_PLAN", "respawn").split(",")
act = plan[min(n - 1, len(plan) - 1)]
if os.environ.get("STUB_STOP"):
    pathlib.Path(os.environ["STUB_STOP"]).write_text("")
def on_int(s, f):
    mark("INT")
    if not act.startswith("stubborn"):
        sys.exit(0)
def on_term(s, f):
    mark("TERM")
    if act != "stubborn2":
        sys.exit(0)
signal.signal(signal.SIGINT, on_int)
signal.signal(signal.SIGTERM, on_term)
now = time.time()
d = home / "sessions" / time.strftime("%Y/%m/%d"); d.mkdir(parents=True, exist_ok=True)
paths = {}
def write(sid, lines, raw=""):
    p = paths.setdefault(sid, d / ("rollout-%s-%s.jsonl" % (time.strftime("%Y-%m-%dT%H-%M-%S"), sid)))
    with open(p, "a") as f:
        f.write(raw + "".join(json.dumps(l) + "\n" for l in lines))
    return p
sid = "stub-%d-%d" % (os.getpid(), n)
if act == "crash":
    sys.exit(3)
if act != "norecord":
    write(sid, [meta_line(sid, os.getcwd(), now), user_message(now, sys.argv[-1]),
                turn_context(now), task_started(now), token_count(now)])
if act == "two":
    write(sid + "-b", [meta_line(sid + "-b", os.getcwd(), now), user_message(now, sys.argv[-1])])
if act == "unread":
    write(sid, [], raw="not json\n")
if act.startswith("follow "):
    write(sid, [token_count(now, 190000)])
    rc, said = follow(dict(os.environ, CODEX_THREAD_ID=sid), os.getcwd(), *act.split(" ")[1:])
    mark("followed %d %s" % (rc, json.dumps(said)))
def charter(next_act):
    c = pathlib.Path("history/sittings"); c.mkdir(parents=True, exist_ok=True)
    (c / "2026-12-20-1.md").write_text(
        "# Sitting 2026-12-20-1: stub\n\n## Next act\n%s\n" % next_act)
if act in ("respawn", "stubborn", "stubborn2", "midturn"):
    charter(os.environ.get("STUB_NEXT_ACT", "RESPAWN: go on"))
    checkpoint()
    if act == "midturn":
        time.sleep(1.0)
        mark("turn-end")
elif act == "plain":
    charter("Build the next item.")
if act != "norecord":
    write(sid, [task_complete(time.time())])
if act == "two" or os.environ.get("STUB_GUARD"):
    log.with_suffix(".ready").touch()
if act == "quit":
    sys.exit(0)
end = time.time() + float(os.environ.get("STUB_WAIT", "4"))
while time.time() < end:
    time.sleep(0.05)
mark("exit")
sys.exit(0)
'''


@pytest.fixture
def box(tmp_path, monkeypatch):
    home, stubs, state = tmp_path / "home", tmp_path / "stubs", tmp_path / "state"
    for d in (home, stubs, state):
        d.mkdir()
    crate = tmp_path / "crate"
    crate.mkdir()
    subprocess.run(["git", "init", "-q", str(crate)], check=True, capture_output=True)
    stub = stubs / "codex"
    stub.write_text(STUB.replace("{python}", sys.executable)
                    .replace("{tests!r}", repr(str(Path(__file__).parent))))
    stub.chmod(0o755)
    env = {"HOME": str(home), "XDG_STATE_HOME": str(state), "CODEX_HOME": str(home / ".codex"),
           "PATH": f"{stubs}{os.pathsep}{BARE}", "STUB_LOG": str(tmp_path / "stub.log"),
           "PYTHONPATH": str(ROOT / "plugin" / "lib") + os.pathsep
           + str(ROOT / "plugin" / "lib" / "_vendor"),
           "PYTHONDONTWRITEBYTECODE": "1", "GIT_CEILING_DIRECTORIES": str(tmp_path)}
    env.update(GIT_AUTHOR_NAME="Tester", GIT_COMMITTER_NAME="Tester",
               GIT_AUTHOR_EMAIL="demo-author", GIT_COMMITTER_EMAIL="demo-author")
    from claude_session import resolver
    state = resolver.state_dir(env)
    state.mkdir()
    monkeypatch.chdir(crate)
    return {"env": env, "crate": crate, "state": state, "tmp": tmp_path, "home": home,
            "log": tmp_path / "stub.log", "stubs": stubs}


class Fx(codex_chain.Effects):
    def __init__(self, env):
        self.env, self.said = env, []

    def spawn(self, argv, env):
        proc = super().spawn(argv, env)
        if env.get("STUB_PLAN") != "two" and not env.get("STUB_GUARD"):
            return proc
        # Start polling only after the requested records and signal handlers are ready.
        ready = Path(env["STUB_LOG"]).with_suffix(".ready")
        deadline = time.monotonic() + 10
        while not ready.exists():
            if time.monotonic() >= deadline:
                proc.kill()
                proc.wait(timeout=5)
                pytest.fail("Codex stub was not ready within 10 seconds")
            try:
                rc = proc.wait(timeout=0.02)
            except subprocess.TimeoutExpired:
                continue
            pytest.fail(f"Codex stub exited with {rc} before signalling readiness")
        return proc

    def send(self, proc, sig):
        """A stubborn stub notes each signal it takes: the grace that follows counts from its
        note, so a slow machine cannot bring the next signal first."""
        super().send(proc, sig)
        note = {signal.SIGINT: "INT", signal.SIGTERM: "TERM"}.get(sig)
        if note is None or not self.env.get("STUB_PLAN", "").startswith("stubborn"):
            return
        log, deadline = Path(self.env["STUB_LOG"]), time.monotonic() + scaled(5)
        while note not in log.read_text().splitlines():
            if time.monotonic() >= deadline:
                pytest.fail("the Codex stub noted no " + note)
            time.sleep(0.01)

    def environ(self):
        return dict(self.env)

    def say(self, line):
        self.said.append(line)

    def tty_save(self):
        return None


def _chain(box, plan, wait=4, name="crate-none-codex", **kw):
    env = {**box["env"], "STUB_PLAN": plan, "STUB_WAIT": str(wait), **kw.pop("env", {})}
    fx = Fx(env)
    g = {"cap": 40, "floor": 0, "settle": 0, **kw.pop("guards", {})}
    c = codex_chain.Chain(name, kw.pop("args", []), "made-up start prompt", box["state"], fx, g,
                          cwd=box["crate"], poll=0.1, grace=kw.pop("grace", 2),
                          kill_grace=kw.pop("kill_grace", 2),
                          record_wait=kw.pop("record_wait", 5))
    rc = c.run()
    log = box["log"].read_text().splitlines() if box["log"].exists() else []
    return rc, fx.said, log, c


def _stops(box):
    return [l for l in ledger.read_chains(box["state"]) if l.get("kind") == "stop"]


def _starts(log):
    return [l for l in log if l.startswith("start")]


# ---- K2, K3: the record, the restart and its rows -----------------------------------------

def test_k3_respawn_after_the_turn_ends_restarts_then_quit_ends_the_chain(box):
    rc, said, log, c = _chain(box, "respawn,quit")
    assert len(_starts(log)) == 2 and "INT" in log, log
    assert json.loads((c.home / "launch.json").read_text())["gen"] == 2
    doc = json.loads((c.home / "handoff-gen-1.json").read_text())
    assert doc["gen"] == 1 and doc["charter_path"] == NOTE and doc["pending_gate_jobs"] == []
    assert c.restarts == 1
    stop = _stops(box)[-1]
    assert stop["reason"] == "quit" and stop["restarts"] == 1
    assert any("the chain stopped (quit" in l for l in said), said


def test_k1_each_start_has_the_same_arguments_and_the_prompt_last(box, monkeypatch):
    box["env"]["CLAUDE_PROJECT_DIR"] = str(box["tmp"] / "other")
    spawn = Fx.spawn

    def checked(self, argv, env):
        assert "CLAUDE_PROJECT_DIR" not in env
        return spawn(self, argv, env)

    monkeypatch.setattr(Fx, "spawn", checked)
    rc, said, log, c = _chain(box, "respawn,quit", args=["-m", "made-up"])
    starts = [json.loads(l.split(" ", 2)[2]) for l in _starts(log)]
    assert starts[0][:-1] == starts[1][:-1] and starts[0][:9] == AUTO + ["-m", "made-up", "--"], starts
    assert "$AGENTIK_HANDOFF" in starts[1][-1] and starts[1][-1].endswith(c.tag)
    assert starts[1][-1].endswith(codex_chain.METER + " " + c.tag)
    assert starts[0][9] == "made-up start prompt " + c.tag, starts     # B2: the chain's tag last
    assert re.fullmatch(r"\[agentik chain crate-none-codex [0-9a-f]{16}\]", c.tag), c.tag


def test_continuous_work_in_both_host_prompts(box, monkeypatch):
    """Check delivery of instructions to both generations, without a live model."""
    from claude_session import chain, cli
    next_act = ("RESPAWN: Work through PLAN.md unattended. Previous Next act complete. "
                "First item waits for a check. Second item is independent and ready.")
    env = dict(box["env"], STUB_PLAN="respawn,quit", STUB_WAIT="12", STUB_NEXT_ACT=next_act)
    (box["crate"] / "history/sittings").mkdir(parents=True)
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(chain, "run_guards", lambda *args: {"floor": 0, "settle": 0})
    monkeypatch.setattr(codex_chain, "Effects", lambda: Fx(env))
    assert cli.main(["run", "--host", "codex", "--profile", "frontier"]) == 0
    starts = _starts(box["log"].read_text().splitlines())
    first, second = [json.loads(line.split(" ", 2)[2])[-1] for line in starts]
    assert next_act in (box["crate"] / NOTE).read_text()
    assert first.startswith("Read the newest charter")
    assert "$AGENTIK_HANDOFF" in second and "resume --inspect" in second
    for prompt in (first, second):           # R4: both starts carry the one text, then the tag
        assert re.fullmatch(r".* " + re.escape(codex_chain.METER) + r" \[agentik chain [^]]+\]",
                            prompt, re.S), prompt
        assert len(prompt) < codex_chain.PROMPT_MAX
        assert prompt.count(codex_chain.METER) == 1, prompt


def test_meter_is_one_line_under_its_bound():
    """R3: a new rule replaces an old one or goes in the session rules; the text never grows."""
    assert len(codex_chain.METER) <= codex_chain.METER_MAX <= 700, len(codex_chain.METER)
    assert codex_chain.METER == " ".join(codex_chain.METER.split())


def commands(text):
    """Each backticked `agentik session ...` command of `text`, parsed as the CLI parses it."""
    import shlex
    from claude_session import cli
    found = re.findall(r"`(agentik session [^`]+)`", text)
    for line in found:
        args = cli.build_parser().parse_args(shlex.split(line)[2:])
        assert callable(args.func), line
    return found


def test_each_command_in_the_meter_and_in_the_rules_parses():
    from claude_session import rules
    meter = commands(codex_chain.METER)
    assert "agentik session rules" in meter and "agentik session status --host codex" in meter
    for env in ({}, {codex_chain.CHAIN_VAR: "made-up"}):
        text = rules.render_codex({}, 80, env)
        assert len(commands(text)) == text.count("`agentik session ") >= 4, text
        assert commands(rules.handoff_steps(env)), env
    assert commands(rules.WORK + rules.MESSAGES)


def test_k3_respawn_written_mid_turn_waits_for_the_turn_to_end(box):
    rc, said, log, c = _chain(box, "midturn,quit")
    assert "turn-end" in log and "INT" in log
    assert log.index("turn-end") < log.index("INT"), log


def test_k3_a_charter_not_respawn_does_not_restart(box):
    rc, said, log, c = _chain(box, "plain", wait=1.0)
    assert len(_starts(log)) == 1 and "INT" not in log
    assert _stops(box)[-1]["reason"] == "quit"


def test_k3_a_respawn_older_than_the_start_does_not_restart(box):
    p = box["crate"] / "history" / "sittings"
    p.mkdir(parents=True)
    f = p / "2026-12-20-1.md"
    f.write_text("# Sitting 2026-12-20-1: old\n\n## Next act\nRESPAWN: old\n")
    os.utime(f, (NOW - 600, NOW - 600))
    rc, said, log, c = _chain(box, "end-only", wait=1.0)
    assert len(_starts(log)) == 1 and "INT" not in log


def test_k3_quit_by_the_person_ends_the_chain_with_its_reason(box):
    rc, said, log, c = _chain(box, "quit")
    assert len(_starts(log)) == 1 and rc == 0
    assert _stops(box)[-1]["reason"] == "quit"
    assert any("Codex was quit" in l for l in said)


def test_k3_a_crash_ends_the_chain(box):
    rc, said, log, c = _chain(box, "crash")
    assert rc == 3 and _stops(box)[-1]["reason"] == "crash"
    assert any("exit 3" in l for l in said)


def test_short_restart_write_holds_successor(box, monkeypatch):
    write = os.write

    def short(fd, data):
        return write(fd, data[:2] if data.startswith(b'{"kind": "restart"') else data)

    monkeypatch.setattr(os, "write", short)
    _, said, log, c = _chain(box, "respawn,quit")
    assert len(_starts(log)) == 1 and c.restarts == 0
    assert _stops(box)[-1]["reason"] == "cap"
    assert any("no successor starts" in line for line in said)


def test_k3_the_cap_holds_the_restart(box):
    rc, said, log, c = _chain(box, "respawn", wait=1.0, guards={"cap": 1})
    assert len(_starts(log)) == 2 and log.count("INT") == 1, log
    assert _stops(box)[-1]["reason"] == "cap"


def test_k3_the_floor_holds_the_restart(box):
    rc, said, log, c = _chain(box, "respawn", wait=1.0, guards={"floor": 600})
    assert len(_starts(log)) == 1 and "INT" not in log


def test_k3_a_stop_file_holds_the_restart(box):
    stop = box["state"] / "respawn-codex" / "crate-none-codex" / "STOP"
    rc, said, log, c = _chain(box, "respawn", wait=1.0, env={"STUB_STOP": str(stop)})
    assert len(_starts(log)) == 1 and "INT" not in log
    assert _stops(box)[-1]["reason"] == "stop-file"


def test_k3_r3_an_interrupt_then_term(box):
    rc, said, log, c = _chain(box, "stubborn,quit", wait=scaled(4), grace=0.5)
    assert log.index("INT") < log.index("TERM") and len(_starts(log)) == 2, log


def test_k3_r3_kill_last(box):
    rc, said, log, c = _chain(box, "stubborn2,quit", wait=scaled(4), grace=0.3,
                             kill_grace=0.3)
    two = next(i for i, l in enumerate(log) if l.startswith("start 2 "))
    assert "INT" in log and "TERM" in log and "exit" not in log[:two]
    assert len(_starts(log)) == 2


def test_k2_an_older_codex_of_the_same_folder_is_not_taken(box):
    d = Path(box["env"]["CODEX_HOME"]) / "sessions" / time.strftime("%Y/%m/%d")
    d.mkdir(parents=True)
    other = d / "rollout-older-made-up-0001.jsonl"
    other.write_text("".join(json.dumps(l) + "\n" for l in (
        meta_line("made-up-0001", box["crate"], NOW - 3600), task_started(NOW - 3600),
        task_complete(NOW - 3500))))
    rc, said, log, c = _chain(box, "end-only", wait=1.0)
    assert "INT" not in log and len(_starts(log)) == 1


def test_k2_r6_two_records_after_the_start_take_none_and_say_so_after_the_bound(box):
    rc, said, log, c = _chain(box, "two", wait=1.5, record_wait=0.5)
    assert "INT" not in log and len(_starts(log)) == 1
    assert any("cannot tell which is its own" in l and "until one alone does" in l
               for l in said), said
    assert _stops(box)[-1]["reason"] == "record"


def test_k2_r6_two_records_inside_the_bound_say_nothing_yet(box):
    rc, said, log, c = _chain(box, "two", wait=0.5, record_wait=5)
    assert "INT" not in log
    assert not any("cannot tell which is its own" in l for l in said), said


def test_late_record_on_first_and_successor(box, monkeypatch):
    find = codex_chain.Chain._find
    polls = {}

    def delayed(self, start):
        polls[self.gen] = polls.get(self.gen, 0) + 1
        if self.gen <= 2 and polls[self.gen] <= 2:
            return None, False
        record, many = find(self, start)
        if self.gen == 2 and record:
            self.record_wait = codex_chain.RECORD_WAIT  # normal timing for the final quit
        return record, many

    monkeypatch.setattr(codex_chain.Chain, "_find", delayed)
    # The deadline expires on the first poll. Reveal each record only after two misses.
    rc, said, log, c = _chain(box, "respawn,respawn,quit", record_wait=0)
    assert rc == 0 and c.restarts == 2 and len(_starts(log)) == 3, said
    assert log.count("INT") == 2 and _stops(box)[-1]["reason"] == "quit"
    assert polls[1] >= 3 and polls[2] >= 3
    assert sum("still looking" in line for line in said) == 2


@pytest.mark.parametrize("plan,reason", [("two", "record"), ("unread", "record"),
                                          ("respawn", "stop-file")])
def test_late_record_preserves_holds(box, monkeypatch, plan, reason):
    find = codex_chain.Chain._find
    polls = []

    def delayed(self, start):
        polls.append(start)
        return (None, False) if len(polls) <= 2 else find(self, start)

    monkeypatch.setattr(codex_chain.Chain, "_find", delayed)
    env = {}
    if plan == "respawn":
        env["STUB_STOP"] = str(box["state"] / "respawn-codex" / "crate-none-codex" / "STOP")
    rc, said, log, c = _chain(box, plan, wait=1, record_wait=0, env=env)
    assert rc == 0 and not c.restarts and "INT" not in log
    assert len(polls) >= 3 and _stops(box)[-1]["reason"] == reason
    assert sum("still looking" in line for line in said) == 1
    if plan == "two":
        assert any("until one alone" in line for line in said)
    if plan == "unread":
        assert any("is not JSON" in line for line in said)


def test_k2_no_record_within_the_bound(box):
    rc, said, log, c = _chain(box, "norecord", wait=1.5, record_wait=0.5)
    assert any("no Codex record of this folder appeared" in l for l in said), said
    assert _stops(box)[-1]["reason"] == "record"


def test_k2_an_unread_line_ends_the_chain(box):
    rc, said, log, c = _chain(box, "unread", wait=1.0)
    assert "INT" not in log
    assert any("is not JSON" in l for l in said), said
    assert _stops(box)[-1]["reason"] == "record"


@pytest.mark.parametrize("change", ["truncate", "replace", "rewrite"])
def test_changed_record_during_settle_holds_restart(box, monkeypatch, change):
    read = codex_record.Reader.read
    changed = []

    def update(record):
        result = read(record)
        if record.turns_ended and not changed:
            path = record.path
            data = path.read_bytes()
            if change == "truncate":
                path.write_bytes(b"")
            elif change == "replace":
                replacement = path.with_suffix(".tmp")
                replacement.write_bytes(data)
                replacement.replace(path)
            else:
                prefix, last = data.rstrip(b"\n").rsplit(b"\n", 1)
                start = json.dumps({"type": "event_msg", "payload": {"type": "task_started"}}).encode()
                assert len(start) <= len(last)
                path.write_bytes(prefix + b"\n" + start.ljust(len(last)) + b"\n")
            changed.append(change)
        return result

    monkeypatch.setattr(codex_record.Reader, "read", update)
    _, said, log, chain = _chain(box, "respawn,quit", wait=1.5, guards={"settle": 0.4})
    assert changed == [change]
    assert len(_starts(log)) == 1 and "INT" not in log
    assert chain.restarts == 0 and _stops(box)[-1]["reason"] == "record"
    assert any("record cannot be read" in line for line in said)


def test_k2_the_reader_takes_turns_counts_and_limits(tmp_path):
    p = tmp_path / "rollout-x-made-up-0002.jsonl"
    p.write_text("".join(json.dumps(l) + "\n" for l in (
        meta_line("made-up-0002", tmp_path, NOW), turn_context(NOW), task_started(NOW),
        token_count(NOW, 170000))))
    r = codex_record.Reader(p).read()
    assert r.turn_open and r.pct() == 85.0 and r.model == MODEL and r.window == 200000
    with open(p, "a") as f:
        f.write(json.dumps(task_complete(NOW)) + "\n" + '{"partial": ')
    r.read()
    assert not r.turn_open and r.turns_ended == 1


@pytest.mark.parametrize("change", ["truncate", "new_turn", "partial"])
def test_own_record_changes_during_other_record_check(box, monkeypatch, change):
    changed = []

    def update(root, cwd, since, own, **kwargs):
        if not changed:
            if change == "truncate":
                own.write_bytes(b"")
            else:
                with own.open("a") as f:
                    line = json.dumps(task_started(NOW)) + "\n"
                    f.write(line[:20] if change == "partial" else line)
            changed.append(change)

    monkeypatch.setattr(codex_record, "other_open", update)
    _, _, log, chain = _chain(box, "respawn,quit", wait=1.5)
    assert changed == [change]
    assert len(_starts(log)) == 1 and "INT" not in log and chain.restarts == 0


def test_partial_line_during_settle_delays_restart_until_complete(box, monkeypatch):
    read = codex_record.Reader.read
    writes = []

    def update(record):
        result = read(record)
        if record.turns_ended and len(writes) == 2:
            assert record.offset == record.path.stat().st_size
            writes.append('consumed')
        if record.turns_ended and len(writes) < 2:
            part = ('{"type":', '"other"}\n')[len(writes)]
            with record.path.open("a") as f:
                f.write(part)
            writes.append(part)
        return result

    monkeypatch.setattr(codex_record.Reader, "read", update)
    _, _, log, chain = _chain(box, "respawn,quit", guards={"settle": 0})
    assert len(writes) == 3 and len(_starts(log)) == 2 and chain.restarts == 1


def test_partial_line_of_resumed_thread_holds_until_complete(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    old = _old_record(day, here, since - 3600)
    start = json.dumps(task_started(since))
    with old.open("a") as f:
        f.write(start[:20])
    os.utime(old, (since + 1, since + 1))
    assert codex_record.other_open(root, here, since, own) is not None
    with old.open("a") as f:
        f.write(start[20:] + "\n" + json.dumps(task_complete(since + 2)) + "\n")
    assert codex_record.other_open(root, here, since, own) is None


def test_reader_completes_partial_line_once(tmp_path):
    path = tmp_path / "record.jsonl"
    start = json.dumps(task_started(NOW))
    path.write_text(json.dumps(meta_line("made-up-0002", tmp_path, NOW)) + "\n" + start[:20])
    reader = codex_record.Reader(path).read()
    assert not reader.turn_open
    with path.open("a") as f:
        f.write(start[20:] + "\n" + json.dumps(task_complete(NOW)))
    assert reader.read().turn_open
    assert reader.read().turns_ended == 0
    with path.open("a") as f:
        f.write("\n")
    assert not reader.read().turn_open
    assert reader.read().turns_ended == 1


def test_reader_rejects_rewrite_even_when_the_record_grows(tmp_path):
    path = tmp_path / "record.jsonl"
    head = json.dumps(meta_line("made-up-0002", tmp_path, NOW)) + "\n"
    tail = json.dumps(task_complete(NOW)) + "\n"
    path.write_text(head + tail)
    reader = codex_record.Reader(path).read()
    path.write_text(head.replace("0002", "0003") + tail + "{}\n")
    with pytest.raises(codex_record.Unread):
        reader.read()


_DEEP_LINE = '{"nested":' + '[' * 10000 + '0' + ']' * 10000 + '}\n'


@pytest.mark.parametrize("line", [
    pytest.param(_DEEP_LINE, id="deep"),
    pytest.param('{"type":"event_msg","payload":{"type":"task_started","type":"task_complete"}}\n',
                 id="duplicate"),
])
def test_unread_event_does_not_terminate_interactive_child(box, monkeypatch, line):
    read = codex_record.Reader.read
    changed = []

    def update(record):
        result = read(record)
        if record.turns_ended and not changed:
            with record.path.open("a") as f:
                f.write(line)
            changed.append(True)
        return result

    monkeypatch.setattr(codex_record.Reader, "read", update)
    _, said, log, chain = _chain(box, "respawn,quit", wait=1.5, guards={"settle": 0.4})
    assert changed and "exit" in log and "INT" not in log
    assert len(_starts(log)) == 1 and chain.restarts == 0
    assert _stops(box)[-1]["reason"] == "record"
    assert any("record cannot be read" in line for line in said)


@pytest.mark.parametrize("scan", [codex_record.files, codex_record.recent])
def test_removal_during_sort_does_not_abort_record_discovery(tmp_path, monkeypatch, scan):
    root, day, here, since, own = _here(tmp_path)
    other = _old_record(day, here, since)
    os.utime(other, (since + 1, since + 1))
    stat = Path.stat
    seen = []

    def disappearing(path, *args, **kwargs):
        result = stat(path, *args, **kwargs)
        if path == other:
            seen.append(result.st_mtime)
            if len(seen) == 2:
                other.unlink()
        return result

    monkeypatch.setattr(Path, "stat", disappearing)
    assert scan(root, since) == [own, other]
    assert len(seen) == 1


def test_duplicate_identity_cannot_select_a_record(tmp_path):
    path = tmp_path / "rollout-id.jsonl"
    meta = json.dumps(meta_line("own", tmp_path, NOW))
    path.write_text(meta.replace('"id": "own"', '"id": "other", "id": "own"') + "\n")
    with pytest.raises(codex_record.Unread):
        codex_record.meta(path)
    message = json.dumps(user_message(NOW, "own"))
    path.write_text(meta + "\n" + message.replace('"message": "own"',
                                               '"message": "other", "message": "own"') + "\n")
    assert codex_record.tagged(path, "own") is None


def test_deep_metadata_is_unread_and_other_status_still_visible(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    other = day / "rollout-other.jsonl"
    other.write_text(_DEEP_LINE.replace('{"nested"', '{"cwd":' + json.dumps(str(here)) + ',"nested"'))
    os.utime(other, (since + 1, since + 1))
    with pytest.raises(codex_record.Unread):
        codex_record.meta(other)
    assert codex_record.other_open(root, here, since, own) is not None
    rows = codex_chain.sittings({"CODEX_HOME": str(tmp_path)}, since)
    assert [row["session_id"] for row in rows] == ["own"]


def test_k2_a_first_line_of_another_form_is_unread(tmp_path):
    p = tmp_path / "rollout-x.jsonl"
    p.write_text(json.dumps({"type": "something_else", "payload": {}}) + "\n")
    with pytest.raises(codex_record.Unread):
        codex_record.meta(p)


# ---- K5: a home of its own ------------------------------------------------------------------

def test_k5_the_lock_is_the_codex_chains_own(box):
    claude_home = box["state"] / "respawn" / "crate-none-codex"
    claude_home.mkdir(parents=True)
    held = os.open(claude_home / "lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)       # a Claude chain of the same name
    try:
        rc, said, log, c = _chain(box, "quit")
        assert len(_starts(log)) == 1
    finally:
        os.close(held)
    own = box["state"] / "respawn-codex" / "crate-none-codex"
    assert (own / "start.json").exists() and (own / "launcher.json").exists()
    assert json.loads((own / "start.json").read_text())["host"] == "codex"
    held = os.open(own / "lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        rc, said, log, c = _chain(box, "quit")
        assert rc == 2 and any("already runs" in l for l in said)
    finally:
        os.close(held)


# ---- K7 (a): the band before each start and in the stop line ----------------------------------

def test_k7a_the_band_before_each_start_and_in_the_stop_line(box):
    rc, said, log, c = _chain(box, "respawn,quit")
    bands = [l for l in said if l.startswith("band: crate")]
    assert len(bands) == 2, said
    assert f"band: crate · {MODEL} · 5h 12% (resets" in said[-2], said
    assert "week 34% (resets" in said[-2]


def test_k7_a_use_not_in_the_record_is_unknown():
    assert codex_record.band("/made/up/crate", None, None).endswith(
        "crate · model unknown · 5h unknown · week unknown")
    w = {"primary": {"used_percent": 0.0, "window_minutes": 10080, "resets_at": None},
         "secondary": None}
    assert codex_record.band("/made/up/crate", "m", w).endswith("5h unknown · week 0%")


# ---- K1: the command line ---------------------------------------------------------------------

def _run(box, *argv, env=None):
    p = subprocess.run([sys.executable, "-m", "claude_session", *argv], cwd=box["crate"],
                       env={**box["env"], **(env or {})}, capture_output=True, text=True,
                       timeout=60, stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout, p.stderr


def test_k1_dry_run_prints_the_first_start(box):
    rc, out, err = _run(box, "run", "--host", "codex", "--profile", "frontier", "-n",
                        "--", "-m", "made-up")
    assert rc == 0, err
    import shlex
    words = shlex.split(out.strip())
    assert words[0] == "CLAUDE_SESSION_PROFILE=frontier"
    assert words[1] == "AGENTIK_CODEX_CHAIN=crate-frontier-codex"
    assert words[2] == str(box["stubs"] / "codex") and words[3:9] == AUTO           # B6
    assert words[9:12] == ["-m", "made-up", "--"]
    assert words[12].startswith("Read the newest charter")
    assert "agentik session status --host codex" in words[12] and len(words) == 13


def test_k1_a_subcommand_is_refused(box):
    rc, out, err = _run(box, "run", "--host", "codex", "-n", "--", "resume")
    assert rc == 2 and "reads as a Codex subcommand" in err


def test_k1_at_no_terminal_it_is_refused(box):
    rc, out, err = _run(box, "run", "--host", "codex")
    assert rc == 2 and "not a terminal" in err


def test_k1_refusals_of_where_it_runs(box):
    env = box["env"]
    assert "no `codex` on PATH" in codex_chain.refusal([], {**env, "PATH": BARE})
    for mark in ("CODEX_THREAD_ID", "CODEX_SANDBOX", "CLAUDECODE", "CLAUDE_SESSION_CHAIN",
                 "AGENTIK_CODEX_CHAIN"):
        assert "inside an agent's session" in codex_chain.refusal([], {**env, mark: "1"}), mark
    assert codex_chain.refusal([], env) is None
    kid = codex_chain.child_env({**env, "CODEX_THREAD_ID": "x", "CLAUDECODE": "1"}, "c")
    assert "CODEX_THREAD_ID" not in kid and "CLAUDECODE" not in kid
    assert kid["CODEX_HOME"] == env["CODEX_HOME"] and kid["AGENTIK_CODEX_CHAIN"] == "c"


# ---- K4, K7 (b): status ---------------------------------------------------------------------------

def _record(box, tokens, limits=True, tid="made-up-thread-0003"):
    d = Path(box["env"]["CODEX_HOME"]) / "sessions" / time.strftime("%Y/%m/%d")
    d.mkdir(parents=True, exist_ok=True)
    (d / f"rollout-2026-12-20T00-00-00-{tid}.jsonl").write_text("".join(
        json.dumps(l) + "\n" for l in (meta_line(tid, box["crate"], NOW), turn_context(NOW),
                                       task_started(NOW), token_count(NOW, tokens, limits))))
    return {"CODEX_THREAD_ID": tid}


def test_k4_status_inside_codex_prints_the_band_first_then_the_context(box):
    rc, out, err = _run(box, "status", env=_record(box, 50000))
    lines = out.splitlines()
    assert rc == 0, err
    assert lines[0].startswith(f"band: crate · {MODEL} · 5h 12%")
    assert lines[1] == "context: 25% (50000/200000) · zone clear"
    assert not any(l.startswith(("CHECKPOINT", "EXIT")) for l in lines)


def _whole_handoff(out, start):
    """The one line that opens with `start` holds every step in order, for a reader who saw
    nothing else: the work committed, the charter, the command, the end of the turn."""
    from claude_session import rules
    line, = [l for l in out.splitlines() if l.startswith(start)]
    assert line.count(rules.handoff_steps({})) == 1, line
    command, = commands(line)
    steps = [line.index(w) for w in ("commit", "charter", "RESPAWN:", command, "end the turn")]
    assert steps == sorted(steps), line


# Where a session reads its handoff: the program's own output, and the line that opens it.
READ = {"status": ["-m", "claude_session", "status", "--host", "codex"],
        "rules": ["-m", "claude_session", "rules"],
        "hook": ["-c", "import os; from claude_session import codex_hooks as h; print(h.handle("
                 "'UserPromptSubmit', {'cwd': os.getcwd(), 'prompt': 'go on'}, dict(os.environ))"
                 "['hookSpecificOutput']['additionalContext'])"]}
LINES = [("status", "CHECKPOINT:"), ("status", "EXIT:"), ("rules", "handoff:"),
         ("hook", "CHECKPOINT:"), ("hook", "EXIT:")]


def follow(env, cwd, reader, start):
    """Do what the printed line says, as a Codex session that saw nothing else does: the work
    committed, the charter written, then the line's own command. That command's exit code,
    then the command with its output."""
    import shlex

    def do(*argv):
        return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)
    seen = do(sys.executable, *READ[reader])
    line, = [x for x in seen.stdout.splitlines() if x.startswith(start)] or [seen.stderr]
    command, = re.findall(r"`agentik session (checkpoint [^`]+)`", line)
    (Path(cwd) / "work.txt").write_text("work\n")
    do("git", "add", "work.txt")
    do("git", "commit", "-qm", "work", "--", "work.txt")
    note = Path(cwd) / NOTE
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("# Sitting 2026-12-20-1: stub\n\n## Next act\nRESPAWN: go on\n")
    p = do(sys.executable, "-m", "claude_session",
           *[NOTE if a == "FILE" else a for a in shlex.split(command)])
    return p.returncode, f"{command}\n{p.stdout}{p.stderr}"


def _committed(box):
    """The tree is clean and the last commit holds the charter alone."""
    def git(*argv):
        return subprocess.run(["git", *argv], cwd=box["crate"], check=True, capture_output=True,
                              text=True).stdout.split()
    return git("status", "--porcelain") == [] and git(
        "show", "--name-only", "--format=", "HEAD") == [NOTE]


@pytest.mark.parametrize("reader,start", LINES)
def test_the_printed_handoff_works_without_a_launcher(box, reader, start):
    rc, said = follow({**box["env"], **_record(box, 190000)}, box["crate"], reader, start)
    assert rc == 0, said
    assert _committed(box)


@pytest.mark.parametrize("reader,start", LINES)
def test_the_printed_handoff_restarts_a_chain(box, reader, start):
    rc, said, log, c = _chain(box, f"follow {reader} {start},quit")
    done, = [x for x in log if x.startswith("followed")]
    assert done.startswith("followed 0 ") and " --respawn " in done, done
    assert (rc, c.restarts, len(_starts(log))) == (0, 1, 2), said
    assert _committed(box)


def test_k4_checkpoint_at_the_profiles_threshold(box):
    rc, out, err = _run(box, "status", "--host", "codex", env=_record(box, 170000))
    assert "CHECKPOINT: 85% context (170000/200000)" in out and "EXIT" not in out
    _whole_handoff(out, "CHECKPOINT: ")


def test_k4_exit_past_the_line(box):
    rc, out, err = _run(box, "status", "--host", "codex", env=_record(box, 190000))
    assert "CHECKPOINT: 95%" in out
    for line in ("CHECKPOINT: ", "EXIT: "):
        _whole_handoff(out, line)


@pytest.mark.parametrize("field", ["total_tokens", "model_context_window"])
def test_oversize_counts_leave_meter_unavailable(box, field):
    tid = "made-up-thread-0003"
    env = {**box["env"], "CODEX_THREAD_ID": tid}
    path = codex_record.sessions(env) / time.strftime("%Y/%m/%d") / f"rollout-test-{tid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    event = token_count(NOW)
    info = event["payload"]["info"]
    start = task_started(NOW)
    if field == "total_tokens":
        info["last_token_usage"][field] = 10 ** 400
    else:
        info[field] = start["payload"][field] = 10 ** 400
    path.write_text("".join(json.dumps(row) + "\n" for row in (
        meta_line(tid, box["crate"], NOW), start, event)))
    doc, lines, rc = codex_chain.status(env, box["crate"], 0.8)
    assert rc == 1 and not doc["available"] and doc["pct_context"] is None
    assert doc["checkpoint"] is None and doc["exit"] is None
    assert "meter unavailable" in lines[-1]
    assert codex_chain.sittings(env, NOW)[0]["pct_context"] is None
    with path.open("a") as f:
        f.write(json.dumps(token_count(NOW)) + "\n")
    doc, _, rc = codex_chain.status(env, box["crate"], 0.8)
    assert rc == 0 and doc["pct_context"] == 25.0


@pytest.mark.parametrize("value", [10 ** 400, -1, float("inf"), float("nan")])
def test_band_invalid_quota_does_not_hide_other_window(value):
    limits = {"primary": {"used_percent": value, "window_minutes": 300},
              "secondary": {"used_percent": 103, "window_minutes": 10080}}
    assert codex_record.band("/made/up/crate", None, limits).endswith("5h unknown · week 103%")


def test_k4_no_limits_read_unknown(box):
    rc, out, err = _run(box, "status", "--host", "codex", env=_record(box, 1000, limits=False))
    assert "5h unknown · week unknown" in out.splitlines()[0]


def test_k4_no_record_is_said(box):
    rc, out, err = _run(box, "status", "--host", "codex")
    assert rc == 1 and "no Codex record" in err



# ---- K7 (c): the band in Codex's own footer -----------------------------------------------------

SNAPSHOT = {"account": {"rate_limits": [{"limit_id": "codex", "limit_name": None,
                                         "primary_limit": {"used_percent": 20.0,
                                                           "window_minutes": 300,
                                                           "resets_at": None},
                                         "secondary_limit": {"used_percent": 61.0,
                                                             "window_minutes": 10080,
                                                             "resets_at": None}}]},
            "app": {"cli_version": "0.179.0", "display_mode": "standard"},
            "config": {"statusline_items": []},
            "thread": {"id": "made-up", "name": None, "agent": {"state": "ready"},
                       "model": {"display_name": MODEL, "provider": "openai"},
                       "workspace": {"cwd": "/made/up/crate"},
                       "usage": {"context": {"used_percentage": 42.4}}}}


def test_k7c_the_provider_answers_codex_with_the_band(box):
    reqs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/read",
             "params": {"uri": "ui://agentik-session/band",
                        "_meta": {"com.openai/codex-statusline-state": SNAPSHOT}}},
            {"jsonrpc": "2.0", "id": 4, "method": "resources/read",
             "params": {"uri": "ui://agentik-session/band", "_meta": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "no/such"}]
    p = subprocess.run([sys.executable, "-m", "claude_session", "codex-statusline"],
                       cwd=box["crate"], env=box["env"], capture_output=True, text=True,
                       timeout=30, input="".join(json.dumps(r) + "\n" for r in reqs))
    out = [json.loads(l) for l in p.stdout.splitlines()]
    assert [o["id"] for o in out] == [1, 2, 3, 4, 5], p.stderr
    tool = out[1]["result"]["tools"][0]
    assert tool["_meta"]["openai/ui"]["entrypoints"] == [
        {"type": "statusline", "resourceUri": "ui://agentik-session/band"}]
    tree = json.loads(out[2]["result"]["contents"][0]["text"])
    assert [item["children"][0] for item in tree["children"]] == [
        "ak-cod", "ctx 42%", "5h 20% used", "7d 61% used", "crate", MODEL]
    bare = json.loads(out[3]["result"]["contents"][0]["text"])
    assert [item["children"][0] for item in bare["children"]] == [
        "ak-cod", "ctx unknown", "7d unknown", "project unknown", "model unknown"]
    assert [item["props"]["color"] for item in tree["children"]] == [
        "primary", "primary", "primary", "green", "primary", "primary"]
    assert all(item["props"]["color"] == "primary" for item in bare["children"])
    assert out[4]["error"]["code"] == -32601


# ---- Review 1's findings, each the reviewer's probe made a test (brief 2, G1 to G5) ---------

LATE = r"""#!{python}
import json, os, signal, sys, time, pathlib
sys.path.insert(0, {tests!r})
from test_codex_chain import meta_line, turn_context, task_started, token_count, task_complete
from test_codex_chain import user_message, checkpoint
home = pathlib.Path(os.environ["CODEX_HOME"]); log = pathlib.Path(os.environ["STUB_LOG"])
def mark(s):
    with open(log, "a") as f:
        f.write(s + "\n")
def on_int(s, f):
    mark("INT before its own turn ended")
    sys.exit(0)
signal.signal(signal.SIGINT, on_int)
mark("start")
c = pathlib.Path("history/sittings"); c.mkdir(parents=True, exist_ok=True)
(c / "2026-12-20-1.md").write_text("# Sitting 2026-12-20-1: stub\n\n## Next act\nRESPAWN: go on\n")
checkpoint()
now = time.time()
time.sleep(2.0)
d = home / "sessions" / time.strftime("%Y/%m/%d"); d.mkdir(parents=True, exist_ok=True)
p = d / ("rollout-late-own-%d.jsonl" % os.getpid())
with open(p, "a") as f:
    for l in (meta_line("own-%d" % os.getpid(), os.getcwd(), now), user_message(now, sys.argv[-1]),
              turn_context(now), task_started(now), token_count(now)):
        f.write(json.dumps(l) + "\n")
mark("own-open")
time.sleep(1.5)
with open(p, "a") as f:
    f.write(json.dumps(task_complete(time.time())) + "\n")
mark("own-end")
signal.signal(signal.SIGINT, lambda s, f: (mark("INT after the turn"), sys.exit(0)))
time.sleep(2.0)
mark("exit")
"""


class OtherFirst(Fx):
    """Another Codex of the same folder, begun `before` seconds ahead of the chain's first
    child (milliseconds, as Codex writes them), whose turn has ended."""

    def __init__(self, env, crate, before=1.0):
        super().__init__(env)
        self.crate, self.n, self.before = crate, 0, before

    def spawn(self, argv, env):
        self.n += 1
        if self.n == 1:
            t = time.time() - self.before
            d = Path(env["CODEX_HOME"]) / "sessions" / time.strftime("%Y/%m/%d")
            d.mkdir(parents=True, exist_ok=True)
            (d / "rollout-other-made-up-0002.jsonl").write_text("".join(
                json.dumps(l) + "\n" for l in (meta_line("made-up-0002", self.crate, t),
                                               task_started(t), task_complete(t + 0.2))))
        return super().spawn(argv, env)


def test_g1_r6_a_codex_begun_a_second_before_the_child_is_not_taken(box):
    stub = box["stubs"] / "codex"
    stub.write_text(LATE.replace("{python}", sys.executable)
                    .replace("{tests!r}", repr(str(Path(__file__).parent))))
    stub.chmod(0o755)
    fx = OtherFirst({**box["env"]}, box["crate"])
    c = codex_chain.Chain("crate-none-codex", [], "made-up start prompt", box["state"], fx,
                          {"cap": 1, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                          grace=5, kill_grace=5, record_wait=10)
    c.run()
    log = box["log"].read_text().splitlines()
    assert "INT before its own turn ended" not in log, log
    assert "INT after the turn" in log, log            # its own record is then taken


def _meta_at(tmp_path, stamp):
    d = tmp_path / "sessions" / "2026" / "12" / "20"
    d.mkdir(parents=True, exist_ok=True)
    m = meta_line("made-up-0004", tmp_path, 0)
    m["payload"]["timestamp"] = m["timestamp"] = stamp
    p = d / "rollout-made-up-0004.jsonl"
    p.write_text(json.dumps(m) + "\n")
    return p


@pytest.mark.parametrize("stamp,since,taken", [
    ("2026-12-20T10:00:00Z", "2026-12-20T10:00:00.700Z", True),       # seconds: the same second
    ("2026-12-20T09:59:59Z", "2026-12-20T10:00:00.700Z", False),
    ("2026-12-20T10:00:00.699Z", "2026-12-20T10:00:00.700Z", False),  # milliseconds
    ("2026-12-20T10:00:00.700Z", "2026-12-20T10:00:00.700Z", True),
    ("2026-12-20T10:00:00.700400Z", "2026-12-20T10:00:00.700500Z", False),  # microseconds
])
def test_g1_r6_a_records_start_is_compared_at_its_own_precision(tmp_path, stamp, since, taken):
    _meta_at(tmp_path, stamp)
    at = codex_record._epoch(since)
    got = codex_record.started_here(tmp_path / "sessions", tmp_path, at)
    assert bool(got) is taken, (stamp, since, got)


def test_duplicate_ledger_kind_holds_the_restart_as_cap(box):
    ledger.path(box["state"]).write_text('{"kind":"restart","chain":"codex:crate-none-codex","kind":"stop"}\n')
    _, said, log, _ = _chain(box, "respawn,quit", wait=1.0, guards={"cap": 1})
    assert len(_starts(log)) == 1 and "INT" not in log, log
    assert any("cap" in line for line in said), said


def test_g3_r7_an_unreadable_ledger_holds_the_restart_as_cap(box):
    ledger.append_chain(box["state"], {"kind": "restart", "chain": "codex:crate-none-codex",
                                       "seq": 1, "from_session": None, "to_session": None,
                                       "profile": None, "repo": "crate", "charter": "",
                                       "sitting_seconds": 1, "ended_by": "launcher",
                                       "restarts_24h": 1, "cap": 5, "model": None})
    with open(ledger.path(box["state"]), "ab") as f:
        f.write(b"\xff\xfe not utf-8\n")
    with pytest.raises(ledger.LedgerError):
        ledger.restarts_in(box["state"], "codex:crate-none-codex", time.time())
    rc, said, log, c = _chain(box, "respawn,quit", wait=1.0, guards={"cap": 5})
    assert len(_starts(log)) == 1 and "INT" not in log, ("restarted past the cap", log)
    assert any("cap" in l for l in said), said


def _claude_restart(box, name):
    ledger.append_chain(box["state"], {"kind": "restart", "chain": name, "seq": 1,
                                       "from_session": None, "to_session": None,
                                       "profile": None, "repo": "crate", "charter": "",
                                       "sitting_seconds": 1, "ended_by": "launcher",
                                       "restarts_24h": 1, "cap": 1, "model": None})


def test_g4_r8_a_claude_chains_lines_never_count_for_a_codex_chain_of_its_name(box):
    _claude_restart(box, "X")
    rc, said, log, c = _chain(box, "respawn,quit", wait=1.0, name="X", guards={"cap": 1})
    assert len(_starts(log)) == 2, ("the Claude chain's restart held the Codex chain's", said)


def test_g4_r8_a_codex_chains_lines_never_count_for_a_claude_chain_of_its_name(box):
    rc, said, log, c = _chain(box, "respawn,quit", wait=1.0, name="X", guards={"cap": 1})
    assert len(_starts(log)) == 2
    now = time.time()
    assert ledger.restarts_in(box["state"], "X", now) == 0          # what the Claude chain counts
    rows = [r for r in ledger.read_chains(box["state"]) if r.get("chain") == "X"]
    assert rows == [], rows                                         # nor its stop line to rejoin


@pytest.mark.parametrize("tokens,want", [
    (160000, ["CHECKPOINT"]), (159999, []),
    (180000, ["CHECKPOINT", "EXIT"]), (179999, ["CHECKPOINT"]),
])
def test_g5_checkpoint_and_exit_compare_the_unrounded_share(box, tokens, want):
    env = {**box["env"], **_record(box, tokens)}
    lines, code = codex_chain.status_lines(env, str(box["crate"]), 0.8)
    kinds = [k for k in ("CHECKPOINT", "EXIT") if any(l.startswith(k) for l in lines)]
    assert code == 0 and kinds == want, lines


# ---- Review 2's findings, each the reviewer's probe made a test (brief 3, B1 to B4) ---------

@pytest.mark.parametrize("reset", [10 ** 20, 1766300000000, -5, "soon", float("inf"),
                                   float("nan"), [1]])
def test_b1_a_reset_out_of_range_reads_unknown(reset):
    w = {"primary": {"used_percent": 12.0, "window_minutes": 300, "resets_at": reset},
         "secondary": {"used_percent": 34.0, "window_minutes": 10080, "resets_at": reset}}
    assert codex_record.band("/made/up/crate", "m", w, NOW).endswith(
        "5h 12% (resets unknown) · week 34% (resets unknown)")


def test_b1_the_launchers_band_and_status_survive_a_reset_out_of_range(box):
    fx = Fx({**box["env"]})
    c = codex_chain.Chain("crate-none-codex", [], "p", box["state"], fx, {}, cwd=box["crate"])
    c.env = fx.environ()
    c.limits = {"primary": {"used_percent": 1.0, "window_minutes": 300, "resets_at": 1e20}}
    assert "5h 1% (resets unknown)" in c._band()
    d = Path(box["env"]["CODEX_HOME"]) / "sessions" / time.strftime("%Y/%m/%d")
    d.mkdir(parents=True)
    tc = token_count(NOW)
    tc["payload"]["rate_limits"]["secondary"]["resets_at"] = 10 ** 20
    (d / "rollout-x-made-up-0009.jsonl").write_text("".join(
        json.dumps(l) + "\n" for l in (meta_line("made-up-0009", box["crate"], NOW),
                                       task_started(NOW), tc)))
    lines, code = codex_chain.status_lines({**box["env"], "CODEX_THREAD_ID": "made-up-0009"},
                                          box["crate"], 0.8)
    assert code == 0 and "week 34% (resets unknown)" in lines[0], lines


def _serve(text):
    import io
    from claude_session import codex_statusline
    out = io.StringIO()
    assert codex_statusline.serve(io.BytesIO(text.encode()), out) == 0
    return [json.loads(l) for l in out.getvalue().splitlines()]


PING = '{"jsonrpc":"2.0","id":2,"method":"ping"}\n'


def test_b1_the_provider_answers_after_a_reset_out_of_range():
    snap = {"account": {"rate_limits": [{"secondary_limit": {
        "used_percent": 20, "window_minutes": 10080, "resets_at": 10 ** 20}}]}}
    out = _serve(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "resources/read",
                             "params": {"uri": "ui://agentik-session/band",
                                        "_meta": {"com.openai/codex-statusline-state": snap}}})
                 + "\n" + PING)
    assert [o["id"] for o in out] == [1, 2] and out[1]["result"] == {}, out
    assert "7d 20% used (resets unknown)" in out[0]["result"]["contents"][0]["text"]


def test_b1_the_provider_answers_after_json_nested_past_the_recursion_limit():
    deep = '{"jsonrpc":"2.0","id":1,"method":"ping","params":' + "[" * 50000 + "]" * 50000 + "}"
    out = _serve(deep + "\n" + PING)
    assert out[-1] == {"jsonrpc": "2.0", "id": 2, "result": {}}, out
    assert "error" in out[0], out


def test_b1_an_error_inside_a_method_is_answered_with_its_id(monkeypatch):
    from claude_session import codex_statusline
    monkeypatch.setattr(codex_statusline, "respond",
                        lambda m, p: (_ for _ in ()).throw(RuntimeError("made-up")))
    out = _serve('{"jsonrpc":"2.0","id":7,"method":"ping"}\n')
    assert out == [{"jsonrpc": "2.0", "id": 7,
                    "error": {"code": -32603, "message": "Internal error"}}], out


class OtherAfter(OtherFirst):
    """Review 2's p2: another Codex of the folder, begun just after the launch, whose turn
    has ended and whose record is written before the chain's own child's (LATE, 2 s)."""

    def spawn(self, argv, env):
        self.n += 1
        if self.n == 1:
            t = time.time()
            d = Path(env["CODEX_HOME"]) / "sessions" / time.strftime("%Y/%m/%d")
            d.mkdir(parents=True, exist_ok=True)
            (d / "rollout-other-made-up-0003.jsonl").write_text("".join(
                json.dumps(l) + "\n" for l in (meta_line("made-up-0003", self.crate, t),
                                               user_message(t, "another person's prompt"),
                                               task_started(t), task_complete(t + 0.2))))
        return Fx.spawn(self, argv, env)


def test_b2_another_codex_begun_after_the_launch_is_not_the_childs(box):
    stub = box["stubs"] / "codex"
    stub.write_text(LATE.replace("{python}", sys.executable)
                    .replace("{tests!r}", repr(str(Path(__file__).parent))))
    fx = OtherAfter({**box["env"]}, box["crate"])
    c = codex_chain.Chain("crate-none-codex", [], "p", box["state"], fx,
                          {"cap": 1, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                          grace=5, kill_grace=5, record_wait=10)
    c.run()
    log = box["log"].read_text().splitlines()
    assert "INT before its own turn ended" not in log, log
    assert "INT after the turn" in log, log            # the child's own record is taken


def test_b2_the_tag_is_read_from_the_first_user_message(tmp_path):
    tag = "[agentik chain x 00ff00ff00ff00ff]"
    p = tmp_path / "rollout-x.jsonl"
    p.write_text(json.dumps(meta_line("made-up-0005", tmp_path, NOW)) + "\n")
    assert codex_record.tagged(p, tag) is None                       # no prompt yet
    with open(p, "a") as f:
        f.write(json.dumps(user_message(NOW, "go on " + tag)) + "\n")
    assert codex_record.tagged(p, tag) is True
    q = tmp_path / "rollout-y.jsonl"
    q.write_text("".join(json.dumps(l) + "\n" for l in (
        meta_line("made-up-0006", tmp_path, NOW), user_message(NOW, "a person's prompt"),
        user_message(NOW, "later, quoting " + tag))))
    assert codex_record.tagged(q, tag) is False                      # only the first counts


NEWTHREAD = r"""#!{python}
import json, os, signal, sys, time, pathlib
sys.path.insert(0, {tests!r})
from test_codex_chain import meta_line, turn_context, task_started, token_count, task_complete
from test_codex_chain import user_message, checkpoint
home = pathlib.Path(os.environ["CODEX_HOME"]); log = pathlib.Path(os.environ["STUB_LOG"])
def mark(s):
    with open(log, "a") as f:
        f.write(s + "\n")
n = 1 + sum(1 for l in (log.read_text().splitlines() if log.exists() else []) if l.startswith("start"))
mark("start %d" % n)
signal.signal(signal.SIGINT, lambda s, f: (mark("INT"), sys.exit(0)))
d = home / "sessions" / time.strftime("%Y/%m/%d"); d.mkdir(parents=True, exist_ok=True)
now = time.time()
with open(d / ("rollout-a-%d-%d.jsonl" % (os.getpid(), n)), "a") as f:
    for l in (meta_line("a-%d" % n, os.getcwd(), now), user_message(now, sys.argv[-1]),
              turn_context(now), task_started(now), token_count(now), task_complete(now + 0.1)):
        f.write(json.dumps(l) + "\n")
if n > 1:
    sys.exit(0)
time.sleep(0.5)
b = d / ("rollout-b-%d.jsonl" % os.getpid())        # a second thread of this folder, turn open
t = time.time()
with open(b, "a") as f:
    for l in (meta_line("b", os.getcwd(), t), user_message(t, "a new thread"), turn_context(t),
              task_started(t), token_count(t)):
        f.write(json.dumps(l) + "\n")
mark("B open")
c = pathlib.Path("history/sittings"); c.mkdir(parents=True, exist_ok=True)
(c / "2026-12-20-1.md").write_text("# Sitting 2026-12-20-1: stub\n\n## Next act\nRESPAWN: go on\n")
checkpoint()
time.sleep(2.0)
with open(b, "a") as f:
    f.write(json.dumps(task_complete(time.time())) + "\n")
mark("B end")
time.sleep(3.0)
mark("exit")
"""


def test_b3_a_second_record_with_its_turn_open_holds_the_restart(box):
    stub = box["stubs"] / "codex"
    stub.write_text(NEWTHREAD.replace("{python}", sys.executable)
                    .replace("{tests!r}", repr(str(Path(__file__).parent))))
    fx = Fx({**box["env"]})
    c = codex_chain.Chain("crate-none-codex", [], "p", box["state"], fx,
                          {"cap": 1, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                          grace=5, kill_grace=5, record_wait=10)
    c.run()
    log = box["log"].read_text().splitlines()
    assert "B open" in log and "INT" in log and log.index("B end") < log.index("INT"), log
    assert len(_starts(log)) == 2, log                  # the restart follows once B's turn ends
    held = [l for l in fx.said if "has its turn open" in l]
    assert len(held) == 1, fx.said                      # said once


def test_b4_status_resolves_host_before_formatting(box):
    env = {**_record(box, 50000), "CLAUDE_CODE_SESSION_ID": "other-session"}
    _record(box, 170000, tid="other-thread-0002")
    for flags in ([], ["--host", "codex"]):
        rc, out, err = _run(box, "status", "--json", *flags, env=env)
        assert rc == 0, (out, err)
        doc = json.loads(out)
        assert doc["host"] == "codex" and doc["thread_id"] == env["CODEX_THREAD_ID"]
        assert doc["context"] == 50000 and doc["window"] == 200000
    rc, out, err = _run(box, "status", "--host", "claude", "--json", env=env)
    assert rc == 2 and "no meter" in err
    # Both session types use the same state root, and a Codex call also writes activity.
    for host, sid in (("claude", "other-session"), ("codex", env["CODEX_THREAD_ID"])):
        call = {"tool_name": "Bash", "tool_input": {"command": "pwd"},
                "cwd": str(box["crate"]), "session_id": sid}
        p = subprocess.run([sys.executable, "-m", "claude_session", "hook", "--host", host,
                            "PreToolUse"], text=True, input=json.dumps(call), capture_output=True,
                           env={**box["env"], **env}, cwd=box["crate"])
        assert p.returncode == 0, (p.stdout, p.stderr)
    expected = {"claude": ["other-session"], "codex": [env["CODEX_THREAD_ID"], "other-thread-0002"]}
    for hosts in (["claude"], ["codex"], ["claude", "codex"]):
        flags = ["--host", hosts[0]] if len(hosts) == 1 else []
        rc, out, err = _run(box, "status", "--all", "--json", *flags, env=env)
        assert rc == 0, (out, err)
        rows = json.loads(out)["sittings"]
        assert sorted((r.get("host", "claude"), r["session_id"]) for r in rows) == sorted(
            (host, sid) for host in hosts for sid in expected[host])
    rc, out, err = _run(box, "status", "--all", env=env)
    assert rc == 0 and "codex" in out.lower()


@pytest.mark.parametrize("env", [{"CODEX_THREAD_ID": "missing-thread"}, {"AGENTIK_CODEX_CHAIN": "demo"}])
def test_unavailable_thread_never_borrows_another(box, env):
    _record(box, 50000)
    rc, out, err = _run(box, "status", "--json", env=env)
    assert rc == 1 and json.loads(out)["available"] is False, (out, err)


@pytest.mark.parametrize("n,check,stop", [
    (206719, False, False), (206720, True, False), (232559, True, False), (232560, True, True)])
def test_live_window_thresholds(box, n, check, stop):
    env = _record(box, n)
    p = codex_record.by_thread(codex_record.sessions(box["env"]), env["CODEX_THREAD_ID"])
    p.write_text(p.read_text().replace('"model_context_window": 200000', '"model_context_window": 258400'))
    rc, out, err = _run(box, "status", "--json", env=env)
    assert rc == 0, (out, err)
    doc = json.loads(out)
    assert (doc["checkpoint_tokens"], doc["exit_tokens"]) == (206720, 232560)
    assert doc["checkpoint"] is check and doc["exit"] is stop
    rc, out, err = _run(box, "status", env=env)
    assert ("CHECKPOINT:" in out) is check and ("EXIT:" in out) is stop


def test_limits_need_positive_evidence():
    week = {"window_minutes": 10080, "used_percent": 5}
    assert codex_record.five_hour({"primary": week}) == "unknown"
    assert codex_record.five_hour({"primary": {"window_minutes": 300, "unlimited": True}}) == "absent"


# ---- The owner's B6: Codex starts in Auto-review mode by default -----------------------------

AUTO = ["--sandbox", "workspace-write", "--ask-for-approval", "on-request",
        "-c", "approvals_reviewer=auto_review"]


def test_b6_each_start_carries_auto_review_before_the_persons_options(box):
    rc, said, log, c = _chain(box, "respawn,quit", args=["-m", "made-up"])
    starts = [json.loads(l.split(" ", 2)[2]) for l in _starts(log)]
    assert len(starts) == 2, log
    assert starts[0][:len(AUTO)] == AUTO and starts[0][len(AUTO):len(AUTO) + 3] == [
        "-m", "made-up", "--"], starts
    assert starts[1][:len(AUTO) + 3] == starts[0][:len(AUTO) + 3], starts   # the restart's too
    assert not any("deferred" in l or "Auto-review" in l for l in said), said


@pytest.mark.parametrize("opts", [
    ["-s", "read-only"], ["--sandbox", "danger-full-access"], ["--sandbox=read-only"],
    ["-a", "never"], ["--ask-for-approval", "untrusted"], ["--ask-for-approval=never"],
    ["-c", "approvals_reviewer=user"], ["--config", "approvals_reviewer=user"],
    ["--config=approvals_reviewer=user"], ["-c", "sandbox_mode=read-only"],
    ["-c", "approval_policy=never"], ["-c", " approval_policy = \"never\""],
    ["--dangerously-bypass-approvals-and-sandbox"], ["--yolo"],
])
def test_b6_an_option_of_the_persons_own_suppresses_all_three(box, opts):
    rc, said, log, c = _chain(box, "respawn,quit", args=["-m", "made-up", *opts])
    starts = [json.loads(l.split(" ", 2)[2]) for l in _starts(log)]
    assert len(starts) == 2, log
    for st in starts:
        assert st[:-1] == ["-m", "made-up", *opts, "--"], st
    told = [l for l in said if "Auto-review" in l]
    assert len(told) == 1 and opts[0].split("=")[0] in told[0], said


def test_b6_another_config_key_keeps_auto_review(box):
    rc, said, log, c = _chain(box, "quit", args=["-c", "model_reasoning_effort=high"])
    st = json.loads(_starts(log)[0].split(" ", 2)[2])
    assert st[:len(AUTO)] == AUTO and st[len(AUTO):len(AUTO) + 2] == [
        "-c", "model_reasoning_effort=high"], st


# ---- build 4, C1 (review 3, F1): a resumed older thread of this folder, mid-turn ----------

RESUMED = NEWTHREAD.split("time.sleep(0.5)\n")[0] + r"""time.sleep(0.5)
old = pathlib.Path(os.environ["OLD_RECORD"])      # /resume: the old thread's file, appended
with open(old, "a") as f:
    t = time.time()
    for l in (user_message(t, "resumed"), turn_context(t), task_started(t)):
        f.write(json.dumps(l) + "\n")
mark("old open")
c = pathlib.Path("history/sittings"); c.mkdir(parents=True, exist_ok=True)
(c / "2026-12-20-1.md").write_text("# Sitting 2026-12-20-1: stub\n\n## Next act\nRESPAWN: go on\n")
checkpoint()
time.sleep(2.0)
with open(old, "a") as f:
    f.write(json.dumps(task_complete(time.time())) + "\n")
mark("old end")
time.sleep(3.0)
mark("exit")
"""


def _old_record(folder, cwd, t0, sid="made-up-0010", open_turn=False):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"rollout-old-{sid}.jsonl"
    lines = [meta_line(sid, cwd, t0), user_message(t0, "an hour ago"), task_started(t0)]
    if not open_turn:
        lines.append(task_complete(t0 + 1))
    p.write_text("".join(json.dumps(l) + "\n" for l in lines))
    return p


def test_c1_a_resumed_older_thread_mid_turn_holds_the_restart(box):
    """Review 3's probe r3c: the old thread's turn, resumed after the start, ends before the
    interrupt, and the restart follows."""
    d = Path(box["env"]["CODEX_HOME"]) / "sessions" / time.strftime("%Y/%m/%d")
    old = _old_record(d, box["crate"], time.time() - 3600)
    (box["stubs"] / "codex").write_text(
        RESUMED.replace("{python}", sys.executable)
        .replace("{tests!r}", repr(str(Path(__file__).parent))))
    fx = Fx({**box["env"], "OLD_RECORD": str(old)})
    c = codex_chain.Chain("crate-none-codex", [], "p", box["state"], fx,
                          {"cap": 1, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                          grace=5, kill_grace=5, record_wait=10)
    c.run()
    log = box["log"].read_text().splitlines()
    assert "old end" in log and "INT" in log and log.index("old end") < log.index("INT"), log
    assert len(_starts(log)) == 2, log
    held = [l for l in fx.said if "begun before this start" in l and str(old) in l]
    assert len(held) == 1, fx.said


def _here(tmp_path):
    root = tmp_path / "sessions"
    day = root / time.strftime("%Y/%m/%d")
    day.mkdir(parents=True)
    here = tmp_path / "here"
    here.mkdir()
    since = time.time()
    own = day / "rollout-own.jsonl"
    own.write_text(json.dumps(meta_line("own", here, since)) + "\n")
    return root, day, here, since, own


def test_c1_an_older_thread_of_an_earlier_day_written_since_the_start_holds(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    back = root / time.strftime("%Y/%m/%d", time.localtime(since - 5 * 86400))
    old = _old_record(back, here, since - 5 * 86400, open_turn=True)
    why = codex_record.other_open(root, here, since, own)
    assert why is not None and str(old) in why and "turn open" in why, why


def test_c1_an_older_thread_open_but_not_written_since_the_start_does_not_hold(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    old = _old_record(day, here, since - 3600, open_turn=True)
    os.utime(old, (since - 1, since - 1))          # inside the files' slack, before the start
    assert codex_record.other_open(root, here, since, own) is None


def test_c1_an_older_thread_whose_newest_line_is_after_the_start_holds(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    old = _old_record(day, here, since - 3600, open_turn=True)
    with open(old, "a") as f:
        f.write(json.dumps(token_count(since + 0.5)) + "\n")
    os.utime(old, (since - 1, since - 1))          # the file's time says before; its line, after
    assert codex_record.other_open(root, here, since, own) is not None


def test_c1_an_older_thread_of_another_folder_does_not_hold(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _old_record(day, elsewhere, since - 3600, open_turn=True)
    assert codex_record.other_open(root, here, since, own) is None


# ---- build 4, C2 (review 3, F2): an unread record holds only where it may be this folder's --

def _first_line_cut(cwd, t):
    """A session_meta line Codex has begun to write: no newline yet, so it does not read."""
    return json.dumps(meta_line("made-up-0011", cwd, t))[:-20]


def test_c2_another_folders_record_whose_first_line_does_not_read_does_not_hold(tmp_path):
    """Review 3's probe: another folder's record, its first line over the reader's cap."""
    root, day, here, since, own = _here(tmp_path)
    big = meta_line("made-up-0012", tmp_path / "elsewhere", since - 3600)
    big["payload"]["instructions"] = "y" * (1 << 20)
    (day / "rollout-elsewhere-big.jsonl").write_text(json.dumps(big) + "\n")
    (day / "rollout-elsewhere-cut.jsonl").write_text(_first_line_cut(tmp_path / "elsewhere",
                                                                      since))
    assert codex_record.other_open(root, here, since, own, settle=60) is None


def test_c2_another_folders_empty_record_does_not_hold_past_settle(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    (day / "rollout-starting-elsewhere.jsonl").write_text("")
    assert codex_record.other_open(root, here, since, own, now=time.time() + 61,
                                   settle=60) is None


def test_c2_an_empty_record_from_before_the_start_does_not_hold(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    e = day / "rollout-empty-before.jsonl"
    e.write_text("")
    os.utime(e, (since - 1, since - 1))
    assert codex_record.other_open(root, here, since, own, settle=60) is None


def test_c2_a_fresh_empty_record_holds_then_stops_after_settle(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    e = day / "rollout-starting.jsonl"
    e.write_text("")
    why = codex_record.other_open(root, here, since, own, now=time.time(), settle=60)
    assert why is not None and str(e) in why and "may be this folder's" in why, why
    assert "begun at or after this start" not in why, why
    assert codex_record.other_open(root, here, since, own, now=time.time() + 61,
                                   settle=60) is None


def test_c2_an_unread_record_of_this_folder_holds_past_settle(tmp_path):
    root, day, here, since, own = _here(tmp_path)
    cut = day / "rollout-cut-here.jsonl"
    cut.write_text(_first_line_cut(here, since))
    why = codex_record.other_open(root, here, since, own, now=time.time() + 61, settle=60)
    assert why is not None and str(cut) in why and "of this folder" in why, why


TWOHOLDS = NEWTHREAD.split("time.sleep(0.5)\n")[0] + r"""time.sleep(0.5)
b = d / ("rollout-b-%d.jsonl" % os.getpid())        # a new thread of this folder, turn open
old = pathlib.Path(os.environ["OLD_RECORD"])        # and a resumed older one, turn open
t = time.time()
with open(b, "a") as f:
    for l in (meta_line("b", os.getcwd(), t), user_message(t, "a new thread"), task_started(t)):
        f.write(json.dumps(l) + "\n")
with open(old, "a") as f:
    for l in (user_message(t, "resumed"), task_started(t)):
        f.write(json.dumps(l) + "\n")
mark("both open")
c = pathlib.Path("history/sittings"); c.mkdir(parents=True, exist_ok=True)
(c / "2026-12-20-1.md").write_text("# Sitting 2026-12-20-1: stub\n\n## Next act\nRESPAWN: go on\n")
checkpoint()
time.sleep(1.5)
with open(b, "a") as f:
    f.write(json.dumps(task_complete(time.time())) + "\n")
mark("B end")
time.sleep(1.5)
with open(old, "a") as f:
    f.write(json.dumps(task_complete(time.time())) + "\n")
mark("old end")
time.sleep(3.0)
mark("exit")
"""


def test_c2_two_holds_in_turn_print_two_lines(box):
    d = Path(box["env"]["CODEX_HOME"]) / "sessions" / time.strftime("%Y/%m/%d")
    old = _old_record(d, box["crate"], time.time() - 3600)
    (box["stubs"] / "codex").write_text(
        TWOHOLDS.replace("{python}", sys.executable)
        .replace("{tests!r}", repr(str(Path(__file__).parent))))
    fx = Fx({**box["env"], "OLD_RECORD": str(old)})
    c = codex_chain.Chain("crate-none-codex", [], "p", box["state"], fx,
                          {"cap": 1, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                          grace=5, kill_grace=5, record_wait=10)
    c.run()
    log = box["log"].read_text().splitlines()
    assert "old end" in log and "INT" in log and log.index("old end") < log.index("INT"), log
    held = [l for l in fx.said if "has its turn open" in l]
    assert len(held) == 2 and "rollout-b-" in held[0] and str(old) in held[1], fx.said


def test_checkpoint_generation_commit_and_edits(box):
    _, _, _, c = _chain(box, "quit")
    env = {"AGENTIK_HOST": "codex", "AGENTIK_CHAIN": c.name, "AGENTIK_CHAIN_GEN": "1"}
    p = Path(NOTE)
    p.parent.mkdir(parents=True)
    p.write_text("## Next act\nRESPAWN: ready\n")
    args = ["checkpoint", "--commit", NOTE, "--respawn", "--charter", NOTE]
    from claude_session import gate
    repo = box["tmp"] / "other"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-qm", "initial"], check=True)
    active = gate.enqueue(box["state"], repo, ["true"], env, [], 10, "active", None, NOW)
    gate.enqueue(box["state"], repo, ["true"], {"CLAUDE_SESSION_CHAIN": c.name},
                 [], 10, "other", None, NOW)
    target = c.home / "handoff-gen-1.json"
    assert _run(box, *args, env={**env, "AGENTIK_CHAIN_GEN": "0"})[0] != 0
    assert not target.exists()
    Path("excluded").write_text("unrelated")
    subprocess.run(["git", "add", "excluded"], check=True)
    hook = Path(".git/hooks/pre-commit")
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o700)
    assert _run(box, *args, env=env)[0] != 0 and not target.exists()
    hook.unlink()
    rc, out, err = _run(box, *args, env=env)
    assert rc == 0, (out, err)
    assert subprocess.check_output(["git", "ls-tree", "-r", "--name-only", "HEAD"]).decode().strip() == NOTE
    doc = json.loads(target.read_text())
    assert [j["job_id"] for j in doc["pending_gate_jobs"]] == [active["id"]]
    p.with_name("2026-12-20-99.md").write_text("## Next act\nRESPAWN: unrelated\n")
    assert codex_chain.verified(c.home, 1, c.cwd) == doc
    for field, bad in (("gen", 2), ("commit_sha", "0"*40), ("blob_sha", "0"*40),
                       ("pending_gate_jobs", [{}]), ("charter_path", "../" + NOTE)):
        target.write_text(json.dumps({**doc, field: bad}))
        with pytest.raises(ValueError):
            codex_chain.verified(c.home, 1, c.cwd)
    target.write_text(json.dumps(doc))
    p.write_text("## Next act\nRESPAWN: edited\n")
    with pytest.raises(ValueError):
        codex_chain.verified(c.home, 1, c.cwd)
    _, _, _, c = _chain(box, "quit")
    with pytest.raises(ValueError):
        codex_chain.verified(c.home, 1, c.cwd)


def test_cross_host_job_handoff_and_inspection(box):
    from claude_session import gate
    _, _, _, c = _chain(box, "quit")
    env = {"AGENTIK_HOST": "codex", "AGENTIK_CHAIN": c.name, "AGENTIK_CHAIN_GEN": "1"}
    repo = box["tmp"] / "component"

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    repo.mkdir()
    git("init", "-q")
    git("checkout", "-qb", "topic")
    git("commit", "--allow-empty", "-qm", "first")
    sha = git("rev-parse", "HEAD")
    job = gate.enqueue(box["state"], repo, ["true"], {"CLAUDE_SESSION_CHAIN": c.name},
                       [], 30, "work", None, NOW)
    gid = job["id"]
    p = Path(NOTE)
    p.parent.mkdir(parents=True)
    p.write_text("## Next act\nRESPAWN: land topic " + sha[:9] + "\nVerify install\n")
    rc, out, err = _run(box, "checkpoint", "--commit", NOTE, "--pending-gate", gid, env=env)
    assert rc == 0, (out, err)
    target = c.home / "handoff-gen-1.json"
    saved = json.loads(target.read_text())
    assert saved["pending_gate_jobs"] == [{"job_id": gid, "repo": str(repo), "branch": "topic",
                                           "expected_sha": sha}]
    env = {"AGENTIK_HANDOFF": str(target)}

    def inspect():
        rc, out, err = _run(box, "resume", "--inspect", "--json", env=env)
        assert rc == 0, (out, err)
        doc = json.loads(out)
        assert len(doc["jobs"]) == 1
        return doc, doc["jobs"][0]

    assert inspect()[1]["state"] == "queued"
    result = gate.result_path(box["state"], gid)
    result.parent.mkdir(parents=True)
    def finish(exit_code, head):
        result.write_text(json.dumps({"id": gid, "repo": str(repo), "head": head,
                                      "exit": exit_code, "ended": NOW, "chain": c.name}))
    finish(1, sha)
    assert inspect()[1]["state"] == "failed"
    finish(0, "0"*40)
    assert inspect()[1]["state"] == "mismatch"
    finish(0, sha)
    assert inspect()[1]["state"] == "passed"
    passed = json.loads(result.read_text())
    result.write_text(json.dumps(dict(passed, dirty={"start": 2, "end": 0})))
    doc, report = inspect()
    assert report["state"] == "passed" and report["clean_check"] is False
    assert doc["next_act"].startswith("Reconcile") and "dirty" in doc["next_act"]
    result.write_text(json.dumps(dict(passed, dirty={"start": 0, "end": 0})))
    assert inspect()[1]["clean_check"] is True
    git("commit", "--allow-empty", "-qm", "second")
    assert inspect()[1]["moved"]
    git("update-ref", "refs/remotes/origin/main", sha)
    doc, report = inspect()
    assert report["on_origin_main"] is True and doc["next_act"] == "Verify install"
    assert target.read_bytes() and not gate.chain_inbox(box["state"], c.name).exists()


def test_codex_guard_paths_and_outputs(box, monkeypatch):
    from claude_session import codex_hooks as ch, hooks
    cwd = box["crate"]
    (cwd / ".claude").mkdir(exist_ok=True)
    (cwd / ".claude" / "edit-gates").write_text("AGENTS.md\n")
    (cwd / "alias").symlink_to(cwd / "AGENTS.md")
    env = {**box["env"], "CODEX_THREAD_ID": "thread-2"}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    event = "PreToolUse"

    def pre(body):
        return ch.handle(event, {"cwd": str(cwd), "tool_name": "apply_patch",
                                 "tool_input": {"command": "*** Begin Patch\n" + body +
                                                "\n*** End Patch"}}, env)

    for body in ["*** Add File: AGENTS.md\n+x", "*** Update File: foo\n*** Move to: alias\n-x\n+y",
                 "*** Delete File: " + str(cwd / "AGENTS.md"), "*** Update File: x\noops",
                 "*** Unknown: x", "*** Delete File: x\n*** Move to: y", "*** Add File: "]:
        assert pre(body)["hookSpecificOutput"]["permissionDecision"] == "deny", body
    assert ch.paths("*** Begin Patch\n*** Add File: x\n+one\n*** Update File: y\n"
                    "*** Move to: z\n@@\n-old\n+new\n*** Delete File: w\n*** End Patch") == [
                        "x", "y", "z", "w"]
    assert ch.output(event, {"hookSpecificOutput": {"permissionDecision": "allow",
                                                     "updatedInput": {}, "other": 1}}) == {}
    asked = ch.output(event, {"hookSpecificOutput": {"permissionDecision": "ask",
                                                     "permissionDecisionReason": "why"}})
    assert "why" in str(asked) and "permissionDecision" not in str(asked)
    assert ch.handle("PreCompact", {"trigger": "auto"}, env)["continue"] is False
    assert ch.observed(env)["thread_id"] == "thread-2"
    assert ch.observed({**env, "CODEX_THREAD_ID": "other"}) == {}
    monkeypatch.setitem(hooks.HANDLERS, event, lambda p: 1 / 0)
    assert pre("*** Delete File: x")["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_codex_hook_meter_and_denial(box):
    env = {**box["env"], **_record(box, 164000)}
    (box["crate"] / "CLAUDE.md").write_text("36. **Commits.** Commit by explicit path.\n")
    args = ["hook", "--host", "codex", "PreToolUse"]
    call = {"tool_name": "Bash", "tool_input": {"command": "git add -A"},
            "cwd": str(box["crate"]), "session_id": env["CODEX_THREAD_ID"]}
    p = subprocess.run([sys.executable, "-m", "claude_session", *args], text=True,
                       input=json.dumps(call), capture_output=True, env=env, cwd=box["crate"])
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "CHECKPOINT" in p.stdout
    path = box["state"] / "sessions" / env["CODEX_THREAD_ID"] / "meter.json"
    assert json.loads(path.read_text())["pct_context"] == 82


def test_codex_process_cleanup(box, monkeypatch):
    from unittest.mock import Mock
    from claude_session import codex_process as cp
    helper = Mock()
    monkeypatch.setattr(cp.sys, "platform", "darwin")
    popen = Mock(return_value=helper)
    monkeypatch.setattr(cp.subprocess, "Popen", popen)
    with pytest.raises(RuntimeError):
        with cp.awake():
            raise RuntimeError("cut")
    assert popen.call_args[0][0][:2] == ["/usr/bin/caffeinate", "-i"]
    helper.terminate.assert_called_once()
    helper.wait.assert_called_once()
    fx = codex_chain.Effects()
    fx.log = box["tmp"] / "chain.log"
    fx.say("hold")
    assert "hold" in fx.log.read_text()
    c = codex_chain.Chain("demo", [], "start", box["state"], fx, {}, cwd=box["crate"])
    old = c._trap()
    try:
        assert signal.getsignal(signal.SIGTTOU) == signal.SIG_IGN
    finally:
        c._untrap(old)


def test_codex_forced_screen_restoration(monkeypatch):
    from claude_session import codex_process as cp
    writes = []
    monkeypatch.setattr(cp.os, "isatty", lambda fd: True)
    monkeypatch.setattr(cp.os, "write", lambda fd, data: writes.append(data))
    cp.restore_screen()
    data = b"".join(writes)
    for mode in (1000, 1002, 1003, 1006):
        assert data.index(f"\x1b[?{mode}l".encode()) < data.index(b"\x1b[?1049l")
    assert b"\x1b[<" not in data and b"\x1b[>4;" not in data
    writes.clear()
    monkeypatch.setattr(cp.os, "isatty", lambda fd: False)
    cp.restore_screen(raw=True)
    assert not writes


@pytest.mark.parametrize("alternate", [True, False])
def test_codex_abandoned_keyboard_modes(monkeypatch, alternate):
    from claude_session import codex_process as cp
    writes = []
    monkeypatch.setattr(cp.os, "isatty", lambda fd: fd == 1)
    monkeypatch.setattr(cp.os, "write", lambda fd, data: writes.append(data))
    cp.restore_screen(raw=True, alternate=alternate)
    data = b"".join(writes)
    pop = b"\x1b[<1u"
    leave = b"\x1b[?1049l"
    assert data.count(pop) == 1 + alternate
    if alternate:
        assert data.index(pop) < data.index(leave) < data.rindex(pop)
    else:
        assert leave not in data
    for flag in (b"\x1b[>4;0m", b"\x1b[?1004l", b"\x1b[?2004l"):
        assert data.rindex(pop) < data.index(flag) < data.index(b"\x1b[?25h")


@pytest.mark.parametrize("plan,raw,expected", [
    ("quit", False, []), ("crash", True, [True]), ("quit", True, [True]),
    ("crash", False, []),
])
def test_codex_keyboard_cleanup_needs_unrestored_input(box, monkeypatch, plan, raw, expected):
    import termios
    from claude_session import codex_process as cp
    cooked = [0, 0, 0, termios.ISIG | termios.ICANON]
    saves = iter([cooked, [0, 0, 0, 0] if raw else cooked])
    monkeypatch.setattr(Fx, "tty_save", lambda self: next(saves))
    monkeypatch.setattr(Fx, "tty_restore", lambda self, attrs: None)
    resets = []
    monkeypatch.setattr(cp, "restore_screen", lambda **kw: resets.append(kw["raw"]))
    _chain(box, plan)
    assert resets == expected


def test_codex_read_only_preflight(box, monkeypatch):
    from claude_session import codex_ready as ready
    env = box["env"]
    folder = Path(env["CODEX_HOME"])
    folder.mkdir()
    (folder / "config.toml").write_text("[features]\nhooks = false\n")
    monkeypatch.setattr(ready, "configured", lambda env: (True, True))
    monkeypatch.setattr(ready, "owner_confirmation", lambda env: True)
    monkeypatch.setattr(ready, "version", lambda env: True)
    monkeypatch.setattr(ready, "loadable", lambda env: True)
    doc = ready.doctor(env, box["crate"])
    assert doc["configured"] and not doc["loadable"] and not doc["observed"]
    assert not doc["ok"] and not doc["prelaunch"]
    (folder / "config.toml").write_text("[features]\nhooks = true\n")
    monkeypatch.setattr(ready, "policy_active", lambda env: True)
    doc = ready.doctor(env, box["crate"])
    assert doc["prelaunch"] and doc["loadable"] and not doc["observed"]
    assert not (box["home"] / ".local").exists()
    monkeypatch.setattr(ready, "owner_confirmation", lambda env: False)
    assert not ready.doctor(env, box["crate"])["prelaunch"]
    assert ready.options([], doc)[:4] == ["--sandbox", "workspace-write",
                                          "--ask-for-approval", "never"]
    for option in ["--yolo", "--dangerously-bypass-hook-trust", "--add-dir", "-c",
                   "--profile", "--config=features.hooks=false", "-aon-request"]:
        with pytest.raises(ValueError):
            ready.options([option], doc)


def test_codex_diagnose_refuses_without_config_and_writes_nothing(box):
    before = list(box["state"].rglob("*"))
    for args in (["doctor", "--host", "codex", "--json"],
                 ["run", "--host", "codex", "--unattended", "--diagnose"]):
        rc, out, err = _run(box, *args)
        assert rc == 1 and json.loads(out)["ok"] is False, (rc, out, err)
    assert not box["log"].exists()
    assert list(box["state"].rglob("*")) == before


def test_readiness_missing_setup_and_nested_worktrees(box):
    env = box["env"]
    cfg = Path(env["CODEX_HOME"]) / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text("[features]\nhooks = SECRET\n")
    for name in ("python3", "python3.11", "python3.12"):
        stub = box["stubs"] / name
        stub.write_text("#!/bin/sh\nexit 1\n")
        stub.chmod(0o755)
    for args in (["commit", "--allow-empty", "-qm", "fixture"],
                 ["worktree", "add", "-qb", "topic", "nested"]):
        subprocess.check_call(["git", *args], env=env)
    for args in (["doctor", "--host", "codex", "--json"],
                 ["run", "--host", "codex", "--unattended", "--diagnose"]):
        rc, out, err = _run(box, *args)
        doc = json.loads(out)
        assert rc == 1 and not doc["prelaunch"] and not doc["ok"] and not doc["roots"]
        errors = " ".join(doc["errors"])
        assert "SECRET" not in out + err and str(cfg) not in out + err
        assert "AttributeError" not in errors and "unobserved" not in errors, errors
        assert "hooks.json" in errors and "agentik.rules" in errors and "--dry-run" in errors
        assert "nested worktrees" in errors, errors
        assert ("invalid" if sys.version_info >= (3, 11) else "Python 3.11") in errors, errors


def test_readiness_configuration_and_observation(box, monkeypatch):
    from claude_session import codex_ready as ready
    env = dict(box["env"], CODEX_THREAD_ID="stub")
    cfg = Path(env["CODEX_HOME"]) / "config.toml"
    cfg.parent.mkdir()
    for key in ("owner_confirmation", "policy_active", "version", "loadable"):
        monkeypatch.setattr(ready, key, lambda env: True)
    monkeypatch.setattr(ready, "configured", lambda env: (True, True))
    doc = ready.doctor(env, box["crate"])
    assert doc["prelaunch"] and not doc["observed"] and not doc["ok"]
    assert "unobserved" in " ".join(doc["errors"])
    monkeypatch.setattr(ready, "observed", lambda env, start: True)
    cfg.write_text("[features]\nhooks = true\n")
    doc = ready.doctor(env, box["crate"])
    assert doc["prelaunch"] and doc["ok"] and not doc["errors"]
    for raw, expected in ((b"[features]\nhooks = false", "disabled"),
                          (b"SECRET\xff", "invalid"), (None, "permissions")):
        if raw is None:
            cfg.unlink()
            cfg.mkdir()
        else:
            cfg.write_bytes(raw)
        doc = ready.doctor(env, box["crate"])
        assert not doc["prelaunch"] and not doc["ok"]
        assert len(doc["errors"]) == 1 and expected in doc["errors"][0], doc
        assert "SECRET" not in str(doc) and str(cfg) not in str(doc)


def test_readiness_missing_hook_or_policy(box, monkeypatch):
    from claude_session import codex_ready as ready
    for key in ("owner_confirmation", "policy_active", "version", "loadable"):
        monkeypatch.setattr(ready, key, lambda env: True)
    env = box["env"]
    local = box["home"] / ".local/bin"
    local.mkdir(parents=True)
    stub = local / "agentik-harness"
    for fresh, missing in (("hooks.json", "rules/agentik.rules"),
                           ("rules/agentik.rules", "hooks.json")):
        action = {"target": str(Path(env["CODEX_HOME"]) / fresh), "status": "fresh"}
        status = {"host": "codex", "ok": True, "actions": [action], "dry_run": True}
        stub.write_text("#!/bin/sh\necho '" + json.dumps(status) + "'\n")
        stub.chmod(0o755)
        doc = ready.doctor(env, box["crate"])
        assert not doc["prelaunch"] and not doc["ok"]
        errors = " ".join(doc["errors"])
        assert missing in errors and fresh not in errors and "--dry-run" in errors, errors


@pytest.mark.skipif(sys.version_info < (3, 11), reason="needs a TOML-capable fallback")
def test_readiness_floor_reader_distinguishes_invalid_toml(box, monkeypatch):
    from types import SimpleNamespace
    from claude_session import codex_ready as ready
    env = box["env"]
    (box["stubs"] / "python3").symlink_to(sys.executable)
    monkeypatch.setattr(ready, "sys", SimpleNamespace(version_info=(3, 9)))
    cfg = Path(env["CODEX_HOME"]) / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text("features.hooks = true\n")
    assert ready.settings(env)["features"]["hooks"] is True
    for text in ("features.hooks = SECRET", 'features.hooks = "SECRET"'):
        cfg.write_text(text)
        doc = ready.doctor(env, box["crate"])
        errors = " ".join(doc["errors"])
        assert "invalid" in errors and "Python 3.11" not in errors, errors
        assert "SECRET" not in errors and str(cfg) not in errors and not doc["prelaunch"]


def test_codex_unattended_probe_only_once(box, monkeypatch):
    from claude_session import codex_hooks as ch, codex_ready as ready, hooks
    # Capture exactly what would cross the launch boundary. Feed the resulting
    # environment to the real readiness hook with an isolated thread record.
    monkeypatch.setattr(ready, "doctor", lambda *a: {"prelaunch": True, "roots": []})
    fx = Fx(box["env"])
    env = {}

    def capture(argv, child):
        assert argv[-1] == ready.START + " " + supervisor.tag
        env.update(child)
        raise OSError("stop before starting the host")

    monkeypatch.setattr(fx, "spawn", capture)
    work = codex_chain.prompt("isolated task")
    supervisor = codex_chain.Chain("isolated", [], work, box["state"], fx, {}, unattended=True)
    assert supervisor.run() == 1
    assert env["AGENTIK_CODEX_WORK"] == work
    env.update(_record(box, 50000))
    monkeypatch.setitem(hooks.HANDLERS, "PreToolUse", lambda p: {})
    pre = {"cwd": str(box["crate"]), "tool_name": "Bash", "tool_input": {"command": "pwd"}}
    assert "deny" in str(ch.handle("PreToolUse", pre, env))
    assert not ready.observed(env, 0)
    assert ready.PROBE == "agentik session status --host codex"
    pre["tool_input"]["command"] = ready.PROBE
    response = ch.handle("PreToolUse", pre, env)
    assert response["hookSpecificOutput"]["additionalContext"] == work
    assert work.endswith(codex_chain.METER)
    assert ready.observed(env, 0)
    assert not ready.observed(dict(env, AGENTIK_CHAIN_GEN="2"), 0)
    assert not ready.observed(env, time.time() + 1)
    assert not ch.handle("PreToolUse", pre, env)


def test_codex_unattended_late_first_count(box, monkeypatch):
    from claude_session import codex_hooks as ch, codex_ready as ready, hooks
    # The work goes out only for a real unattended launch: take the child's own environment.
    monkeypatch.setattr(ready, "doctor", lambda *a: {"prelaunch": True, "roots": []})
    fx = Fx(box["env"])
    env = {}

    def capture(argv, child):
        env.update(child)
        raise OSError("stop before starting the host")

    monkeypatch.setattr(fx, "spawn", capture)
    supervisor = codex_chain.Chain("fixture", [], "private task", box["state"], fx, {}, unattended=True)
    assert supervisor.run() == 1
    env.update(_record(box, 50000))
    path = codex_record.by_thread(codex_record.sessions(env), env["CODEX_THREAD_ID"])
    rows = path.read_bytes().splitlines(keepends=True)
    pre = {"cwd": str(box["crate"]), "tool_name": "Bash",
           "tool_input": {"command": ready.PROBE}}
    calls = []
    monkeypatch.setitem(hooks.HANDLERS, "PreToolUse", calls.append)

    def denied(payload):
        result = ch.handle("PreToolUse", payload, env)
        assert "private task" not in str(result)
        assert not ready.observed(env, 0) and not calls
        spec = result["hookSpecificOutput"]
        assert spec["permissionDecision"] == "deny"
        return spec["permissionDecisionReason"]

    # A corrupt record is a hard failure. On a fresh thread Codex can write
    # the first token_count only after returning the first tool result.
    path.write_bytes(b"broken\n")
    assert ready.PENDING not in denied(pre)
    path.write_bytes(b"".join(rows[:-1]))
    assert ready.PENDING not in denied(dict(pre, tool_input={"command": ready.PROBE + " && pwd"}))
    assert ready.PENDING in denied(pre)
    assert ready.PENDING in ready.START and "retry once" in ready.START
    with path.open("ab") as f:
        f.write(rows[-1])
    spec = ch.handle("PreToolUse", pre, env)["hookSpecificOutput"]
    assert spec["additionalContext"] == "private task"
    assert len(calls) == 1 and ready.observed(env, 0)
    assert not ch.handle("PreToolUse", pre, env)


def test_codex_first_turn_guard_deadline(box, monkeypatch):
    from claude_session import codex_ready as ready
    monkeypatch.setattr(ready, "doctor", lambda env, cwd: {"prelaunch": True, "roots": []})

    poll = 0.1

    class GuardFx(Fx):
        def __init__(self, plan, log):
            super().__init__({**box["env"], "STUB_PLAN": plan, "STUB_LOG": str(log),
                              "STUB_GUARD": "1"})
            self.launch = time.time()
            self.polls = 0
            self.term_polls = []

        def wait(self, proc, timeout):
            rc = super().wait(proc, timeout)
            if rc is None:
                self.polls += 1
            return rc

        def now(self):
            # Count completed waits, excluding interpreter startup and scheduler delays.
            return self.launch + self.polls * poll

        def send(self, proc, sig):
            if sig == signal.SIGTERM:
                self.term_polls.append(self.polls)
            super().send(proc, sig)

    # A completed unguarded turn can stop early. No record must hit the deadline itself.
    for plan in ("norecord", "plain"):
        path = box["tmp"] / f"{plan}.log"
        fx = GuardFx(plan, path)
        c = codex_chain.Chain("fixture", [], "private task", box["state"], fx, {}, unattended=True,
                              record_wait=1, poll=poll)
        assert c.run() == 1
        log = path.read_text()
        assert "private task" not in log and "never" in log and "TERM" in log
        stop = _stops(box)[-1]
        assert bool(stop["session"]) == (plan == "plain")
        if plan == "norecord":
            assert stop["reason"] == "record"
            assert any("no matching" in line for line in fx.said)
            assert stop["sitting_seconds"] >= 1
            assert fx.term_polls == [10]  # first poll at the one-second deadline
            assert not any("no Codex record of this folder" in line for line in fx.said)
        else:
            assert stop["reason"] == "guard"
            assert any("no verified guard" in line for line in fx.said)
            assert all("record could not be read" not in line for line in fx.said)
            assert fx.term_polls == [2]  # read the unguarded turn, then stop


def test_codex_installed_guard_files_and_policy(box):
    from claude_session import codex_ready as ready
    local = box["home"] / ".local/bin"
    local.mkdir(parents=True)
    env = dict(box["env"], PATH=str(local) + ":" + box["env"]["PATH"])
    for plugin, files in ready.OWNER_FILES.items():
        launcher = local / ("agentik-" + plugin)
        source = ROOT.parent / plugin / "plugin/lib"
        if not source.is_dir():
            pytest.skip("this fixture requires the suite checkout")
        tree = box["tmp"] / plugin
        names = list(files)
        if plugin == "session":
            names.extend("claude_session/" + f for f in ("codex_hooks.py", "codex_ready.py", "cli.py"))
        for relative in names:
            dest = tree / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes((source / relative).read_bytes())
        launcher.write_text("#!/bin/sh\nTREE='" + str(tree) + "'\nexit 1\n")
        launcher.chmod(0o755)
    assert ready.owner_confirmation(env)
    (box["tmp"] / "harness/agentik_suite/send.py").write_text("# older\n")
    assert not ready.owner_confirmation(env)
    current = Path(env["CODEX_HOME"])
    stub = local / "agentik-harness"
    fresh = [{"target": str(current / rel), "status": "fresh"}
             for rel in ("hooks.json", "rules/agentik.rules")]
    status = {"host": "codex", "ok": True, "actions": fresh, "dry_run": True}
    stub.write_text("#!/bin/sh\necho '" + json.dumps(status) + "'\n")
    assert ready.configured(env) == (True, True)
    stub = box["stubs"] / "codex"
    stub.write_text("#!/bin/sh\necho '{\"decision\":\"forbidden\"}'\n")
    assert ready.policy_active(env)
    stub.write_text("#!/bin/sh\necho '{\"decision\":\"allow\"}'\n")
    assert not ready.policy_active(env)


@pytest.mark.parametrize("module", ["gatesbatch.py", "gatesconfirm.py"])
def test_codex_installed_guard_holds_the_modules_that_ask_the_owner(box, monkeypatch, module):
    """Row s2-gates-batch-approval: `gates batch` asks for the owner's code as `gates write`
    does, so an installed tree with another text of its module, or without it, is refused."""
    import shutil
    from claude_session import codex_ready as ready
    monkeypatch.setattr(ready, "OWNER_FILES", {"session": ready.OWNER_FILES["session"]})
    tree = box["tmp"] / "tree"
    shutil.copytree(ROOT / "plugin/lib", tree, ignore=shutil.ignore_patterns("__pycache__"))
    launcher = box["home"] / ".local/bin/agentik-session"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\nTREE='" + str(tree) + "'\nexit 1\n")
    launcher.chmod(0o755)
    env = dict(box["env"], PATH=str(launcher.parent) + ":" + box["env"]["PATH"])
    assert ready.owner_confirmation(env)
    installed = tree / "claude_session" / module
    installed.write_bytes(installed.read_bytes() + b"# changed\n")
    assert not ready.owner_confirmation(env)
    installed.unlink()
    with pytest.raises(FileNotFoundError):              # `doctor` reads it as not confirmed
        ready.owner_confirmation(env)


def test_codex_excludes_nested_and_detached_worktrees(box):
    from claude_session import codex_ready as ready
    main = box["tmp"] / "product"
    env = box["env"]
    def git(*words):
        subprocess.check_call(["git", "-C", str(main), *words], env=env)
    main.mkdir()
    git("init", "-q")
    git("commit", "--allow-empty", "-qm", "fixture")
    child = main / ".claude/worktrees/topic"
    check = main / ".claude/worktrees/publish-check-fixture"
    git("worktree", "add", "-qb", "topic", str(child))
    git("worktree", "add", "-q", "--detach", str(check))
    (box["crate"] / "suite.json").write_text(json.dumps({"repos": [{"name": "product"}]}))
    roots = {Path(row) for row in ready.roots(env, box["crate"])}
    assert child.resolve() in roots and check.resolve() not in roots and main.resolve() not in roots
    assert not any(a in b.parents for a in roots for b in roots)


def test_codex_doctor_loads_installed_adapter_without_writes(box, monkeypatch):
    import shutil
    from claude_session import codex_ready as ready, install, SEMVER
    env = dict(box["env"], AGENTIK_PYTHON=sys.executable)
    for key in ("owner_confirmation", "policy_active", "version"):
        monkeypatch.setattr(ready, key, lambda env: True)
    monkeypatch.setattr(ready, "configured", lambda env: (True, True))
    launcher = box["home"] / ".local/bin/agentik-session"
    launcher.parent.mkdir(parents=True)
    tree = box["home"] / ".local/share/agentik-session/fixture"
    shutil.copytree(ROOT / "plugin/lib", tree, ignore=shutil.ignore_patterns("__pycache__"))
    launcher.write_text(install.launcher_text(tree, SEMVER))
    launcher.chmod(0o755)
    before = list(box["home"].rglob("*"))
    doc = ready.doctor(env, box["crate"])
    assert doc["prelaunch"] and doc["loadable"] and not doc["observed"], doc
    assert list(box["home"].rglob("*")) == before
    for entry in ("agentik-session", "claude_session/codex_record.py"):
        target = tree / entry
        target.rename(tree / "saved")
        doc = ready.doctor(env, box["crate"])
        assert not doc["loadable"] and not doc["prelaunch"] and not doc["ok"], doc
        (tree / "saved").rename(target)


def test_codex_named_landing_and_follow_up_without_pending_job(box):
    from claude_session import resume
    def git(*args):
        return subprocess.check_output(["git", *args], text=True, env=box["env"]).strip()
    git("commit", "--allow-empty", "-qm", "first")
    git("branch", "finished")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    sha = git("rev-parse", "--short", "HEAD")
    def next_act(action, jobs=()):
        return resume._next("## Next act\nRESPAWN: " + action + "\nNext item\n", jobs, box["crate"])
    assert next_act("land finished") == "Next item"
    assert next_act("land " + sha + " and verify installation") == "verify installation"
    assert next_act("land finished, then verify installation.") == "verify installation."
    assert next_act("land unknown").startswith("Reconcile")
    assert next_act("land unfinished").startswith("Reconcile")
    assert next_act("land finished and land unknown").startswith("Reconcile")
    evidence = dict(job_id="demo", branch="finish", expected_sha="a"*40, moved=True,
                    on_origin_main=True, state="passed")
    assert next_act("land finish-extra", [evidence]).startswith("Reconcile")
    assert next_act("verify installation then land finished").startswith("verify installation")


def test_codex_wait_chain_releases_power_on_interrupt(box, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from claude_session import cli, codex_process as cp, gate
    helper = Mock()
    monkeypatch.setattr(cp.sys, "platform", "darwin")
    popen = Mock(return_value=helper)
    monkeypatch.setattr(cp.subprocess, "Popen", popen)
    env = dict(box["env"], AGENTIK_CHAIN="fixture", CODEX_THREAD_ID="thread")
    monkeypatch.setattr(gate, "chain_taker", lambda root, env, sid: gate.environment_chain(env))

    def wait(root, name, sid, timeout):
        assert sid == "thread" and name == "codex:fixture"
        assert popen.called and not helper.terminate.called
        raise KeyboardInterrupt

    monkeypatch.setattr(gate, "wait_chain", wait)
    args = SimpleNamespace(id=None, strict=False, json=False, timeout=5)
    with pytest.raises(KeyboardInterrupt):
        cli._gate_wait_chain(box["state"], args, env)
    helper.terminate.assert_called_once()
    helper.wait.assert_called_once()


@pytest.mark.skipif(not Path("/bin/zsh").exists(), reason="requires interactive zsh")
@pytest.mark.parametrize("finish", ["interrupt", "terminate"])
def test_codex_zsh_job_control(box, finish):
    """A real controlling terminal, a disposable shell and a foreground TUI surrogate."""
    import pty
    import select
    import shlex

    stub = box["stubs"] / "codex"
    stub.write_text("#!" + sys.executable + "\n" + r'''
import os, signal

def report(what):
    print(what, os.getpid(), os.getppid(), os.tcgetpgrp(0) == os.getpgrp(), flush=True)

signal.signal(signal.SIGTSTP, signal.SIG_DFL)
signal.signal(signal.SIGINT, signal.SIG_DFL)
signal.signal(signal.SIGCONT, lambda *_: report("continued"))
report("started")
while True:
    if input() == "pause":
        os.kill(0, signal.SIGTSTP)
''')
    env = {**box["env"], "ZDOTDIR": str(box["home"]), "PS1": "ready%# ",
           "TERM": "dumb", "HISTFILE": "/dev/null"}
    shell, master = pty.fork()
    if shell == 0:
        os.execve("/bin/zsh", ["zsh", "-fi"], env)
    buf = bytearray()

    def expect(pattern):
        deadline = time.monotonic() + scaled(7)
        while time.monotonic() < deadline:
            match = re.search(pattern, buf)
            if match:
                groups = match.groups()
                del buf[:match.end()]
                return groups
            if select.select([master], [], [], 0.1)[0]:
                block = os.read(master, 4096)
                if not block:
                    break
                buf.extend(block)
        pytest.fail("missing %r in %r" % (pattern, bytes(buf)[-600:]))

    prompt = rb"ready[%#] "
    child = None
    try:
        expect(prompt)
        cmd = shlex.join([sys.executable, "-m", "claude_session", "run", "--host", "codex"])
        os.write(master, (cmd + "\n").encode())
        pid, parent = expect(rb"started (\d+) (\d+) True")
        child = int(pid)
        for suspend in (b"\x1a", b"pause\n"):
            os.write(master, suspend)
            expect(prompt)
            os.write(master, b"fg\n")
            assert expect(rb"continued (\d+) (\d+) True") == (pid, parent)
        if finish == "interrupt":
            os.write(master, b"\x03")
        else:
            os.kill(int(parent), signal.SIGTERM)
        expect(prompt)
        with pytest.raises(ProcessLookupError):
            os.kill(child, 0)
        child = None
    finally:
        if child:
            try:
                os.kill(child, signal.SIGKILL)
            except ProcessLookupError:
                pass
        os.close(master)
        try:
            os.kill(shell, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(shell, 0)


def test_codex_suspend_does_not_expire_record_watchdog(box, monkeypatch):
    from unittest.mock import Mock
    fx = Mock()
    fx.wait.side_effect = [codex_chain._STOPPED, None, 0]
    fx.now.side_effect = [10, 130, 131]
    c = codex_chain.Chain("fixture", [], "work", box["state"], fx, {}, record_wait=5)
    find = Mock(return_value=(None, False))
    monkeypatch.setattr(c, "_find", find)
    assert c._watch(Mock(), 9) == (0, None, None, None)
    find.assert_called_once_with(9)
    fx.suspend.assert_called_once()
    fx.send.assert_not_called()


def test_footer_text_preserves_full_model_display_name_or_id():
    from claude_session import codex_statusline
    model = {"id": "sample-model-2026-12", "display_name": "Sample Model (High)"}
    snapshot = {"thread": {"model": model}}
    prefix = "ak-cod · ctx unknown · 7d unknown · project unknown · "
    assert codex_statusline.text(snapshot) == prefix + model["display_name"]
    del model["display_name"]
    assert codex_statusline.text(snapshot) == prefix + model["id"]
    assert codex_statusline.text({}) == prefix + "model unknown"


def _footer(snapshot, now=NOW):
    from claude_session import codex_statusline
    tree = codex_statusline.render(snapshot, now)
    assert tree["props"] == {"wrap": "wrap", "rowGap": 0, "gap": 1}
    title, *fields = tree["children"]
    assert title == {"type": "text", "props": {"color": "primary"}, "children": ["ak-cod"]}
    return [(n["children"][0], n["props"].get("color")) for n in fields]


@pytest.mark.parametrize("used,word,color", [
    (19, "19% used", "green"), (80, "80% used", "green"), (80.5, "81% used", "yellow"),
    (81, "81% used", "yellow"), (94, "94% used", "yellow"), (94.5, "95% used", "red"),
    (95, "95% used", "red"), (103, "103% used", "red"), (0, "0% used", "green"),
    (-1, "unknown", None), (True, "unknown", None), ("81", "unknown", None),
    (float("inf"), "unknown", None), (float("nan"), "unknown", None)])
def test_footer_consumption(used, word, color):
    week = {"window_minutes": 10080, "used_percent": used}
    limit = {"limit_id": "codex", "primary_limit": week}
    other = {"limit_id": "other", "primary_limit": {**week, "used_percent": 77}}
    snapshot = {"account": {"rate_limits": [other, limit]}}
    assert _footer(snapshot)[1] == ("7d " + word, color or "primary")
    assert not any(word.startswith("5h") for word, _ in _footer(snapshot))
    assert _footer({"account": {"rate_limits": [other]}})[1] == ("7d unknown", "primary")


def test_footer_windows():
    limit = {"limit_id": "codex", "secondary_limit": {"window_minutes": 300, "unlimited": True},
             "primary_limit": {"window_minutes": 10080, "used_percent": 19, "resets_at": NOW + 60}}
    snapshot = {"account": {"rate_limits": [limit]}}
    reset = time.strftime("%a %H:%M", time.localtime(NOW + 60))
    for five in ({"unlimited": True, "used_percent": 0}, {}, {"used_percent": -1},
                 {"used_percent": True}, {"used_percent": "0"}):
        limit["secondary_limit"] = {"window_minutes": 300, **five}
        assert _footer(snapshot)[1] == (f"7d 19% used (resets {reset})", "green")
    limit["secondary_limit"] = {"window_minutes": 300, "used_percent": 50, "resets_at": NOW + 30}
    assert _footer(snapshot)[1][0] == "5h 50% used (resets " + time.strftime(
        "%H:%M", time.localtime(NOW + 30)) + ")"


def test_footer_context(monkeypatch, tmp_path):
    from claude_session import cli
    ctx = {}
    snapshot = {"thread": {"workspace": {"cwd": str(tmp_path)}, "usage": {"context": ctx}}}
    monkeypatch.setattr(cli, "_codex_session", lambda *a: {"checkpoint_at": 0.8})
    for count, pct, warning in [(0, 0, ""), (158605, 61, ""), (206719, 80, ""),
                                (206720, 80, " CHECKPOINT"), (232559, 90, " CHECKPOINT"),
                                (232560, 90, " EXIT")]:
        ctx.update(used_tokens=count, context_window_size=258400, used_percentage=22)
        assert _footer(snapshot)[0][0] == f"ctx {pct}%{warning} ({count / 1000:.1f}K/258.4K)"
    ctx.update(used_tokens=158605)
    monkeypatch.setattr(cli, "_codex_session", lambda *a: {"checkpoint_at": 0.6})
    assert _footer(snapshot)[0][0] == "ctx 61% CHECKPOINT (158.6K/258.4K)"
    ctx.clear()
    ctx.update(used_percentage=42.5)
    assert _footer(snapshot)[0][0] == "ctx 43%"
    for bad in (None, -1, True, float("nan"), "0"):
        ctx.update(used_percentage=bad, used_tokens=bad, context_window_size=100)
        assert _footer(snapshot)[0] == ("ctx unknown", "primary")


@pytest.mark.parametrize("finish", ["task_complete", "turn_aborted"])
def test_footer_supervisor(box, monkeypatch, finish):
    from unittest.mock import Mock
    from claude_session import store
    monkeypatch.setenv("XDG_STATE_HOME", box["env"]["XDG_STATE_HOME"])
    fx = Mock()
    c = codex_chain.Chain("fixture", [], "work", box["state"], fx,
                          lambda: c.g, cwd=box["crate"])
    c.env, c.gen, c.started = box["env"], 1, NOW
    c.home.mkdir(parents=True)
    launch = {"gen": 1, "cwd": c.cwd, "started": NOW}
    path = c.home / "launch.json"
    path.write_text(json.dumps(launch))
    day = codex_record.sessions(c.env) / time.strftime("%Y/%m/%d", time.localtime(NOW))
    own = _old_record(day, c.cwd, NOW)
    worker = _old_record(day, c.cwd, NOW, "worker-0001", open_turn=True)
    thread = {"id": "made-up-0010", "workspace": {"cwd": c.cwd}}
    snap = {"thread": thread}
    monkeypatch.setattr(c, "_find", lambda start: (codex_record.Reader(own), False))
    proof = {"charter_path": NOTE, "commit_sha": "1" * 40}   # a verified handoff names its commit
    verify = Mock(return_value=proof)
    monkeypatch.setattr(codex_chain, "verified", verify)
    monkeypatch.setattr(c, "_capped", lambda now: False)
    clock = [NOW + 1]
    fx.now.side_effect = lambda: clock[0]

    def check(seconds, expected=None, color=None):
        clock[0] = NOW + seconds
        actual = [item for item in _footer(snap, clock[0]) if item[0].startswith("respawn")]
        assert actual == ([(expected, color)] if expected else [])

    def ticks():
        c.g.update(floor=0, settle=60)
        yield None
        check(1, "respawn in 1:00", "yellow")
        check(1.01, "respawn in 1:00", "yellow")
        thread["id"] = "foreign-0001"
        check(1)
        thread["id"] = "made-up-0010"
        thread["workspace"]["cwd"] = "/wrong"
        check(1)
        thread["workspace"]["cwd"] = c.cwd
        path.write_text(json.dumps({**launch, "gen": 2}))
        check(1)
        path.write_text(json.dumps(launch))
        check(20)
        for tick, shown, color in [(50, "0:11", "yellow"), (51, "0:10", "red"), (60, "0:01", "red")]:
            clock[0] = NOW + tick
            yield None
            check(tick, "respawn in " + shown, color)
        check(61, "respawn in 0:00", "red")
        yield None
        check(61, "respawn held: another turn", "yellow")
        with own.open("a") as f:
            f.write(json.dumps(task_started(NOW + 62)) + "\n")
        clock[0] = NOW + 62
        yield None
        check(62)
        with own.open("a") as f:
            f.write(json.dumps(task_complete(NOW + 63)) + "\n")
        clock[0] = NOW + 63
        yield None
        check(63, "respawn in 1:00", "yellow")
        c.g.update(floor=3664)
        yield None
        check(63, "respawn in 1:00:01", "yellow")
        yield codex_chain._STOPPED
        check(63)
        c.g.update(floor=0, settle=0)
        (c.home / "STOP").touch()
        yield None
        check(63, "respawn held: stop file", "yellow")
        (c.home / "STOP").unlink()
        monkeypatch.setattr(c, "_capped", lambda now: True)
        yield None
        check(63, "respawn held: restart cap", "yellow")
        monkeypatch.setattr(c, "_capped", lambda now: False)
        verify.side_effect = ValueError("changed")
        yield None
        check(63)
        verify.side_effect = None
        yield None
        check(63, "respawn held: another turn", "yellow")
        with worker.open("a") as f:
            f.write(json.dumps({"type": "event_msg", "payload": {"type": finish}}) + "\n")
        c.g.update(settle=60)
        broken = Mock(side_effect=OSError("full"))
        monkeypatch.setattr(store, "_write_private", broken)
        yield None
        broken.assert_called_once()
        check(63)
        c.g.update(settle=0)
        yield None
        check(63)
        yield 0

    fx.wait.side_effect = ticks()
    proc = Mock()
    assert c._watch(proc, NOW)[1] == "launcher"
    fx.send.assert_called_once_with(proc, signal.SIGINT)


def test_footer_stdio_thread_and_notice_validation(box, monkeypatch):
    from claude_session import codex_countdown
    monkeypatch.setenv("XDG_STATE_HOME", box["env"]["XDG_STATE_HOME"])
    now = time.time()
    cwd = str(box["crate"])
    thread = {**SNAPSHOT["thread"], "workspace": {"cwd": cwd}, "id": "thread-0001",
              "usage": {"context": {"used_tokens": 158605, "context_window_size": 258400}}}
    launch = box["state"] / "respawn-codex" / "fixture" / "launch.json"
    launch.parent.mkdir(parents=True)
    launch.write_text(json.dumps({"gen": 2, "started": now, "cwd": cwd}))
    notice = codex_countdown.Notice(box["state"], "fixture", cwd)
    notice.show(thread["id"], 2, now, now, now + 60)
    assert notice.path.stat().st_mode & 0o777 == 0o600
    states = [thread, {**thread, "id": "other-0001"}, {**thread, "agent": {"state": "working"}}]
    account = {"rate_limits": [{"limit_id": "codex", "secondary_limit": {
        "window_minutes": 10080, "used_percent": 19}}]}
    params = [{"uri": "ui://agentik-session/band",
               "_meta": {"com.openai/codex-statusline-state": {"account": account, "thread": th}}}
              for th in states]
    calls = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": "resources/read",
                                "params": p}) + "\n" for i, p in enumerate(params))
    result = subprocess.run([sys.executable, "-m", "claude_session", "codex-statusline"],
                            env=box["env"], capture_output=True, text=True, check=True,
                            input=calls, timeout=scaled(10))
    first, other, resumed = [json.loads(json.loads(line)["result"]["contents"][0]["text"])
                             for line in result.stdout.splitlines()]
    title, countdown, *fields = first["children"]
    assert title["children"] == ["ak-cod"]
    assert countdown["children"][0].startswith("respawn in ")
    assert countdown["props"]["color"] == "yellow"
    assert [title, *fields] == other["children"] == resumed["children"]
    assert fields[0]["children"] == ["ctx 61% (158.6K/258.4K)"]
    assert fields[1]["children"] == ["7d 19% used"]
    assert [n["props"]["color"] for n in other["children"]] == [
        "primary", "primary", "green", "primary", "primary"]
    doc = json.loads(notice.path.read_text())
    for bad in ({"gen": True}, {"at": now + 1}, {"deadline": "soon"}, {"hold": "unknown"},
                {"chain": ".."}, {"started": now - 1}, {"thread": "other-0001"}):
        notice.path.write_text(json.dumps({**doc, **bad}))
        assert _footer({"thread": thread}, now)[0][0].startswith("ctx ")
    for raw in ("{", " " * 65537 + json.dumps(doc)):
        notice.path.write_text(raw)
        assert _footer({"thread": thread}, now)[0][0].startswith("ctx ")


def test_observation_export_only_for_host_scoped_json(box):
    from claude_session import codex_countdown, codex_hooks

    env = _record(box, 50000)
    thread = env["CODEX_THREAD_ID"]
    cwd = str(box["crate"])
    now = time.time()
    start = NOW - 1
    launch = box["state"] / "respawn-codex" / "fixture" / "launch.json"
    launch.parent.mkdir(parents=True)
    launch.write_text(json.dumps({"gen": 2, "started": start, "cwd": cwd}))
    notice = codex_countdown.Notice(box["state"], "fixture", cwd)
    notice.show(thread, 2, start, now, now, "stop file")
    stamp = codex_hooks.stamp_path({**box["env"], **env})
    stamp.parent.mkdir(parents=True, exist_ok=True)
    guard = {"thread_id": thread, "chain": "fixture", "generation": "2",
             "at": now, "pre_tool": True, "extra": "private"}
    stamp.write_text(json.dumps(guard))

    def listing(*args):
        rc, raw, err = _run(box, "status", "--all", "--json", *args)
        assert rc == 0, err
        row, = json.loads(raw)["sittings"]
        return row

    assert "observation" not in listing()
    row = listing("--host", "codex")
    assert row["observation"] == {"generation": 2, "guard_at": now,
                                  "hold": "stop file", "at": now}
    assert all(secret not in json.dumps(row) for secret in (cwd, "private", "fixture"))
    assert json.loads(stamp.read_text()) == guard
    assert not box["log"].exists()


def test_observation_export_does_not_borrow_other_generations(box):
    from claude_session import codex_countdown, codex_hooks

    env = {**box["env"], **_record(box, 50000)}
    thread = env["CODEX_THREAD_ID"]
    cwd, start = str(box["crate"]), NOW - 1
    launch = box["state"] / "respawn-codex" / "fixture" / "launch.json"
    launch.parent.mkdir(parents=True)
    launch.write_text(json.dumps({"gen": 2, "started": start, "cwd": cwd}))
    notice = codex_countdown.Notice(box["state"], "fixture", cwd)
    notice.show(thread, 2, start, NOW, NOW, "restart cap")
    stamp = codex_hooks.stamp_path(env)
    stamp.parent.mkdir(parents=True, exist_ok=True)
    guard = {"thread_id": thread, "chain": "fixture", "generation": "2",
             "at": NOW, "pre_tool": True}
    for bad in ({"thread_id": "other"}, {"chain": "other"}, {"generation": "1"},
                {"at": NOW + 1}, {"at": start - 1}, {"pre_tool": 1}):
        stamp.write_text(json.dumps({**guard, **bad}))
        row, = codex_chain.sittings(env, NOW, observations=True)
        assert row["observation"]["guard_at"] is None
    for when in (NOW - 1, NOW + 7):
        row, = codex_chain.sittings(env, when, observations=True)
        assert row["observation"] is None
    launch.write_text(json.dumps({"gen": 3, "started": start, "cwd": cwd}))
    row, = codex_chain.sittings(env, NOW, observations=True)
    assert row["observation"] is None


@pytest.mark.parametrize("part,first", [
    ("launch", '"gen":3'), ("notice", '"hold":null'),
    ("stamp", '"generation":"1"'), ("stamp", '"pre_tool":false'),
])
def test_ambiguous_codex_observation_is_unavailable(box, part, first):
    from claude_session import codex_countdown, codex_hooks, codex_ready

    env = dict(box["env"], **_record(box, 50000))
    env.update(AGENTIK_CHAIN="fixture", AGENTIK_CHAIN_GEN="2")
    thread, cwd = env["CODEX_THREAD_ID"], str(box["crate"])
    launch = box["state"] / "respawn-codex" / "fixture" / "launch.json"
    launch.parent.mkdir(parents=True)
    launch.write_text(json.dumps({"gen": 2, "started": NOW - 1, "cwd": cwd}))
    notice = codex_countdown.Notice(box["state"], "fixture", cwd)
    notice.show(thread, 2, NOW - 1, NOW, NOW, "restart cap")
    stamp = codex_hooks.stamp_path(env)
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(json.dumps(dict(thread_id=thread, chain="fixture", generation="2", at=NOW, pre_tool=True)))
    assert codex_ready.observed(env, NOW - 1)
    assert codex_countdown.observation(env, thread, cwd, NOW)["guard_at"] == NOW

    path = {"launch": launch, "notice": notice.path, "stamp": stamp}[part]
    ambiguous = "{" + first + "," + path.read_text()[1:]
    path.write_text(ambiguous)
    row, = codex_chain.sittings(env, NOW, observations=True)
    if part == "stamp":
        assert not codex_ready.observed(env, NOW - 1)
        assert not codex_hooks.observed(env)
        assert row["observation"]["guard_at"] is None
        assert row["observation"]["hold"] == "restart cap"
    else:
        assert row["observation"] is None
        assert codex_countdown.current(env, thread, cwd, NOW) is None
    assert path.read_text() == ambiguous
    assert not box["log"].exists()


def test_manual_default_codex_run_extends_only_this_launch(box, monkeypatch):
    from claude_session import chain, cli
    env = dict(box["env"], STUB_PLAN="respawn,quit", STUB_WAIT="5")
    for _ in range(40):
        _claude_restart(box, "codex:X")
    before = ledger.path(box["state"]).read_bytes()
    fx = Fx(env)
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(cli, "_rex_foreground", lambda: True)
    monkeypatch.setattr(codex_chain, "Effects", lambda: fx)
    assert cli.main(["run", "--host", "codex", "--chain", "X", "--profile", "frontier",
                     "--floor", "0", "--settle", "0"]) == 0
    assert len(_starts(box["log"].read_text().splitlines())) == 2
    assert ledger.path(box["state"]).read_bytes().startswith(before)
    rows = ledger.read_chains(box["state"])
    assert (rows[-2]["restarts_24h"], rows[-2]["cap"]) == (41, 80)
    assert any("40 restarts remaining" in line for line in fx.said)
    assert any("39 restarts remaining" in line for line in fx.said)
    saved = json.loads((box["state"] / "respawn-codex/X/start.json").read_text())
    assert "cap" not in saved["flags"] and "--cap" not in saved["argv"]


def test_no_restart_if_ledger_fails_after_interrupt(box, monkeypatch):
    send = Fx.send

    def interrupt(self, proc, sig):
        send(self, proc, sig)
        if sig == signal.SIGINT:
            ledger.path(box["state"]).write_bytes(b"\xff")

    monkeypatch.setattr(Fx, "send", interrupt)
    rc, said, log, c = _chain(box, "respawn,quit")
    assert len(_starts(log)) == 1 and "INT" in log
    assert c.restarts == 0 and any("chain stopped (cap" in line for line in said)
    assert ledger.path(box["state"]).read_bytes().startswith(b"\xff")


def test_only_manual_foreground_launch_qualifies(monkeypatch):
    from types import SimpleNamespace
    from claude_session import cli
    args = SimpleNamespace(_ux_flags={}, unattended=False)
    monkeypatch.setattr(cli, "_rex_foreground", lambda: False)
    assert not cli._manual_launch(args)
    monkeypatch.setattr(cli, "_rex_foreground", lambda: True)
    assert cli._manual_launch(args)
    args.unattended = True
    assert not cli._manual_launch(args)
    args.unattended = False
    args._ux_flags["no_input"] = True
    assert not cli._manual_launch(args)


def test_unnamed_codex_launch_honors_frontier_zero_cap(box, monkeypatch):
    from claude_session import chain, cli, resolver
    env = dict(box["env"], STUB_PLAN="respawn,quit", STUB_WAIT="5")
    user = resolver._user_file(env)
    user.parent.mkdir(parents=True, exist_ok=True)
    user.write_text("profiles:\n  frontier:\n    respawn: {cap: 0}\n")
    fx = Fx(env)
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(cli, "_rex_foreground", lambda: True)
    monkeypatch.setattr(codex_chain, "Effects", lambda: fx)
    assert cli.main(["run", "--host", "codex", "--floor", "0", "--settle", "0"]) == 0
    log = box["log"].read_text().splitlines()
    assert len(_starts(log)) == 1 and "INT" not in log
    assert _stops(box)[-1]["reason"] == "cap"
    assert any("0 restarts remaining" in line for line in fx.said)
