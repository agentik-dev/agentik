"""Row mw1-main-wait: under `helpers.wait`, the main thread's foreground `gate run --wait`, a
`gate wait` with no bound of 100 s or less and sleeps adding to a minute are denied (`refuse`)
or told as context (`say`); in the background, and under `allow`, they pass untouched."""
import pytest

from test_hw2_helper_rules import _session, call, opened

WAITS = [("agentik session gate wait X", "a wait with no bound of 100 s or less"),
         ("agentik session gate wait X --timeout 598", "a wait with no bound of 100 s or less"),
         ("agentik session gate run . --wait -- make check", "gate run --wait"),
         ("sleep 90", "sleeps of 90 s")]


def text(clause):
    return (f"agentik-session: a foreground wait holds this session's turn, so the owner's "
            f"messages and lines wait behind it ({clause}). Run the same command with "
            f"run_in_background: true and end the turn: its end wakes you.")


@pytest.mark.parametrize("cmd, clause", WAITS)
def test_1_refuse_denies_in_the_foreground_and_passes_in_the_background(cmd, clause):
    _session("refuse")
    p, out = call(cmd, agent=None)
    assert out == {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "permissionDecision": "deny",
                                          "permissionDecisionReason": text(clause)}}
    assert not opened(p)
    assert call(cmd, agent=None, background=True)[1] == {}


@pytest.mark.parametrize("cmd", ["agentik session gate wait X --timeout 60", "sleep 5"])
def test_1_a_bounded_wait_passes(cmd):
    _session("refuse")
    assert call(cmd, agent=None)[1] == {}


@pytest.mark.parametrize("cmd, clause", WAITS)
def test_2_say_tells_and_allow_is_nothing(cmd, clause):
    _session("say")
    assert call(cmd, agent=None)[1] == {"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "additionalContext": text(clause)}}
    _session("allow")
    assert call(cmd, agent=None)[1] == {}
