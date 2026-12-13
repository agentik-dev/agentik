"""Row bs5-burst-words: the burst's CHECKPOINT names its trigger (W1) and keeps within MAX_OUT,
else goes as before (W2). The state is bs4b's, in the test's own temp state root."""
import dataclasses
import json
import os

import pytest

from claude_session import hooks, store
from test_b1 import transcript
from test_bs4a_burst_line import BURST, M, NOW, SID, _ctx, _prompt, _stop_p
from test_bs4b_burst_checkpoint import _meter, _state, fixed_now, launched  # noqa: F401

HEAD = "CHECKPOINT at a burst's end (ALL IN past burst.line 50% context): "
ABS = "/home/someone/code/an-orgxy/an-orgxy-observer/history/sittings/2026-12-01-1.md"  # 78 bytes
REL = "history/sittings/2026-12-01-1.md"


def _today(sdir, m):
    """The line as `_speaking` gives it, the PostToolUse's words."""
    resolved = json.loads((sdir / "resolved.json").read_text())
    return hooks._speaking({"session_id": SID}, os.environ, sdir, m, resolved, None)


@pytest.mark.parametrize("burst, pct, line", [(None, 55.0, "50"), ({"line": 0.3}, 35.0, "30")])
@pytest.mark.parametrize("turn", ["prompt", "stop"])
def test_w1_the_head_names_burst_line(burst, pct, line, turn, launched, tmp_path):
    sdir, m = _state(pct, burst=burst)
    said = _ctx(_today(sdir, m))
    assert said.startswith(f"CHECKPOINT: {pct}% context ("), said
    if turn == "stop":
        store._write_private(sdir / BURST, json.dumps({"at": (NOW - 60 * M).timestamp()}))
    ctx = _ctx(_prompt()) if turn == "prompt" else hooks.stop(_stop_p(), os.environ)["reason"]
    assert ctx.endswith(f"ALL IN: none out\n\nCHECKPOINT at a burst's end (ALL IN past burst.line "
                        f"{line}% context): " + said[len("CHECKPOINT: "):]), ctx
    p = {"session_id": SID, "tool_name": "Read",
         "transcript_path": str(transcript(tmp_path, 144000))}
    assert _ctx(hooks.post_tool_use(p, os.environ)).startswith("CHECKPOINT: 80.0% context (14")


@pytest.mark.parametrize("spare, named", [(0, True), (-1, False)])
def test_w2_past_max_out_the_line_goes_as_before(spare, named, launched, monkeypatch):
    sdir, m = _state(55.0)                           # bl1: past the shipped half, as many bytes
    today = _today(sdir, m)
    grow = len("CHECKPOINT at a burst's end (ALL IN past burst.line 50% context): ") - 12
    monkeypatch.setattr(hooks, "MAX_OUT", len(json.dumps(today)) + grow + spare)
    assert _today(sdir, m) == today                  # the line itself, as at MAX_OUT 640
    said = _ctx(today)
    ctx = _ctx(_prompt())
    assert ctx.endswith("ALL IN: none out\n\n" + (
        "CHECKPOINT at a burst's end (ALL IN past burst.line 50% context): "
        + said[len("CHECKPOINT: "):] if named else said)), ctx


def _spellings(monkeypatch, *files):
    for name in ("_charter_file", "_charter_file_out"):
        monkeypatch.setattr(hooks, name, lambda *a: list(files))


def test_f1_n2_at_640_a_long_absolute_spelling_carries_the_head_in_the_relative(
        launched, monkeypatch):
    """Build 2 N2: the real MAX_OUT, a 78-byte absolute charter, a 1M window's meter."""
    assert (hooks.MAX_OUT, len(ABS)) == (640, 78)
    sdir, m = _state(52.0)                           # bl1: past the shipped half, as many bytes
    m = dataclasses.replace(_meter(52.0, 34.75), ceilings={"context": 400000, "turns": 400},
                            window=1000000, context=208000, max_context=208000, turns=139)
    (sdir / "meter.json").write_text(json.dumps(m.as_dict()))
    _spellings(monkeypatch, ABS, REL, hooks.NO_CHARTER)
    today = _ctx(_today(sdir, m))
    assert today.startswith("CHECKPOINT: 52.0% context (208000/400000)") and ABS in today, today
    ctx = _ctx(_prompt())
    tail = ctx[ctx.index("ALL IN: none out\n\n") + 18:]
    assert tail.startswith(HEAD + "52.0% context (208000/400000), 34.75% turns (139/400); "
                           f"charter {REL}; "), ctx
    assert ABS not in tail and len(json.dumps(_after(tail))) <= 640, tail


def _after(line):
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": line}}


def test_n1_the_warning_goes_and_the_head_stays(launched, monkeypatch):
    sdir, m = _state(55.0)                           # bl1: past the shipped half, as many bytes
    _spellings(monkeypatch, REL)
    bare = _ctx(_today(sdir, m))
    r = json.loads((sdir / "resolved.json").read_text())
    r["profile_warning"] = "w" * (640 - len(json.dumps(_after(bare))) - 4 - 10)
    (sdir / "resolved.json").write_text(json.dumps(r))
    assert _ctx(_today(sdir, m)) == bare + "\n\n" + r["profile_warning"]  # the 80% line keeps it
    ctx = _ctx(_prompt())
    assert ctx.endswith("ALL IN: none out\n\n" + HEAD + bare[len("CHECKPOINT: "):]), ctx
