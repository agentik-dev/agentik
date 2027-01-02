"""Row s2-config-key-older-launcher (row 287), R1 to R3: a running chain whose settings stop
resolving restarts on the guards of the last read that succeeded, and says so once for each
distinct error text; the first read still refuses. Both hosts, the Claude chain on the fake
effects of test_chain, the Codex chain on the stub of test_codex_chain."""
from __future__ import annotations

import os
import signal
from pathlib import Path

from claude_session import chain as claude_chain, codex_chain, ledger, resolver
from test_chain import C, _chain, _fx, _state, _stops, end, fake, respawn_seq, touch, write  # noqa: F401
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
