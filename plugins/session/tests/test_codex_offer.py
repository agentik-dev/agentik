"""design/71 section 5, stage 1: the supervisor offers one wake for a waiting line.

Every sender is a double: the supervisor is a made-up object over a temporary state folder and
inbox, `queue` records its calls, and no Codex runs."""
import contextlib
import json
import os
import time
from types import SimpleNamespace

import pytest

from claude_session import codex_chain, codex_wake, lines, waiter
from test_in3_line import send, state, two  # noqa: F401
from test_lr3_standing import made_up, plain  # noqa: F401

@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    """`wake.codex` ships off; these tests are of a launch where it is on."""
    monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: True)


T1 = "01234567-89ab-cdef-0123-456789abcde1"
T2 = "01234567-89ab-cdef-0123-456789abcde2"
FIVE = {"window_minutes": 300, "used_percent": 20}
WEEK = {"window_minutes": 10080, "used_percent": 30}


class Fx:
    def __init__(self):
        self.queued, self.idle, self.out = [], float("inf"), ("queued", "q-1")

    def queue(self, thread, text):
        self.queued.append((thread, text))
        return self.out

    def input_idle(self):
        if isinstance(self.idle, Exception):
            raise self.idle
        return self.idle


class Said:
    """What the reader of the session's record says, set by hand. `grows` is what the next read
    finds in it."""

    def __init__(self, thread):
        self.meta, self.limits = {"id": thread}, {"primary": FIVE, "secondary": WEEK}
        self.woke, self.last, self.asked, self.grows = [], None, None, None
        self.turn_open = self.partial = False

    def end(self, turn, how="clean", wake=None, prompt=True, at=None):
        self.last = {"turn": turn, "at": time.time() if at is None else at, "how": how, "wake": wake}
        self.asked = self.last if prompt else self.asked
        self.woke += [self.last] * (wake is not None)

    def read(self):
        if self.grows:
            self.grows()


class Sup:
    """One supervisor of one idle Codex session at `co`, its launch opted in."""

    def __init__(self, co, name, thread, turn="turn-1"):
        self.state, self.cwd, self.name, self.gen = state(), os.path.realpath(co), name, 1
        self.env, self.fx, self.cap = dict(os.environ), Fx(), False
        self.home = codex_chain.home(self.state, name)
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        now = time.time() - 5
        self.doc = {"gen": 1, "cwd": self.cwd, "started": now, "launched": now, "wake": True}
        (self.home / "launch.json").write_text(json.dumps(self.doc))
        self.thread, self.record, self.whys = thread, Said(thread), []
        self.idle(turn)
        self.offers = codex_wake.Offers(codex_wake.launch_id(name, self.doc))

    def idle(self, turn):
        """A turn with a prompt ended, and its Stop hook ran."""
        self.record.end(turn)
        self.prompted(turn)
        self.mark(turn)

    def prompted(self, turn, thread=None):
        """The prompt hook of `thread` ran for `turn` (brief 14, item 1)."""
        (self.home / "prompt-turn.json").write_text(
            json.dumps({"thread": thread or self.thread, "turn": turn}))

    def mark(self, turn):
        (self.home / "idle-turn.json").write_text(json.dumps({"thread": self.thread, "turn": turn}))

    def _capped(self, now):
        return self.cap

    def poll(self, after=120, at=None):
        """What the supervisor says, but for why no wake is offered: that goes to `whys`."""
        said = self.offers.poll(self, self.record, time.time() + after if at is None else at)
        if said and said.startswith(codex_wake.NONE):
            self.whys.append(said[len(codex_wake.NONE):])
            return None
        return said

    def sent(self):
        return json.loads((self.home / "wake-offer.json").read_text())


@pytest.fixture
def sup(two, plain):
    return Sup(two[0], "alpha-codex", T1)


def test_one_line_one_offer(sup, two):
    a, b = two
    lid = send(b, a)
    assert sup.poll(after=10) is None                  # it has not waited a minute
    said = sup.poll()
    assert said and "1 waiting line" in said and len(sup.fx.queued) == 1
    thread, text = sup.fx.queued[0]
    assert thread == T1 and text.startswith(codex_wake.PREFIX)
    assert lid not in text and "fix the gate" not in text          # no content, no permission
    rec = waiter._wakes(state(), str(a.resolve()), T1)
    assert rec["ids"] == {lid} and len(rec["at"]) == 1
    assert json.loads((sup.home / "wake-offer.json").read_text())["ids"] == [lid]
    assert sup.poll() is None and len(sup.fx.queued) == 1           # one offer out at a time
    assert listed_waiting(a, lid)


def aged(a, *ids):
    """The lines `ids` in this order, the oldest first, by their files' times."""
    for n, lid in enumerate(ids):
        at = time.time() - 50 + n
        os.utime(lines.box(state(), str(a.resolve())) / f"{lid}.json", (at, at))
    return list(ids)


def listed_waiting(a, lid):
    return lines._load(lines.box(state(), str(a.resolve())) / f"{lid}.json") is not None


def test_nothing_waits_no_offer(sup):
    assert sup.poll() is None and not sup.fx.queued
    assert not (sup.home / "wake-offer.json").exists()


def test_two_idle_sessions_one_line_wake_one(two, plain):
    a, b = two
    first, second = Sup(a, "alpha-codex", T1), Sup(a, "alpha-codex-2", T2)
    made_up(a, T1, time.time())                        # the first stands at the checkout
    made_up(a, T2, time.time())
    send(b, a)
    assert first.poll() and second.poll() is None
    assert len(first.fx.queued) == 1 and not second.fx.queued


def _inside_the_first_offer(monkeypatch, other):
    """Run `other` while the first supervisor is between its read of the box and its record."""
    real, nested = codex_wake.offer, []

    def offer(state_, name, *rest):
        if name == "alpha-codex" and not nested:
            nested.append(other())
        return real(state_, name, *rest)

    monkeypatch.setattr(codex_wake, "offer", offer)
    return nested


@pytest.mark.parametrize("n", [1, 3])
def test_two_supervisors_polling_together_wake_one(two, plain, monkeypatch, n):
    """Review 2, F4: the checkout's lock in wakes/ spans the used lines' read and their record."""
    a, b = two
    first, second = Sup(a, "alpha-codex", T1), Sup(a, "alpha-codex-2", T2)
    made_up(a, T1, time.time())
    made_up(a, T2, time.time())
    ids = aged(a, *(send(b, a) for _ in range(n)))
    nested = _inside_the_first_offer(monkeypatch, second.poll)
    said = first.poll()
    assert said and "1 waiting line" in said and nested == [None], (said, nested)
    assert len(first.fx.queued) == 1 and not second.fx.queued
    assert first.sent()["ids"] == ids[:1]
    assert bool(second.poll()) == (n > 1)              # the first line is used, and it alone
    assert [s.sent()["ids"] for s in (second,) if n > 1] == [ids[1:2]] * (n > 1)


def test_a_claude_waiter_inside_the_offer_wakes_nothing(two, plain, monkeypatch):
    a, b = two
    first = Sup(a, "alpha-codex", T1)
    made_up(a, T1, time.time())
    made_up(a, T2, time.time())
    send(b, a)
    t = str(a.resolve())
    nested = _inside_the_first_offer(
        monkeypatch, lambda: waiter._wake(state(), t, T2, time.time() + 120, lambda: True))
    assert first.poll() and nested == [0]
    assert waiter._wake(state(), t, T2, time.time() + 120, lambda: True) == 0


def test_a_held_checkout_lock_means_no_offer_at_this_poll(sup, two):
    a, b = two
    send(b, a)
    t = str(a.resolve())
    fd = waiter.hold(state(), t)
    assert fd is not None and waiter.hold(state(), t) is None
    try:
        assert sup.poll() is None and not sup.fx.queued
        assert waiter._wake(state(), t, T2, time.time() + 120, lambda: True) == 0
    finally:
        os.close(fd)
    assert sup.poll() and len(sup.fx.queued) == 1


@pytest.mark.parametrize("kind", ["link", "folder"])
def test_a_lock_that_is_no_file_means_no_offer(sup, two, kind):
    a, b = two
    send(b, a)
    d = lines.box(state(), str(a.resolve())) / waiter.WAKES
    d.mkdir(exist_ok=True)
    lock = d / waiter.USED
    lock.symlink_to(d / "elsewhere") if kind == "link" else lock.mkdir()
    assert sup.poll() is None and not sup.fx.queued


@pytest.mark.parametrize("kind", ["none", "link", "folder", "pipe"])
def test_a_lock_that_is_no_file_does_not_end_a_claude_waiters_wakes(two, plain, kind):
    """Review 3, F3: the waiter goes on without the lock, as before there was one."""
    a, b = two
    send(b, a)
    t, now = str(a.resolve()), time.time() + 120
    d = lines.box(state(), t) / waiter.WAKES
    d.mkdir(exist_ok=True)
    lock = d / waiter.USED
    {"none": lambda: None, "link": lambda: lock.symlink_to(d / "elsewhere"),
     "folder": lock.mkdir, "pipe": lambda: os.mkfifo(lock)}[kind]()
    looks = [waiter._wake(state(), t, T2, now + 30 * i, lambda: True) for i in range(5)]
    assert looks == [1, 0, 0, 0, 0] and not (d / "elsewhere").exists()


def test_a_waiter_reads_the_used_lines_again_under_the_lock(two, plain):
    """Review 3, F5: another sender records the line between the waiter's two reads."""
    a, b = two
    made_up(a, T1, time.time())
    made_up(a, T2, time.time())
    lid, t, now = send(b, a), str(a.resolve()), time.time() + 120

    def there():
        fd = waiter.hold(state(), t)
        try:
            assert waiter.record(state(), t, T1, now, [lid], {lid})
        finally:
            os.close(fd)
        return True

    assert waiter._wake(state(), t, T2, now, there) == 0
    assert waiter._wakes(state(), t, T2)["ids"] == set()


def test_a_prune_spares_the_lock(two, plain):
    """Review 3, F5: an old lock file unlinked under its holder would let a second one in."""
    a, b = two
    send(b, a)
    t = str(a.resolve())
    box = lines.box(state(), t)
    fd = waiter.hold(state(), t)
    try:
        os.utime(box / waiter.WAKES / waiter.USED, (1, 1))
        waiter.prune(box, time.time())
        assert (box / waiter.WAKES / waiter.USED).exists() and waiter.hold(state(), t) is None
    finally:
        os.close(fd)


def test_a_fifth_wake_in_an_hour_is_not_offered(sup, two):
    a, b = two
    now = time.time() + 120
    f = waiter._wakes_file(state(), str(a.resolve()), T1)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"session": T1, "at": [now - 3000, now - 2000, now - 1000, now - 10],
                             "ids": []}))
    send(b, a)
    assert sup.poll() is None and not sup.fx.queued
    f.write_text(json.dumps({"session": T1, "at": [now - 3000, now - 2000, now - 1000], "ids": []}))
    assert sup.poll() and len(sup.fx.queued) == 1


HOLDS = {
    "cap": (lambda s: setattr(s, "cap", True), "restart cap"),
    "limit": (lambda s: s.record.limits["primary"].update(used_percent=100), "usage window"),
    "keystroke": (lambda s: setattr(s.fx, "idle", codex_wake.QUIET - 1), "key was pressed"),
    "terminal unread": (lambda s: setattr(s.fx, "idle", PermissionError()), "terminal cannot"),
    "stop": (lambda s: (s.home / "STOP").touch(), "STOP file"),
    "handoff": (lambda s: codex_chain.handoff_path(s.home, 1).write_text("{}"), "handoff"),
    "no marker": (lambda s: (s.home / "idle-turn.json").unlink(), "no marker"),
    "another thread": (lambda s: s.record.meta.update(id=T2), "another conversation"),
    "another thread's marker": (lambda s: s.record.meta.update(id=T2) or s.prompted("turn-1", T2),
                                "no marker"),
    "interrupted": (lambda s: s.record.end("t-2", "interrupted"), "interrupted"),
    "error": (lambda s: s.record.end("t-2", "error", at=time.time() + 100), "ended in an error"),
    "no prompt yet": (lambda s: setattr(s.record, "asked", None), "no turn with a prompt"),
    "deaf": (lambda s: setattr(s.offers, "deaf", True) or s.record.end("t-2"),
             "typed nothing since"),
    # Named first: after a prompt in the other thread, "you have typed nothing since" is not true.
    "deaf, and another thread's prompt": (
        lambda s: setattr(s.offers, "deaf", True) or s.record.end("t-2") or s.prompted("b-1", T2),
        "typed in another conversation of this client"),
    "off": (None, "wake.codex is off"), "another sender": (None, "another sender"),
    "four an hour": (None, "four wakes")}


@pytest.mark.parametrize("hold", HOLDS)
def test_the_offer_waits_and_says_why_once(sup, two, monkeypatch, hold):
    """Live run 3: an idle session with a waiting line got no wake for 14 minutes and nothing was
    said. Once for each reason and idle turn, and only where a line waits."""
    a, b = two
    t, held = str(a.resolve()), None
    sup.record.limits = {"primary": dict(FIVE), "secondary": WEEK}
    act, why = HOLDS[hold]
    if act:
        act(sup)
    elif hold == "off":
        monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: False)
    elif hold == "another sender":
        send(b, a)                                     # the box is made with its first line
        held = waiter.hold(state(), t)
    else:
        f = waiter._wakes_file(state(), t, T1)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"session": T1, "at": [time.time() + 100] * 4, "ids": []}))
    assert hold == "another sender" or sup.poll() is None and sup.whys == []     # no line waits
    send(b, a)
    for _ in range(3):
        assert sup.poll() is None
    assert not sup.fx.queued and len(sup.whys) == 1 and why in sup.whys[0], sup.whys
    assert waiter._wakes(state(), t, T1)["ids"] == set()
    sup.record.last = dict(sup.record.last, turn="t-3")                # another idle turn
    assert sup.poll() is None and sup.whys == sup.whys[:1] * 2
    if held is not None:
        os.close(held)


def test_two_reasons_in_one_idle_turn_are_each_said_once(sup, two):
    a, b = two
    send(b, a)
    for _ in range(2):
        sup.fx.idle = 1
        assert sup.poll() is None
        sup.cap = True
        assert sup.poll() is None
        sup.cap = False
    assert ["key" in w for w in sup.whys] == [True, False]


@pytest.mark.parametrize("window", ["primary", "secondary"])
@pytest.mark.parametrize("resets, held", [(60, True), (-1, False), (None, True), ("soon", True),
                                          (float("nan"), True)])
def test_a_spent_window_holds_until_its_reset(sup, two, window, resets, held):
    """n923: an idle session's record gets no newer count, so the reset is read from the last."""
    a, b = two
    send(b, a)
    now = time.time() + 120
    spent = dict({"primary": FIVE, "secondary": WEEK}[window], used_percent=100.0)
    spent["resets_at"] = now + resets if isinstance(resets, int) else resets
    sup.record.limits = {"primary": FIVE, "secondary": WEEK, window: spent}
    assert (sup.poll(at=now) is None) == held and len(sup.fx.queued) == (not held)


@pytest.mark.parametrize("stdin", ["terminal", "unnamed", "gone", "pipe", "closed", "none"])
def test_a_terminal_that_cannot_be_asked_is_not_idle(monkeypatch, stdin):
    """n923: no terminal at all is idle; one that is there and gives no time is an error, which the
    offer waits for."""
    import pty
    import sys
    ends = os.pipe() if stdin in ("pipe", "closed") else pty.openpty()
    f = os.fdopen(ends[1] if stdin not in ("pipe", "closed") else ends[0], "rb", buffering=0)
    monkeypatch.setattr(sys, "stdin", None if stdin == "none" else f)
    try:
        ask = codex_chain.Effects().input_idle
        if stdin == "closed":
            f.close()
        if stdin in ("unnamed", "gone"):
            def fails(*a):
                raise FileNotFoundError(2, "gone")
            monkeypatch.setattr(os, "ttyname", fails if stdin == "unnamed" else lambda fd: "/no/tty")
            with pytest.raises(OSError):
                ask()
        else:
            assert (ask() == float("inf")) == (stdin != "terminal")
    finally:
        monkeypatch.undo()
        f.close()
        os.close(ends[0] if stdin not in ("pipe", "closed") else ends[1])


# ---- design/71 section 6: what an offer comes to -------------------------------------------

def test_accepted_spends_the_lines(sup, two):
    a, b = two
    lid = send(b, a)
    assert sup.poll()
    accept(sup)
    take(a, lid)
    assert sup.poll() == "the wake was accepted"
    sup.idle("turn-2")
    assert sup.poll() is None and len(sup.fx.queued) == 1          # its line is spent
    send(b, a, "another word")
    assert sup.poll() and len(sup.fx.queued) == 2


def take(a, lid):
    """What the woken turn's hook does with the line it shows."""
    b = lines.box(state(), str(a.resolve()))
    assert lines._move(b / f"{lid}.json", b / lines.TAKEN)


def test_each_of_two_lines_wakes_its_own_idle_turn(sup, two):
    """Audit 1, F2: an offer names the oldest line that is ready, and it alone is used."""
    a, b = two
    first, second = aged(a, send(b, a), send(b, a, "another word"))
    said = sup.poll()
    assert "1 waiting line" in said and sup.sent()["ids"] == [first] and used(sup) == {first}
    accept(sup)
    take(a, first)
    assert sup.poll() == "the wake was accepted"
    sup.idle("turn-2")
    assert sup.poll() and sup.sent()["ids"] == [second]
    accept(sup)
    take(a, second)
    assert sup.poll() == "the wake was accepted"
    sup.idle("turn-3")
    assert sup.poll() is None and len(sup.fx.queued) == 2


def test_a_second_line_handled_in_the_first_turn_wakes_nobody(sup, two):
    a, b = two
    first, second = aged(a, send(b, a), send(b, a, "another word"))
    assert sup.poll()
    accept(sup)
    take(a, first)
    assert lines.close(state(), str(a.resolve()), second, "done")[1] is None
    assert sup.poll() == "the wake was accepted"
    sup.idle("turn-2")
    assert sup.poll() is None and len(sup.fx.queued) == 1


def test_an_offer_names_no_older_line_that_wakes_nobody(sup, two):
    a, b = two
    old, lid = aged(a, no_waker(a), send(b, a))
    assert sup.poll() and sup.sent()["ids"] == [lid] and used(sup) == {lid}


def no_waker(a):
    """A tool's line: a prompt shows it, and it wakes no session."""
    lid = lines.send_text(state(), str(a), "a tool's word")
    f = lines.box(state(), str(a.resolve())) / f"{lid}.json"
    f.write_text(json.dumps(dict(json.loads(f.read_text()), tool=True)))
    return lid


def test_an_accepted_wake_whose_line_was_not_shown_gives_it_back(sup, two):
    """The hook died between its acceptance and its take: the line is still in the box when that
    turn has ended, and is offered for once the owner has typed."""
    a, b = two
    lid = send(b, a)
    assert sup.poll()
    accept(sup)
    assert sup.poll() == "the wake was accepted"
    assert sup.poll() is None and used(sup) == {lid}   # the hook may still be at work
    woken(sup, "turn-2")
    said = sup.poll()
    assert "was not shown" in said and "given back" in said and used(sup) == set()
    assert sup.poll() is None and len(sup.fx.queued) == 1          # not for a wake's own marker
    sup.idle("turn-3")                                             # the owner typed
    assert sup.poll() and sup.sent()["ids"] == [lid] and len(sup.fx.queued) == 2


def test_a_line_that_waits_again_later_is_not_shown_either(sup, two):
    """Brief 13: a hook cut after its take leaves a line that waits again after a bound."""
    a, b = two
    lid = send(b, a)
    assert sup.poll()
    accept(sup)
    take(a, lid)
    assert sup.poll() == "the wake was accepted"
    woken(sup, "turn-2")
    assert sup.poll() is None
    box = lines.box(state(), str(a.resolve()))
    os.rename(box / lines.TAKEN / f"{lid}.json", box / f"{lid}.json")
    assert "was not shown" in sup.poll() and used(sup) == set() and sup.offers.deaf


def test_refused_keeps_the_lines_for_one_more_offer_a_minute_on(sup, two):
    a, b = two
    lid = send(b, a)
    t0 = time.time() + 120
    assert sup.poll(at=t0)
    (sup.home / "wake-refused.json").write_text(json.dumps(
        {"digest": sup.sent()["digest"], "reason": "a STOP file is present", "turns": ["turn-9"]}))
    assert "refused" in sup.poll(at=t0 + 2)
    assert lid not in waiter._wakes(state(), str(a.resolve()), T1)["ids"]
    assert sup.offers.skipped(sup.home) == {"turn-9"}             # left out of the ended turns
    assert sup.poll(at=t0 + 30) is None and len(sup.fx.queued) == 1
    assert sup.poll(at=t0 + 63)                                    # on the marker that stands
    assert len(sup.fx.queued) == 2 and sup.fx.queued[1] == sup.fx.queued[0]
    assert sup.offers.skipped(sup.home) == {"turn-9"}             # kept for the launch


def test_a_hook_that_let_the_wake_through(sup, two):
    a, b = two
    send(b, a)
    assert sup.poll()
    let_through(sup)
    assert "a hook failed" in sup.poll()
    send(b, a, "another word")
    assert sup.poll() is None and len(sup.fx.queued) == 1          # deaf in this launch
    sup.idle("turn-2")                                             # a Stop hook ran
    assert sup.poll() and len(sup.fx.queued) == 2


def woken(sup, turn, how="clean"):
    """The turn that the wake accepted last began has ended, its Stop hook run where it was clean."""
    sup.record.end(turn, how, sup.sent()["digest"])
    if how == "clean":
        sup.mark(turn)


@pytest.mark.parametrize("copy", ["the one offer", "the second of two"])
@pytest.mark.parametrize("stop", [True, False])
def test_a_prompt_hook_that_stays_broken_costs_a_turn_for_each_prompt(sup, two, copy, stop):
    """Item 5: after a turn with no acceptance none is offered until a turn that another prompt than
    a wake began has ended with its own marker."""
    a, b = two
    send(b, a)
    t = time.time() + 120
    if copy != "the one offer":
        t = lose(sup, "delivery", t)[0] + 601
    assert sup.poll(at=t)
    for n in range(1, 4):
        sent = len(sup.fx.queued)
        let_through(sup, f"w-{n}")
        if stop:
            sup.mark(f"w-{n}")                         # its Stop hook works: the prompt's does not
        said = sup.poll(at=t)
        assert "no acceptance" in said and "given back" in said and used(sup) == set()
        sup.record.end(f"c-{n}", prompt=False, at=t)   # a compaction
        assert sup.poll(at=t + 3000) is None
        t += 4000
        sup.record.end(f"o-{n}", "error", at=t)        # the owner's, with no Stop hook
        assert sup.poll(at=t + 700) is None and len(sup.fx.queued) == sent
        sup.idle(f"p-{n}")
        assert sup.poll(at=t + 700) and len(sup.fx.queued) == sent + 1
        t += 700


def test_a_second_copy_with_no_hook_after_an_accepted_one(sup, two):
    """Two copies, one acceptance: the record's two turns are told apart by the turn it began."""
    a, b = two
    lid = send(b, a)
    t, _ = lose(sup, "delivery", time.time() + 120)
    assert sup.poll(at=t + 601)
    accept(sup, "w-1")
    take(a, lid)
    woken(sup, "w-1")
    let_through(sup, "w-2")
    assert sup.poll(at=t + 603) == "the wake was accepted"
    assert "no acceptance" in sup.poll(at=t + 605) and sup.offers.took["over"]
    assert sup.poll(at=t + 700) is None and len(sup.fx.queued) == 2


@pytest.mark.parametrize("then", ["nothing", "closed"])
def test_an_accepted_wake_whose_turn_ended_in_an_error(sup, two, then):
    """Item 6, live run 3: nothing was done with its line, so the same idle session is woken for it
    again, ten minutes on, by the marker the supervisor writes."""
    a, b = two
    lid = send(b, a)
    assert sup.poll()
    accept(sup, "w-1")
    take(a, lid)
    if then == "closed":
        assert lines.close(state(), str(a.resolve()), lid, "done")[1] is None
    woken(sup, "w-1", "error")
    assert sup.poll() == "the wake was accepted"
    now = sup.record.last["at"]
    if then == "closed":
        assert sup.poll(at=now + 601) is None and used(sup) == {lid} and not sup.offers.deaf
        return
    assert "error" in sup.poll(at=now + 1) and used(sup) == set() and not sup.offers.deaf
    assert sup.poll(at=now + 599) is None and len(sup.fx.queued) == 1
    assert sup.poll(at=now + 601) and sup.sent()["ids"] == [lid] and sup.sent()["turn"] == "w-1"


def let_through(sup, turn="turn-8", how="clean"):
    """The record of a turn the wake out began with no word of its hook."""
    sup.record.end(turn, how, sup.sent()["digest"])


def used(sup):
    return waiter._wakes(state(), sup.cwd, T1)["ids"]


def accept(sup, began=None):
    """The hook's acceptance, cut before it wrote which turn it began where `began` is None."""
    done = sup.home / "wake-accepted.json"
    if began:
        sup.prompted(began)
    os.rename(sup.home / "idle-turn.json", done)
    if began:
        done.write_text(json.dumps(dict(json.loads(done.read_text()), began=began)))


def refuse(sup, turn="turn-9"):
    (sup.home / "wake-refused.json").write_text(json.dumps(
        {"digest": sup.sent()["digest"], "reason": "the idle turn has passed", "turns": [turn],
         "at": time.time()}))


def lose(sup, how, at):
    """One offer at `at` whose delivery stays unknown, `codex queue` having failed or not; when that
    was judged."""
    sup.fx.out = ("unknown", None) if how == "failed" else ("queued", "q-1")
    said = sup.poll(at=at)
    assert said and ("did not say" in said) == (how == "failed"), said
    said = sup.poll(at=at + codex_wake.DELIVERY)
    assert "unknown" in said
    return at + codex_wake.DELIVERY, said


LOSSES = pytest.mark.parametrize("how", ["failed", "delivery"])


def test_the_offer_keeps_the_id_codex_printed(sup, two):
    a, b = two
    send(b, a)
    sup.fx.out = ("queued", "01a2d1be-0000")
    assert sup.poll() and sup.sent()["queued"] == "01a2d1be-0000"


def test_a_wake_that_was_certainly_not_queued(sup, two):
    """Finding 6: no copy is out, so the line is back at once; the second offer waits as for a loss."""
    a, b = two
    send(b, a)
    t0 = time.time() + 120
    sup.fx.out = ("not queued", None)
    said = sup.poll(at=t0)
    assert "could not be started" in said and "given back" in said and "ten minutes" in said
    assert used(sup) == set() and sup.offers.sent is sup.offers.late is None
    assert sup.poll(at=t0 + 599) is None and len(sup.fx.queued) == 1
    assert "no more offers" in sup.poll(at=t0 + 601)
    assert sup.poll(at=t0 + 86400) is None and len(sup.fx.queued) == 2


def test_a_queue_that_failed_may_have_queued(sup, two):
    """Finding 6: its copy may arrive, so the offer stays out and is judged as any other."""
    a, b = two
    lid = send(b, a)
    t0 = time.time() + 120
    sup.fx.out = ("unknown", None)
    assert "did not say" in sup.poll(at=t0) and used(sup) == {lid}
    accept(sup)
    assert sup.poll(at=t0 + 5) == "the wake was accepted"


@pytest.mark.parametrize("first", ["refused", "failed", "delivery"])
@pytest.mark.parametrize("second", ["refused", "failed", "delivery"])
def test_an_idle_turn_has_two_offers_and_no_more(sup, two, first, second):
    """Finding 9: whatever became of the first. A refusal could be followed by offers without end."""
    a, b = two
    lid = send(b, a)
    t, wait = time.time() + 120, {"refused": 60}

    def once(how, n, t):
        if how != "refused":
            return lose(sup, how, t)
        sup.fx.out = ("queued", "q-1")
        assert sup.poll(at=t)
        refuse(sup, f"turn-9{n}")
        return t, sup.poll(at=t)
    t, said = once(first, 1, t)
    assert ("minute" in said) and "no more" not in said
    soon = wait.get(first, 600)
    assert sup.poll(at=t + soon - 1) is None and len(sup.fx.queued) == 1
    t, said = once(second, 2, t + soon + 1)
    assert "no more offers for this idle turn" in said and used(sup) == set()
    for later in (61, 601, 3601, 86400):
        assert sup.poll(at=t + later) is None
    assert len(sup.fx.queued) == 2
    sup.idle("turn-2")
    assert sup.poll(at=t + 86401) and sup.sent()["ids"] == [lid]


CODEX = {"queued": ("echo Queued message 01a2d1be-9e07 for thread $3.", ("queued", "01a2d1be-9e07")),
         "queued, no ID said": ("echo done", ("queued", None)),
         "a nonzero exit": ("echo Queued message 01a2d1be-9e07 for thread $3.; exit 3", ("unknown", None)),
         "a time-out": ("exec sleep 30", ("unknown", None)),
         "not a program": (None, ("not queued", None)), "absent": ("", ("not queued", None))}


@pytest.mark.parametrize("case", CODEX)
def test_what_became_of_codex_queue(tmp_path, monkeypatch, case):
    """Finding 6, on a stand-in for `codex` alone."""
    body, outcome = CODEX[case]
    stub = tmp_path / "codex"
    if case != "absent":
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o755 if body else 0o644)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}/bin" if body else str(tmp_path))
    monkeypatch.setattr(codex_chain, "QUEUE_WAIT", 0.5 if case == "a time-out" else 20)
    assert codex_chain.Effects().queue(T1, "a wake") == outcome


def test_unknown_after_two_minutes_with_no_turn_open(sup, two):
    a, b = two
    lid = send(b, a)
    t0 = time.time() + 120
    assert sup.poll(at=t0)
    assert sup.poll(at=t0 + 100) is None
    sup.offers.busy()                                  # a turn opened: its time is not counted
    assert sup.poll(at=t0 + 400) is None
    assert "unknown" in sup.poll(at=t0 + 421)
    assert used(sup) == set() and listed_waiting(a, lid)           # given back: no message is lost
    assert sup.poll(at=t0 + 500) is None and len(sup.fx.queued) == 1   # not before ten minutes


@LOSSES
def test_a_lost_offer_gives_its_line_back_for_one_more_ten_minutes_on(sup, two, how):
    a, b = two
    lid = send(b, a)
    t, said = lose(sup, how, time.time() + 120)
    assert "given back" in said and "one more" in said and "ten minutes" in said
    assert used(sup) == set()
    assert sup.poll(at=t + 599) is None and len(sup.fx.queued) == 1
    t, said = lose(sup, how, t + 601)
    assert len(sup.fx.queued) == 2 and sup.fx.queued[1] == sup.fx.queued[0]
    assert "given back" in said and "no more" in said and "one more" not in said
    assert used(sup) == set()
    for later in (601, 3601, 86400):                   # the second was the last of this idle turn
        assert sup.poll(at=t + later) is None
    assert len(sup.fx.queued) == 2
    sup.idle("turn-2")                                 # the next idle turn: at once, and its own two
    t, _ = lose(sup, how, t + 86402)
    assert sup.sent()["turn"] == "turn-2" and sup.sent()["ids"] == [lid]
    assert sup.poll(at=t + 601) and len(sup.fx.queued) == 4


@LOSSES
def test_the_four_an_hour_hold_over_the_lost_offers(sup, two, how):
    a, b = two
    send(b, a)
    t0 = time.time() + 120
    for n in range(4):
        sup.idle(f"turn-{n}")
        lose(sup, how, t0 + 200 * n)
    sup.idle("turn-5")
    assert sup.poll(at=t0 + 900) is None and len(sup.fx.queued) == 4
    assert sup.poll(at=t0 + 3601) and len(sup.fx.queued) == 5


def test_an_offer_that_cannot_be_written_gives_its_line_back(sup, two, monkeypatch):
    a, b = two
    send(b, a)
    real = codex_wake.store.write_private

    def write(path, *rest):
        if path.name == codex_wake.OFFER:
            raise OSError("no room")
        return real(path, *rest)

    monkeypatch.setattr(codex_wake.store, "write_private", write)
    assert sup.poll() is None and not sup.fx.queued and used(sup) == set()


@LOSSES
def test_the_first_copy_accepted_after_the_second_offer(sup, two, how):
    """Late copies, order 1: one digest, so the acceptance is the second offer's; the copy left
    over is refused, and neither that nor a later poll offers for the same idle turn."""
    a, b = two
    send(b, a)
    t, _ = lose(sup, how, time.time() + 120)
    assert sup.poll(at=t + 601)
    accept(sup)                                        # by the first copy: no one can tell
    refuse(sup)                                        # the second, before the supervisor looks
    assert sup.poll(at=t + 603) == "the wake was accepted"
    assert sup.poll(at=t + 5000) is None and len(sup.fx.queued) == 2


@LOSSES
def test_a_copy_accepted_before_the_second_offer(sup, two, how):
    a, b = two
    send(b, a)
    t, _ = lose(sup, how, time.time() + 120)
    accept(sup)
    assert "accepted after all" in sup.poll(at=t + 30)
    assert sup.poll(at=t + 601) is None and len(sup.fx.queued) == 1


def test_an_acceptance_while_the_second_offer_is_made_is_kept(sup, two, monkeypatch):
    """The late copy is accepted between the offer's read of the marker and its record."""
    a, b = two
    send(b, a)
    t, _ = lose(sup, "delivery", time.time() + 120)
    real = waiter.record
    monkeypatch.setattr(waiter, "record", lambda *r: accept(sup) or real(*r))
    assert sup.poll(at=t + 601)
    assert sup.poll(at=t + 603) == "the wake was accepted"


@LOSSES
def test_one_copy_refused_while_the_other_is_out(sup, two, how):
    """A refusal that leaves the marker, as a held lock does, with a second copy still to come: no
    third offer, and the second copy's acceptance is said."""
    a, b = two
    send(b, a)
    t, _ = lose(sup, how, time.time() + 120)
    assert sup.poll(at=t + 601)
    refuse(sup)
    said = sup.poll(at=t + 603)
    assert "refused" in said and "no more" in said and "minute" not in said
    assert sup.poll(at=t + 5000) is None and len(sup.fx.queued) == 2
    accept(sup)
    assert "accepted after all" in sup.poll(at=t + 5002)


@LOSSES
def test_no_second_offer_where_a_turn_ran_since(sup, two, how):
    """A hook let the first copy through and no Stop hook ran: the marker stands and names neither
    turn of the record."""
    a, b = two
    send(b, a)
    t, _ = lose(sup, how, time.time() + 120)
    sup.record.end("turn-8")
    assert sup.poll(at=t + 601) is None and len(sup.fx.queued) == 1
    sup.idle("turn-2")
    assert sup.poll(at=t + 603) and len(sup.fx.queued) == 2


# ---- brief 12, item 3: which idle turn may be woken ------------------------------------------

def marker(sup):
    f = sup.home / "idle-turn.json"
    return json.loads(f.read_text())["turn"] if f.exists() else None


def fresh(sup, *ended, mark=None):
    """The record's last turns, each (ID, how, whether it held a prompt), and the marker."""
    now = time.time()
    for turn, how, prompt in ended:
        sup.record.end(turn, how, prompt=prompt, at=now)
        if prompt:
            sup.prompted(turn)
    sup.mark(mark) if mark else (sup.home / "idle-turn.json").unlink()
    return now


WOKEN = {
    "a clean turn": ([("t-2", "clean", True)], "t-2", "t-2"),
    "a compaction after it": ([("t-2", "clean", True), ("t-3", "clean", False)], "t-2", "t-2"),
    "a turn with no prompt, its Stop hook run": ([("t-2", "clean", False)], "t-2", "t-2"),
    "no Stop hook ran": ([("t-2", "clean", True)], "turn-1", None),
    "no Stop hook, no marker": ([("t-2", "clean", True)], None, None),
    "interrupted": ([("t-2", "interrupted", True)], None, None),
    "interrupted after its Stop hook": ([("t-2", "interrupted", True)], "t-2", None),
    "a compaction after an interrupt": ([("t-2", "interrupted", True), ("t-3", "clean", False)],
                                        "t-2", None),
    "an interrupted compaction": ([("t-2", "clean", True), ("t-3", "interrupted", False)], "t-2", None),
}


@pytest.mark.parametrize("case", WOKEN)
def test_which_idle_turn_is_woken(sup, two, case):
    """Finding 5 and live run 3: by what the record says of its last turn and its last prompt's."""
    a, b = two
    send(b, a)
    ended, mark, woken = WOKEN[case]
    now = fresh(sup, *ended, mark=mark)
    assert bool(sup.poll(at=now + 3000)) == bool(woken) == bool(sup.fx.queued)
    assert marker(sup) == mark and (not woken or sup.sent()["turn"] == woken)


@pytest.mark.parametrize("ended, mark, waits", [
    ([("t-2", "error", True)], None, True), ([("t-2", "error", True)], "turn-1", True),
    ([("t-2", "error", True)], "t-2", True),
    ([("t-2", "error", True), ("t-3", "clean", False)], None, False),
    ([("t-2", "clean", True), ("t-3", "error", False)], "t-2", True)],
    ids=["no marker", "a stale marker", "its own marker", "a compaction after it",
         "a compaction that failed"])
def test_a_turn_ended_by_an_error_is_woken_ten_minutes_on(sup, two, ended, mark, waits):
    """Live run 3: no Stop hook runs after an error, so the supervisor writes the turn's marker."""
    a, b = two
    send(b, a)
    now = fresh(sup, *ended, mark=mark)
    if waits:
        assert sup.poll(at=now + 599) is None and not sup.fx.queued and marker(sup) == mark
    assert sup.poll(at=now + 601) and len(sup.fx.queued) == 1
    assert marker(sup) == sup.sent()["turn"] == "t-2"


def begins(record):
    record.turn_open = True


def torn(record):
    record.partial = True


def unread(record):
    from claude_session import codex_record
    raise codex_record.Unread("the record was replaced")


@pytest.mark.parametrize("grows", [begins, torn, unread, lambda r: r.end("t-3", "interrupted")],
                         ids=["begun", "half a line", "unread", "begun and over"])
def test_a_marker_is_taken_back_where_a_turn_has_begun(sup, two, grows):
    a, b = two
    send(b, a)
    now = fresh(sup, ("t-2", "error", True))
    sup.record.grows = lambda: grows(sup.record)
    assert sup.poll(at=now + 601) is None and not sup.fx.queued and marker(sup) is None
    sup.record.grows, sup.record.turn_open, sup.record.partial = None, False, False
    sup.record.end("t-2", "error", at=now)             # nothing came of it: its marker may come yet
    assert sup.poll(at=now + 603) and sup.sent()["turn"] == "t-2"


def test_the_supervisor_writes_a_turns_marker_once(sup, two, monkeypatch):
    """One that has gone was taken by a prompt, whether the record shows that turn yet or not."""
    a, b = two
    lid = send(b, a)
    now = fresh(sup, ("t-2", "error", True))
    monkeypatch.setattr(codex_wake, "offer", lambda *r: (sup.home / "idle-turn.json").unlink())
    assert sup.poll(at=now + 601) is None and marker(sup) is None
    monkeypatch.undo()
    monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: True)
    assert sup.poll(at=now + 603) is None and marker(sup) is None and not sup.fx.queued


def test_a_marker_that_changes_under_the_offer(sup, two, monkeypatch):
    """The owner's turn began and ended since the record was read: its marker names neither turn."""
    a, b = two
    send(b, a)
    real = codex_wake.offer
    monkeypatch.setattr(codex_wake, "offer", lambda *r: sup.mark("t-9") or real(*r))
    assert sup.poll() is None and not sup.fx.queued and used(sup) == set()


@pytest.mark.parametrize("hold", ["STOP", "handoff", "lock"])
def test_no_marker_is_written_where_the_launch_takes_no_wake(sup, two, hold):
    a, b = two
    send(b, a)
    now = fresh(sup, ("t-2", "error", True))
    if hold == "STOP":
        (sup.home / "STOP").touch()
    elif hold == "handoff":
        codex_chain.handoff_path(sup.home, 1).write_text("{}")
    with codex_chain.transition(sup.home) if hold == "lock" else contextlib.nullcontext():
        assert sup.poll(at=now + 601) is None and marker(sup) is None and not sup.fx.queued


def test_a_hook_that_failed_gives_the_line_back(sup, two):
    a, b = two
    send(b, a)
    assert sup.poll()
    let_through(sup)
    said = sup.poll()
    assert "a hook failed" in said and "given back" in said and used(sup) == set()
    assert sup.poll() is None                          # deaf until a Stop hook is seen to work
    sup.idle("turn-2")
    assert sup.poll() and len(sup.fx.queued) == 2


# The record's lines of a prompt, as Codex 0.180 writes them (live run 3) and as the versions
# before did; every ID here is made up.
TURN = "01a2d1c2-0000-7000-8000-{:012d}"


def message_line(t, text, turn):
    return {"timestamp": iso(t), "type": "event_msg", "payload": {
        "type": "item_completed", "thread_id": T1, "turn_id": turn,
        "item": {"type": "UserMessage", "id": "item-1", "client_id": "client-1",
                 "content": [{"type": "text", "text": text, "text_elements": []}]}}}


def response_line(t, text):
    return {"timestamp": iso(t), "type": "response_item", "payload": {
        "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}


def iso(t):
    from test_codex_chain import _iso
    return _iso(t)


def old_message_line(t, text, turn):
    from test_codex_chain import user_message
    return user_message(t, text)


FORMS = pytest.mark.parametrize("form", [message_line, old_message_line], ids=["0.180", "before"])
CUT = {"message": "We're currently experiencing high demand.",
       "codex_error_info": "internal_server_error"}


class Record:
    """A record on disk, turn by turn, and the product's reader of it."""

    def __init__(self, tmp_path, form=message_line):
        from claude_session import codex_record
        from test_codex_chain import meta_line
        self.path, self.form, self.t = tmp_path / "rollout.jsonl", form, time.time() - 4000
        self.write(meta_line(T1, str(tmp_path), self.t))
        self.reader, self.n = codex_record.Reader(self.path), 0

    def write(self, *events):
        with self.path.open("a") as f:
            f.write("".join(json.dumps(e) + "\n" for e in events))

    def event(self, kind, **more):
        self.write({"timestamp": iso(self.t), "type": "event_msg", "payload": {"type": kind, **more}})

    def begin(self, *texts):
        self.n, self.t = self.n + 1, self.t + 10
        turn = TURN.format(self.n)
        self.event("task_started", turn_id=turn)
        for text in texts:
            self.write(response_line(self.t, text), self.form(self.t, text, turn))
        return turn

    def end(self, turn, how="clean"):
        self.t += 1
        if how == "interrupted":
            self.event("turn_aborted", turn_id=turn, reason="interrupted")
        else:
            self.event("task_complete", turn_id=turn, last_agent_message=None,
                       error=CUT if how == "error" else None)
        return {"turn": turn, "at": pytest.approx(self.t, abs=0.002), "how": how, "wake": None}


def wake_text(tag, text=None):
    return f"{codex_wake.PREFIX}{text or codex_wake.TEXT} [agentik wake {tag}]"


@FORMS
@pytest.mark.parametrize("how", ["clean", "error", "interrupted"])
def test_the_reader_keeps_the_last_turn_and_the_last_with_a_prompt(tmp_path, form, how):
    """Brief 12, item 2: of each its ID, when it ended and how; a compaction holds no prompt."""
    rec = Record(tmp_path, form)
    assert rec.reader.read().last is None and rec.reader.asked is None
    first = rec.end(rec.begin("start", "and one more word"), how)
    r = rec.reader.read()
    assert r.last == r.asked == first and r.woke == []
    turn = rec.begin()
    other = message_line(rec.t, "the session's own words", turn)       # no user's message
    other["payload"]["item"]["type"] = "AgentMessage"
    rec.write(other)
    compaction = rec.end(turn)
    r = rec.reader.read()
    assert r.last == compaction and r.asked == first and r.turns_ended == 2
    rec.begin("lost: its end never came")
    last = rec.end(rec.begin())
    r = rec.reader.read()
    assert r.last == last and r.asked == first


@FORMS
def test_the_reader_knows_a_turn_a_wake_began(tmp_path, form):
    """By the wake's whole text as the turn's first prompt; the owner's word after it, or an edited
    copy, changes nothing. Live run 3 wrote the 0.180 form alone."""
    rec = Record(tmp_path, form)
    one, two, three = "a" * 64, "b" * 64, "c" * 64
    woken = dict(rec.end(rec.begin(wake_text(one), "the owner's word")), wake=one)
    old = dict(rec.end(rec.begin(wake_text(two, BEFORE)), "error"), wake=two)
    rec.end(rec.begin("the owner's word", wake_text(three)))
    rec.end(rec.begin(wake_text(three).replace("end the turn.", "end the turn, and say so.")))
    assert rec.reader.read().woke == [woken, old] and rec.reader.asked["wake"] is None


def test_a_message_of_two_parts_is_no_wake(tmp_path):
    rec = Record(tmp_path)
    turn = rec.begin()
    line = message_line(rec.t, wake_text("a" * 64), turn)
    line["payload"]["item"]["content"].append({"type": "text", "text": "and this"})
    rec.write(line)
    rec.end(turn)
    assert rec.reader.read().woke == [] and rec.reader.asked["turn"] == turn


@FORMS
def test_a_launchs_record_is_known_by_either_form(tmp_path, form):
    from claude_session import codex_record
    rec = Record(tmp_path, form)
    rec.write(form(rec.t, "start [agentik chain x]", TURN.format(1)))
    assert codex_record.tagged(rec.path, "[agentik chain x]") is True
    assert codex_record.tagged(rec.path, "[agentik chain y]") is False


def test_every_refused_turn_is_left_out(sup, tmp_path):
    """Findings 8 and 9: two refusals between two looks, and one written after the record was last
    read and before its turn's end."""
    rec = Record(tmp_path)
    rec.reader.skip = lambda: sup.offers.skipped(sup.home)
    first = rec.end(rec.begin("start"))
    assert rec.reader.read().turns_ended == 1
    for tag in ("a" * 64, "b" * 64, "b" * 64):
        turn = rec.begin(wake_text(tag))
        codex_wake._refuse(sup.home, tag, "the idle turn has passed", turn)
        rec.end(turn)
    r = rec.reader.read()
    assert r.turns_ended == 1 and r.last == r.asked == first and r.woke == [] and not r.turn_open
    assert codex_wake.Offers(None).skipped(sup.home) == {TURN.format(n) for n in (2, 3, 4)}


def test_the_supervisors_watch_leaves_refused_turns_out(sup, two, tmp_path, monkeypatch):
    """Through `Chain._watch` itself: a turn refused between two looks does not end the idle one."""
    a, b = two
    send(b, a)
    rec, looks, said = Record(tmp_path), [], []
    idle = rec.end(rec.begin("start"))

    def wait(proc, poll):
        looks.append(rec.reader.turns_ended)
        if len(looks) == 3:
            turn = rec.begin(wake_text("a" * 64))
            codex_wake._refuse(sup.home, "a" * 64, "a STOP file is present", turn)
            rec.end(turn)
        return 0 if len(looks) == 6 else None
    fx = SimpleNamespace(wait=wait, now=lambda: time.time() + 120, say=said.append,
                         environ=lambda: sup.env, input_idle=lambda: 0)
    chain = codex_chain.Chain(sup.name, [], "start", sup.state, fx, {}, cwd=sup.cwd)
    chain.env, chain.gen = sup.env, 1
    chain._issued = codex_wake.launch_id(sup.name, sup.doc)
    monkeypatch.setattr(chain, "_find", lambda start: (rec.reader, False))
    assert chain._watch(None, time.time())[0] == 0
    assert looks == [0, 1, 1, 1, 1, 1] and rec.reader.last == idle
    assert [codex_wake.NONE in line for line in said] == [True], said         # and it says why once


def test_a_refusal_is_read_after_the_bytes_that_end_its_turn(sup, tmp_path, monkeypatch):
    """The refusal and the turn's end both land while the reader has the record open."""
    rec = Record(tmp_path)
    rec.end(rec.begin("start"))
    rec.reader.read()
    turn, real = rec.begin(wake_text("a" * 64)), codex_wake.refused_turns

    def skip():
        codex_wake._refuse(sup.home, "a" * 64, "a STOP file is present", turn)
        rec.end(turn)                   # in the record only after these bytes were read
        return set(real(sup.home))
    rec.reader.skip = skip
    assert rec.reader.read().turn_open and rec.reader.read().turns_ended == 1


def test_the_refusals_on_disk_are_bounded_and_readable(sup):
    for n in range(50):
        codex_wake._refuse(sup.home, "a" * 64, "\u00e9" * 500, f"{n:0128d}")
    kept = codex_wake.refused_turns(sup.home)
    assert kept == [f"{n:0128d}" for n in range(50 - codex_wake.REFUSALS, 50)]


def test_a_refusal_before_the_second_offer_is_not_its_own(sup, two):
    """One digest for both offers of an idle turn: the first one's refusal stays on disk."""
    a, b = two
    send(b, a)
    t0 = time.time() + 120
    assert sup.poll(at=t0)
    refuse(sup)
    assert "refused" in sup.poll(at=t0 + 2)
    assert sup.poll(at=t0 + 63)
    assert sup.poll(at=t0 + 65) is None and sup.offers.sent and not sup.offers.deaf
    refuse(sup, "turn-10")
    assert "refused" in sup.poll(at=t0 + 67)


def test_an_owner_edited_copy_of_the_wake_out_is_no_failed_hook(sup, two, tmp_path):
    """Fix brief 4, item 2: the record knows a wake where `WAKE` matches it whole, as the hook does."""
    a, b = two
    send(b, a)
    assert sup.poll()
    _, text = sup.fx.queued[0]
    rec = Record(tmp_path)
    rec.end(rec.begin(text.replace("end the turn.", "end the turn, and say so.")))
    sup.record.woke += rec.reader.read().woke
    said = sup.poll()
    assert said is None or "a hook failed" not in said
    assert not sup.offers.deaf                                 # offers go on


@FORMS
@pytest.mark.parametrize("version", ["now", "before"])
def test_a_whole_wake_with_no_acceptance_is_a_failed_hook(sup, two, tmp_path, form, version):
    """F1, item 3: a record read after the update knows the old text's wake as a wake too."""
    a, b = two
    send(b, a)
    assert sup.poll()
    rec = Record(tmp_path, form)
    text = wake_text(sup.sent()["digest"], BEFORE if version == "before" else None)
    rec.end(rec.begin(text))
    sup.record.woke += rec.reader.read().woke
    assert "a hook failed" in sup.poll()
    assert sup.offers.deaf


def unattended(s):
    """The launch as an unattended chain writes it."""
    s.doc["unattended"] = True
    (s.home / "launch.json").write_text(json.dumps(s.doc))


@pytest.mark.parametrize("alone", [False, True], ids=["attended", "unattended"])
def test_the_fifth_line_in_an_hour(sup, two, alone):
    """Fix brief 4, item 5: Session ADR 28 sets no limit on an unattended chain's wakes for lines."""
    a, b = two
    if alone:
        unattended(sup)
    now = time.time() + 120
    f = waiter._wakes_file(state(), str(a.resolve()), T1)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"session": T1, "at": [now - 3000, now - 2000, now - 1000, now - 10],
                             "ids": []}))
    send(b, a)
    said = sup.poll()
    assert (said is not None and "1 waiting line" in said) is alone
    assert len(sup.fx.queued) == int(alone)
    if alone:
        assert len(waiter._wakes(state(), str(a.resolve()), T1)["at"]) == 5


# The text the version before F1's mend wrote, byte for byte (5780f8f09).
BEFORE = ("Messages may be waiting for this session. Before anything else, check for a STOP, a "
          "handover or an owner hold, and keep it. Then read the inbox with `agentik session line "
          "inbox`. If there is nothing to do, end the turn.")


# ---- brief 14, item 1: no wake for a thread the owner has left ----------------------------------

T3 = "01234567-89ab-cdef-0123-456789abcde3"     # a second thread of the same client


def hook_env(sup, thread):
    return dict(sup.env, AGENTIK_CHAIN=sup.name, AGENTIK_CHAIN_GEN="1", CODEX_THREAD_ID=thread,
                **{codex_chain.CHAIN_VAR: sup.name, codex_wake.LAUNCH_VAR: sup.offers.issued})


def prompt(sup, thread, turn, text="a task of the owner's"):
    """The real prompt hook's first part, in `thread` of the client; its refusal or None."""
    return codex_wake.submitted(hook_env(sup, thread), {
        "prompt": text, "session_id": thread, "cwd": sup.cwd, "turn_id": turn})


def stop(sup, thread, turn):
    """The real Stop hook's marker, in `thread`."""
    codex_wake.ended(hook_env(sup, thread), {"session_id": thread, "cwd": sup.cwd, "turn_id": turn})


@pytest.mark.parametrize("new", ["open", "ended"])
@pytest.mark.parametrize("how", ["clean", "error"])
def test_no_wake_for_a_thread_the_owner_has_left(sup, two, how, new):
    """Review 10, F1: thread A's last turn ends; the owner opens thread B in the same client and
    gives it a task, and a line arrives. The supervisor follows A's record, and wakes nothing."""
    a, b = two
    now = time.time()
    assert prompt(sup, T1, "t-2") is None
    sup.record.end("t-2", how, at=now)
    if how == "clean":
        stop(sup, T1, "t-2")
    assert prompt(sup, T3, "b-1") is None
    if new == "ended":
        stop(sup, T3, "b-1")
    send(b, a)
    for after in (1, 601, 1200, 3000):
        sup.poll(at=now + after)
    assert sup.fx.queued == [] and marker(sup) in (None, "b-1"), sup.whys


def test_an_owners_turn_ended_by_an_error_is_still_woken(sup, two):
    a, b = two
    now = time.time()
    assert prompt(sup, T1, "t-2") is None
    sup.record.end("t-2", "error", at=now)
    send(b, a)
    assert sup.poll(at=now + 599) is None and not sup.fx.queued
    assert sup.poll(at=now + 601) and sup.fx.queued[0][0] == T1 and sup.sent()["turn"] == "t-2"


def test_a_woken_turn_ended_by_an_error_is_still_woken(sup, two):
    a, b = two
    lid = send(b, a)
    assert sup.poll()
    assert prompt(sup, T1, "w-1", sup.fx.queued[0][1]) is None          # accepted
    take(a, lid)
    sup.record.end("w-1", "error", sup.sent()["digest"])
    assert sup.poll() == "the wake was accepted"
    now = sup.record.last["at"]
    assert "error" in sup.poll(at=now + 1) and used(sup) == set()
    assert sup.poll(at=now + 601) and len(sup.fx.queued) == 2 and sup.sent()["turn"] == "w-1"


@pytest.mark.parametrize("raw", [None, "", '{"thread": "' + T1, "[]", '{"thread": 1, "turn": "t-2"}',
                                 "folder", json.dumps({"thread": T1, "turn": "t-1"})],
                         ids=["missing", "empty", "torn", "no object", "no thread", "a folder",
                              "another turn"])
def test_a_prompt_turn_that_cannot_be_read_writes_no_marker(sup, two, raw):
    a, b = two
    now = fresh(sup, ("t-2", "error", True))
    f = sup.home / "prompt-turn.json"
    f.unlink()
    if raw == "folder":
        f.mkdir()
    elif raw is not None:
        f.write_text(raw)
    send(b, a)
    assert sup.poll(at=now + 601) is None and not sup.fx.queued and marker(sup) is None


@pytest.mark.parametrize("raw, woken", [
    (None, True), ("", True), ('{"thread": "' + T3, True), ("[]", True), ("folder", True),
    ('{"thread": 1, "turn": "b-1"}', True), (json.dumps({"thread": T3, "turn": None}), False)],
    ids=["missing", "empty", "torn", "no object", "a folder", "no thread", "a thread and no turn"])
def test_a_stop_hooks_marker_and_a_prompt_turn_that_cannot_be_read(sup, two, raw, woken):
    """Brief 15, item 1: only a file that names another thread holds a marker of a Stop hook."""
    a, b = two
    f = sup.home / "prompt-turn.json"
    f.unlink()
    if raw == "folder":
        f.mkdir()
    elif raw is not None:
        f.write_text(raw)
    send(b, a)
    assert bool(sup.poll()) == bool(sup.fx.queued) == woken and marker(sup) == "turn-1"
    assert ["another conversation" in why for why in sup.whys] == [True] * (not woken)


LOOKS = ["after the first look", "before the marker", "after the second look"]


@pytest.mark.parametrize("when", LOOKS)
def test_a_prompt_in_another_thread_while_the_marker_is_written(sup, two, monkeypatch, when):
    """The hook writes its turn first and spends the marker after, with the lock or without it;
    the supervisor looks for what holds an offer, then before it writes the marker and again after,
    and takes it back where the turn has changed. Each order ends with no marker and no wake."""
    a, b = two
    now = fresh(sup, ("t-2", "error", True))
    send(b, a)
    real, looks = codex_wake.prompted, []

    def look(home):
        seen = real(home)
        looks.append(seen)
        if len(looks) == LOOKS.index(when) + 1:
            assert prompt(sup, T3, "b-1") is None
        return seen
    monkeypatch.setattr(codex_wake, "prompted", look)
    assert sup.poll(at=now + 601) is None and not sup.fx.queued and marker(sup) is None
    assert looks[0] == {"thread": T1, "turn": "t-2"}
    assert len(looks) == (2 if when == LOOKS[0] else 3)


def test_the_supervisor_looks_before_the_other_threads_hook_writes(sup, two, monkeypatch):
    """Review 11, F2: the supervisor writes a marker and offers just before the other thread's hook
    names its turn. The hook spends the marker after that, so the wake is out and refused."""
    a, b = two
    now = fresh(sup, ("t-2", "error", True))
    send(b, a)
    real = codex_wake._prompted
    monkeypatch.setattr(codex_wake, "_prompted", lambda folder, payload: (
        sup.poll(at=now + 601), real(folder, payload)))
    assert prompt(sup, T3, "b-1") is None
    monkeypatch.undo()
    monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: True)
    (_, text), = sup.fx.queued
    assert marker(sup) is None and "has passed" in prompt(sup, T1, "w-1", text)
    assert sup.poll(at=now + 700).startswith("the wake was refused") and marker(sup) is None
