"""Row sw5-hooks: wish-list rows n428, n429 and n506 of the PreToolUse hook.

n428: a loop in a substitution inside double quotes is seen where a backtick opens in a `$(`
frame, a `$(` in a backtick frame, a `case` pattern's `)` sits in the frame, or a `#` is glued
to a nested substitution's end. n429 (the reader's reach, in part): `/usr/bin/env sleep`, the
`e` and `0x` durations GNU and BSD sleep read. n506: a helper's Bash whose `tool_input` is no
dict is denied by the reviewer rule, as the rule alone denies it.

Every state is under the per-test temp roots (conftest); no test starts a `claude` or a `make`.
"""
import json
import math
import os

import pytest

from claude_session import hooks, resolver, store

SID = "sw5-session-0001"
HELPER = "agent-sw5-a"
RULE = ("Queue the run with agentik session gate run <dir> --label <row> -- <command> (add "
        "--within 100 to wait once), write gate | <id> running in your hand-back and end your "
        "turn; the result reaches the coordinator.")
DENY_NOTE = "agentik-session: denied a helper's wait."
LOOP = "a sleep in a loop"
DEEP = "a sleep or loop nested past the reader's reach"


def denied(clause):
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": f"agentik-session: an agent is never the wait ({clause}). "
                                    + RULE},
        "systemMessage": DENY_NOTE}


def _env():
    return {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}


def _sdir(sid=SID):
    return resolver.session_dir(resolver.state_dir(os.environ), sid)


def _session(value="refuse"):
    s = {"profile": "frontier", "posture": "signal", "helpers": {"wait": value}}
    store._write_private(_sdir() / "resolved.json", json.dumps({"session": s}))


_N = [0]


def call(command, agent=HELPER):
    _N[0] += 1
    p = {"session_id": SID, "tool_name": "Bash", "tool_use_id": f"toolu_sw5_{_N[0]:04d}",
         "tool_input": {"command": command}, "cwd": str(_sdir().parent)}
    if agent:
        p["agent_id"] = agent
    return hooks.pre_tool_use(p, _env())


# ---- n428: the frames of `_unquoted` -------------------------------------------------------

N428 = [
    # hw2 review 2 F1: a backtick in a `$(` frame, a `$(` in a backtick frame, in double quotes
    'echo "$(echo `until agentik session gate status | grep -q done; do sleep 5; done`)"',
    'out="`x=$(until agentik session gate status | grep -q done; do sleep 5; done)`"',
    'x="`echo $(while :; do sleep 5; done)`"',
    # hw2 review 2 F2: a `case` pattern's `)` in the frame
    'x="$(case a in a) echo;; esac; while :; do sleep 5; done)"',
    'out="$(case $x in a) echo a;; esac; until test -f /tmp/d; do sleep 5; done)"',
    'x="$(case a in (a) echo;; esac; while :; do sleep 5; done)"',
    # hw2 review 3 N1: a `#` glued to a nested substitution's end is no comment
    'echo "$(echo $(x)#; while :; do sleep 5; done)"',
    'echo "$(echo `x`#; while :; do sleep 5; done)"',
    # review 1 F1: a `case` in a paren group inside the frame
    'x="$( (case a in a) echo;; esac); while :; do sleep 5; done)"',
    'x="$(f() (case a in a) echo;; esac); while :; do sleep 5; done)"',
    'x="$( ( (case a in a) echo;; esac) ); while :; do sleep 5; done)"',
    'x="$( (case a in (a) echo;; esac); while :; do sleep 5; done)"',
]


def test_n428_sleep_in_a_cased_group_is_read():
    """Review 1 F1: the reader ends such a frame early in quotes; the frame is read again,
    its sleeps judged alone and kept out of the line's sum."""
    _session()
    assert call('x="$( (case a in a) echo;; esac); sleep 90)"') == denied("a sleep of 90 s")
    assert "permissionDecision" not in json.dumps(
        call('x="$(case a in a) sleep 35;; esac)"; echo a'))


@pytest.mark.parametrize("command", N428)
def test_n428_loop_in_quoted_frame_refused(command):
    _session()
    assert call(command) == denied(LOOP)


N428_PASSED = [
    # a comment in a substitution's text still reads as none (hw2 build 3, S1)
    'msg="$(\n  # for the record\n  git log -1 --format=%s\n)"; sleep 2',
    'x="$(echo x # while sleep\n)"; sleep 2',
    'x="$(echo `echo a` # while\n)"; sleep 2',
    # a case whose pattern's `)` sits before quoted text, with no loop
    'x="$(case a in a) echo "while";; esac)"; sleep 2',
    # the frame closes where the shell closes it
    'x="$(echo a)" ; echo "for"; sleep 2',
    'x="`echo a`"; echo "while"; sleep 2',
    # review 1 F1: a group's `)` after its `case` closes the group, then the frame
    'x="$( (case a in a) echo;; esac) )"; echo "while"; sleep 2',
    'x="$( (case a in a) (echo);; esac); echo a)" "for"; sleep 2',
]


@pytest.mark.parametrize("command", N428_PASSED)
def test_n428_no_loop_passes(command):
    _session()
    assert "permissionDecision" not in json.dumps(call(command))


# ---- n429: the reach of `_sleep_seconds` and of the sleep's name --------------------------

N429 = [
    ("/usr/bin/env sleep 90", "a sleep of 90 s"),
    ("/usr/bin/env -i sleep 90", "a sleep of 90 s"),
    ("env -- sleep 61", "a sleep of 61 s"),
    ("sleep 1e2", "a sleep of 100 s"),
    ("sleep 0x60", "a sleep of 96 s"),
    ("sleep 6E1", "a sleep of 60 s"),
    ("sleep 0X3C", "a sleep of 60 s"),
    ("sleep 1e0m", "a sleep of 60 s"),
    ("sleep 30; sleep 3e1", "sleeps of 60 s"),
]


@pytest.mark.parametrize("command,clause", N429)
def test_n429_sleep_reach_refused(command, clause):
    _session()
    assert call(command) == denied(clause)


N429_INNER = [
    ("sh -c \"sh -c 'sleep 90'\"", "a sleep of 90 s"),
    ("sh -c \"sh -c 'while :; do sleep 5; done'\"", LOOP),
    ("bash -c \"sh -c 'bash -c \\\"sleep 61\\\"'\"", "a sleep of 61 s"),
    ("eval 'sleep 90'", "a sleep of 90 s"),
    ('echo "$(eval "while :; do sleep 5; done")"', LOOP),
    ("eval 'sleep 30'; sleep 30", "sleeps of 60 s"),
    ("eval \"eval 'sleep 70'\"", "a sleep of 70 s"),
    # review 1 F2: a loop in a shell's script that a fresh read yields at its level 0
    ("eval \"bash -c 'while :; do sleep 5; done'\"", LOOP),
    ("eval \"sh -c 'until test -f d; do sleep 5; done'\"", LOOP),
    ("x=$(eval \"bash -c 'while :; do sleep 5; done'\")", LOOP),
    ("sh -c \"eval \\\"sh -c 'while :; do sleep 5; done'\\\"\"", LOOP),
    ("bash -c \"bash -c \\\"sh -c 'while :; do sleep 5; done'\\\"\"", LOOP),
    # review 1 F2: a nesting past the reader's reach is refused where it holds a sleep or loop
    ("eval \"eval \\\"eval \\\\\\\"eval 'sleep 5'\\\\\\\"\\\"\"", DEEP),
]


@pytest.mark.parametrize("command,clause", N429_INNER)
def test_n429_inner_scripts_refused(command, clause):
    _session()
    assert call(command) == denied(clause)


@pytest.mark.parametrize("command", [
    "sh -c \"sh -c 'sh -c \\\"sleep 30\\\"'\"",      # read once each, so 30 s, not 60
    "sh -c \"sh -c 'sleep 30'\"; sleep 20",
    "eval sleep 5", 'eval "$CMD"',
    "sh -c \"sh -c 'echo while'\"",
])
def test_n429_inner_short_passes(command):
    _session()
    assert "permissionDecision" not in json.dumps(call(command))


@pytest.mark.parametrize("command", ["sleep 5e1", "sleep 0x3b", "sleep 1e", "sleep 0x",
                                     "sleep e2", "/usr/bin/env FOO=1 true; sleep 2",
                                     "sleep 0x1p4"])
def test_n429_short_or_unread_passes(command):
    _session()
    assert "permissionDecision" not in json.dumps(call(command))


def test_n429_sleep_seconds_reads_both_forms():
    assert hooks._sleep_seconds(["1e2"]) == 100.0
    assert hooks._sleep_seconds(["0x60"]) == 96.0
    assert hooks._sleep_seconds(["1.5e1s"]) == 15.0
    assert hooks._sleep_seconds(["0x10m"]) == 960.0
    assert hooks._sleep_seconds(["1e"]) is None
    assert hooks._sleep_seconds(["0x"]) is None
    assert hooks._sleep_seconds(["5"]) == 5.0
    assert hooks._sleep_seconds(["+90"]) == 90.0
    assert hooks._sleep_seconds(["INF"]) == hooks._sleep_seconds(["Infinity"]) == math.inf
    assert hooks._sleep_seconds(["++9"]) is None


@pytest.mark.parametrize("command,clause", [("sleep +90", "a sleep of 90 s"),
                                            ("sleep INF", "a sleep of infinity s"),
                                            ("sleep Infinity", "a sleep of infinity s")])
def test_n429_strtod_sign_and_case(command, clause):
    _session()
    assert call(command) == denied(clause)


# ---- n506: a helper's Bash with no dict for its input -------------------------------------

REVIEWER = "session:security-reviewer"


@pytest.mark.parametrize("ti", [["a"], "make test", 7, True, 1.5])
def test_n506_no_dict_input_meets_the_reviewer_rule(ti):
    p = {"session_id": SID, "tool_name": "Bash", "tool_use_id": "toolu_sw5_n506",
         "tool_input": ti, "cwd": str(_sdir().parent), "agent_id": "agent-sw5-r",
         "agent_type": REVIEWER}
    assert hooks._helper_charter(p) is False
    alone = hooks._reviewer_write(p, _env())
    assert alone is not None and alone["hookSpecificOutput"]["permissionDecision"] == "deny"
    out = hooks.pre_tool_use(p, _env())
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.parametrize("ti", [None, {}, [], "", 0, False])
def test_n506_empty_input_still_passes_charter_rule(ti):
    p = {"tool_name": "Bash", "tool_input": ti, "agent_id": "agent-sw5-r"}
    assert hooks._helper_charter(p) is False
