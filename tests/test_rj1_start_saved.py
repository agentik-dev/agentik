"""Packet rj1-start-saved (design/43 items 1, 2, 3, 10 and 11): the launcher saves how it was
started, a sitting's process is on record, and a sitting resumed outside its chain is told.

Every case runs in the per-test temp HOME and state root (conftest); the chain runs on
test_chain's fake effects, so no test starts claude. The process a hook finds is made up, since
the suite may itself run under one."""
import fcntl
import json
import os
import signal
import stat
import time
from pathlib import Path

import pytest

from claude_session import chain, gate, harness, hooks, ledger, resolver, store

from test_chain import (FAST, RESPAWN_TEXT, _chain, _cli, _frun, _fx, _lines, _state, end,
                        fake, respawn_seq)  # noqa: F401
from test_in3_line import two  # noqa: F401
from test_rs2_start_launcher import CHAIN, PROFILE, PROMPT, _start, desk  # noqa: F401

FIELDS = {"format", "launched", "cwd", "argv", "argv_again", "args", "args_again", "names",
          "profile", "config_dir", "flags"}
LEFT = ("this sitting belongs to the chain {}, and its launcher is gone: nothing restarts it and "
        "its gate results wait. ")
REJOIN = LEFT + "To rejoin: exit, then agentik session run --rejoin {}"
OWN = LEFT + "The chain is started again by its own start line"
SID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture(autouse=True)
def _nothing_named_runs_as_at_the_pin(monkeypatch):
    """Packet ux3-run-starter R2, R4: these chains start in a temp folder with no
    history/sittings/ and nothing named, which `run` now reads as starter (its own tests are
    test_ux3_run_starter.py); here each runs as before, as in a set-up folder (st1 C4)."""
    from claude_session import cli
    monkeypatch.setattr(cli, "run_starter", lambda cwd, env: False)


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    for k in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR", "CLAUDE_SESSION_HELPER", "RELAY_ROW"):
        monkeypatch.delenv(k, raising=False)
    real = harness.claude_process
    monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: os.getpid())
    monkeypatch.undo_process = lambda: monkeypatch.setattr(harness, "claude_process", real)


def home(name="c1") -> Path:
    return _state() / "respawn" / name


def doc(name, where="c1"):
    return json.loads((home(where) / name).read_text())


def mode(name, where="c1"):
    return stat.S_IMODE(os.stat(home(where) / name).st_mode)


def both(where="c1"):
    return [(home(where) / n).read_bytes() for n in (chain.LAUNCHER, chain.START)]


# ---- A1: the two files -----------------------------------------------------------------------

def test_a1_run_saves_its_start(desk, monkeypatch):                            # noqa: F811
    monkeypatch.setenv(PROFILE, "frontier")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(desk.work / "ccd"))
    fx = desk.plans([end(1)])
    rc, _, err = _cli("run", "--chain", "c1", "--cap", "5", "--", "--model", "opus", "go")
    assert rc == 0, err
    assert doc("launcher.json") == {"pid": os.getpid(), "started": chain.proc_started(os.getpid())}
    d = doc("start.json")
    assert set(d) == FIELDS
    assert d["format"] == 1 and d["cwd"] == os.getcwd() and d["flags"] == {"cap": 5}
    words = ["agentik", "session", "run", "--chain", "c1", "--cap", "5", "--", "--model", "opus", "go"]
    assert d["argv"] == d["argv_again"] == words
    assert d["args"] == d["args_again"] == fx.procs[0].argv[3:]
    assert (d["names"], d["profile"], d["config_dir"]) == ({}, "frontier", str(desk.work / "ccd"))
    assert mode("launcher.json") == mode("start.json") == 0o600
    assert chain.saved_start(_state(), "c1") == d


def test_a1_an_absent_profile_and_folder_are_absent_and_an_empty_one_is_not(desk, monkeypatch):   # noqa: F811
    desk.plans([end(1)])
    assert _cli("run", "--chain", "c1", "--", "--model", "opus", "go")[0] == 0
    assert (doc("start.json")["profile"], doc("start.json")["config_dir"]) == (None, None)
    monkeypatch.setenv(PROFILE, "")
    assert _cli("run", "--chain", "c1", "--", "--model", "opus", "go")[0] == 0
    assert (doc("start.json")["profile"], doc("start.json")["config_dir"]) == ("", None)


def test_a1_start_saves_its_start(desk):                                       # noqa: F811
    fx = desk.plans([end(1)])
    rc, _, err = _start("orchestrator-opus", "--max-turns", "5", "--", "do the first thing")
    assert rc == 0, err
    c = desk.chains[0]
    d = doc("start.json", c.name)
    assert set(d) == FIELDS and mode("start.json", c.name) == mode("launcher.json", c.name) == 0o600
    assert d["argv"] == ["agentik", "session", "start", "orchestrator-opus", "--max-turns", "5", "--",
                         "do the first thing"]
    assert d["argv_again"] == c.argv_again and PROMPT in d["argv_again"]
    assert d["args"] == fx.procs[0].argv[3:] and d["args_again"] == c.again
    assert d["names"] == c.names and d["names"]["CLAUDE_SESSION_MAX_TURNS"] == "5"
    assert all(fx.procs[0].env[k] == v for k, v in d["names"].items())
    assert (d["profile"], d["flags"]) == ("orchestrator-opus", {})


def test_a1_the_names_a_review_adds_are_saved(desk):                           # noqa: F811
    from types import SimpleNamespace
    from claude_session import cli
    desk.plans([end(1)])
    ns = SimpleNamespace(chain="c1", claude_args=["--model", "opus", "go"], dry_run=False,
                         raw_argv=["run"])
    os.environ["RJ1_NAME"] = ""
    try:
        assert cli.cmd_run(ns, extra_env={"RJ1_NAME": "v"}) == 0
    finally:
        del os.environ["RJ1_NAME"]
    assert doc("start.json")["names"] == {"RJ1_NAME": "v"}


def test_a1_a_refused_launch_leaves_a_running_chain_s_two(desk, tmp_path, monkeypatch):   # noqa: F811
    fx = desk.plans([end(1)])
    assert _cli("run", "--chain", "c1", "--", "--model", "opus", "go")[0] == 0
    was = both()
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    with open(home() / "lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rc = _cli("run", "--chain", "c1", "--", "--model", "opus", "another")[0]
    assert rc == 2 and "already runs" in fx.said[-1] and both() == was


@pytest.mark.parametrize("how", ["lock", "guards"])
def test_a1_a_refused_first_launch_writes_neither(desk, monkeypatch, how):     # noqa: F811
    fx = desk.plans([end(1)])
    home().mkdir(parents=True)

    def broken():
        raise resolver.ResolveError("no")
    held = open(home() / "lock", "a")
    try:
        if how == "lock":
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        c = chain.Chain("c1", ["go"], _state(), fx, broken if how == "guards" else dict(FAST))
        assert c.run() == 2
    finally:
        held.close()
    assert not (home() / "launcher.json").exists() and not (home() / "start.json").exists()


@pytest.mark.parametrize("name", ["start.json", "launcher.json"])
def test_a1_a_failed_write_removes_the_old_file_and_goes_on(fake, monkeypatch, name):   # noqa: F811
    fx = _fx(monkeypatch, [[end(1)]])
    assert _frun(fx, FAST) == 0 and (home() / name).exists()
    real = store._write_private

    def full(path, text):
        if Path(path).name == name:
            raise OSError(28, "No space left on device")
        return real(path, text)
    monkeypatch.setattr(store, "_write_private", full)
    fx = _fx(monkeypatch, [[end(1)]])
    assert _frun(fx, FAST) == 0 and len(fx.procs) == 1
    said = [l for l in fx.said if name in l]
    assert len(said) == 1 and said[0].startswith(f"c1: {name} was not written (") \
        and "No space left" in said[0]
    assert not (home() / name).exists()
    other = {"start.json": "launcher.json", "launcher.json": "start.json"}[name]
    assert (home() / other).exists()


def test_a1_a_folder_that_is_gone_is_a_failed_write(fake, monkeypatch):        # noqa: F811
    fx = _fx(monkeypatch, [[end(1)]])

    def gone():
        raise FileNotFoundError(2, "No such file or directory")
    monkeypatch.setattr(chain.os, "getcwd", gone)
    fx.said.clear()
    c = _chain(fx, dict(FAST))
    c._save_start({})
    assert len(fx.said) == 1 and "start.json was not written" in fx.said[0]
    assert (home() / "launcher.json").exists()


def test_a1_no_verb_prints_a_saved_value(desk, monkeypatch, capsys):           # noqa: F811
    fx = desk.plans([end(1)])
    secret = "zz-made-up-value"
    c = chain.Chain("c1", ["--settings", secret, "go"], _state(), fx, dict(FAST),
                    argv=["agentik", "session", "run"], names={"RJ1_NAME": secret})
    assert c.run() == 0
    assert secret in (home() / "start.json").read_text()
    assert not any(secret in l for l in fx.said)
    for verb in (["report", "--chains"], ["status"], ["doctor"]):
        _, out, err = _cli(*verb)
        assert secret not in out + err, verb
    assert secret not in ledger.path(_state()).read_text()


# ---- A2: the launch time ---------------------------------------------------------------------

def test_a2_the_launch_time_ties_the_three(fake, monkeypatch):                 # noqa: F811
    fx = _fx(monkeypatch, [respawn_seq(fake.charter) + [end(7200)], [end(9)]])
    assert _frun(fx, FAST) == 0 and len(fx.procs) == 2
    at = doc("start.json")["launched"]
    sit = doc("sitting.json")
    assert isinstance(at, float) and sit["launched"] == at < sit["at"]          # a restart's too
    assert [r["launched"] for r in _lines("stop")] == [at]
    assert "launched" not in _lines("restart")[0]


def test_a2_a_hangup_s_stop_line_carries_it(fake, monkeypatch):                # noqa: F811
    box = {}
    fx = _fx(monkeypatch, [[(5, lambda f, p: box["c"].got.append(signal.SIGHUP)), end(9)]])
    box["c"] = c = _chain(fx, dict(FAST))
    c.run()
    (stop,) = _lines("stop")
    assert (stop["reason"], stop["launched"]) == ("hangup", doc("start.json")["launched"])


def test_a2_the_writer_knows_the_key_on_a_stop_alone():
    entry = {"kind": "stop", "chain": "c1", "launched": 5.5}
    ledger.append_chain(_state(), entry)
    assert _lines("stop")[0]["launched"] == 5.5
    with pytest.raises(ledger.LedgerError):
        ledger.append_chain(_state(), {**entry, "kind": "restart"})


# ---- A3: the sitting's process ---------------------------------------------------------------

def payload(sid=SID, source="startup", **over):
    return {"session_id": sid, "hook_event_name": "SessionStart", "cwd": os.getcwd(),
            "source": source, "model": "m", "transcript_path": os.path.join(os.getcwd(), "t.jsonl"),
            **over}


def record(sid=SID):
    return resolver.session_dir(_state(), sid) / "processes" / f"{os.getpid()}.json"


def env(**over):
    return {**os.environ, **over}


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "compact"])
def test_a3_the_record_at_a_start_and_gone_at_the_end(fake, source):           # noqa: F811
    hooks.session_start(payload(source=source), env())
    assert json.loads(record().read_text()) == {"pid": os.getpid(),
                                                "started": chain.proc_started(os.getpid())}
    assert stat.S_IMODE(os.stat(record()).st_mode) == 0o600
    hooks.session_end({"session_id": SID, "cwd": os.getcwd(), "reason": "other"}, env())
    assert not record().exists()


@pytest.mark.parametrize("over,e", [({"agent_id": "a1"}, {}), ({}, {"CLAUDE_SESSION_HELPER": "1"}),
                                    ({}, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}),
                                    ({}, {"CLAUDE_CODE_ENTRYPOINT": "sdk-ts"})],
                         ids=["agent", "helper", "print", "sdk"])
def test_a3_a_helper_and_a_print_mode_child_write_none_and_remove_none(fake, over, e):   # noqa: F811
    hooks.session_start(payload(**over), env(**e))
    assert not record().exists()
    hooks.session_start(payload(), env(CLAUDE_CODE_ENTRYPOINT="cli"))
    assert record().exists()
    hooks.session_start(payload(**over), env(**e))
    hooks.session_end({"session_id": SID, "cwd": os.getcwd(), **over}, env(**e))
    assert record().exists()


PRINT = {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}
CHILD_ID = "99999999-2222-3333-4444-555555555555"


@pytest.fixture
def lone(monkeypatch):
    """rs2-service-profile R4: the process table as a fixture: the session's `claude` (this
    process, as the autouse fixture above has it) has a made-up supervisor above it and no
    `claude` ancestor."""
    tree = {os.getpid(): (900001, "/usr/bin/python3 -m pytest"),
            900001: (1, "/usr/bin/python3 supervisor")}
    monkeypatch.setattr(harness, "_ps", tree.get)


@pytest.mark.parametrize("over,e,mark,want", [
    ({}, PRINT, SID, True), ({}, {"CLAUDE_CODE_ENTRYPOINT": "sdk-ts"}, SID, True),
    ({"agent_id": "a1"}, PRINT, SID, False),
    ({}, {**PRINT, "CLAUDE_SESSION_HELPER": "1"}, SID, False),
    ({}, PRINT, CHILD_ID, False), ({}, PRINT, "", False)],
    ids=["print", "sdk", "agent", "helper", "child", "empty"])
def test_a3_a_marked_print_mode_session_writes_and_removes_its_record(  # noqa: F811
        fake, lone, over, e, mark, want):
    """rs1 R5: with `CLAUDE_SESSION_SERVICE` its own id, a print-mode session's SessionStart
    writes its record and its SessionEnd removes it; a helper with the mark, and a child whose
    inherited mark is another session's id, write none, as beside it above."""
    e = {**e, "CLAUDE_SESSION_SERVICE": mark}
    hooks.session_start(payload(**over), env(**e))
    assert record().exists() is want
    hooks.session_end({"session_id": SID, "cwd": os.getcwd(), "reason": "other", **over}, env(**e))
    assert not record().exists()


def test_a3_another_process_s_record_stays(fake, monkeypatch):                 # noqa: F811
    hooks.session_start(payload(), env())
    monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: os.getppid())
    hooks.session_end({"session_id": SID, "cwd": os.getcwd()}, env())
    assert record().exists()


def test_a3_a_start_time_not_said_keeps_the_session_s_own_record(fake, monkeypatch):   # noqa: F811
    hooks.session_start(payload(), env())
    was = record().read_bytes()
    monkeypatch.setattr(chain, "proc_started", lambda pid: None)
    hooks.session_start(payload(source="compact"), env())
    assert record().read_bytes() == was
    hooks.session_end({"session_id": SID, "cwd": os.getcwd()}, env())
    assert not record().exists()


def test_a3_no_process_found_writes_none_and_breaks_nothing(fake, monkeypatch):   # noqa: F811
    hooks.session_start(payload(), env())
    was = hooks.session_start(payload(), env())
    hooks.session_end({"session_id": SID, "cwd": os.getcwd()}, env())
    monkeypatch.setattr(harness, "claude_process", lambda *a, **kw: None)
    assert hooks.session_start(payload(), env()) == was and not record().exists()
    for sid in (None, "../up", 7):
        hooks.session_start(payload(sid=sid), env())
        hooks.session_end({"session_id": sid, "cwd": os.getcwd()}, env())


def test_a3_a_record_that_holds_no_process_goes_with_its_own(fake):            # noqa: F811
    for bad in ("", "[]", '{"pid": true}', "x" * 70000):
        hooks.session_start(payload(), env())
        record().write_text(bad)
        hooks.session_end({"session_id": SID, "cwd": os.getcwd()}, env())
        assert not record().exists(), bad


def test_a3_f2_the_process_tree_is_read_once_in_a_hook_s_run(two, monkeypatch):   # noqa: F811
    """In a checkout that takes lines the standing record has read it, so this row adds no ps;
    SessionEnd's ledger line reads the same walk."""
    alpha = str(two[0])
    walks, starts, real = [], [], chain._lstart
    monkeypatch.undo_process()
    monkeypatch.setattr(harness, "_ps", lambda pid: walks.append(pid) or (1, "claude"))
    monkeypatch.setattr(chain, "_lstart", lambda pid: starts.append(pid) or real(pid))
    p = payload(cwd=alpha, transcript_path=str(two[0] / "t.jsonl"))
    (two[0] / "t.jsonl").write_text("")
    hooks.session_start(p, env(CLAUDE_PROJECT_DIR=alpha))
    assert (walks, starts) == ([os.getppid()], [os.getppid()])
    assert json.loads((record().parent / f"{os.getppid()}.json").read_text())["pid"] == os.getppid()
    assert len(list(_state().glob("lines/*/sessions/*.json"))) == 1           # lr3's record too
    del walks[:], starts[:]
    hooks.session_end({**p, "reason": "other"}, env(CLAUDE_PROJECT_DIR=alpha))
    assert len(walks) == 1 and not record().parent.exists()
    assert harness._WALK is None                                              # this run's alone
    harness.claude_process()
    harness.claude_process()
    assert len(walks) == 3


def test_a3_f2_a_walk_that_found_nothing_is_not_made_again(two, monkeypatch):  # noqa: F811
    alpha, walks = str(two[0]), []
    monkeypatch.undo_process()
    monkeypatch.setattr(harness, "_ps", lambda pid: walks.append(pid))
    p = payload(cwd=alpha)
    hooks.session_start(p, env(CLAUDE_PROJECT_DIR=alpha))
    assert len(walks) == 1
    hooks.session_end(p, env(CLAUDE_PROJECT_DIR=alpha))
    assert len(walks) == 2


def test_a3_f2_the_record_is_written_after_the_start_and_where_it_raised(fake, monkeypatch):   # noqa: F811
    seen = []
    monkeypatch.setattr(hooks, "_start", lambda *a: seen.append(record().exists()) or 1 / 0)
    with pytest.raises(ZeroDivisionError):
        hooks.session_start(payload(), env())
    assert seen == [False] and record().exists()
    hooks.session_end({"session_id": SID, "cwd": os.getcwd()}, env())
    assert not record().parent.parent.exists()                                # O3: nothing else there


# ---- A4: the line ----------------------------------------------------------------------------

DEAD = {"pid": 2 ** 22 + 12345, "started": 5.0}


@pytest.fixture
def left(fake, monkeypatch):                                                   # noqa: F811
    """A chain whose launcher has gone: its one sitting's folder, files and transcript there."""
    def make(name="c1", plan=None):
        fx = _fx(monkeypatch, [plan or [end(9)]])
        assert _frun(fx, {"cap": 12, "floor": 0, "settle": 60}, name=name) == 0
        monkeypatch.undo_clock()
        (home(name) / "launcher.json").write_text(json.dumps(DEAD))
        t = fake.work / "t.jsonl"
        t.write_text("")
        return fx.procs[0].sid
    real = time.time
    monkeypatch.undo_clock = lambda: monkeypatch.setattr(time, "time", real)
    return make


def told(out):
    return (out.get("systemMessage"),
            (out.get("hookSpecificOutput") or {}).get("additionalContext") or "")


def says(out, line):
    said, ctx = told(out)
    return bool(said and said.split("\n")[-1] == line and ctx.split("\n")[-1] == line
                and said.count(line) == ctx.count(line) == 1)


def silent(out):
    said, ctx = told(out)
    return "belongs to the chain" not in (said or "") + ctx


@pytest.mark.parametrize("source", ["startup", "resume"])
def test_a4_the_line_at_a_start_and_a_resume(left, source):
    sid = left()
    out = hooks.session_start(payload(sid, source), env())
    assert says(out, REJOIN.format("c1", sid)), out
    assert told(out)[1].startswith("agentik-session: profile ")


@pytest.mark.parametrize("source", ["compact", "clear", "fork", "", None, 7])
def test_a4_not_at_another_reason(left, source):
    assert silent(hooks.session_start(payload(left(), source), env()))


def test_a4_under_300_bytes_at_a_64_character_name(left):
    name = "n" * 64
    sid = left(name)
    out = hooks.session_start(payload(sid, "resume"), env())
    assert says(out, REJOIN.format(name, sid))
    assert len(told(out)[0].encode()) < 300
    (home(name) / "start.json").unlink()
    out = hooks.session_start(payload(sid, "resume"), env())
    assert says(out, OWN.format(name)) and len(told(out)[0].encode()) < 300


def test_a4_after_today_s_messages(left, monkeypatch):
    sid = left()
    monkeypatch.setattr(hooks, "follow_launcher_on", lambda *a, **kw: True)
    monkeypatch.setattr(hooks, "watcher_share", lambda *a: "a watcher is not running")
    said, ctx = told(hooks.session_start(payload(sid, "resume"), env()))
    line = REJOIN.format("c1", sid)
    assert said == f"a watcher is not running\n{hooks.FOLLOW_NOTE}\n{line}"
    assert ctx.startswith("a watcher is not running\n\nagentik-session: profile ")
    assert ctx.endswith(f"\n\n{line}")


def test_a4_still_said_where_the_start_resolves_nothing_or_raises(left, monkeypatch):
    sid = left()
    line = REJOIN.format("c1", sid)
    hooks.session_start(payload(sid, "resume"), env())                          # its request.json
    monkeypatch.setattr(resolver, "resolve", lambda *a, **kw: 1 / 0)
    assert told(hooks.session_start(payload(sid, "resume"), env())) == (line, line)
    monkeypatch.setattr(hooks, "_start", lambda *a: 1 / 0)
    assert told(hooks.session_start(payload(sid, "resume"), env())) == (line, line)
    with pytest.raises(ZeroDivisionError):                                      # as at the pin
        hooks.session_start(payload(SID, "resume"), env())


@pytest.mark.parametrize("over,e", [({"agent_id": "a1"}, {}), ({}, {"CLAUDE_SESSION_HELPER": "1"}),
                                    ({}, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}),
                                    ({}, {CHAIN: "c1"}), ({}, {CHAIN: "c2"}),
                                    ({"session_id": SID}, {})],
                         ids=["agent", "helper", "print", "its-chain", "another-chain", "not-named"])
def test_a4_who_hears_none(left, over, e):
    assert silent(hooks.session_start({**payload(left(), "resume"), **over}, env(**e)))


def test_a4_none_where_the_launcher_is_alive_whatever_the_lock(left):
    sid = left()
    me = {"pid": os.getpid(), "started": chain.proc_started(os.getpid())}
    (home() / "launcher.json").write_text(json.dumps(me))
    assert silent(hooks.session_start(payload(sid, "resume"), env()))           # the lock is free
    (home() / "launcher.json").write_text(json.dumps(DEAD))
    with open(home() / "lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert says(hooks.session_start(payload(sid, "resume"), env()), REJOIN.format("c1", sid))
        with open(home() / "lock", "a") as again, pytest.raises(OSError):       # and still held
            fcntl.flock(again, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_a4_a_pid_reused_is_a_launcher_gone_and_a_start_time_unsaid_is_not(left, monkeypatch):
    sid = left()
    (home() / "launcher.json").write_text(json.dumps({"pid": os.getpid(), "started": 5.0}))
    assert says(hooks.session_start(payload(sid, "resume"), env()), REJOIN.format("c1", sid))
    (home() / "launcher.json").write_text(json.dumps({"pid": os.getpid(), "started": None}))
    assert silent(hooks.session_start(payload(sid, "resume"), env()))
    monkeypatch.setattr(chain, "proc_started", lambda pid: None)
    (home() / "launcher.json").write_text(json.dumps({"pid": os.getpid(), "started": 5.0}))
    assert silent(hooks.session_start(payload(sid, "resume"), env()))


def _edit(name, **over):
    p = home() / name
    p.write_text(json.dumps({**json.loads(p.read_text()), **over}))


SPOILS = {
    "no-start": lambda sid: (home() / "start.json").unlink(),
    "broken-start": lambda sid: (home() / "start.json").write_text("{"),
    "deep-start": lambda sid: (home() / "start.json").write_text("[" * 100000),
    "start-a-list": lambda sid: (home() / "start.json").write_text("[]"),
    "start-a-fifo": lambda sid: ((home() / "start.json").unlink(), os.mkfifo(home() / "start.json")),
    "a-later-format": lambda sid: _edit("start.json", format=2),
    "a-true-format": lambda sid: _edit("start.json", format=True),
    "no-args": lambda sid: _edit("start.json", args=None),
    "no-names": lambda sid: _edit("start.json", names=["x"]),
    "no-cwd": lambda sid: _edit("start.json", cwd=None),
    "another-launch": lambda sid: _edit("start.json", launched=doc("start.json")["launched"] - 1),
    "no-launch": lambda sid: _edit("start.json", launched=None),
    "no-transcript": lambda sid: Path("t.jsonl").unlink(),
}


@pytest.mark.parametrize("how", sorted(SPOILS))
def test_a4_the_other_words_where_a_file_test_fails(left, how):
    sid = left()
    SPOILS[how](sid)
    out = hooks.session_start(payload(sid, "resume"), env())
    assert says(out, OWN.format("c1")), out


def _of_no_launch(sid):
    (home() / "sitting.json").write_text(json.dumps({"session": sid,
                                                     "at": doc("sitting.json")["at"]}))


def _older(sid):
    _of_no_launch(sid)
    for n in ("launcher.json", "start.json"):
        (home() / n).unlink()


UNSAID = {                              # review 1, F1: nothing says that the launcher is gone
    "an-older-install": _older,
    "no-launcher-file": lambda sid: (home() / "launcher.json").unlink(),
    "an-older-install-over-a-dead-launcher": _of_no_launch,
    "no-launch-in-either": lambda sid: (_edit("start.json", launched=None),
                                        _edit("sitting.json", launched=None)),
    "a-launch-that-is-no-number": lambda sid: _edit("sitting.json", launched="5"),
    "launcher-broken": lambda sid: (home() / "launcher.json").write_text("{"),
    "launcher-a-list": lambda sid: (home() / "launcher.json").write_text("[]"),
    "launcher-empty": lambda sid: (home() / "launcher.json").write_text("{}"),
    "launcher-pid-true": lambda sid: _edit("launcher.json", pid=True),
    "launcher-pid-words": lambda sid: _edit("launcher.json", pid="7"),
    "launcher-a-fifo": lambda sid: ((home() / "launcher.json").unlink(),
                                    os.mkfifo(home() / "launcher.json")),
    "launcher-past-the-read": lambda sid: _edit("launcher.json", x="x" * 70000),
}


@pytest.mark.parametrize("how", sorted(UNSAID))
def test_a4_f1_nothing_is_said_where_no_file_says_the_launcher_is_gone(left, how):
    sid = left()
    UNSAID[how](sid)
    assert silent(hooks.session_start(payload(sid, "resume"), env()))


def test_a4_f1_a_live_launcher_whose_file_was_not_written(left, monkeypatch):
    sid = left()
    real = store._write_private

    def full(path, text):
        if Path(path).name == "launcher.json":
            raise OSError(28, "No space left on device")
        return real(path, text)
    monkeypatch.setattr(store, "_write_private", full)
    c = _chain(_fx(monkeypatch, [[end(9)]]), dict(FAST))
    c.started = 5.5
    c._save_start({})
    gate.write_sitting(_state(), "c1", sid, 6.0, launched=5.5)
    assert chain.saved_start(_state(), "c1")["launched"] == 5.5
    assert silent(hooks.session_start(payload(sid, "resume"), env()))


def closed(sid, fake, at):                                                     # noqa: F811
    """The sitting's confirmed RESPAWN close, its charter written at `at`."""
    import hashlib
    sdir = resolver.session_dir(_state(), sid)
    sdir.mkdir(parents=True, exist_ok=True)
    fake.charter.write_text(RESPAWN_TEXT)
    os.utime(fake.charter, (at, at))
    raw = json.dumps({"session": sid, "written": at, "charter": str(fake.charter)}).encode()
    (sdir / hooks.MARKER).write_bytes(raw)
    (sdir / hooks.CONFIRMED).write_text(json.dumps(
        {"marker_sha256": hashlib.sha256(raw).hexdigest()}))
    return sdir


def test_a4_a_sitting_the_launcher_would_have_restarted(left, fake):           # noqa: F811
    sid = left(plan=[end(7200)])                            # rj2 A6: past the floor
    at = doc("sitting.json")["at"]
    closed(sid, fake, at + 5)
    out = hooks.session_start(payload(sid, "resume"), env())
    assert says(out, OWN.format("c1")), out
    # an earlier sitting's charter, a charter reopened, an unconfirmed mark: not closed
    closed(sid, fake, at - 5)
    assert says(hooks.session_start(payload(sid, "resume"), env()), REJOIN.format("c1", sid))
    closed(sid, fake, at + 5)
    fake.charter.write_text("# Sitting\n\n## Next act\nGo on.\n")
    assert says(hooks.session_start(payload(sid, "resume"), env()), REJOIN.format("c1", sid))
    (closed(sid, fake, at + 5) / hooks.CONFIRMED).unlink()
    assert says(hooks.session_start(payload(sid, "resume"), env()), REJOIN.format("c1", sid))


def test_a4_a_stop_file_held_the_restart(left, fake):                          # noqa: F811
    sid = left(plan=[end(7200)])                            # rj2 A6: past the floor
    closed(sid, fake, doc("sitting.json")["at"] + 5)
    stop, since = home() / "STOP", doc("start.json")["launched"]
    stop.write_text("")
    os.utime(stop, (since - 5, since - 5))                  # older than the launch: ignored
    assert says(hooks.session_start(payload(sid, "resume"), env()), OWN.format("c1"))
    os.utime(stop, (since + 5, since + 5))
    assert says(hooks.session_start(payload(sid, "resume"), env()), REJOIN.format("c1", sid))


def test_a4_the_charter_test_counts_from_the_meter_s_start(left, fake):        # noqa: F811
    sid = left(plan=[end(7200)])                            # rj2 A6: past the floor
    at = doc("sitting.json")["at"]
    _edit("sitting.json", at=at + 1000)                     # as after a rejoin (item 9)
    closed(sid, fake, at + 500)
    first = {"type": "assistant", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z",
                                                             time.gmtime(at)),
             "message": {"role": "assistant", "model": "m", "id": "x",
                         "usage": {"input_tokens": 1, "output_tokens": 1}}}
    Path("t.jsonl").write_text(json.dumps(first) + "\n")
    assert says(hooks.session_start(payload(sid, "resume"), env()), OWN.format("c1"))


def test_a4_odd_folders_beside_the_chain_raise_nothing(left):
    sid = left()
    root = _state() / "respawn"
    (root / "STOP").write_text("")
    (root / "a b").mkdir()
    (root / "a").mkdir()
    (root / "b").mkdir()
    os.mkfifo(root / "b" / "sitting.json")
    (root / "c0").mkdir()
    (root / "c0" / "sitting.json").write_text("[" * 100000)
    assert says(hooks.session_start(payload(sid, "resume"), env()), REJOIN.format("c1", sid))


# ---- A5: a session nobody launched -----------------------------------------------------------

def test_a5_a_session_no_chain_names_is_told_what_it_is_told_today(left):
    left()
    out = hooks.session_start(payload(SID, "resume"), env())
    assert set(out) == {"hookSpecificOutput"} and silent(out)
    assert hooks.session_start(payload(SID, "compact"), env()) == out
    assert "nothing" not in told(out)[1].split(";")[0]
