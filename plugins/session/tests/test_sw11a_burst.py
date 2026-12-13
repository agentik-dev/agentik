"""Row sw11a-session-burst, n630: a job's notice inside a turn brings the CHECKPOINT it held."""
import json, os, time, types  # noqa: E401
import pytest
from claude_session import hooks
from test_b1 import transcript
from test_bs4a_burst_line import M, NOW, _job, _stop_p
from test_bs4b_burst_checkpoint import _state, fixed_now, launched  # noqa: F401
T = NOW.timestamp()
HEAD = "CHECKPOINT at a burst's end (ALL IN past burst.line 50% context): "


def _notice(task, kind="user"):
    """A transcript entry holding a job's notice, as one delivered inside a turn."""
    text = (f"<task-notification>\n<task-id>{task}</task-id>\n<status>completed</status>\n"
            "<summary>a background call ended</summary>\n</task-notification>")
    if kind == "assistant":
        return {"type": "assistant", "message": {"role": "assistant",
                                                 "content": [{"type": "text", "text": text}]}}
    return {"type": "user", "message": {"role": "user", "content": text}}


@pytest.fixture
def world(tmp_path, launched, monkeypatch):  # noqa: F811
    monkeypatch.setattr(hooks, "time", types.SimpleNamespace(**{**vars(time), "time": lambda: T}))

    def make(ctx_pct=55.0):
        sdir, _ = _state(ctx_pct)
        _job("job-1", NOW - 10 * M)
        tp = transcript(tmp_path, int(1800 * ctx_pct))      # the shipped 180000 ceiling
        return sdir, tp, lambda: hooks.stop({**_stop_p(), "transcript_path": str(tp)}, os.environ)
    return make


def _add(tp, *rows):
    with open(tp, "a") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))


def test_n630_a_notice_inside_a_turn_brings_the_held_checkpoint(world):
    sdir, tp, stop = world()
    first = stop()["reason"]
    assert "ALL IN: none out; 1 background job" in first and "CHECKPOINT" not in first, first
    assert stop() == {}                                 # no notice yet: still held, said once
    _add(tp, _notice("task-job-1"))
    said = stop()
    assert said.get("decision") == "block", said
    assert said["reason"].startswith("ALL IN: none out\n\n" + HEAD), said
    assert not (sdir / hooks.JOBS / "job-1").exists()
    assert stop() == {}                                 # said once: the record is gone


def test_n630_an_assistant_line_quoting_a_notice_clears_nothing(world):
    sdir, tp, stop = world()
    assert "CHECKPOINT" not in stop()["reason"]
    _add(tp, _notice("task-job-1", "assistant"), _notice("task-other"))
    assert stop() == {}
    assert (sdir / hooks.JOBS / "job-1").exists()


def _text(task):
    return (f"<task-notification>\n<task-id>{task}</task-id>\n<status>completed</status>\n"
            "<summary>a background call ended</summary>\n</task-notification>")


@pytest.mark.parametrize("kind", ["enqueue", "attachment"])
def test_n630_the_in_turn_shapes_bring_the_held_checkpoint(world, kind):
    """Fix 1 F1: the harness's own shapes of a notice inside a turn clear the record."""
    row = ({"type": "queue-operation", "operation": "enqueue", "content": _text("task-job-1")}
           if kind == "enqueue" else
           {"type": "attachment", "attachment": {"type": "queued_command",
                                                 "prompt": _text("task-job-1")}})
    sdir, tp, stop = world()
    assert "CHECKPOINT" not in stop()["reason"]
    _add(tp, row)
    said = stop()
    assert said.get("reason", "").startswith("ALL IN: none out\n\n" + HEAD), said
    assert not (sdir / hooks.JOBS / "job-1").exists()


@pytest.mark.parametrize("name", ["tool_result quote", "assistant words in api-request-blob"])
def test_n630_a_quote_of_a_notice_clears_nothing(world, name):
    """Fix 1 F1 (review 1's probe p2): a tool's result quoting a notice, or the assistant's words
    as the harness copies them into an `api-request-blob` entry, leave a running job's record."""
    row = ({"type": "user", "message": {"role": "user", "content": [
               {"type": "tool_result", "tool_use_id": "toolu_x",
                "content": "fixture:\n" + _text("task-job-1")}]}}
           if name == "tool_result quote" else
           {"type": "api-request-blob", "hash": "h", "sessionId": "s", "message": {
               "role": "assistant",
               "content": [{"type": "text", "text": "I quote it: " + _text("task-job-1")}]}})
    sdir, tp, stop = world()
    assert "CHECKPOINT" not in stop()["reason"]
    _add(tp, row)
    assert stop() == {}
    assert (sdir / hooks.JOBS / "job-1").exists(), "a quote removed a running job's record"


def test_n630_below_the_line_the_notice_clears_the_record_and_says_nothing(world):
    sdir, tp, stop = world(30.0)
    assert stop()["reason"].startswith("ALL IN: none out; 1 background job")
    _add(tp, _notice("task-job-1"))
    assert stop() == {}
    assert not (sdir / hooks.JOBS / "job-1").exists()
