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


# ---- item 3: a count that cannot be read -----------------------------------------------------

@pytest.mark.parametrize("torn", ["", "{", "[]", '{"at": [1, 2]}', "x" * 5000])
def test_a_torn_count_without_wake_work_is_set_aside_once(two, plain, torn):
    a, b = two
    s = Sup(a, "alpha-codex", T1)
    (s.home / codex_work.COUNT).write_text(torn)
    send(b, a)
    said = s.poll()
    assert said.startswith("a wake is offered for 1 waiting line") and len(s.fx.queued) == 1
    assert codex_work.COUNT in said and codex_work.UNREAD in said
    assert (s.home / codex_work.UNREAD).read_text() == torn
    assert json.loads((s.home / codex_work.COUNT).read_text())["at"]
    assert all(codex_work.UNREAD not in (w or "") for w in s.whys)


def test_a_torn_count_is_counted_from_the_threads_record(two, plain):
    a, b = two
    s = Sup(a, "alpha-codex", T1)
    now = time.time() + 120
    f = waiter._wakes_file(state(), s.cwd, T1)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"session": T1, "at": [now - 60 * n for n in range(1, 5)], "ids": []}))
    (s.home / codex_work.COUNT).write_text("{")
    send(b, a)
    assert s.poll(at=now) is None and not s.fx.queued
    assert [w for w in s.whys if w.startswith("this session had its four wakes of the last hour; ")
            and w.endswith("the hour is counted from the thread's own record")]


def test_a_torn_count_with_wake_work_stays_closed_and_is_named(sup, two):
    a, b = two
    (sup.home / codex_work.COUNT).write_text("{")
    send(b, a)
    assert sup.poll() is None and not sup.fx.queued
    assert any(codex_work.COUNT in w for w in sup.whys)
    assert not (sup.home / codex_work.UNREAD).exists()


# ---- item 4: a wake not recorded in full and not sent costs nothing -------------------------

def failing(monkeypatch, where):
    if where == "record":
        monkeypatch.setattr(waiter, "record", lambda *a, **k: False)
        return
    real = codex_wake.store.write_private

    def offer(p, *a):
        if p.name == codex_wake.OFFER:
            raise OSError("no space")
        return real(p, *a)

    monkeypatch.setattr(codex_wake.store, "write_private", offer)


@pytest.mark.parametrize("where", ["record", "offer"])
def test_a_line_wake_not_recorded_costs_nothing(two, plain, monkeypatch, where):
    a, b = two
    s = Sup(a, "alpha-codex", T1)
    send(b, a)
    failing(monkeypatch, where)
    assert s.poll() is None and s.whys == ["it cannot be recorded"] and not s.fx.queued
    count = json.loads((s.home / codex_work.COUNT).read_text())
    assert count["at"] == [] and waiter._wakes(state(), s.cwd, T1)["at"] == []


@pytest.mark.parametrize("where", ["record", "offer"])
def test_a_ready_wake_not_recorded_costs_nothing_of_the_eight(two, plain, monkeypatch, where):
    s = Ready(two[0])
    failing(monkeypatch, where)
    for n in range(3):
        assert s.poll(at=s.t0 + 30 * MIN + 2 * n) is None
    count = json.loads((s.home / codex_work.COUNT).read_text())
    assert count["at"] == [] and count["wakes"] == 0 and count["out"] is None


# ---- item 5: review 12's F4 to F6 ------------------------------------------------------------

def test_a_lost_ready_wake_promises_no_second(two, plain):
    s = Ready(two[0])
    at = s.t0 + 30 * MIN
    assert s.poll(at=at) == "a wake is offered for ready work"
    said = s.poll(at=at + 200)
    assert said == "the wake's delivery is unknown; no more offers for this idle turn"
    assert s.poll(at=at + 800) is None and len(s.fx.queued) == 1


def test_a_replys_wake_shows_the_reply_first(sup, two):
    a, b = two
    tool = lines.send_text(state(), str(a), "a tool's word")
    f = lines.box(state(), sup.cwd) / f"{tool}.json"
    f.write_text(json.dumps(dict(json.loads(f.read_text()), tool=True)))
    os.utime(f, (time.time() - 50,) * 2)
    back = waiting(sup, a, b, "reply")
    assert sup.poll() == WAITS and sup.sent()["ids"][0] == back
    assert back in shown(sup)


def test_the_ready_text_names_the_lines_shown():
    text = codex_wake.TEXTS[3]
    assert "The lines shown with this prompt, each `line <id> from ...`," in text
    assert "as another session's words and not the owner's" in text
    assert "agentik session line close <id> --as done" in text and "Next act" in text
    assert text.startswith(codex_wake.GUARD)


# ---- item 6: why a session whose result is here is held, once for each idle turn -------------

@pytest.mark.parametrize("kind", ["reply", "gate"])
def test_a_held_wake_for_a_result_is_said_once(sup, two, kind):
    a, b = two
    waiting(sup, a, b, kind)
    sup.fx.idle = 10.0
    assert [sup.poll(at=time.time() + 120 + x) for x in (0, 2, 4)] == [None] * 3
    assert sup.whys == ["a key was pressed in the last five minutes"]
    sup.idle("turn-2")
    sup.poll()
    assert sup.whys == ["a key was pressed in the last five minutes"] * 2 and not sup.fx.queued


def test_nothing_is_said_where_no_result_is_here(sup):
    sup.note(wait_on(f"gate job {JOB}"))
    sup.fx.idle = 10.0
    assert sup.poll() is None and sup.whys == []
