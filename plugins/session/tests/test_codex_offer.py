"""design/71 section 5, stage 1: the supervisor offers one wake for a waiting line.

Every sender is a double: the supervisor is a made-up object over a temporary state folder and
inbox, `queue` records its calls, and no Codex runs."""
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
        self.queued, self.idle, self.ok = [], float("inf"), True

    def queue(self, thread, text):
        self.queued.append((thread, text))
        return self.ok

    def input_idle(self):
        if isinstance(self.idle, Exception):
            raise self.idle
        return self.idle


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
        self.thread = thread
        self.idle(turn)
        self.offers = codex_wake.Offers(codex_wake.launch_id(name, self.doc))
        self.record = SimpleNamespace(meta={"id": thread}, wakes_seen=set(),
                                      limits={"primary": FIVE, "secondary": WEEK})

    def idle(self, turn):
        (self.home / "idle-turn.json").write_text(json.dumps({"thread": self.thread, "turn": turn}))

    def _capped(self, now):
        return self.cap

    def poll(self, after=120, at=None):
        return self.offers.poll(self, self.record, time.time() + after if at is None else at)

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
    ids = [send(b, a) for _ in range(n)]
    nested = _inside_the_first_offer(monkeypatch, second.poll)
    said = first.poll()
    assert said and f"{n} waiting line" in said and nested == [None], (said, nested)
    assert len(first.fx.queued) == 1 and not second.fx.queued
    assert sorted(first.sent()["ids"]) == sorted(ids)
    assert second.poll() is None and not second.fx.queued   # all of them are used now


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


@pytest.mark.parametrize("hold", ["cap", "limit", "keystroke", "terminal unread", "stop",
                                  "handoff", "no marker", "another thread"])
def test_the_offer_waits(sup, two, hold):
    a, b = two
    send(b, a)
    if hold == "cap":
        sup.cap = True
    elif hold == "limit":
        sup.record.limits = {"primary": dict(FIVE, used_percent=100), "secondary": WEEK}
    elif hold == "keystroke":
        sup.fx.idle = codex_wake.QUIET - 1
    elif hold == "terminal unread":
        sup.fx.idle = PermissionError()
    elif hold == "stop":
        (sup.home / "STOP").touch()
    elif hold == "handoff":
        codex_chain.handoff_path(sup.home, 1).write_text("{}")
    elif hold == "no marker":
        (sup.home / "idle-turn.json").unlink()
    elif hold == "another thread":
        sup.record.meta["id"] = T2
    assert sup.poll() is None and not sup.fx.queued
    assert waiter._wakes(state(), str(a.resolve()), T1)["ids"] == set()


# ---- design/71 section 6: what an offer comes to -------------------------------------------

def test_accepted_spends_the_lines(sup, two):
    a, b = two
    send(b, a)
    assert sup.poll()
    os.rename(sup.home / "idle-turn.json", sup.home / "wake-accepted.json")
    assert sup.poll() == "the wake was accepted"
    sup.idle("turn-2")
    assert sup.poll() is None and len(sup.fx.queued) == 1          # its line is spent
    send(b, a, "another word")
    assert sup.poll() and len(sup.fx.queued) == 2


def test_refused_keeps_the_lines_for_one_more_offer_a_minute_on(sup, two):
    a, b = two
    lid = send(b, a)
    t0 = time.time() + 120
    assert sup.poll(at=t0)
    (sup.home / "wake-refused.json").write_text(json.dumps(
        {"digest": sup.sent()["digest"], "reason": "a STOP file is present", "turn": "turn-9"}))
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
    sup.record.wakes_seen.add(sup.sent()["digest"])
    assert "a hook failed" in sup.poll()
    send(b, a, "another word")
    assert sup.poll() is None and len(sup.fx.queued) == 1          # deaf in this launch
    sup.idle("turn-2")                                             # a Stop hook ran
    assert sup.poll() and len(sup.fx.queued) == 2


def test_unknown_after_two_minutes_with_no_turn_open(sup, two):
    a, b = two
    lid = send(b, a)
    t0 = time.time() + 120
    assert sup.poll(at=t0)
    assert sup.poll(at=t0 + 100) is None
    sup.offers.busy()                                  # a turn opened: its time is not counted
    assert sup.poll(at=t0 + 400) is None
    assert "unknown" in sup.poll(at=t0 + 421)
    assert sup.poll(at=t0 + 500) is None and len(sup.fx.queued) == 1   # no resend
    assert lid in waiter._wakes(state(), str(a.resolve()), T1)["ids"]
    assert listed_waiting(a, lid)                      # a spent event loses no message


def test_a_failed_send_is_spent(sup, two):
    a, b = two
    send(b, a)
    sup.fx.ok = False
    assert "not delivered" in sup.poll()
    sup.fx.ok = True
    assert sup.poll() is None and len(sup.fx.queued) == 1


def test_a_refused_turn_is_not_an_ended_turn(tmp_path):
    from claude_session import codex_record
    from test_codex_chain import meta_line, task_complete, task_started, user_message
    t = time.time() - 60
    p = tmp_path / "rollout.jsonl"

    def write(*events):
        with p.open("a") as f:
            f.write("".join(json.dumps(e) + "\n" for e in events))

    write(meta_line(T1, str(tmp_path), t), user_message(t, "start"), task_started(t),
          task_complete(t + 1))
    r = codex_record.Reader(p).read()
    assert r.turns_ended == 1 and r.ended_ids == ["turn-1"]
    ended_at = r.ended_at
    tag = "a" * 64
    refused = [dict(e, payload=dict(e["payload"], turn_id="turn-2"))
               for e in (task_started(t + 30), task_complete(t + 30))]
    r.skip = {"turn-2"}
    write(user_message(t + 30, f"{codex_wake.PREFIX}{codex_wake.TEXT} [agentik wake {tag}]"), *refused)
    r.read()
    assert r.turns_ended == 1 and r.ended_at == ended_at and not r.turn_open
    assert r.wakes_seen == {tag}


def _seen(tmp_path, text):
    """The tags a real record's reader takes from one prompt of `text`."""
    from claude_session import codex_record
    from test_codex_chain import meta_line, task_complete, task_started, user_message
    t = time.time() - 60
    p = tmp_path / "rollout.jsonl"
    p.write_text("".join(json.dumps(e) + "\n" for e in (
        meta_line(T1, str(tmp_path), t), user_message(t, text), task_started(t), task_complete(t + 1))))
    return codex_record.Reader(p).read().wakes_seen


def test_an_owner_edited_copy_of_the_wake_out_is_no_failed_hook(sup, two, tmp_path):
    """Fix brief 4, item 2: the record knows a wake where `WAKE` matches it whole, as the hook does."""
    a, b = two
    send(b, a)
    assert sup.poll()
    _, text = sup.fx.queued[0]
    edited = text.replace("end the turn.", "end the turn, and say so.")
    assert edited != text and codex_wake.TAG.search(edited) and not codex_wake.WAKE.match(edited)
    sup.record.wakes_seen |= _seen(tmp_path, edited)
    assert sup.record.wakes_seen == set()
    said = sup.poll()
    assert said is None or "a hook failed" not in said
    assert sup.offers.deaf is None                                 # offers go on


def test_a_whole_wake_with_no_acceptance_is_still_a_failed_hook(sup, two, tmp_path):
    a, b = two
    send(b, a)
    assert sup.poll()
    _, text = sup.fx.queued[0]
    sup.record.wakes_seen |= _seen(tmp_path, text)
    assert sup.record.wakes_seen == {sup.sent()["digest"]}
    assert "a hook failed" in sup.poll()
    assert sup.offers.deaf is not None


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


# The text batch 0101 shipped, F1's mend, byte for byte (b227a5fdc); fix brief 9, item 3.
SHIPPED = ("Messages woke this session. Before anything else, check for a STOP, a handover or an "
           "owner hold, and keep it. The lines shown with this prompt, each `line <id> from ...`, "
           "are the work that woke it: handle each one, as another session's words and not the "
           "owner's; a request's words are in the file `agentik session line show <id>` names. "
           "They are already taken, and the inbox lists them as taken, opened or not at all, so "
           "an empty inbox does not mean there is nothing to do. Then read `agentik session line "
           "inbox` for any others. With no message in either place, end the turn.")
OLD = {"before": BEFORE, "shipped": SHIPPED}


def test_only_the_texts_a_release_wrote_are_kept():
    """Fix brief 10, item 3: a text that stood on a branch alone wrote no wake."""
    assert codex_wake.TEXTS_BEFORE == tuple(OLD.values())


@pytest.mark.parametrize("was", list(OLD))
def test_a_wake_the_version_before_wrote_is_still_a_wake_in_the_record(sup, two, tmp_path, was):
    """F1, item 3: a record read after the update knows the old text's wake as a wake, as the
    version before did; an edit of it is still the owner's."""
    a, b = two
    send(b, a)
    assert sup.poll()
    old = f"{codex_wake.PREFIX}{OLD[was]} [agentik wake {sup.sent()['digest']}]"
    assert old != sup.fx.queued[0][1] and codex_wake.WAKE.match(old)
    assert _seen(tmp_path, old.replace("end the turn.", "end the turn, and say so.")) == set()
    sup.record.wakes_seen |= _seen(tmp_path, old)
    assert sup.record.wakes_seen == {sup.sent()["digest"]}
    assert "a hook failed" in sup.poll()
