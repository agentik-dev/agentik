"""s2-live-wiring-settle-landing, the check of c6f4765aa: the landing pins GIT_NO_REPLACE_OBJECTS
and GIT_GRAFT_FILE in its own environment (review 1, B2 and note 1), and every script it starts,
the check among them, runs with both whatever its caller held; so the check proof leaves the two
names out of its comparison, and a kept check is taken with both set. Each test is red at
c6f4765aa (`check: would run its own (environment: GIT_GRAFT_FILE differs)`)."""
import os

import pytest

from agentik_runner.land import GRAFTS, NO_REPLACE
from claude_session import land

from test_nw5_check_proof import box, ok, remake, seen  # noqa: F401 - box is a fixture

PINS = ("GIT_NO_REPLACE_OBJECTS", "GIT_GRAFT_FILE")


@pytest.fixture
def unpinned(monkeypatch):
    """The two names absent, as a caller that never landed holds them; restored after, so an
    earlier landing in this process (which pins them in os.environ) reads as before."""
    for name in PINS:
        monkeypatch.delenv(name, raising=False)


def test_kept_check_taken_while_the_landing_pins_both(box, unpinned):
    remake(box)
    gid = box.check()
    # update 19 Part 1.2 (a): the record names the two pins the check ran with
    assert {k: box.record(gid)["env"].get(k) for k in (NO_REPLACE, GRAFTS)} == \
        {NO_REPLACE: land._value_digest("1"), GRAFTS: land._value_digest(os.devnull)}
    # the check itself ran with both, as every script a landing starts does
    env = seen(box, gid)
    assert (env.get(PINS[0]), env.get(PINS[1])) == ("1", os.devnull)
    rc, out, err = box.land()
    assert (rc, out, box.count()) == (0, ok(box, gid), 1), err
    assert "land-step: check: kept " + gid in err


def test_kept_check_taken_whatever_the_caller_held_of_both(box, monkeypatch, unpinned):
    remake(box)
    grafts = box.tmp / "grafts"
    grafts.write_text("")
    monkeypatch.setenv(PINS[0], "0")
    monkeypatch.setenv(PINS[1], str(grafts))
    gid = box.check()
    env = seen(box, gid)
    assert (env.get(PINS[0]), env.get(PINS[1])) == ("1", os.devnull)
    for name in PINS:
        monkeypatch.delenv(name)
    rc, out, err = box.land()
    assert (rc, out, box.count()) == (0, ok(box, gid), 1), err


def test_the_comparison_leaves_out_both_alone():
    was = land.env_digest({"A": "x"})
    for name in PINS:
        assert land.env_differs(was, land.env_digest({"A": "x", name: "1"})) is None
        assert land.env_differs(land.env_digest({"A": "x", name: "1"}), was) is None
    assert land.env_differs(was, land.env_digest({"A": "y", PINS[1]: "1"})) == "A"
    assert land.env_differs(was, land.env_digest({"A": "x", "GIT_REPLACE_REF_BASE": "r"})) \
        == "GIT_REPLACE_REF_BASE"


# s2-gate-graft-advice R7: the rule sets GIT_ADVICE=0, which changes no object git reads; a
# check record written before the rule (without the name, or without all three) is kept.

ADVICE = "GIT_ADVICE"


@pytest.mark.parametrize("lost", [(ADVICE,), (ADVICE,) + PINS])
def test_kept_record_from_before(box, unpinned, monkeypatch, lost):
    monkeypatch.delenv(ADVICE, raising=False)
    remake(box)
    gid = box.check()
    rec = box.record(gid)
    assert ADVICE in rec["env"]
    box.rewrite(gid, env={k: v for k, v in rec["env"].items() if k not in lost})
    rc, out, err = box.land()
    assert (rc, out, box.count()) == (0, ok(box, gid), 1), err
    assert "land-step: check: kept " + gid in err


def test_the_comparison_leaves_out_the_advice_and_pinned_is_as_it_was():
    assert land.PINNED == (NO_REPLACE, GRAFTS)
    was = land.env_digest({"A": "x"})
    for value in ("0", "1", ""):
        assert land.env_differs(was, land.env_digest({"A": "x", ADVICE: value})) is None
        assert land.env_differs(land.env_digest({"A": "x", ADVICE: value}), was) is None
    assert land.env_differs(was, land.env_digest({"A": "y", ADVICE: "0"})) == "A"
    for name in ("GIT_REPLACE_REF_BASE", "GIT_OBJECT_DIRECTORY", "GIT_ADVICE_X", "LANG"):
        assert land.env_differs(was, land.env_digest({"A": "x", name: "r"})) == name
