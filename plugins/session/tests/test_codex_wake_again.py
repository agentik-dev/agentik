"""Fix brief 16, review 12: a wake for a result that came to nothing is offered again, and the
count of a launch without --wake-work as main keeps it."""
import json
import os
import time

import pytest

from claude_session import codex_wake, codex_work, gate, lines, waiter
from test_codex_offer import T1, Sup, accept, switched_on  # noqa: F401
from test_codex_wake_named import JOB, Work, asked, result, sup, wait_on  # noqa: F401
from test_codex_wake_ready import READY, Ready
from test_in3_line import send, state, two  # noqa: F401
from test_lr3_standing import plain  # noqa: F401

MIN = 60.0
WAITS = "a wake is offered for what the Next act waits for"


def waiting(sup, a, b, kind):
    """The Next act waits for a job's result or a reply that is here: the reply's ID, or None."""
    if kind == "gate":
        done = json.loads(result(repo=sup.cwd, seconds=60, ended=1.0, log="/dev/null").read_text())
        assert gate.inbox_write(state(), T1, done)
        sup.note(wait_on(f"gate job {JOB}"))
        return None
    lid, back = asked(a, b, "done")
    sup.note(wait_on(f"line {lid}"))
    return back


def shown(sup):
    """What the woken turn's prompt hook takes into the turn, as `submitted` names it."""
    return lines.take(state(), {"cwd": sup.cwd, "session_id": T1, "_agentik_host": "codex",
                                "_agentik_line": sup.sent()["ids"][0]}, dict(os.environ))


def cycle(s, a, b, at, n):
    """One line sent, and the wake for it, if one is offered, accepted and its turn ended."""
    send(b, a, f"w{n}")
    said = s.poll(at=at)
    if said:
        accept(s, f"w-{n}")
        for p in lines._oldest(lines.box(state(), s.cwd)):      # the hook shows each
            assert lines._move(p, lines.box(state(), s.cwd) / lines.TAKEN)
        s.poll(at=at + 1)
        s.record.end(f"w-{n}", "clean", s.sent()["digest"], at=at + 2)
        s.prompted(f"w-{n}")
        s.mark(f"w-{n}")
    return said


# ---- item 1: a stage 2 wake in vain gives its event back, as a line is given back ------------

@pytest.mark.parametrize("kind", ["reply", "gate"])
def test_an_error_in_a_stage_two_turn_gives_its_event_back(sup, two, kind):
    a, b = two
    back = waiting(sup, a, b, kind)
    t = time.time() + 120
    assert sup.poll(at=t) == WAITS
    accept(sup, "w-1")
    took = shown(sup)
    if kind == "gate":
        assert gate.inbox_take(state(), T1)                # the hook showed the result
    else:
        assert took and back in took
    sup.poll(at=t + 1)
    sup.record.end("w-1", "error", sup.sent()["digest"], at=t + 2)
    sup.record.ended_at = t + 2
    assert sup.poll(at=t + 3) == "the woken turn ended in an error; its line is given back"
    assert not {JOB, back} & waiter._wakes(state(), sup.cwd, T1)["ids"]
    assert sup.poll(at=t + 300) is None and len(sup.fx.queued) == 1     # ten minutes, as a line
    assert sup.poll(at=t + 603) == WAITS and len(sup.fx.queued) == 2
    if kind == "reply":
        assert back in (shown(sup) or "")                  # its own pointer came back


@pytest.mark.parametrize("kind", ["reply", "gate"])
def test_a_cut_hook_in_a_stage_two_turn_gives_its_event_back(sup, two, kind):
    a, b = two
    waiting(sup, a, b, kind)
    t = time.time() + 120
    assert sup.poll(at=t) == WAITS
    accept(sup, "w-1")
    sup.poll(at=t + 1)                                     # the hook was cut before its take
    sup.record.end("w-1", "clean", sup.sent()["digest"], at=t + 2)
    sup.prompted("w-1")
    sup.mark("w-1")
    sup.record.ended_at = t + 2
    assert sup.poll(at=t + 3) == ("the woken turn was not shown its line; the line is given "
                                  "back. " + codex_wake.DEAF)
    assert sup.poll(at=t + 8000) is None and len(sup.fx.queued) == 1
    sup.idle("owner-1")                                    # the owner typed
    sup.record.ended_at = t + 8100
    assert sup.poll(at=t + 8200) == WAITS and len(sup.fx.queued) == 2


def test_a_handled_reply_is_not_offered_again(sup, two):
    a, b = two
    back = waiting(sup, a, b, "reply")
    t = time.time() + 120
    assert sup.poll(at=t) == WAITS
    accept(sup, "w-1")
    assert back in shown(sup)
    lines.close(state(), sup.cwd, back, "done")            # handled, then the error
    sup.poll(at=t + 1)
    sup.record.end("w-1", "error", sup.sent()["digest"], at=t + 2)
    sup.record.ended_at = t + 2
    for x in (3, 603, 3700, 24 * 3600):
        assert sup.poll(at=t + x) is None
    assert len(sup.fx.queued) == 1


# ---- item 2: four an hour for every launch without --wake-work ------------------------------

@pytest.mark.parametrize("alone", [False, True], ids=["attended", "unattended"])
def test_a_launch_without_wake_work_has_four_an_hour(two, plain, alone):
    a, b = two
    s = Sup(a, "alpha-codex", T1)
    s.doc["unattended"] = alone
    (s.home / "launch.json").write_text(json.dumps(s.doc))
    t = time.time() + 120
    said = [cycle(s, a, b, t + n * 8 * MIN, n) for n in range(7)]
    assert len(s.fx.queued) == 4 and said[-1] is None, (said, s.whys)
    assert "this session had its four wakes of the last hour" in s.whys


def test_the_bound_docstring_says_who_is_asked():
    assert codex_wake.bounded({"unattended": True})
    assert codex_wake.bounded({"wake_work": True})
    assert not codex_wake.bounded({"unattended": True, "wake_work": True})
    assert "owner" in codex_wake.bounded.__doc__
