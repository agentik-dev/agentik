"""Packet rs1-service-thread (design/53 §6 step 2 and §9): a session a supervisor holds in print
mode is a main thread to the session plugin where `CLAUDE_SESSION_SERVICE` equals its own id.

R1: one test, `lines.service_thread`. R2: `lines.taker`, `hooks.main_thread` and
`gate.chain_taker` take such a session; a helper stays refused. R3: a print-mode child, which
inherits the variable under another id, stays refused, and an empty, malformed or foreign value
changes nothing, interactive sessions included. R5: the box's session record, the line shown and
the chain's gate results. Every case runs in the per-test temp HOME and state root (conftest) with
temp checkouts under `tmp_path`; no test starts claude. The ids are made up."""
import os
import time

import pytest

from claude_session import cli, gate, hooks, lines, standing

from test_in3_line import EVENTS, SID, call, ctx, send, start_payload, state, two  # noqa: F401
from test_nw2_chain_inbox import A, B, Fx, box, cenv, chained, prompt, put, repo, root  # noqa: F401

VAR = "CLAUDE_SESSION_SERVICE"
OTHER = "another-session"
ENTRY = "CLAUDE_CODE_ENTRYPOINT"


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    for k in (ENTRY, VAR, "CLAUDE_SESSION_HELPER"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture(autouse=True)
def table(monkeypatch):
    """rs2-service-profile R4: the process table as a fixture. The session's `claude` (this
    test's parent, or this process under `mine`) has a supervisor above it and no `claude`
    ancestor; the pids above them are made up."""
    from claude_session import harness
    sup = 900001
    tree = {os.getpid(): (sup, "/usr/bin/python3 -m pytest"),
            os.getppid(): (sup, "/usr/local/bin/claude -p --session-id x"),
            sup: (1, "/usr/bin/python3 supervisor")}
    monkeypatch.setattr(harness, "_ps", tree.get)


@pytest.fixture
def mine(monkeypatch):
    """This test's own process stands for the session's `claude`."""
    from claude_session import harness
    monkeypatch.setattr(harness, "claude_process", lambda *a, **k: os.getpid())


def _taker(co, sid, env, extra=None):
    return lines.taker({"session_id": sid, **(extra or {})},
                       {"CLAUDE_PROJECT_DIR": str(co), **env})


def _main(co, sid, env, extra=None):
    return hooks.main_thread({"session_id": sid, **(extra or {})}, env)


def _chain(co, sid, env, extra=None):
    if extra:                               # chain_taker reads no payload: agent_id is n/a
        return "n/a"
    return gate.chain_taker(state(), {gate.CHAIN_VAR: "c1", **env}, sid)


THREE = {"taker": _taker, "main_thread": _main, "chain_taker": _chain}


def taken(fn, co, sid, env, extra=None):
    got = THREE[fn](co, sid, env, extra)
    return got if got == "n/a" else bool(got)


# R1: the one test.

@pytest.mark.parametrize("value,sid,want", [
    (SID, SID, True), (OTHER, SID, False), ("", SID, False), (None, SID, False),
    ("../x", "../x", False), ("a b", "a b", False), (SID, None, False), (SID, 7, False),
    ("x" * 129, "x" * 129, False)],
    ids=["own", "another", "empty", "absent", "dots", "space", "no-sid", "int-sid", "long"])
def test_r1_the_mark_is_a_well_formed_id_equal_to_the_session_s_own(value, sid, want):
    env = {} if value is None else {VAR: value}
    assert lines.service_thread(env, sid) is want
    assert lines.SERVICE_VAR == VAR


# R2: a marked print-mode session is a main thread to each of the three.

@pytest.mark.parametrize("entry", ["sdk-cli", "sdk-ts", "sdk-py"])
@pytest.mark.parametrize("fn", sorted(THREE))
def test_r2_a_marked_print_mode_session_is_taken(two, fn, entry):
    alpha, beta = two
    assert taken(fn, alpha, SID, {ENTRY: entry}) is False                 # as at the pin
    assert taken(fn, alpha, SID, {ENTRY: entry, VAR: SID}) is True


@pytest.mark.parametrize("fn", sorted(THREE))
@pytest.mark.parametrize("extra,env", [({"agent_id": "a1"}, {}),
                                       ({}, {"CLAUDE_SESSION_HELPER": "1"})],
                         ids=["agent", "helper"])
def test_r2_a_helper_with_the_mark_stays_refused(two, fn, extra, env):
    alpha, beta = two
    got = taken(fn, alpha, SID, {ENTRY: "sdk-cli", VAR: SID, **env}, extra)
    assert got in (False, "n/a")
    assert taken(fn, alpha, SID, {ENTRY: "cli", VAR: SID, **env}, extra) in (False, "n/a")


# R3: a child stays a child; a value that is no mark changes nothing.

@pytest.mark.parametrize("fn", sorted(THREE))
@pytest.mark.parametrize("value,sid", [(OTHER, SID), ("", SID), ("../x", SID),
                                       ("a b", "a b"), (None, SID)],
                         ids=["child", "empty", "malformed", "malformed-equal", "absent"])
def test_r3_a_print_mode_child_stays_refused(two, fn, value, sid):
    alpha, beta = two
    env = {ENTRY: "sdk-cli", **({} if value is None else {VAR: value})}
    assert taken(fn, alpha, sid, env) is False


@pytest.mark.parametrize("fn", sorted(THREE))
@pytest.mark.parametrize("value", [OTHER, SID, "", "../x"])
def test_r3_an_interactive_session_is_unchanged(two, fn, value):
    alpha, beta = two
    plain_ = taken(fn, alpha, SID, {ENTRY: "cli"})
    assert plain_ is True
    assert taken(fn, alpha, SID, {ENTRY: "cli", VAR: value}) is plain_
    assert taken(fn, alpha, SID, {VAR: value}) is taken(fn, alpha, SID, {})


# R5: what follows from the three.

def test_r5_line_send_finds_the_marked_session_s_record(two, mine, monkeypatch, capsys):
    alpha, beta = two
    with monkeypatch.context() as mp:
        mp.setenv(ENTRY, "sdk-cli")
        mp.setenv(VAR, OTHER)                                             # a child: no record
        hooks.session_start(start_payload(alpha))
        assert standing.live(state(), str(alpha.resolve()), time.time()) == []
        mp.setenv(VAR, SID)
        hooks.session_start(start_payload(alpha))
        recs = standing.live(state(), str(alpha.resolve()), time.time())
        assert [r["session"] for r in recs] == [SID] and recs[0]["pid"] == os.getpid()
    capsys.readouterr()
    assert cli.main(["line", "send", str(alpha), "--text", "a word"]) in (0, None)
    err = capsys.readouterr().err
    assert ": live" in err and "no session" not in err
    with monkeypatch.context() as mp:
        mp.setenv(ENTRY, "sdk-cli")
        mp.setenv(VAR, SID)
        hooks.session_end({"session_id": SID, "cwd": str(alpha), "reason": "other",
                           "hook_event_name": "SessionEnd"})
    assert standing.live(state(), str(alpha.resolve()), time.time()) == []


def test_r5_a_line_to_the_checkout_is_shown_to_the_marked_session(two, monkeypatch):
    alpha, beta = two
    lid = send(beta, alpha)
    monkeypatch.setenv(ENTRY, "sdk-cli")
    monkeypatch.setenv(VAR, OTHER)
    for event in EVENTS:
        assert lid not in ctx(call(event, alpha))
    monkeypatch.setenv(VAR, SID)
    assert lid in ctx(call("UserPromptSubmit", alpha))
    lid2 = send(beta, alpha)
    assert lid2 not in ctx(call("UserPromptSubmit", alpha, agent_id="a1"))     # its helper


def test_r5_a_marked_chain_session_takes_the_chain_s_results(root, repo, monkeypatch):  # noqa: F811
    put(root, repo, cenv(), A)
    gate.serve(root, Fx().make())
    chained(monkeypatch, A)
    monkeypatch.setenv(ENTRY, "sdk-cli")
    monkeypatch.setenv(VAR, B)                                            # a child of A's
    assert prompt(A) == [] and len(box(root)) == 1
    monkeypatch.setenv(VAR, A)
    assert len(prompt(A)) == 1 and box(root) == []
