"""Packet cd1-respawn-countdown C3: the moment the module's countdown ends at is the one the
launcher signals at, read from the files the launcher and the hooks wrote. The words, the
colours and the bad files are in the module's own tests.

Every case runs on stand-ins: the fake effects of test_chain, a temp state folder, made-up
sessions; no launcher of this machine is read or signalled."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from claude_session import chain, hooks, resolver
from test_chain import G, T0, TERM, _frun, _fx, _state, end, fake, hook, respawn_seq  # noqa: F401
from test_sd1_draft_hold import draft

SESSION_TS = Path(__file__).resolve().parent.parent / "plugin" / "hooks" / ("session." + "ts")
POLL = 2                                # the launcher's


def look(seen):
    """At its time: each file the band reads, and the time."""
    def act(fx, p):
        sdir, home = resolver.session_dir(_state(), p.sid), _state() / "respawn" / "c1"
        of = {"marker": sdir / hooks.MARKER, "confirm": sdir / hooks.CONFIRMED,
              "held": home / chain.HELD, "guards": home / chain.LAUNCHER_GUARDS,
              "ended": sdir / hooks.TURN_ENDED, "activity": sdir / hooks.ACTIVITY,
              "first": sdir / hooks.FIRST_MARK, "helper": sdir / hooks.HELPER_ACTIVITY}
        files = {k: p_.read_text() if p_.exists() else None for k, p_ in of.items()}
        if files["marker"]:              # the fixture's verb runs with no chain's environment
            files["marker"] = json.dumps({**json.loads(files["marker"]), "chain": "c1"})
        files["open"] = any(not n.name.startswith(".") for d in (hooks.CALLS, hooks.PARKED)
                            if (sdir / d).is_dir() for n in (sdir / d).iterdir())
        seen.append((files, p.sid, fx.t))
    return act


def part(files, sid, at):
    """The module's own `respawnPart(files, sid, now)`."""
    if not SESSION_TS.exists():
        pytest.skip("no plugin/hooks/*.ts: the classic path stands alone")
    node = shutil.which("node")
    if node is None:
        pytest.skip("no node on PATH: the module's own test draws the line")
    js = ("const m = await import(process.argv[1]); const [f, s, t] = JSON.parse(process.argv[2]);"
          "console.log(JSON.stringify(m.respawnPart(f, s, t)))")
    r = subprocess.run([node, "--input-type=module", "-e", js, SESSION_TS.as_uri(),
                        json.dumps([files, sid, round(at * 1000)])],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _run(fake, monkeypatch, seq, **guards):
    """The fake launcher's run: what was seen, and the moment it signalled."""
    seen = []
    fx = _fx(monkeypatch, [respawn_seq(fake.charter)
                           + [(t, look(seen) if a is None else a) for t, a in seq]
                           + [end(9000)], [end(1)]])
    assert _frun(fx, {**G, **guards}) == 0
    ((t, sig),) = fx.procs[0].signals
    assert sig == TERM
    return seen, t


def _left(word, at_floor=False):
    """The seconds a countdown's word says."""
    m = re.fullmatch(r"respawn (at the floor )?in (\d+):(\d\d)", word)
    assert m and bool(m[1]) is at_floor, word
    return int(m[2]) * 60 + int(m[3])


@pytest.mark.parametrize("guards,at_floor", [({}, False), ({"settle": 100}, False),
                                             ({"floor": 30}, False), ({"floor": 400}, True)])
def test_the_countdown_ends_where_the_launcher_signals(fake, monkeypatch, guards, at_floor):
    seen, signal = _run(fake, monkeypatch, [(40, None), (60, None)], **guards)
    assert len(seen) == 2
    for files, sid, at in seen:
        got = part(files, sid, at)
        ends = at + _left(got["word"], at_floor)
        assert got["counted"] and ends - 1 <= signal <= ends + POLL, (got, signal - T0)


def test_a_draft_s_hold_counts_to_the_ceiling(fake, monkeypatch):
    seen, signal = _run(fake, monkeypatch, [(t, draft(5)) for t in range(40, 700, 50)]
                        + [(301, None)], hold_max=600)
    ((files, sid, at),) = seen
    got = part(files, sid, at)
    m = re.fullmatch(r"respawn held: draft at most (\d+):(\d\d)", got["word"])
    assert m, got
    ends = at + int(m[1]) * 60 + int(m[2])
    assert ends - 1 <= signal <= ends + POLL, (got, signal - T0)


def test_a_turn_still_running_is_not_counted(fake, monkeypatch):
    seen, _ = _run(fake, monkeypatch, [(1, None)])
    ((files, sid, at),) = seen
    got = part(files, sid, at)
    assert got is None or not got["counted"]


def _call(event):
    return hook(event, tool_use_id="toolu_01", agent_id="a1", tool_name="Bash")


def test_a_helper_s_hold_becomes_the_countdown_once_its_call_closes(fake, monkeypatch):
    """Review 1, the question on red: a call open until 100, so the signal is at 160."""
    seen, signal = _run(fake, monkeypatch,
                        [(12, _call("PreToolUse")), (80, None), (100, _call("PostToolUse")),
                         (110, None), (152, None)], hold_max=1800)
    assert 160 <= signal - T0 <= 162
    out, back, last = (part(f, sid, at) for f, sid, at in seen)
    assert re.fullmatch(r"respawn held: helpers at most \d+:\d\d", out["word"]), out
    for got, (_, _, at) in ((back, seen[1]), (last, seen[2])):
        ends = at + _left(got["word"])
        assert ends - 1 <= signal <= ends + POLL, (got, signal - T0)
    assert (out["color"], back["color"], last["color"]) == ("yellow", "yellow", "red")


def test_a_helper_out_behind_the_floor_holds(fake, monkeypatch):
    """Review 1, note 2: held.json says `floor` alone until it lifts; the open call says the rest."""
    seen, signal = _run(fake, monkeypatch,
                        [(12, _call("PreToolUse")), (40, None), (95, None),
                         (200, _call("PostToolUse"))], floor=100, hold_max=1800)
    assert 260 <= signal - T0 <= 262
    for files, sid, at in seen:
        assert json.loads(files["held"])["reason"] == "floor"
        got = part(files, sid, at)
        assert re.fullmatch(r"respawn held: helpers at most \d+:\d\d", got["word"]), got
        assert got["color"] == "yellow"
