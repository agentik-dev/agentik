"""Packet bs4b-burst-checkpoint: under a launcher, where bs4a says ALL IN and the context is at
or past `burst.line` (0.5; bl1), the CHECKPOINT line `_speaking` gives follows it, at a prompt and
at a held Stop; the daily cap of restarts is 40 (rulings C1 to C5).

The state is bs4a's: the admission ledger's lines, the `ended/` records, `resolved.json` and a
`meter.json`, in the test's own temp state root, with made-up values; the chain variable is set
in the test's own environment. No test starts a `claude`, a `make` or a launcher."""
import json
import os

import pytest

from claude_session import chain, hooks, meter, resolver, store
from test_b1 import transcript
from test_bs4a_burst_line import (BURST, M, NOW, SID, _ctx, _done, _ended, _ledger, _prompt,
                                  _sdir, _session, _spawn, _stop_p, fixed_now)  # noqa: F401

CHAIN = "bs4b-chain"
HEAD = "CHECKPOINT at a burst's end (ALL IN past burst.line 50% context): "     # bs5 W1, bl1


def _meter(ctx_pct, turns_pct=4.0):
    c = {"context": 180000, "turns": 400}
    return meter.Meter(session_id=SID, turns=int(turns_pct * 4), sidechain_turns=0,
                       tokens=1000, context=int(ctx_pct * 1800), max_context=int(ctx_pct * 1800),
                       median_context=1000, model="claude-opus-5-5", started=None, ceilings=c,
                       window=200000, checkpoint_at=0.8, pct_context=float(ctx_pct),
                       pct_turns=float(turns_pct), zone="clear", ts="2026-11-28T10:00:00Z",
                       transcript={})


def _state(ctx_pct, turns_pct=4.0, burst=None, **kw):
    """The last helper handed back at NOW - 2 min; the meter at `ctx_pct`."""
    sdir = _session(**kw)
    if burst is not None:
        r = json.loads((sdir / "resolved.json").read_text())
        r["session"]["burst"] = burst
        (sdir / "resolved.json").write_text(json.dumps(r))
    _ledger([_spawn(NOW - 30 * M, "agent-a", "build 1 of row-a"), _done(NOW - 2 * M, "agent-a", 28)])
    _ended("agent-a", NOW - 2 * M)
    m = _meter(ctx_pct, turns_pct)
    (sdir / "meter.json").write_text(json.dumps(m.as_dict()))
    return sdir, m


def _said(sdir, m, payload, line="50"):
    """The CHECKPOINT line `_speaking` gives at that meter, its head naming the burst (bs5 W1)."""
    resolved = json.loads((sdir / "resolved.json").read_text())
    said = _ctx(hooks._speaking(payload, os.environ, sdir, m, resolved, None))
    assert said.startswith("CHECKPOINT: "), said
    return (f"CHECKPOINT at a burst's end (ALL IN past burst.line {line}% context): "
            + said[len("CHECKPOINT: "):])


@pytest.fixture
def launched(monkeypatch):
    monkeypatch.setenv(hooks.CHAIN_VAR, CHAIN)


# ---- C2: the checkpoint at ALL IN -------------------------------------------------------------

def test_c2_prompt_all_in_then_the_checkpoint(launched):
    sdir, m = _state(55.0)                                  # bl1: past the shipped half
    want = _said(sdir, m, {"session_id": SID})
    assert want.startswith(HEAD + "55.0% context"), want
    ctx = _ctx(_prompt())
    assert ctx.endswith("ALL IN: none out\n\n" + want), ctx
    assert (sdir / BURST).exists()


def test_c2_stop_all_in_then_the_checkpoint(launched):
    sdir, m = _state(55.0)                                  # bl1: past the shipped half
    store._write_private(sdir / BURST, json.dumps({"at": (NOW - 60 * M).timestamp()}))
    want = _said(sdir, m, _stop_p())
    out = hooks.stop(_stop_p(), os.environ)
    assert out == {"decision": "block", "reason": "ALL IN: none out\n\n" + want}
    assert hooks.stop(_stop_p(), os.environ) == {}


@pytest.mark.parametrize("pct, past", [(50.0, True), (49.99, False)])
def test_c2_prompt_at_the_line_itself(pct, past, launched):
    """A context exactly at `burst.line` (0.5, bl1) is past it; one just under is not."""
    sdir, m = _state(pct)
    ctx = _ctx(_prompt())
    if past:
        want = _said(sdir, m, {"session_id": SID})
        assert want.startswith(HEAD + "50.0% context"), want
        assert ctx.endswith("ALL IN: none out\n\n" + want), ctx
    else:
        assert ctx.endswith("ALL IN: none out") and "CHECKPOINT" not in ctx, ctx


@pytest.mark.parametrize("case", ["low", "off launcher", "waiver"])
def test_c2_quiet(case, monkeypatch):
    if case != "off launcher":
        monkeypatch.setenv(hooks.CHAIN_VAR, CHAIN)
    if case == "low":
        _state(20.0, 30.0)
    elif case == "off launcher":
        _state(50.0)
    else:
        _state(50.0, discipline=False)
    ctx = _ctx(_prompt())
    assert "CHECKPOINT" not in ctx, ctx
    if case == "waiver":
        assert "ALL IN" not in ctx
    else:
        assert ctx.endswith("ALL IN: none out"), ctx


def test_c2_quiet_stop_under_the_waiver_holds_nothing_as_at_the_pin(launched):
    sdir, _ = _state(50.0, discipline=False)
    store._write_private(sdir / BURST, json.dumps({"at": (NOW - 60 * M).timestamp()}))
    assert hooks.stop(_stop_p(), os.environ) == {}


# ---- C1: the key ------------------------------------------------------------------------------

def _resolve(tmp_path, body):
    d = tmp_path / "repo" / resolver.REPO_DIR
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.yaml").write_text(body)
    return resolver.resolve(tmp_path / "repo", "bs4b-key", dict(os.environ)).sections["session"]


def test_c1_key_defaults_a_layer_and_the_refusals(tmp_path, monkeypatch):
    assert resolver.resolve(tmp_path, "bs4b-key", dict(os.environ)).sections["session"][
        "burst"] == {"line": 0.5}                              # bl1 B1: half, no user layer
    assert _resolve(tmp_path, "session:\n  burst: {line: 0.3}\n")["burst"] == {"line": 0.3}
    s = _resolve(tmp_path, "session:\n  burst: {line: 0.5}\n")
    assert s["burst"] == {"line": 0.5}
    monkeypatch.setenv(hooks.CHAIN_VAR, CHAIN)
    _state(30.0, burst=s["burst"])
    assert _ctx(_prompt()).endswith("ALL IN: none out")
    sdir, m = _state(55.0, burst=s["burst"])
    want = _said(sdir, m, {"session_id": SID}, "50")
    assert _ctx(_prompt()).endswith("ALL IN: none out\n\n" + want)
    for body, words in (("{line: 0}", "burst.line must be in (0, 1]"),
                        ("{line: 2}", "burst.line must be in (0, 1]"),
                        ("{line: true}", "burst.line must be in (0, 1]"),
                        ("{lines: 0.3}", "burst must be a mapping of line")):
        with pytest.raises(resolver.ResolveError) as e:
            _resolve(tmp_path, f"session:\n  burst: {body}\n")
        assert words in str(e.value), (body, str(e.value))


def test_threshold_and_line_trigger_the_same_checkpoint(tmp_path, monkeypatch):
    monkeypatch.setenv(hooks.CHAIN_VAR, CHAIN)
    for key in ("threshold", "line"):
        section = _resolve(tmp_path, f"session:\n  burst: {{{key}: 0.4}}\n")
        assert section["burst"] == {"line": 0.4}
        _state(39.0, burst=section["burst"])
        assert _ctx(_prompt()).endswith("ALL IN: none out")
        sdir, meter = _state(40.0, burst=section["burst"])
        want = _said(sdir, meter, {"session_id": SID}, "40")
        assert _ctx(_prompt()).endswith("ALL IN: none out\n\n" + want)


def test_c1_key_in_defaults_frontier_and_plug():
    from claude_session import plug
    defaults, profiles = resolver.load_profiles({"HOME": "/nonexistent"})    # the shipped file alone
    assert defaults["burst"] == {"line": 0.5}                           # bl1 B1
    assert profiles["frontier"]["burst"] == {"line": 0.5}
    assert "burst" in resolver.SESSION_KEYS
    assert plug.TYPES["burst.line"] == "number"
    assert plug.SUMMARIES["burst.line"]


# ---- C3: what stays ---------------------------------------------------------------------------

def test_c3_room_is_the_pin_s(launched):
    _state(30.0)
    _ledger([_spawn(NOW - 30 * M, "agent-a", "build 1 of row-a"), _done(NOW - 2 * M, "agent-a", 28),
             _spawn(NOW - 10 * M, "agent-b", "build 1 of row-b")])
    out = hooks.pre_tool_use({"session_id": SID, "tool_name": "Agent", "tool_use_id": "tu-new",
                              "tool_input": {"prompt": "the brief", "description": "review 1",
                                             "subagent_type": "relay:adversary"}}, os.environ)
    assert out["hookSpecificOutput"]["additionalContext"].startswith(ROOM_PIN), out


# Measured at the pin, `abf8920b`: one helper out (agent-b), the meter at 30%: 80 - 30 - 2.5.
ROOM_PIN = "launch: room 47.5 to the line, 1 out"


def test_c3_post_tool_use_is_the_pin_s(tmp_path, launched):
    _session()

    def tool(context):            # a transcript of its own: the meter reads a new file whole
        (tmp_path / str(context)).mkdir()
        t = transcript(tmp_path / str(context), context)
        return _ctx(hooks.post_tool_use({"session_id": SID, "tool_name": "Read",
                                         "transcript_path": str(t)},
                                        os.environ))
    assert "CHECKPOINT" not in tool(72000)                          # 40%
    assert tool(144000).startswith("CHECKPOINT: 80.0% context (144000/180000)")


# ---- C4: the cap ------------------------------------------------------------------------------

def test_c4_cap_is_forty():
    assert chain.DEFAULTS["cap"] == 40
    defaults, _ = resolver.load_profiles({"HOME": "/nonexistent"})           # the shipped file alone
    assert defaults["respawn"]["cap"] == 40


def test_c4_layers_the_flag_and_a_repo_layer_still_win(tmp_path):
    work = tmp_path / "work"
    assert chain.guards(work, dict(os.environ), {})["cap"] == 40
    d = work / resolver.REPO_DIR
    d.mkdir(parents=True)
    (d / "config.yaml").write_text("session:\n  respawn: {cap: 5}\n")
    assert chain.guards(work, dict(os.environ), {})["cap"] == 5
    assert chain.guards(work, dict(os.environ), {"cap": 3})["cap"] == 3
