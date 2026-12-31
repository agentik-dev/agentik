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
        self.record = SimpleNamespace(meta={"id": thread},
                                      limits={"primary": FIVE, "secondary": WEEK})

    def idle(self, turn):
        (self.home / "idle-turn.json").write_text(json.dumps({"thread": self.thread, "turn": turn}))

    def _capped(self, now):
        return self.cap

    def poll(self, after=120):
        return self.offers.poll(self, self.record, time.time() + after)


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
