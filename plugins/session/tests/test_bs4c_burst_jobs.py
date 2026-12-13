"""Row bs4c-burst-jobs: no CHECKPOINT at ALL IN while a background call is out (R1 to R4)."""
import json, os, time, types  # noqa: E401
import pytest
from claude_session import hooks, store
from test_b1 import transcript
from test_bs4a_burst_line import M, NOTICE, NOW, SID, _ctx, _job, _prompt, _stop_p
from test_bs4b_burst_checkpoint import _said, _state, fixed_now, launched  # noqa: F401
T = NOW.timestamp()


@pytest.mark.parametrize("turn", ["prompt", "stop"])
def test_held_then_whole_at_the_job_s_own_notice(turn, launched, monkeypatch):
    monkeypatch.setattr(hooks, "time", types.SimpleNamespace(**{**vars(time), "time": lambda: T}))
    sdir, m = _state(55.0)                  # bl1: past the shipped half; n633: the clock frozen
    _job("job-1", NOW - 10 * M)
    want, real = _said(sdir, m, {"session_id": SID}), hooks._speaking
    monkeypatch.setattr(hooks, "_speaking", lambda *a: (sdir / "spoke").write_text("x") and real(*a))
    files = lambda: {(p.name, p.read_bytes()) for p in sdir.parents[1].rglob("*") if p.is_file()}  # noqa: E731
    was = files()
    said = _ctx(_prompt()) if turn == "prompt" else hooks.stop(_stop_p(), os.environ)["reason"]
    own = {"activity.json", "meter-line.json", "turn-ended.json"}      # a turn's stamps, said or held
    assert (said[said.index("ALL IN"):], {n for n, _ in was ^ files()} - own) == (
        "ALL IN: none out; 1 background job not known to have ended (started "
        f"{(NOW - 10 * M).astimezone():%H:%M})", {"burst.json"})
    assert _ctx(_prompt(NOTICE.replace("bg-x", "task-job-1"))).endswith("ALL IN: none out\n\n" + want)


@pytest.mark.parametrize("rec, held", [
    ({"at": T, "watcher": True}, 0), ({"at": T - 5400}, 0), ({"at": T - 9999}, 0), ({}, 0), ({"at": str(T)}, 0),
    ({"at": float("nan")}, 0), ({"at": float("inf")}, 0), ({"at": T - 600, "watcher": False}, 1),
    ({"at": T - 5399}, 1), ({"at": T + 60}, 1), ([{"at": T - 9999}, {"at": T - 600}], 1)])  # sw11a n631
def test_which_record_holds_and_the_80_line_is_said(rec, held, tmp_path, launched, monkeypatch):
    monkeypatch.setattr(hooks, "time", types.SimpleNamespace(**{**vars(time), "time": lambda: T}))
    sdir, m = _state(55.0)                  # bl1: past the shipped half
    for i, r in enumerate(rec if isinstance(rec, list) else [rec]):
        store._write_private(sdir / hooks.JOBS / f"job-{i + 1}", json.dumps(r))
    ctx = _ctx(_prompt())
    assert "ALL IN" in ctx and ctx.endswith(")" if held else "\n\n" + _said(sdir, m, {})), ctx
    p = {"session_id": SID, "tool_name": "Read", "transcript_path": str(transcript(tmp_path, 144000))}
    assert _ctx(hooks.post_tool_use(p, os.environ)).startswith("CHECKPOINT: 80.0% context (14")
