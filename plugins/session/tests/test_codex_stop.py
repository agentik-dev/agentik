"""Row s1-codex-stop: a stop file or a pending termination stops the next Codex start, holds
the interrupt and withholds unattended work (R1 to R6). No host runs: every spawn is
intercepted, and no signal leaves the test."""
import contextlib
import json
import os
import signal
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from claude_session import codex_chain, codex_hooks, codex_ready, hooks, ledger, store
from test_codex_chain import Fx, _record, _stops, box  # noqa: F401

HANDOFF = {"gen": 1, "commit_sha": "a" * 40, "charter_path": "history/sittings/x.md"}
NAME = "crate-none-codex"


class Launches(Fx):
    """Spawns nothing: each start is recorded and handed to a fake watch."""

    def __init__(self, env, fail_at=None):
        super().__init__(env)
        self.started, self.fail_at = [], fail_at

    def spawn(self, argv, env):
        if self.fail_at == len(self.started) + 1:
            raise OSError("made-up spawn failure")
        self.started.append((list(argv), dict(env)))
        return SimpleNamespace(pid=None)


def _supervisor(box, monkeypatch, *, children=2, unattended=False, fail_at=None):
    """A chain whose first `children - 1` children each end with a verified handoff, and whose
    last quits."""
    fx = Launches(box["env"], fail_at)
    c = codex_chain.Chain(NAME, [], "made-up start prompt", box["state"], fx,
                          {"cap": 40, "floor": 0, "settle": 0}, cwd=box["crate"],
                          unattended=unattended)
    monkeypatch.setattr(codex_chain.codex_process, "awake", contextlib.nullcontext)
    monkeypatch.setattr(codex_chain, "verified", lambda *a: HANDOFF)
    if unattended:
        monkeypatch.setattr(codex_ready, "doctor", lambda *a: {"prelaunch": True, "roots": []})

    def watch(self, proc, start, attrs=None):
        self._charter = None
        if len(fx.started) < children:
            self._handoff = HANDOFF
            return -signal.SIGINT, "launcher", None, None
        return 0, None, None, None

    monkeypatch.setattr(codex_chain.Chain, "_watch", watch)
    return c, fx


def _stop(chain, where):
    if where in ("hangup", "terminated"):
        chain.got.append(signal.SIGHUP if where == "hangup" else signal.SIGTERM)
        return
    folder = chain.state / "respawn" if where == "global" else chain.home
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "STOP").touch()


def _restarts(box):
    return [line for line in ledger.read_chains(box["state"]) if line.get("kind") == "restart"]


# ---- R1, R3: the first start and each successor -------------------------------------------

@pytest.mark.parametrize("unattended", [False, True])
@pytest.mark.parametrize("where", ["chain", "global", "terminated", "hangup"])
def test_r1_a_stop_after_the_start_record_starts_no_child(box, monkeypatch, where, unattended):
    c, fx = _supervisor(box, monkeypatch, unattended=unattended)
    save = codex_chain.Chain._save

    def saved(self, name, doc):
        save(self, name, doc)
        if name == codex_chain.chain.START:
            _stop(self, where)

    monkeypatch.setattr(codex_chain.Chain, "_save", saved)
    assert c.run() == 0
    assert fx.started == []
    stop = _stops(box)[-1]
    assert stop["reason"] == ("stop-file" if where in ("chain", "global") else where)
    assert stop["restarts"] == 0 and stop["session"] is None and _restarts(box) == []


@pytest.mark.parametrize("where", ["chain", "global", "terminated"])
def test_r1_a_stop_while_the_arguments_are_built_starts_no_child(box, monkeypatch, where):
    c, fx = _supervisor(box, monkeypatch)
    build = codex_chain.command

    def command(*args):
        argv = build(*args)
        _stop(c, where)
        return argv

    monkeypatch.setattr(codex_chain, "command", command)
    c.run()
    assert fx.started == []
    assert json.loads((c.home / "launch.json").read_text())["gen"] == 1   # a record, no child


def test_r1_a_signal_during_the_stop_read_starts_no_child(box, monkeypatch):
    c, fx = _supervisor(box, monkeypatch)
    real = os.stat
    chain_stop = c.home / "STOP"

    def stat(path, *args, **kwargs):
        if Path(path) == chain_stop and c.started:
            c.got.append(signal.SIGTERM)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(codex_chain.os, "stat", stat)
    c.run()
    assert fx.started == []
    assert _stops(box)[-1]["reason"] == "terminated"


def test_r1_a_stop_at_the_exit_decision_reserves_no_restart(box, monkeypatch):
    c, fx = _supervisor(box, monkeypatch)
    decide = codex_chain.Chain._decide

    def decided(self, *args):
        out = decide(self, *args)
        _stop(self, "chain")
        return out

    monkeypatch.setattr(codex_chain.Chain, "_decide", decided)
    assert c.run() == 0
    assert len(fx.started) == 1 and _restarts(box) == []
    assert _stops(box)[-1]["reason"] == "stop-file"


@pytest.mark.parametrize("where", ["chain", "global", "hangup"])
def test_r1_r3_a_stop_after_the_reservation_keeps_it_charged(box, monkeypatch, where):
    c, fx = _supervisor(box, monkeypatch)
    append = Launches.append

    def appended(self, state, entry):
        out = append(self, state, entry)
        if entry["kind"] == "restart":
            _stop(c, where)
        return out

    monkeypatch.setattr(Launches, "append", appended)
    c.run()
    assert len(fx.started) == 1
    assert [r["seq"] for r in _restarts(box)] == [1]
    assert ledger.restarts_in(box["state"], c.key, time.time()) == 1
    stop = _stops(box)[-1]
    assert stop["restarts"] == 0 and c.restarts == 0


def test_r1_a_stop_after_one_restart_ends_before_the_third(box, monkeypatch):
    c, fx = _supervisor(box, monkeypatch, children=3)
    build = codex_chain.command

    def command(*args):
        argv = build(*args)
        if c.gen == 3:
            _stop(c, "chain")
        return argv

    monkeypatch.setattr(codex_chain, "command", command)
    c.run()
    assert len(fx.started) == 2 and len(_restarts(box)) == 2
    assert _stops(box)[-1]["restarts"] == 1


def test_r3_a_failed_successor_spawn_is_not_counted(box, monkeypatch):
    c, fx = _supervisor(box, monkeypatch, fail_at=2)
    assert c.run() == 1
    stop = _stops(box)[-1]
    assert stop["reason"] == "spawn" and stop["restarts"] == 0 and len(_restarts(box)) == 1


# ---- R2: a stop state that cannot be read -------------------------------------------------

def _deny(monkeypatch, path):
    real = os.stat

    def stat(p, *args, **kwargs):
        if Path(p) == path:
            raise PermissionError("made-up denial")
        return real(p, *args, **kwargs)

    monkeypatch.setattr(codex_chain.os, "stat", stat)


def test_r2_strict_stop_file_tells_absent_from_unreadable(box, monkeypatch):
    state = box["state"]
    assert codex_chain.stop_file(state, NAME, 0, strict=True) is False
    (state / "respawn").mkdir()
    (state / "respawn" / "STOP").mkdir()                  # not a regular file
    with pytest.raises(OSError):
        codex_chain.stop_file(state, NAME, 0, strict=True)
    (state / "respawn" / "STOP").rmdir()
    _deny(monkeypatch, state / codex_chain.HOME / NAME / "STOP")
    with pytest.raises(PermissionError):
        codex_chain.stop_file(state, NAME, 0, strict=True)
    assert codex_chain.stop_file(state, NAME, 0) is False   # the lenient reader is unchanged


@pytest.mark.parametrize("scope", ["chain", "global"])
def test_r2_an_unreadable_stop_ends_the_launch_with_status_one(box, monkeypatch, scope):
    c, fx = _supervisor(box, monkeypatch)
    _deny(monkeypatch, (c.home if scope == "chain" else c.state / "respawn") / "STOP")
    assert c.run() == 1
    assert fx.started == []
    stop = _stops(box)[-1]
    assert stop["reason"] == "stop-unreadable" and stop["exit_status"] == 1
    assert "stop-unreadable" in ledger.chain_table(ledger.read_chains(box["state"]))
    assert any("could not check for a stop file" in line for line in fx.said), fx.said


@pytest.mark.parametrize("ended_by,rc", [("launcher", -2), ("term", -15), (None, 0)])
def test_r2_an_unreadable_stop_at_exit_restarts_nothing(box, monkeypatch, ended_by, rc):
    c, _ = _supervisor(box, monkeypatch)
    c.env = box["env"]
    _deny(monkeypatch, c.state / "respawn" / "STOP")
    assert c._decide(rc, ended_by, None) == ("stop-unreadable", 1)


# ---- R4: the interrupt -----------------------------------------------------------------------

@pytest.fixture
def watch(box, monkeypatch):
    fx = Mock()
    fx.now.return_value = 100
    fx.wait.side_effect = [None, 0]
    c = codex_chain.Chain(NAME, [], "", box["state"], fx, {"settle": 0, "floor": 0},
                          cwd=box["crate"])
    c.gen, c.env, c.g, c.started = 1, box["env"], c.guards(), 1
    c.home.mkdir(parents=True, exist_ok=True)
    launch = c.home / "launch.json"
    doc = {"gen": 1, "cwd": os.path.realpath(box["crate"]), "base": "b" * 40, "incoming": False,
           "charter_dir": "history/sittings", "started": 1}
    launch.write_text(json.dumps(doc))
    record = SimpleNamespace(meta={"id": "made-up-thread"}, path=box["crate"] / "unused",
                             partial=False, turn_open=False, turns_ended=1, read=Mock())
    c._find = Mock(return_value=(record, False))
    c._read_record = Mock(return_value=None)
    c._capped = Mock(return_value=False)
    c.notice = Mock()
    monkeypatch.setattr(codex_chain, "verified", lambda *a: HANDOFF)
    monkeypatch.setattr(codex_chain.codex_record, "other_open", lambda *a, **k: None)
    return SimpleNamespace(chain=c, fx=fx, launch=launch, doc=doc,
                           run=lambda: c._watch(object(), 1)[1])


def _after_decision(monkeypatch, launch, change):
    write = store.write_private_if
    seen = []

    def written(path, text, ready):
        done = write(path, text, ready)
        if done and Path(path) == launch and "interrupting" in json.loads(text):
            seen.append(json.loads(text)["interrupting"])
            change()
        return done

    monkeypatch.setattr(store, "write_private_if", written)
    return seen


def test_r4_the_interrupt_saves_its_decision(watch):
    assert watch.run() == "launcher"
    assert watch.fx.send.call_args[0][1] == signal.SIGINT
    assert json.loads(watch.launch.read_text())["interrupting"] == HANDOFF["commit_sha"]


@pytest.mark.parametrize("scope", ["chain", "global"])
def test_r4_an_unreadable_stop_holds_the_interrupt(watch, monkeypatch, scope):
    c = watch.chain
    _deny(monkeypatch, (c.home if scope == "chain" else c.state / "respawn") / "STOP")
    assert watch.run() is None
    watch.fx.send.assert_not_called()
    assert json.loads(watch.launch.read_text()) == watch.doc


@pytest.mark.parametrize("change", ["chain", "global", "unreadable", "terminated"])
def test_r4_a_stop_after_the_decision_releases_it(watch, monkeypatch, change):
    c = watch.chain

    def act():
        if change == "unreadable":
            _deny(monkeypatch, c.home / "STOP")
        else:
            _stop(c, change)

    seen = _after_decision(monkeypatch, watch.launch, act)
    assert watch.run() in (None, "signal")
    assert seen == [HANDOFF["commit_sha"]]
    assert signal.SIGINT not in [call[0][1] for call in watch.fx.send.call_args_list]
    assert json.loads(watch.launch.read_text()) == watch.doc


def test_r4_the_release_spares_a_newer_launch(watch, monkeypatch):
    newer = {"gen": 2, "cwd": watch.doc["cwd"]}

    def act():
        watch.launch.write_text(json.dumps(newer))
        _stop(watch.chain, "chain")

    _after_decision(monkeypatch, watch.launch, act)
    assert watch.run() is None
    watch.fx.send.assert_not_called()
    assert json.loads(watch.launch.read_text()) == newer


# ---- design/71 section 7: the transition lock in the interrupt (row 279, review 2) ------------

def _opted(watch, wake=True):
    doc = dict(watch.doc, wake=True) if wake else watch.doc
    watch.launch.write_text(json.dumps(doc))
    return doc


def test_w_off_the_interrupt_makes_no_lock(watch):
    lock = watch.chain.home / codex_chain.TRANSITION
    assert callable(watch.chain._take(HANDOFF))
    assert "interrupting" in json.loads(watch.launch.read_text()) and not os.path.lexists(lock)


def test_w_off_a_held_lock_is_no_matter(watch):
    with codex_chain.transition(watch.chain.home):
        assert callable(watch.chain._take(HANDOFF))


def test_w_on_a_held_lock_holds_the_interrupt_for_this_poll(watch):
    doc = _opted(watch)
    with codex_chain.transition(watch.chain.home):
        with pytest.raises(ValueError, match="transition lock is held"):
            watch.chain._take(HANDOFF)
    assert json.loads(watch.launch.read_text()) == doc        # no decision saved
    assert callable(watch.chain._take(HANDOFF))               # the next poll takes it


def test_w_on_the_stop_check_runs_inside_the_lock(watch, monkeypatch):
    _opted(watch)
    c, held = watch.chain, []

    def pending():
        try:
            with codex_chain.transition(c.home):
                held.append(False)
        except ValueError:
            held.append(True)
        return False

    monkeypatch.setattr(c, "_stop_pending", pending)
    assert callable(c._take(HANDOFF)) and held == [True]


@pytest.mark.parametrize("kind", ["link", "folder"])
def test_w_on_a_lock_that_is_no_file_does_not_hold_for_good(watch, kind):
    _opted(watch)
    c = watch.chain
    lock = c.home / codex_chain.TRANSITION
    if kind == "link":
        lock.symlink_to(c.home / "elsewhere")
    else:
        lock.mkdir()
    release = c._take(HANDOFF)
    assert callable(release) and "interrupting" in json.loads(watch.launch.read_text())
    release()
    assert callable(c._take(HANDOFF))
    said = [call[0][0] for call in watch.fx.say.call_args_list]
    assert len([s for s in said if "without it" in s]) == 1, said


# ---- R5, R6: the first readiness probe of an unattended child ------------------------------

PROBE = {"tool_name": "Bash", "tool_input": {"command": codex_ready.PROBE}}
WORK = "made-up assignment"


@pytest.fixture
def probe(box, monkeypatch):
    fx = Launches(box["env"])
    c = codex_chain.Chain(NAME, [], WORK, box["state"], fx, {}, cwd=box["crate"], unattended=True)
    monkeypatch.setattr(codex_ready, "doctor", lambda *a: {"prelaunch": True, "roots": []})
    monkeypatch.setattr(codex_chain.codex_process, "awake", contextlib.nullcontext)

    def watch(self, proc, start, attrs=None):
        return 0, None, None, None

    monkeypatch.setattr(codex_chain.Chain, "_watch", watch)
    c.run()
    (argv, env), = fx.started
    assert env["AGENTIK_CODEX_WORK"] == WORK and WORK not in argv[-1]
    env.update(_record(box, 50000))
    monkeypatch.setitem(hooks.HANDLERS, "PreToolUse", lambda payload: {})
    return SimpleNamespace(chain=c, env=env, launch=c.home / "launch.json",
                           stamp=codex_hooks.stamp_path(env))


def _released(result):
    return WORK in str(result)


def test_r5_the_first_probe_releases_the_work(probe):
    assert _released(codex_hooks.handle("PreToolUse", PROBE, probe.env))
    assert codex_ready.observed(probe.env, probe.chain.started)


def _edit(launch, **fields):
    launch.write_text(json.dumps(dict(json.loads(launch.read_text()), **fields)))


CHANGES = {
    "chain stop": lambda p: _stop(p.chain, "chain"),
    "global stop": lambda p: _stop(p.chain, "global"),
    "missing launch": lambda p: p.launch.unlink(),
    "duplicate fields": lambda p: p.launch.write_text('{"gen":0,' + p.launch.read_text()[1:]),
    "next generation": lambda p: _edit(p.launch, gen=2),
    "other checkout": lambda p: _edit(p.launch, cwd=str(p.chain.state)),
    "interactive": lambda p: _edit(p.launch, unattended=False),
    "interrupting": lambda p: _edit(p.launch, interrupting="a" * 40),
    "handoff": lambda p: codex_chain.handoff_path(p.chain.home, 1).write_text("{}"),
    "dangling handoff": lambda p: codex_chain.handoff_path(p.chain.home, 1).symlink_to("missing"),
}


@pytest.mark.parametrize("change", sorted(CHANGES))
def test_r5_the_first_probe_withholds_the_work(probe, change):
    CHANGES[change](probe)
    result = codex_hooks.handle("PreToolUse", PROBE, probe.env)
    assert not _released(result)
    assert result["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert not codex_ready.observed(probe.env, probe.chain.started)


def test_r5_a_stop_since_the_chain_began_withholds_a_successors_work(probe):
    first = probe.chain.started
    stop = probe.chain.home / "STOP"
    stop.touch()
    os.utime(stop, (first - 5, first - 5))
    _edit(probe.launch, launched=first - 10)             # this child follows the chain's start
    assert not _released(codex_hooks.handle("PreToolUse", PROBE, probe.env))


def test_r5_an_unreadable_stop_withholds_the_work(probe, monkeypatch):
    _deny(monkeypatch, probe.chain.state / "respawn" / "STOP")
    assert not _released(codex_hooks.handle("PreToolUse", PROBE, probe.env))


@pytest.mark.parametrize("change", ["chain stop", "next generation"])
def test_r5_a_change_while_the_stamp_is_prepared_withholds_the_work(probe, monkeypatch, change):
    previous = json.dumps({"thread_id": probe.env["CODEX_THREAD_ID"], "at": 1, "pre_tool": False})
    probe.stamp.parent.mkdir(parents=True, exist_ok=True)
    probe.stamp.write_text(previous)
    chmod = os.chmod

    def prepared(path, mode, *args, **kwargs):
        chmod(path, mode, *args, **kwargs)
        if not isinstance(path, int) and Path(path).name.startswith("." + probe.stamp.name + "."):
            CHANGES[change](probe)

    monkeypatch.setattr(os, "chmod", prepared)
    result = codex_hooks.handle("PreToolUse", PROBE, probe.env)
    assert not _released(result)
    assert probe.stamp.read_text() == previous
    assert not list(probe.stamp.parent.glob("." + probe.stamp.name + ".*"))


@pytest.mark.parametrize("when", ["handler", "prepared", "replace"])
@pytest.mark.parametrize("event", ["PreToolUse", "SessionStart", "UserPromptSubmit"])
def test_r6_two_callbacks_release_the_work_once(probe, monkeypatch, event, when):
    inner = []

    def overlap():
        if not inner:
            inner.append(None)
            inner[0] = codex_hooks.handle("PreToolUse", PROBE, probe.env)

    def handler(payload):
        if when == "handler":
            overlap()
        return {}

    chmod, replace = os.chmod, os.replace

    def prepared(path, mode, *args, **kwargs):
        chmod(path, mode, *args, **kwargs)
        if when == "prepared" and not isinstance(path, int) \
                and Path(path).name.startswith("." + probe.stamp.name + "."):
            overlap()

    def publish(src, dst, *args, **kwargs):
        if when == "replace" and Path(dst) == probe.stamp:
            overlap()
        return replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "chmod", prepared)
    monkeypatch.setattr(os, "replace", publish)
    monkeypatch.setitem(hooks.HANDLERS, "PreToolUse", handler)
    monkeypatch.setitem(hooks.HANDLERS, event, handler)
    outer = codex_hooks.handle(event, PROBE if event == "PreToolUse" else {}, probe.env)
    assert len(inner) == 1 and inner[0] is not None
    retry = codex_hooks.handle("PreToolUse", PROBE, probe.env)
    assert sum(_released(r) for r in (outer, inner[0], retry)) == 1
    assert codex_ready.observed(probe.env, probe.chain.started)
