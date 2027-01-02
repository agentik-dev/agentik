"""n880, merge brief 2, items 3 and 4: an attended chain's four wakes an hour are counted for the
chain, in COUNT in its folder, and go on over a respawn, whose thread is new. A launch that did not
opt in to --wake-work keeps them there too. An unattended chain's wakes for lines have no such
bound. Then stage 3's limits over the merge with main's offer: a refused or unqueued wake for ready
work is none, and one lost and accepted late is one."""
from __future__ import annotations

import json
import time

import pytest

from claude_session import codex_chain, codex_wake, codex_work
from test_codex_offer import T1, T2, Sup, switched_on, take  # noqa: F401
from test_codex_chain import _run, box  # noqa: F401
from test_codex_wake_ready import MIN, Ready, restarted
from test_in3_line import send, state, two  # noqa: F401
from test_lr3_standing import plain  # noqa: F401

KINDS = ["plain", "work"]


def launch(kind, co):
    """A launch that opted in to wakes alone, or to wakes for its work too (READY: work)."""
    return Sup(co, "alpha-codex", T1) if kind == "plain" else Ready(co)


def start(s):
    """A time a line sent now has waited its minute by."""
    return getattr(s, "t0", time.time()) + 2 * MIN


def woken(s, at, n, co=None, lid=None):
    """A wake offered at `at` for a waiting line, accepted, its line shown, and its turn ended with
    its marker."""
    said = s.poll(at=at)
    assert said and "waiting line" in said, (said, s.whys)
    sent = s.sent()
    if lid:
        take(co, lid)
    (s.home / "wake-accepted.json").write_text(json.dumps(
        {"thread": sent["thread"], "turn": sent["turn"]}))
    assert s.poll(at=at + 1) == "the wake was accepted"
    turn = f"w-{n}"
    s.record.end(turn, wake=sent["digest"], at=at + 2)
    s.prompted(turn)
    s.mark(turn)
    s.record.ended_at = at + 2
    if isinstance(s, Ready):
        s.turns += 1


def refused(s, at, n):
    said = s.poll(at=at)
    assert said and "waiting line" in said, (said, s.whys)
    (s.home / "wake-refused.json").write_text(json.dumps(
        {"digest": s.sent()["digest"], "reason": "the lock is held", "turn": f"r-{n}"}))
    assert "refused" in s.poll(at=at + 1)


def respawn(s, kind, incoming=True, thread=T2, **more):
    """The chain's next launch, handed on, in a new thread of its own; or, not `incoming`, its
    supervisor started again in the same thread. Either reads a record of its own launch."""
    if kind == "plain":
        s.gen = 2
        s.doc.update(gen=2, started=s.doc["started"] + 2, incoming=incoming, **more)
        (s.home / "launch.json").write_text(json.dumps(s.doc))
        (s.home / "idle-turn.json").unlink(missing_ok=True)
        s.offers = codex_wake.Offers(codex_wake.launch_id(s.name, s.doc))
    else:
        restarted(s, incoming, **more)
    s.thread = thread
    s.record.meta.update(id=thread)
    s.record.woke = []
    s.idle("n-1")


def four(s, a, b, at, refuse=False):
    """Four wakes inside one hour, the second of them refused where `refuse`: a refused one is
    one of the hour's, as main has it, and its line's second offer another."""
    for n in range(3 if refuse else 4):
        lid = send(b, a, f"word {n}")
        if refuse and n == 1:
            refused(s, at + n * MIN, n)
            s.poll(at=at + n * MIN + 30)                  # its second offer waits a minute
            woken(s, at + n * MIN + 62, n, a, lid)
        else:
            woken(s, at + n * MIN, n, a, lid)


@pytest.mark.parametrize("refuse", [False, True], ids=["four", "a refused one between"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_respawn_goes_on_counting_the_chains_four(two, plain, kind, refuse):
    a, b = two
    s = launch(kind, a)
    at = start(s)
    four(s, a, b, at, refuse)
    had = len(s.fx.queued)
    assert had == 4
    respawn(s, kind)
    send(b, a, "one more word")
    for later in (6, 20, 45, 58):
        assert s.poll(at=at + later * MIN) is None and len(s.fx.queued) == had, s.whys
    assert "four wakes" in s.whys[-1]
    count = json.loads((s.home / codex_work.COUNT).read_text())
    assert len(count["at"]) == had and {st for _, st in count["at"]} == {1}
    said = s.poll(at=at + 62 * MIN + (2 if refuse else 0) * MIN)
    assert said and "waiting line" in said and len(s.fx.queued) == had + 1
    assert s.sent()["thread"] == T2


@pytest.mark.parametrize("kind", KINDS)
def test_a_supervisor_started_again_goes_on_counting(two, plain, kind):
    a, b = two
    s = launch(kind, a)
    at = start(s)
    four(s, a, b, at)
    respawn(s, kind, incoming=False, thread=T1)
    send(b, a, "one more word")
    assert s.poll(at=at + 30 * MIN) is None and len(s.fx.queued) == 4
    assert "four wakes" in s.whys[-1]


@pytest.mark.parametrize("kind", KINDS)
def test_an_unattended_chain_has_no_bound_for_lines_over_a_respawn_with_wake_work_alone(
        two, plain, kind):
    """Review 12, D1: without --wake-work the four hold, attended or not, as main holds them."""
    a, b = two
    s = launch(kind, a)
    s.doc["unattended"] = True
    (s.home / "launch.json").write_text(json.dumps(s.doc))
    at = start(s)
    four(s, a, b, at)
    respawn(s, kind, unattended=True)
    send(b, a, "one more word")
    said = s.poll(at=at + 6 * MIN)
    if kind == "plain":
        assert said is None and len(s.fx.queued) == 4 and "four wakes" in s.whys[-1]
    else:
        assert said and "waiting line" in said and len(s.fx.queued) == 5, s.whys


def test_the_count_of_a_launch_that_did_not_opt_in_is_the_chains(two, plain):
    """It keeps its wakes where a launch that opted in keeps them, as stage 1's."""
    a, b = two
    s = launch("plain", a)
    at = start(s)
    woken(s, at, 0, a, send(b, a))
    count = json.loads((s.home / codex_work.COUNT).read_text())
    assert [st for _, st in count["at"]] == [1] and count["wakes"] == 0


# ---- stage 3's limits over the merge ----------------------------------------------------------

def test_a_refused_wake_for_ready_work_is_none(two, plain):
    s = Ready(two[0])
    t = s.t0 + 30 * MIN
    assert s.poll(at=t) == "a wake is offered for ready work"
    assert json.loads((s.home / codex_work.COUNT).read_text())["wakes"] == 1
    (s.home / "wake-refused.json").write_text(json.dumps(
        {"digest": s.sent()["digest"], "reason": "the lock is held", "turn": "r-1"}))
    said = s.poll(at=t + 2)
    assert "refused" in said and "no more offers for this idle turn" in said
    count = json.loads((s.home / codex_work.COUNT).read_text())
    assert count["wakes"] == 0 and count["out"] is None and len(count["at"]) == 1
    for later in (65, 700, 3600):
        assert s.poll(at=t + later) is None
    assert len(s.fx.queued) == 1


def test_a_lost_wake_for_ready_work_accepted_late_is_one(two, plain):
    s = Ready(two[0])
    t = s.t0 + 30 * MIN
    assert s.poll(at=t) == "a wake is offered for ready work"
    said = None
    for k in range(1, 5):
        said = s.poll(at=t + 60 * k) or said
    assert "delivery is unknown" in said
    for later in (700, 1300):
        assert s.poll(at=t + later) is None                 # no second one for this idle turn
    assert len(s.fx.queued) == 1
    sent = s.sent() if (s.home / "wake-offer.json").exists() else None
    (s.home / "wake-accepted.json").write_text(json.dumps(
        {"thread": sent["thread"], "turn": sent["turn"]}))
    assert s.poll(at=t + 1400) == "a wake no longer waited for was accepted after all"
    s.end(t + 1500)
    s.poll(at=t + 1500 + 30 * MIN)                          # the next look settles it
    count = json.loads((s.home / codex_work.COUNT).read_text())
    assert count["wakes"] >= 1 and count["idle"] == 1, count
    assert sum(1 for _, st in count["at"] if st == 3) == len(s.fx.queued)


def test_an_unqueued_wake_for_ready_work_is_none(two, plain):
    s = Ready(two[0])
    s.fx.out = (codex_chain.NOT_QUEUED, None)
    assert "not queued" in s.poll(at=s.t0 + 30 * MIN)
    count = json.loads((s.home / codex_work.COUNT).read_text())
    assert count["wakes"] == 0 and count["out"] is None
