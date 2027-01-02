"""design/71 section 5, stage 3: one wake for each idle turn of 30 minutes with ready work left
in the charter, and the limits on it.

Every sender is a double on a simulated clock, over a temporary state folder, checkout and
charter; no Codex runs."""
import json
import os
import time

import pytest

from claude_session import charter, codex_chain, codex_wake, codex_work, waiter
from test_codex_offer import FIVE, T1, WEEK, switched_on  # noqa: F401
from test_codex_chain import _run, box  # noqa: F401
from test_codex_wake_named import JOB, Work, result, used, wait_on
from test_in3_line import send, state, two  # noqa: F401
from test_lr3_standing import plain  # noqa: F401

READY = "RESPAWN: READY: build the next piece of the parser"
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
        had = len(self.fx.queued)
        self.poll(at=at)
        if len(self.fx.queued) == had:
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


# Fix brief 5, item 1: ready work is a Next act that opens with the mark READY:, and only that.
# Real Next acts of HQ's charters that are a wait, an owner's pause or a closed sitting (review 4, F1).
REAL = [
    "RESPAWN: No helper goes out until gate 20261231-014924-10298, the full check of cddc1e4dc, ends: ...",
    "RESPAWN: 267 B's twelfth full check, gate 20261231-154033-10503, no helper beside it, about 105 min. ...",
    "RESPAWN: read `agentik session gate status --chain`. Job 9276 still open: wait for it by a scheduled wake, ...",
    "RESPAWN: nothing is in flight, and the owner pauses the work for a few days from 2026-11-19, so start no row. ...",
    "RESPAWN: at the meter's 80.2% line; the owner paused this session for an overnight agy swarm ...",
    "Done; the sitting closes. ..."]
UNDER_MARK = ("0. Until the other tree's line says its window (from about 01:15, about 2 h) is closed, "
              "start no test, build or `make`: ...")


@pytest.mark.parametrize("line", REAL)
def test_real_next_acts_with_no_mark_wake_nobody(sup, line):
    sup.note(line)
    assert codex_work.ready(line) is None
    assert sup.poll(at=sup.t0 + 60 * MIN) is None and not sup.fx.queued


def test_a_real_next_act_under_a_lone_mark_wakes_nobody(sup):
    sup.note("RESPAWN:", more=f"\n{UNDER_MARK}\n")
    assert sup.act() == UNDER_MARK
    assert sup.poll(at=sup.t0 + 60 * MIN) is None and not sup.fx.queued


@pytest.mark.parametrize("line", [
    "Ready: build it", "READY build it", "READY:", "READY:  ", "- **READY:**", "ALREADY: build it",
    "NOT READY: build it", "Build it. READY: the parser", "RESPAWN: build it, READY: the parser",
    "ready: build it", "READY; build it", "READYING: build it"])
def test_no_mark_at_the_opening_is_no_ready_work(sup, line):
    sup.note(line)
    assert codex_work.ready(line) is None
    assert sup.poll(at=sup.t0 + 60 * MIN) is None and not sup.fx.queued


@pytest.mark.parametrize("line", [
    "READY: build it", "RESPAWN: READY: build it", "- **READY:** build it", "READY:build it",
    "**RESPAWN**: READY: build it", "1. READY: build it"])
def test_the_mark_is_ready_work(sup, line):
    assert codex_work.ready(line) == "build it"
    sup.note(line)
    assert sup.poll(at=sup.t0 + 30 * MIN) == "a wake is offered for ready work"


def test_the_mark_on_the_line_after_a_lone_respawn_is_ready_work(sup):
    sup.note("RESPAWN:", more="\nREADY: build it\n")
    assert codex_work.ready(sup.act()) == "build it"
    assert sup.poll(at=sup.t0 + 30 * MIN) == "a wake is offered for ready work"


@pytest.mark.parametrize("line", [
    READY, "READY: build the next piece", "- READY: build it", "READY: notify the reader",
    "RESPAWN. READY: fix the parser", "**READY:** fix the parser, then wait"])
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
    # Main's queue says whether codex took it (merge brief 2, item 1).
    sup.fx.out = (codex_chain.NOT_QUEUED, None)
    assert "not queued" in sup.poll(at=sup.t0 + 30 * MIN)
    assert json.loads((sup.home / codex_work.COUNT).read_text())["wakes"] == 0   # no wake
    sup.fx.out = ("queued", "q-1")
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
    sup.record.skip = lambda: {"turn-9"}          # main's reader asks the supervisor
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


# ---- the limits: four an hour, two with no progress, eight in a launch ------------------------

HALF = 31 * MIN                        # one idle half hour, the woken minute included


def hooked(sup, prompt, turn="turn-x"):
    """The session's own prompt hook, over the launch's real files: None lets the prompt in."""
    env = dict(sup.env, AGENTIK_CHAIN=sup.name, AGENTIK_CHAIN_GEN=str(sup.gen),
               **{codex_chain.CHAIN_VAR: sup.name, codex_wake.LAUNCH_VAR: sup.offers.issued})
    return codex_wake.submitted(env, {"prompt": prompt, "session_id": sup.thread, "cwd": sup.cwd,
                                      "turn_id": turn})


def types(sup, at, text="look at the parser first"):
    assert hooked(sup, text) is None
    sup.end(at)


def restarted(sup, incoming, gen=2, **more):
    """The next launch of the chain: the supervisor's own successor, or a supervisor started
    again, its launch record's `more` fields set. Codex begins it with the chain's start prompt,
    and its session opens a charter of its own (`charter open --continue`, fix brief 8) and
    writes the act it had in it."""
    sup.gen = gen
    for k in ("by_hand", "unattended"):
        sup.doc.pop(k, None)
    sup.doc.update(gen=gen, started=sup.doc["started"] + gen, incoming=incoming, **more)
    (sup.home / "launch.json").write_text(json.dumps(sup.doc))
    (sup.home / "idle-turn.json").unlink(missing_ok=True)
    sup.offers = codex_wake.Offers(codex_wake.launch_id(sup.name, sup.doc), work=True)
    m = charter.NAME.match(sup.mine.name)
    f = sup.mine.with_name(f"{m[1]}-{int(m[2]) + 1}.md")
    f.write_text(sup.mine.read_text())
    sup.file = f.name
    sup.opened(f)
    assert hooked(sup, "Read the newest charter. " + codex_chain.tag(sup.name)) is None


def wakes(sup, at, n, change=True):
    """`n` tries half an hour apart, the Next act changed by each woken turn: (the wakes had,
    the next time)."""
    had = 0
    for i in range(n):
        if sup.woken(at):
            had += 1
            if change:
                sup.note(f"{READY}, part {at + i}")
        at += HALF
    return had, at


def test_eight_idle_hours_with_ready_work_and_no_progress_start_two_turns(sup):
    """Each prompt goes through the session's own hook, and each turn ends without a change."""
    started, ends, step = [], None, 30.0
    at = sup.t0
    while at < sup.t0 + 8 * 3600:
        at += step
        if ends is not None:
            if at >= ends:
                sup.end(ends)
                ends = None
            else:
                sup.offers.busy()
            continue
        sup.poll(at=at)
        if len(sup.fx.queued) > len(started):
            assert hooked(sup, sup.fx.queued[-1][1]) is None
            started.append(at)
            ends = at + 5 * MIN
    assert len(started) == len(sup.fx.queued) == 2
    assert 30 * MIN <= started[0] - sup.t0 < 31 * MIN and 35 * MIN <= started[1] - started[0] < 37 * MIN


def test_the_third_wake_after_two_without_progress_waits_for_the_owner(sup):
    had, at = wakes(sup, sup.t0 + 30 * MIN, 2, change=False)
    assert had == 2
    assert "until the owner types" in sup.poll(at=at) and sup.poll(at=at + 5) is None
    sup.note("READY: something else, written later")          # too late: the owner is asked for
    assert sup.poll(at=at + 3600) is None and len(sup.fx.queued) == 2
    types(sup, at + 3700)
    assert sup.poll(at=at + 3700 + 29 * MIN) is None and sup.poll(at=at + 3700 + 30 * MIN)


@pytest.mark.parametrize("how", ["next act", "commit"])
@pytest.mark.parametrize("after", [1, 2])
def test_progress_begins_the_count_again(sup, how, after):
    at = sup.t0 + 30 * MIN
    for n in range(1, after + 3):
        assert sup.woken(at), n
        if n == after and how == "next act":
            sup.note("READY: build the piece after it")
        elif n == after:
            codex_work.committed(dict(sup.env, AGENTIK_CHAIN=sup.name, AGENTIK_CHAIN_GEN="1"),
                                 "b" * 40)
        at += HALF
    assert "until the owner types" in sup.poll(at=at) and len(sup.fx.queued) == after + 2


@pytest.mark.parametrize("line", ["WAITING 1: a word; its line; by me; est none", READY + "  "])
def test_a_wait_or_the_same_act_is_no_progress(sup, line):
    at = sup.t0 + 30 * MIN
    assert sup.woken(at)
    assert sup.woken(at + HALF)
    sup.note(line)
    sup.poll(at=at + HALF + 2 * MIN)                         # its turn's end is judged as it stands
    sup.note("READY: build another piece")
    sup.poll(at=at + 2 * HALF)
    assert len(sup.fx.queued) == 2


def test_the_fifth_wake_in_an_hour(sup, two):
    """Over all stages: four with a wake for ready work among them hold every stage."""
    a, b = two
    at = sup.t0 + 30 * MIN
    assert sup.woken(at)
    for n in range(3):
        send(b, a, f"word {n}")
        assert "waiting line" in sup.poll(at=at + (n + 2) * 3 * MIN)
        sup.accept(at + (n + 2) * 3 * MIN + 2)
        sup.end(at + (n + 2) * 3 * MIN + 4)
    send(b, a, "one more word")
    # Another thread's record knows none of them, so the chain's own count holds it.
    f = waiter._wakes_file(state(), str(a.resolve()), T1)
    f.write_text(json.dumps({"session": T1, "at": [], "ids": sorted(used(a))}))
    assert sup.poll(at=at + 40 * MIN) is None and len(sup.fx.queued) == 4
    assert sup.poll(at=at + 61 * MIN) and len(sup.fx.queued) == 5


def test_four_waiting_lines_hold_ready_work_and_no_line_after_them(sup, two):
    a, b = two
    for n in range(4):
        send(b, a, f"word {n}")
        assert "waiting line" in sup.poll(at=sup.t0 + (n + 2) * MIN)
        sup.accept(sup.t0 + (n + 2) * MIN + 2)
        sup.end(sup.t0 + (n + 2) * MIN + 4)
    f = waiter._wakes_file(state(), str(a.resolve()), T1)
    f.write_text(json.dumps({"session": T1, "at": [], "ids": sorted(used(a))}))
    assert sup.poll(at=sup.t0 + 50 * MIN) is None            # the fifth would be stage 3's
    assert len(sup.fx.queued) == 4
    # n880: the chain's count is the one for lines too, whatever the thread's record says.
    send(b, a, "one more word")
    assert sup.poll(at=sup.t0 + 51 * MIN) is None and len(sup.fx.queued) == 4
    assert "four wakes" in sup.whys[-1]
    assert "waiting line" in sup.poll(at=sup.t0 + 63 * MIN)


def test_the_ninth_wake_in_a_launch_waits_for_the_owner(sup):
    had, at = wakes(sup, sup.t0 + 30 * MIN, 9)
    assert had == 8 and len(sup.fx.queued) == 8
    types(sup, at)
    had, _ = wakes(sup, at + 30 * MIN, 1)
    assert had == 1


@pytest.mark.parametrize("incoming", [False, True], ids=["supervisor restarted", "handed over"])
def test_the_count_over_a_new_launch(sup, incoming):
    """On disk before each send: a supervisor started again goes on counting. The successor of a
    handoff is another launch."""
    had, at = wakes(sup, sup.t0 + 30 * MIN, 8)
    assert had == 8
    restarted(sup, incoming)
    sup.end(at)
    had, _ = wakes(sup, at + 30 * MIN, 1)
    assert had == int(incoming)


@pytest.mark.parametrize("seen", [True, False], ids=["accepted", "unknown"])
def test_two_without_progress_are_kept_over_a_restarted_supervisor(sup, seen):
    """Even where the first supervisor went before it saw what the second wake came to."""
    at = sup.t0 + 30 * MIN
    assert sup.woken(at) and sup.poll(at=at + HALF)
    if seen:
        os.rename(sup.home / "idle-turn.json", sup.home / "wake-accepted.json")
    restarted(sup, False)
    sup.end(at + 2 * HALF)
    sup.poll(at=at + 3 * HALF)
    assert len(sup.fx.queued) == 2
    types(sup, at + 4 * HALF)
    assert sup.poll(at=at + 5 * HALF) and len(sup.fx.queued) == 3


# ---- fix brief 5, item 5: a `run` typed by the owner counts as typing ------------------------

@pytest.mark.parametrize("how", ["by hand", "respawn", "supervisor restarted", "unattended"])
def test_a_chain_at_its_two_started_again(sup, how):
    """Only a start by hand, attended and with no handoff coming in, clears the two."""
    had, at = wakes(sup, sup.t0 + 30 * MIN, 2, change=False)
    assert had == 2 and "until the owner types" in sup.poll(at=at)
    more = {"by hand": {"by_hand": True}, "respawn": {"by_hand": True},
            "unattended": {"by_hand": True, "unattended": True}}.get(how, {})
    restarted(sup, how == "respawn", **more)
    sup.end(at + MIN)
    had, _ = wakes(sup, at + MIN + 30 * MIN, 1, change=False)
    assert had == int(how == "by hand"), how


@pytest.mark.parametrize("how", ["by hand", "respawn", "supervisor restarted", "unattended"])
def test_a_chain_at_its_eight_started_again(sup, how):
    had, at = wakes(sup, sup.t0 + 30 * MIN, 8)
    assert had == 8
    more = {"by hand": {"by_hand": True}, "unattended": {"by_hand": True, "unattended": True}}
    if how == "respawn":
        restarted(sup, False)                       # the eight go on over a supervisor restart,
        sup.end(at)
        assert not wakes(sup, at + 30 * MIN, 1)[0]
        at += HALF
    restarted(sup, how == "respawn", gen=3, **more.get(how, {}))
    sup.end(at)
    had, _ = wakes(sup, at + 30 * MIN, 1)
    # a handoff, for its part, begins another launch's eight as before
    assert had == int(how in ("by hand", "respawn")), how


@pytest.mark.parametrize("change, most", [(False, 2), (True, 8)], ids=["no progress", "progress"])
def test_one_start_by_hand_clears_the_count_once(sup, change, most):
    """Review 5's F4: the launch stays marked `by_hand`, and its two and its eight still hold."""
    had, at = wakes(sup, sup.t0 + 30 * MIN, most, change)
    assert had == most
    restarted(sup, False, by_hand=True)
    sup.end(at + MIN)
    had, _ = wakes(sup, at + 31 * MIN, most + 4, change)
    assert had == most


def test_the_fourth_and_fifth_wake_in_an_hour_over_a_start_by_hand(sup, two):
    a, b = two
    at = sup.t0 + 30 * MIN
    assert sup.woken(at)
    for n in range(2):
        send(b, a, f"word {n}")
        assert "waiting line" in sup.poll(at=at + (n + 2) * 3 * MIN)
        sup.accept(at + (n + 2) * 3 * MIN + 2)
        sup.end(at + (n + 2) * 3 * MIN + 4)
    restarted(sup, False, by_hand=True)
    sup.end(at + 12 * MIN)
    send(b, a, "a third word")
    assert "waiting line" in sup.poll(at=at + 15 * MIN)             # the fourth
    sup.accept(at + 15 * MIN + 2)
    sup.end(at + 15 * MIN + 4)
    send(b, a, "one more word")
    f = waiter._wakes_file(state(), str(a.resolve()), T1)
    f.write_text(json.dumps({"session": T1, "at": [], "ids": sorted(used(a))}))
    assert sup.poll(at=at + 40 * MIN) is None and len(sup.fx.queued) == 4      # the fifth waits
    assert sup.poll(at=at + 61 * MIN) and len(sup.fx.queued) == 5


def test_a_handoff_is_progress(sup):
    at = sup.t0 + 30 * MIN
    assert sup.woken(at) and sup.woken(at + HALF)
    restarted(sup, True)                                     # its second turn committed a handoff
    sup.end(at + 2 * HALF)
    assert sup.woken(at + 3 * HALF)


def test_only_accepted_wakes_count_toward_the_two(sup):
    at = sup.t0 + 30 * MIN
    for n in range(3):
        assert sup.poll(at=at)
        (sup.home / "wake-refused.json").write_text(json.dumps(
            {"digest": sup.sent()["digest"], "reason": "the lock is held", "turn": "turn-9"}))
        assert "refused" in sup.poll(at=at + 2)
        sup.end(at + 4)
        at += HALF
    assert sup.woken(at)


def test_a_wake_that_a_failed_hook_let_through_counts(sup):
    """Main's rule: after a failed hook no offer follows until the owner types, so one such wake
    is seen, and counts as accepted."""
    at = sup.t0 + 30 * MIN
    assert sup.poll(at=at)
    sup.record.end("w-1", wake=sup.sent()["digest"], at=at + 1)
    assert "a hook failed" in sup.poll(at=at + 2)
    assert sup.poll(at=at + HALF) is None and len(sup.fx.queued) == 1
    # The next look, at the idle turn after it, counts it as accepted (review 12, F7).
    look = codex_work.Count(sup.home, sup.doc, sup.offers.issued, {"thread": T1, "turn": "w-1"},
                            READY)
    assert look.doc["idle"] == 1 and look.doc["out"] is None


@pytest.mark.parametrize("how", ["torn", "wrong", "a folder", "unwritable"])
def test_a_count_that_cannot_be_kept_is_no_wake(sup, two, monkeypatch, how):
    f = sup.home / codex_work.COUNT
    if how == "torn":
        f.write_text("{")
    elif how == "wrong":
        f.write_text(json.dumps({"wakes": "two"}))
    elif how == "a folder":
        f.mkdir()
    else:
        real = codex_work.store.write_private

        def full(p, *a):
            if p == f:
                raise OSError("no space")
            return real(p, *a)

        monkeypatch.setattr(codex_work.store, "write_private", full)
    send(two[1], two[0])
    assert sup.poll(at=sup.t0 + 40 * MIN) is None and not sup.fx.queued


def test_the_count_is_on_disk_before_the_send(sup):
    seen = []
    sup.fx.queue = lambda *a: seen.append(json.loads((sup.home / codex_work.COUNT).read_text())) \
        or ("queued", "q-1")
    assert sup.poll(at=sup.t0 + 30 * MIN)
    assert seen[0]["wakes"] == 1 and seen[0]["out"]["turn"] == "turn-1"


def test_what_is_not_the_owners_typing(sup):
    """The chain's own start prompt, a wake, a helper's prompt."""
    f = sup.home / codex_work.TYPED
    assert hooked(sup, "Read the newest charter. " + codex_chain.tag(sup.name)) is None
    sup.idle("turn-1")
    assert sup.poll(at=sup.t0 + 30 * MIN) and hooked(sup, sup.fx.queued[0][1]) is None
    sup.env["CLAUDE_SESSION_HELPER"] = "1"
    assert hooked(sup, "a helper's words") is None
    del sup.env["CLAUDE_SESSION_HELPER"]
    assert not f.exists()
    assert hooked(sup, "why did this come? " + sup.fx.queued[0][1]) is None and f.exists()


def test_without_the_flag_the_owners_typing_writes_nothing(sup):
    del sup.doc["wake_work"]
    (sup.home / "launch.json").write_text(json.dumps(sup.doc))
    before = sorted(os.listdir(sup.home))
    assert hooked(sup, "words") is None
    codex_work.committed(dict(sup.env, AGENTIK_CHAIN=sup.name, AGENTIK_CHAIN_GEN="1"), "b" * 40)
    after = sorted(os.listdir(sup.home))
    assert set(after) - set(before) <= {codex_chain.TRANSITION}
    assert not {codex_work.TYPED, codex_work.COMMITTED} & set(after)


@pytest.mark.parametrize("work", [True, False])
def test_the_chains_own_checkpoint_leaves_its_commit(box, work):
    """`checkpoint --commit` with no handoff, by the command itself, in a real checkout."""
    from test_codex_wake import NAME, Writer
    w = Writer(box)
    w.issue(dict(json.loads(w.launch.read_text()), **({"wake_work": True} if work else {})))
    (box["crate"] / "part.txt").write_text("a part\n")
    env = {k: w.env[k] for k in ("AGENTIK_HOST", "AGENTIK_CHAIN", "AGENTIK_CHAIN_GEN",
                                 codex_chain.CHAIN_VAR)}
    rc, _, err = _run(box, "checkpoint", "--commit", "part.txt", "-m", "a part", env=env)
    assert rc == 0, err
    f = codex_chain.home(box["state"], NAME) / codex_work.COMMITTED
    assert f.exists() is work
    if work:
        rc, _, _ = _run(box, "checkpoint", "--commit", "part.txt", "-m", "again", env=env)
        assert rc == 0 and json.loads(f.read_text())["sha"]
        first = f.read_text()
        assert _run(box, "checkpoint", "--commit", "part.txt", env=env)[0] == 0
        assert f.read_text() == first                       # nothing was committed


# ---- fix brief 4, item 4: the RESPAWN mark alone on its line ---------------------------------

@pytest.mark.parametrize("mark", ["RESPAWN:", "RESPAWN", "**RESPAWN**:", "- RESPAWN:", "RESPAWN.  "])
def test_the_respawn_mark_alone_takes_the_next_line(sup, mark):
    from claude_session import charter
    sup.note(mark, more="\n  READY: build the next piece of the parser\n\n- later: more\n")
    text = (sup.dir / "2026-12-31-4.md").read_text()
    assert charter.next_act_line(text) == mark.rstrip()                 # unchanged for its callers
    assert sup.act() == "  READY: build the next piece of the parser"
    assert sup.poll(at=sup.t0 + 30 * MIN) == "a wake is offered for ready work"


@pytest.mark.parametrize("more", [
    "", "\n\n", "\n## Done-ness\n\nREADY: build the parser\n", "\n```\nREADY: build the parser\n```\n",
    "\nWait for the review\n", "\nRESPAWN:\nREADY: build the parser\n"],
    ids=["nothing", "blank", "next section", "fenced", "a wait", "a second mark"])
def test_the_respawn_mark_alone_with_no_ready_line_after_it(sup, more):
    sup.note("RESPAWN:", more=more)
    assert sup.poll(at=sup.t0 + 60 * MIN) is None and not sup.fx.queued


@pytest.mark.parametrize("info", ["sh", "READY: deploy"])
def test_a_fence_with_an_info_string_after_a_lone_mark_is_no_act(sup, info):
    """Fix brief 5, item 4 (review 4, F6): the fence's opening line is never the act."""
    sup.note("RESPAWN:", more=f"\n```{info}\nREADY: make deploy\n```\n")
    assert sup.act() is None
    assert sup.poll(at=sup.t0 + 60 * MIN) is None and not sup.fx.queued


def test_a_respawn_mark_with_words_is_read_as_before(sup):
    sup.note("RESPAWN: wait for the review", more="\nREADY: build the parser\n")
    assert sup.act() == "RESPAWN: wait for the review"
    assert sup.poll(at=sup.t0 + 60 * MIN) is None and not sup.fx.queued



# ---- fix brief 4, item 5: an unattended chain has no hourly bound on wakes for lines ---------

def test_unattended_one_ready_wake_among_four_holds_the_fifth_line(sup, two):
    from test_codex_offer import unattended
    a, b = two
    unattended(sup)
    at = sup.t0 + 30 * MIN
    assert sup.woken(at)
    for n in range(3):
        send(b, a, f"word {n}")
        assert "waiting line" in sup.poll(at=at + (n + 2) * 3 * MIN)
        sup.accept(at + (n + 2) * 3 * MIN + 2)
        sup.end(at + (n + 2) * 3 * MIN + 4)
    send(b, a, "one more word")
    assert len(waiter._wakes(state(), str(a.resolve()), T1)["at"]) == 4
    assert sup.poll(at=at + 40 * MIN) is None and len(sup.fx.queued) == 4
    assert sup.poll(at=at + 61 * MIN) and len(sup.fx.queued) == 5


def test_unattended_four_lines_hold_ready_work_and_not_the_fifth_line(sup, two):
    from test_codex_offer import unattended
    a, b = two
    unattended(sup)
    for n in range(4):
        send(b, a, f"word {n}")
        assert "waiting line" in sup.poll(at=sup.t0 + (n + 2) * MIN)
        sup.accept(sup.t0 + (n + 2) * MIN + 2)
        sup.end(sup.t0 + (n + 2) * MIN + 4)
    assert len(waiter._wakes(state(), str(a.resolve()), T1)["at"]) == 4     # the record is whole
    assert "four wakes" in sup.poll(at=sup.t0 + 50 * MIN)    # the fifth would be stage 3's
    assert len(sup.fx.queued) == 4
    send(b, a, "one more word")
    assert "waiting line" in sup.poll(at=sup.t0 + 51 * MIN) and len(sup.fx.queued) == 5


def test_unattended_the_fifth_named_result_in_an_hour(sup, two):
    from test_codex_offer import unattended
    from test_codex_wake_named import wait_on
    a, b = two
    unattended(sup)
    for n in range(4):
        send(b, a, f"word {n}")
        assert "waiting line" in sup.poll(at=sup.t0 + (n + 2) * MIN)
        sup.accept(sup.t0 + (n + 2) * MIN + 2)
        sup.end(sup.t0 + (n + 2) * MIN + 4)
    result()
    sup.note(wait_on(JOB))
    assert "waits for" in sup.poll(at=sup.t0 + 7 * MIN) and len(sup.fx.queued) == 5


# ---- fix brief 5, item 3: a chain reads its own charter alone (review 4, F2) -------------------

def test_two_chains_in_one_checkout_neither_wakes_for_the_other(two, plain):
    """Review 4's test_p3: alpha's charter is the folder's newest and holds ready work."""
    from test_codex_offer import T2
    a, _ = two
    sb = Ready(a, name="beta-codex", thread=T2, file="2026-12-31-4.md")
    sa = Ready(a, file="2026-12-31-5.md")
    sb.note("WAITING 1: the review; its line; by the other session; est none")
    t = sa.t0 + 31 * MIN
    assert sa.poll(at=t) == "a wake is offered for ready work"
    assert sb.poll(at=t) is None and not sb.fx.queued


def test_the_other_chains_edit_is_no_progress(two, plain):
    from test_codex_offer import T2
    a, _ = two
    sb = Ready(a, name="beta-codex", thread=T2, file="2026-12-31-4.md")
    sa = Ready(a, file="2026-12-31-5.md")
    had, at = wakes(sb, sb.t0 + 30 * MIN, 2, change=False)
    assert had == 2
    for k in range(3):
        sa.note(f"READY: build the lexer, part {k}")             # alpha's own edits
        assert sb.poll(at=at + k * HALF) in (None, "ready work is left: two wakes made no "
                                             "progress; no more for ready work until the owner types")
    assert len(sb.fx.queued) == 2
    assert json.loads((sb.home / codex_work.COUNT).read_text())["idle"] == 2
