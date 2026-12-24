"""Row sw12b-session-hooks-reader: wish-list row n428 (n188 and n370 are left).

n428 (sw5-hooks review 2, F1 to F3): a `case` in a nested `$(` marks the enclosing frame too,
so a loop or a long sleep after it is read; an `eval`'s or a shell's script is searched for
such frames; a frame's sleeps the reader missed reach the line's sum once. The hw2 review 2
F1 and F2 lines stay refused. Review 1 of the row: a sleep outside a frame cancels none in
it (B1), a cased frame quoted in another frame reaches the sum (B2), and the frames are read
again in time linear in the line (B3).

Every state is under the per-test temp roots (conftest); no test starts a `claude` or a `make`.
"""
import json
import os

import pytest

from claude_session import hooks, resolver, store

SID = "sw12b-session-0001"
HELPER = "agent-sw12b-a"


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
    p = {"session_id": SID, "tool_name": "Bash", "tool_use_id": f"toolu_sw12b_{_N[0]:04d}",
         "tool_input": {"command": command}, "cwd": str(_sdir().parent)}
    if agent:
        p["agent_id"] = agent
    return hooks.pre_tool_use(p, _env())


def reason(out):
    if not out or "permissionDecision" not in json.dumps(out):
        return None
    return out["hookSpecificOutput"]["permissionDecisionReason"]


def clause(out):
    r = reason(out)
    return r and r.split("(", 1)[1].split(")", 1)[0]


# ---- n428 ---------------------------------------------------------------------------------

N428 = [
    # hw2 review 2 F1 and F2: held since sw5, kept here
    ('echo "$(echo `until agentik session gate status | grep -q done; do sleep 5; done`)"',
     "a sleep in a loop"),
    ('x="`echo $(while :; do sleep 5; done)`"', "a sleep in a loop"),
    ('x="$(case a in a) echo;; esac; while :; do sleep 5; done)"', "a sleep in a loop"),
    # sw5 review 2 F1: the case in a nested `$(`, the loop or sleep in the enclosing frame
    ('x="$(echo $( (case a in a) echo;; esac)); while :; do sleep 5; done)"',
     "a sleep in a loop"),
    ('x="$(y=$( (case a in a) echo;; esac)); while :; do sleep 5; done)"',
     "a sleep in a loop"),
    ('x="$(echo $( (case a in a) echo;; esac)); sleep 90)"', "a sleep of 90 s"),
    # sw5 review 2 F2: the cased group inside an `eval`'s or a shell's script
    ('eval \'x="$( (case a in a) echo;; esac); while :; do sleep 5; done)"\'',
     "a sleep in a loop"),
    ('bash -c \'x="$( (case a in a) echo;; esac); while :; do sleep 5; done)"\'',
     "a sleep in a loop"),
    ('bash -c \'x="$( (case a in a) echo;; esac); sleep 90)"\'', "a sleep of 90 s"),
    # sw5 review 2 F3: a reread frame's sleeps reach the sum once
    ('x="$( (case a in a) echo;; esac); sleep 30; sleep 40)"', "sleeps of 70 s"),
    ('x="$( (case a in a) echo;; esac); sleep 35)"; sleep 30', "sleeps of 65 s"),
    # the plain form is counted once, not twice
    ('x="$(case a in a) echo;; esac; sleep 30; sleep 40)"', "sleeps of 70 s"),
]


@pytest.mark.parametrize("command,said", N428)
def test_n428_refused(command, said):
    _session()
    assert clause(call(command)) == said


N428_PASSED = [
    'x="$(case a in a) sleep 35;; esac)"; sleep 20',
    'x="$(case a in a) echo;; esac; sleep 20; sleep 20)"',
    'x="$( (case a in a) echo;; esac); sleep 25)"; sleep 25',
    'x="$(echo $( (case a in a) sleep 20;; esac)); sleep 20)"',
    'x="$(sleep 1)"',
    'echo "$(sleep 1)"',
    'x="$(case $1 in a) sleep 1;; esac)"',
    'x="$( (case a in a) sleep 1;; esac); echo ok)"',
    'eval "$(ssh-agent -s)"; sleep 1',
    'make test ARGS="$(case $OS in Darwin) echo -x;; esac)"; sleep 1',
    'bash -c \'x="$( (case a in a) echo;; esac); echo ok)"\'; sleep 1',
]


@pytest.mark.parametrize("command", N428_PASSED)
def test_n428_passes(command):
    _session()
    assert reason(call(command)) is None


def test_n428_frames_outermost():
    """A `case` marks each open frame; each frame is read again once, its cased frames blanked,
    and the sleep the reader missed is the one that reaches the sum."""
    frames = []
    hooks._unquoted('x="$(echo $( (case a in a) echo;; esac)); sleep 5)"', frames)
    assert len(frames) == 2
    again, missed = hooks._frames_again(
        ['x="$(echo $( (case a in a) echo;; esac)); sleep 5)"'], None, _env())
    assert [c.name for c in again].count("sleep") == 1
    assert [(c.name, c.args) for c in missed] == [("sleep", ["5"])]


# ---- review 1 of sw12b --------------------------------------------------------------------

FIX1 = [
    # B1: a sleep outside the frame does not cancel an equal one inside it
    ('x="$( (case a in a) echo;; esac); sleep 59)"; sleep 59', "sleeps of 118 s"),
    ('bash -c \'x="$( (case a in a) echo;; esac); sleep 35)"\'; sleep 35', "sleeps of 70 s"),
    ('eval \'x="$( (case a in a) echo;; esac); sleep 35)"\'; sleep 35', "sleeps of 70 s"),
    # B2: a cased frame quoted inside another frame
    ('x="$(echo "$( (case a in a) echo;; esac); sleep 40; sleep 30)")"', "sleeps of 70 s"),
    ('echo "$(echo "$( (case a in a) echo;; esac); sleep 40)"; sleep 30)"', "sleeps of 70 s"),
    ('x="$(echo "$( (case a in a) echo;; esac); while :; do sleep 5; done)")"',
     "a sleep in a loop"),
]


@pytest.mark.parametrize("command,said", FIX1)
def test_fix1_refused(command, said):
    _session()
    assert clause(call(command)) == said


FIX1_PASSED = [
    'x="$(echo "$( (case a in a) echo;; esac); sleep 20)"; sleep 20)"; sleep 15',
    'x="$(echo $( (case a in a) sleep 20;; esac)); sleep 20)"; sleep 15',
    'x="$( (case a in a) echo;; esac); sleep 29)"; y="$( (case b in b) echo;; esac); sleep 29)"',
]


@pytest.mark.parametrize("command", FIX1_PASSED)
def test_fix1_passes(command):
    _session()
    assert reason(call(command)) is None


def _long_line():
    """B3's line, 66,875 bytes: 30 nested frames around 1,800 cased groups, then a loop."""
    return ('x="' + "$(echo " * 30 + "echo $( (case a in a) echo;; esac)); " * 1800 + "echo"
            + ")" * 30 + '"; while :; do sleep 5; done')


def test_fix1_long_line_in_time():
    """B3: the frames are read again in time linear in the line, well inside the 5 s timeout
    (main 0.33 s, the first build 9.4 s on the reviewer's machine)."""
    import time
    _session()
    line = _long_line()
    assert len(line) > 66000
    t = time.process_time()
    out = call(line)
    took = time.process_time() - t
    assert clause(out) == "a sleep in a loop"
    assert took < 2.5, took


# ---- review 2 of sw12b --------------------------------------------------------------------

FIX2 = [
    # B1: a cased group frame in backticks inside double quotes is counted once
    ('echo "`echo $( (case a in a) echo;; esac); sleep 35)`"', None),
    ('x="`echo $( (case a in a) echo;; esac); sleep 35)`"', None),
    ('echo "`x=$( (case a in a) echo;; esac); sleep 35)`"', None),
    ('echo "`echo $( (case a in a) echo;; esac); sleep 35)`"; sleep 30', "sleeps of 65 s"),
]


@pytest.mark.parametrize("command,said", FIX2)
def test_fix2_backtick_frame(command, said):
    _session()
    assert clause(call(command)) == said


ONCE = (
    [c for c, _ in N428 + FIX1 + FIX2] + N428_PASSED + FIX1_PASSED
    + [
        # review 2's controls: the frame in a `$(` frame in quotes, a plain case in backticks
        'x="$(echo "`echo $( (case a in a) echo;; esac); sleep 35)`")"; sleep 30',
        'echo "`echo $(case a in a) echo;; esac; sleep 35)`"',
        'x="`echo $( (case a in a) echo;; esac); sleep 20)`"; sleep 1',
        'x=`echo "$( (case a in a) echo;; esac); sleep 35)"`',
        'x="$(echo $( (case a in a) echo;; esac); sleep 35))"',
        'x="$( (case a in a) echo;; esac); sleep 35)"; y="`echo $( (case a in a) echo;; esac);'
        ' sleep 10)`"',
    ])


@pytest.mark.parametrize("command", ONCE)
def test_fix2_no_sleep_counted_twice(command, monkeypatch):
    """The sum never passes the sleeps written in the line: with the bound set just above
    that sum, no line is refused for its sleeps' sum."""
    import re
    written = sum(int(s) for s in re.findall(r"\bsleep (\d+)\b", command))
    assert written > 0
    monkeypatch.setattr(hooks, "LONG_SLEEP", written + 0.5)
    _session()
    assert not (clause(call(command)) or "").startswith("sleeps of"), written
