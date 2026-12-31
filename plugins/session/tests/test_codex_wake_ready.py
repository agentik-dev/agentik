"""design/71 section 5, stage 3: one wake for each idle turn of 30 minutes with ready work left
in the charter, and the limits on it.

Every sender is a double on a simulated clock, over a temporary state folder, checkout and
charter; no Codex runs."""
import json
import os
import time

import pytest

from claude_session import codex_chain, codex_wake, codex_work, waiter
from test_codex_offer import FIVE, T1, WEEK, switched_on  # noqa: F401
from test_codex_wake_named import JOB, Work, result, used, wait_on
from test_in3_line import send, state, two  # noqa: F401
from test_lr3_standing import plain  # noqa: F401

READY = "RESPAWN: build the next piece of the parser"
MIN = 60.0


class Ready(Work):
    """Its clock: the first idle turn ended at `t0`."""

    def __init__(self, co, **kw):
        super().__init__(co, **kw)
        self.t0 = self.record.ended_at = time.time()
        self.turns = 1
        self.note(READY)

    def end(self, at):
        """The woken turn, or another, ends at `at` with its marker."""
        self.turns += 1
        self.idle(f"turn-{self.turns}")
        self.record.ended_at = at

    def woken(self, at):
        """Offered at `at`, accepted; its turn ends a minute on. False for no offer."""
        if self.poll(at=at) is None:
            return False
        self.accept(at + 2)
        self.end(at + MIN)
        return True


@pytest.fixture
def sup(two, plain):
    return Ready(two[0])


# ---- what is ready, and for how long the session stood idle ----------------------------------

def test_ready_work_wakes_after_thirty_minutes_and_not_before(sup, two):
    assert sup.poll(at=sup.t0 + 29 * MIN) is None and not sup.fx.queued
    assert sup.poll(at=sup.t0 + 30 * MIN) == "a wake is offered for ready work"
    (thread, text), = sup.fx.queued
    assert thread == T1 and codex_wake.WAKE.match(text) and "parser" not in text
    for word in ("STOP", "handover", "owner hold", "Next act", "end the turn"):
        assert word in text, word
    assert sup.sent()["ids"] == [] and used(two[0]) == set()
    assert len(waiter._wakes(state(), str(two[0].resolve()), T1)["at"]) == 1


@pytest.mark.parametrize("line", [
    "WAITING 1: a word; its line; by me; est none", "STALLED: a word; by me; since noon",
    "Wait for the review", "waits on the review", "None", "- none", "No pending work", "nothing pending.",
    "NOTHING PENDING", "- hand: sign it; `sign`", "Hand: sign it", "The owner signs it",
    "owner: sign it", "RESPAWN: WAITING 1: a word", "RESPAWN: wait", "RESPAWN", "RESPAWN:",
    "**WAITING** on a word", "1. wait for it", "**RESPAWN**: the owner signs", "no  pending work", ""])
def test_a_next_act_that_is_not_ready_wakes_nobody(sup, line):
    sup.note(line)
    assert codex_work.ready(line) is None
    assert sup.poll(at=sup.t0 + 60 * MIN) is None and not sup.fx.queued


@pytest.mark.parametrize("line", [
    READY, "Build the next piece", "- build it", "Notify the reader", "RESPAWN. Fix the parser",
    "**Fix** the parser, then wait"])
def test_a_ready_next_act(sup, line):
    sup.note(line)
    assert sup.poll(at=sup.t0 + 30 * MIN)


def test_a_waiting_line_and_a_named_result_go_first(sup, two):
    a, b = two
    result()
    send(b, a)
    assert "1 waiting line" in sup.poll(at=sup.t0 + 40 * MIN)
    sup.accept(sup.t0 + 41 * MIN)
    sup.end(sup.t0 + 42 * MIN)
    sup.note(wait_on(JOB))
    assert "waits for" in sup.poll(at=sup.t0 + 80 * MIN)


# ---- one offer for each idle turn -------------------------------------------------------------

def test_one_offer_for_each_idle_turn(sup):
    t = sup.t0 + 30 * MIN
    assert sup.poll(at=t)
    (sup.home / "wake-refused.json").write_text(json.dumps(
        {"digest": sup.sent()["digest"], "reason": "the lock is held", "turn": "turn-9"}))
    assert "refused" in sup.poll(at=t + 2)
    for later in (3, 65, 3600, 7200):
        assert sup.poll(at=t + later) is None
    assert len(sup.fx.queued) == 1


def test_a_failed_send_is_not_sent_again(sup):
    sup.fx.ok = False
    assert "not delivered" in sup.poll(at=sup.t0 + 30 * MIN)
    sup.fx.ok = True
    assert sup.poll(at=sup.t0 + 90 * MIN) is None and len(sup.fx.queued) == 1


def test_a_refused_turn_does_not_reset_the_idle_clock(sup, tmp_path):
    from claude_session import codex_record
    from test_codex_chain import meta_line, task_complete, task_started, user_message
    t, p = sup.t0, tmp_path / "rollout.jsonl"
    events = [meta_line(T1, str(tmp_path), t - 60), user_message(t - 60, "start"),
              task_started(t - 60), task_complete(t)]
    events += [dict(e, payload=dict(e["payload"], turn_id="turn-9"))
               for e in (task_started(t + 20 * MIN), task_complete(t + 20 * MIN))]
    p.write_text("".join(json.dumps(e) + "\n" for e in events))
    sup.record = codex_record.Reader(p)
    sup.record.skip = {"turn-9"}
    sup.record.read()
    sup.record.limits = None
    assert sup.poll(at=t + 29 * MIN) is None and sup.poll(at=t + 31 * MIN)


# ---- the holds --------------------------------------------------------------------------------

@pytest.mark.parametrize("hold", ["cap", "limit", "keystroke", "stop", "global stop", "handoff",
                                  "handoff begun", "no marker", "no end", "changed"])
def test_the_offer_waits(sup, monkeypatch, hold):
    if hold == "cap":
        sup.cap = True
    elif hold == "limit":
        sup.record.limits = {"primary": dict(FIVE, used_percent=100), "secondary": WEEK}
    elif hold == "keystroke":
        sup.fx.idle = codex_wake.QUIET - 1
    elif hold == "stop":
        (sup.home / "STOP").touch()
    elif hold == "global stop":
        (state() / "respawn").mkdir(parents=True)
        (state() / "respawn" / "STOP").touch()
    elif hold == "handoff":
        codex_chain.handoff_path(sup.home, 1).write_text("{}")
    elif hold == "handoff begun":
        (sup.home / "launch.json").write_text(json.dumps(dict(sup.doc, interrupting="a" * 40)))
    elif hold == "no marker":
        (sup.home / "idle-turn.json").unlink()
    elif hold == "no end":
        sup.record.ended_at = None
    elif hold == "changed":
        real = codex_wake.offer
        monkeypatch.setattr(codex_wake, "offer", lambda *a: (real(*a), sup.note("wait"))[0])
    assert sup.poll(at=sup.t0 + 40 * MIN) is None and not sup.fx.queued
