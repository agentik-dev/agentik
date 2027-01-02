"""Row s2-config-key-older-launcher (row 287), R1 to R3: a running chain whose settings stop
resolving restarts on the guards of the last read that succeeded, and says so once for each
distinct error text; the first read still refuses. Both hosts, the Claude chain on the fake
effects of test_chain, the Codex chain on the stub of test_codex_chain."""
from __future__ import annotations

import os
import pty
import signal
from pathlib import Path

import pytest

from agentik_runner import process
from claude_session import chain as claude_chain, codex_chain, ledger, resolver
from test_chain import (C, _chain, _fx, _lines, _state, _stops, end, fake,  # noqa: F401
                        respawn_seq, touch, write)
from test_codex_chain import Fx, box  # noqa: F401

KEPT = "the restart uses the settings of the last good read"
UNKNOWN = "defaults:\n  helpers: {zzz: on}\n"
BROKEN = "session:\n  respawn: {cap: 5\n"


def _profiles(home) -> Path:
    p = Path(home) / ".claude" / "agentik" / "profiles.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _cfg(work) -> Path:
    p = Path(work) / resolver.REPO_DIR / "config.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    exclude = Path(work) / ".git" / "info" / "exclude"
    if exclude.parent.is_dir():                 # the Codex crate: the file is no change of it
        exclude.write_text(f"/{resolver.REPO_DIR}/\n")
    return p


def _guards(fake):
    return lambda: C().guards(fake.work, dict(os.environ), {"floor": 0})


def _kept(said):
    return [s for s in said if KEPT in s]


# ---- the Claude chain ---------------------------------------------------------------------

def test_claude_an_unknown_key_after_the_start_restarts_with_one_line(fake, monkeypatch):
    seq = respawn_seq(fake.charter) + [(40, write(_profiles(os.environ["HOME"]), UNKNOWN))]
    fx = _fx(monkeypatch, [seq + [end(3600)], [end(1)]])
    assert _chain(fx, _guards(fake)).run() == 0
    assert len(fx.procs) == 2 and _stops() == ["no-marker"], (fx.said, _stops())
    kept = _kept(fx.said)
    assert len(kept) == 1 and "helpers must be a mapping" in kept[0], fx.said


def test_claude_a_broken_file_keeps_the_cap_it_last_read(fake, monkeypatch):
    cfg = _cfg(fake.work)
    cfg.write_text("session:\n  respawn:\n    cap: 1\n")
    one = respawn_seq(fake.charter) + [(40, write(cfg, BROKEN))]
    fx = _fx(monkeypatch, [one + [end(3600)], respawn_seq(fake.charter) + [end(3600)]])
    assert _chain(fx, _guards(fake)).run() == 0
    assert len(fx.procs) == 2 and _stops() == ["cap"], (fx.said, _stops())
    assert len(_kept(fx.said)) == 1, fx.said


def test_claude_a_mended_file_with_a_lower_cap_holds_at_once(fake, monkeypatch):
    cfg = _cfg(fake.work)
    cfg.write_text("session:\n  respawn:\n    cap: 5\n")
    one = respawn_seq(fake.charter) + [(40, write(cfg, BROKEN))]
    two = [(5, write(cfg, "session:\n  respawn:\n    cap: 1\n"))] + respawn_seq(fake.charter)
    fx = _fx(monkeypatch, [one + [end(3600)], two + [end(3600)]])
    assert _chain(fx, _guards(fake)).run() == 0
    assert len(fx.procs) == 2 and _stops() == ["cap"], (fx.said, _stops())


def test_claude_the_first_read_still_refuses(fake, monkeypatch):
    _profiles(os.environ["HOME"]).write_text(UNKNOWN)
    fx = _fx(monkeypatch, [[end(1)]])
    assert _chain(fx, _guards(fake)).run() == 2
    assert fx.procs == [] and any("error: agentik-session run: helpers must be a mapping" in s
                                  for s in fx.said), fx.said


def test_claude_a_stop_file_ends_a_chain_whose_file_is_unreadable(fake, monkeypatch):
    seq = respawn_seq(fake.charter) + [(40, write(_cfg(fake.work), BROKEN)),
                                       (45, touch(_state() / "respawn" / "c1" / "STOP"))]
    fx = _fx(monkeypatch, [seq + [end(3600)], [end(1)]])
    assert _chain(fx, _guards(fake)).run() == 0
    assert len(fx.procs) == 1 and _stops() == ["stop-file"], (fx.said, _stops())


def test_claude_a_ctrl_c_ends_a_chain_whose_file_is_unreadable(fake, monkeypatch):
    seq = respawn_seq(fake.charter) + [(40, write(_cfg(fake.work), BROKEN))]
    fx = _fx(monkeypatch, [seq + [end(3600)], [end(1)]])
    c = _chain(fx, _guards(fake))
    fx.tty_restore = lambda attrs: c.got.append(signal.SIGINT)
    assert c.run() == 0
    assert len(fx.procs) == 1 and _stops() == ["interrupted"], (fx.said, _stops())


# ---- review 1: the line is said at the restart itself, and nowhere else (F2, F3) ----------

GOOD = "session:\n  respawn: {cap: %d, floor: 0, settle: 60}\n"


def _hung(fake, monkeypatch):
    """A close held by a stop file, the settings broken while it is held, then the hang-up."""
    cfg = _cfg(fake.work)
    cfg.write_text(GOOD % 20)
    box = {}
    seq = respawn_seq(fake.charter) + [
        (11, touch(_state() / "respawn" / "c1" / "STOP")), (100, write(cfg, BROKEN)),
        (200, lambda fx, p: box["c"].got.append(signal.SIGHUP)), end(210)]
    fx = _fx(monkeypatch, [seq, [end(1)]])

    def run():
        box["c"] = _chain(fx, _guards(fake))
        return box["c"].run()
    return fx, run


def test_hangup_writes_nothing_more(fake, monkeypatch):
    fx, run = _hung(fake, monkeypatch)
    run()
    assert _stops() == ["hangup"] and fx.said == [], fx.said


def test_hangup_on_a_dead_terminal_still_writes_its_stop_line(fake, monkeypatch):
    """The launcher's own `say` on a pty whose master is closed: a write there raises."""
    fx, run = _hung(fake, monkeypatch)
    master, slave = pty.openpty()
    tty = os.fdopen(slave, "w")
    os.close(master)
    monkeypatch.setattr(process.sys, "stderr", tty)
    fx.say = lambda line: process.ProcessEffects.say(fx, line)
    err = None
    try:
        run()
    except OSError as e:
        err = e
    got = _stops()
    monkeypatch.undo()
    tty.close()
    assert err is None and got == ["hangup"], (repr(err), got)


def test_line_after_a_mend_is_still_true(fake, monkeypatch):
    """Broken, then mended with another cap, in one sitting: the restart uses the mended
    file, and no line says otherwise."""
    cfg = _cfg(fake.work)
    cfg.write_text(GOOD % 20)
    stop = _state() / "respawn" / "c1" / "STOP"
    seq = respawn_seq(fake.charter) + [
        (11, touch(stop)), (100, write(cfg, BROKEN)), (200, write(cfg, GOOD % 7)),
        (300, lambda fx, p: stop.unlink()), end(4000)]
    fx = _fx(monkeypatch, [seq, [end(1)]])
    _chain(fx, _guards(fake)).run()
    assert [r["cap"] for r in _lines("restart")] == [7]
    assert _kept(fx.said) == [], fx.said


def test_claude_a_stop_on_a_broken_file_says_nothing_of_a_restart(fake, monkeypatch):
    seq = respawn_seq(fake.charter) + [(40, write(_cfg(fake.work), BROKEN)),
                                       (45, touch(_state() / "respawn" / "c1" / "STOP"))]
    fx = _fx(monkeypatch, [seq + [end(3600)], [end(1)]])
    _chain(fx, _guards(fake)).run()
    assert _stops() == ["stop-file"] and _kept(fx.said) == [], fx.said


def _shut_out(cfg, how):
    if how == "mode-000":
        cfg.chmod(0)
    else:
        cfg.unlink()
        cfg.mkdir()


def _let_in(cfg):
    if cfg.is_dir():
        cfg.rmdir()
    elif cfg.exists():
        cfg.chmod(0o600)


@pytest.mark.parametrize("how", ["mode-000", "a-folder"])
def test_claude_a_later_read_that_raises_oserror_keeps_the_guards(fake, monkeypatch, how):
    """Row 287, taken from review 1: an OSError of a later read keeps the guards as a
    ResolveError does, with its line."""
    cfg = _cfg(fake.work)
    cfg.write_text("session:\n  respawn:\n    cap: 1\n")
    seq = respawn_seq(fake.charter) + [(20, lambda fx, p: _shut_out(cfg, how))]
    fx = _fx(monkeypatch, [seq + [end(3600)], respawn_seq(fake.charter) + [end(3600)]])
    try:
        assert _chain(fx, _guards(fake)).run() == 0
    finally:
        _let_in(cfg)
    assert len(fx.procs) == 2 and _stops() == ["cap"], (fx.said, _stops())
    kept = _kept(fx.said)
    assert len(kept) == 1 and str(cfg) in kept[0], fx.said


# ---- the Codex chain ----------------------------------------------------------------------

FAST = "session:\n  respawn:\n    cap: {cap}\n    floor: 0\n    settle: 0\n"


def _codex(box, plan, after, wait=1.0, first=None):
    """The chain on the stub, its guards read from the files as `run` reads them. `first`
    (path, text) is written before the first read; `after` is in place for every later read
    of the launcher alone, and the file as it was is put back once that read is done, since
    the stub's own `checkpoint` reads the same files."""
    env = {**box["env"], "STUB_PLAN": plan, "STUB_WAIT": str(wait)}
    reads = []

    def guards():
        if first and not reads:
            first[0].write_text(first[1])
        was = after[0].read_text() if after and reads and after[0].exists() else None
        if after and reads:
            after[0].write_text(after[1])
        try:
            return claude_chain.run_guards(box["crate"], box["env"], {})
        finally:
            if after and reads:
                after[0].write_text(was) if was is not None else after[0].unlink()
            reads.append(1)
    fx = Fx(env)
    c = codex_chain.Chain("crate-none-codex", [], "made-up start prompt", box["state"], fx,
                          guards, cwd=box["crate"], poll=0.1, grace=2, kill_grace=2,
                          record_wait=5)
    rc = c.run()
    log = box["log"].read_text().splitlines() if box["log"].exists() else []
    stops = [l["reason"] for l in ledger.read_chains(box["state"]) if l.get("kind") == "stop"]
    return rc, fx.said, [l for l in log if l.startswith("start")], stops


def test_codex_an_unknown_key_after_the_start_restarts_with_one_line(box):
    _cfg(box["crate"]).write_text(FAST.format(cap=40))
    rc, said, starts, stops = _codex(box, "respawn,quit",
                                     (_profiles(box["home"]), UNKNOWN))
    assert len(starts) == 2 and stops[-1:] == ["quit"], (said, starts, stops)
    kept = _kept(said)
    assert len(kept) == 1 and "helpers must be a mapping" in kept[0], said


def test_codex_a_broken_file_keeps_the_cap_it_last_read(box):
    """Every read after the first raises as a broken YAML does, the launcher's alone."""
    reads = []

    def guards():
        reads.append(1)
        if len(reads) > 1:
            raise resolver.ResolveError("config.yaml: line 2: unterminated flow mapping")
        return {"cap": 1, "floor": 0, "settle": 0}
    env = {**box["env"], "STUB_PLAN": "respawn", "STUB_WAIT": "1.0"}
    fx = Fx(env)
    c = codex_chain.Chain("crate-none-codex", [], "made-up start prompt", box["state"], fx,
                          guards, cwd=box["crate"], poll=0.1, grace=2, kill_grace=2,
                          record_wait=5)
    c.run()
    log = box["log"].read_text().splitlines()
    stops = [l["reason"] for l in ledger.read_chains(box["state"]) if l.get("kind") == "stop"]
    assert len([l for l in log if l.startswith("start")]) == 2 and stops == ["cap"], (
        fx.said, stops)
    assert len(_kept(fx.said)) == 1 and len(reads) > 2, fx.said


def test_codex_the_first_read_still_refuses(box):
    _cfg(box["crate"]).write_text(FAST.format(cap=40))
    rc, said, starts, stops = _codex(box, "respawn,quit", None,
                                     first=(_profiles(box["home"]), UNKNOWN))
    assert rc == 2 and starts == [], (said, starts)
    assert any("error: agentik-session run: helpers must be a mapping" in s for s in said), said


def _codex_reads(box, answers, plan="respawn"):
    """The Codex chain on the stub, each read of its guards answered from `answers` in turn:
    a dict is returned, an exception raised; the last answer holds for every later read."""
    reads = []

    def guards():
        reads.append(1)
        answer = answers[min(len(reads), len(answers)) - 1]
        if isinstance(answer, BaseException):
            raise answer
        return answer
    fx = Fx({**box["env"], "STUB_PLAN": plan, "STUB_WAIT": "1.0"})
    c = codex_chain.Chain("crate-none-codex", [], "made-up start prompt", box["state"], fx,
                          guards, cwd=box["crate"], poll=0.1, grace=2, kill_grace=2,
                          record_wait=5)
    c.run()
    log = box["log"].read_text().splitlines()
    stops = [l["reason"] for l in ledger.read_chains(box["state"]) if l.get("kind") == "stop"]
    return fx.said, [l for l in log if l.startswith("start")], stops, reads


def test_codex_a_later_read_that_raises_oserror_keeps_the_guards(box):
    said, starts, stops, reads = _codex_reads(box, [
        {"cap": 1, "floor": 0, "settle": 0},
        PermissionError(13, "Permission denied", "/made/up/config.yaml")])
    assert len(starts) == 2 and stops == ["cap"], (said, stops)
    kept = _kept(said)
    assert len(kept) == 1 and "Permission denied" in kept[0] and len(reads) > 2, said


def test_codex_a_mended_file_is_used_at_once_and_says_nothing_more(box):
    """As built: a read that succeeds again is used at once (cap 1 stops the chain at its
    next restart) and says nothing; the failed read before it said its line once."""
    said, starts, stops, reads = _codex_reads(box, [
        {"cap": 40, "floor": 0, "settle": 0},
        resolver.ResolveError("config.yaml: line 2: unterminated flow mapping"),
        {"cap": 1, "floor": 0, "settle": 0}])
    assert len(starts) == 2 and stops == ["cap"], (said, starts, stops)
    assert len(_kept(said)) == 1 and len(reads) > 2, said
