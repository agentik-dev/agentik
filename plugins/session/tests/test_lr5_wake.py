"""Packet lr5-wake: a line wakes an idle session by itself (design/42 §3 E, items 17 and 18).

Every case runs in the per-test temp HOME and state root (conftest) with temp checkouts under
`tmp_path`; no live state, box or map is read, no `claude` is started and no real interval is
slept: the waiter's clock and sleep are arguments. The names are made up: `alpha` is the checkout
the session sits in, `beta` a sender, `gamma` a repo alpha answers for."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from _timing import scaled
from claude_session import (chain, cli, doctor, gate, harness, hooks, lines, plug, records, resolver,
                            standing, stranded, waiter)

from test_in3_line import SID, call, ctx, forge, send, start_payload, state, two, worktree  # noqa: F401
from test_lr2_answers import map_file, three, write_map  # noqa: F401
from test_lr3_standing import (DAY, HOUR, dead_pid, made_up, mine, one_line, plain, rec_file,  # noqa: F401
                               started, verb)

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin"
HOOKS_JSON = PLUGIN / "hooks" / "hooks.json"
WAIT_CMD = "\"${CLAUDE_PLUGIN_ROOT}/hooks/run\" line-wait"


# ---- A4: the key ------------------------------------------------------------------------------

def repo_file(co, body, name="config.yaml"):
    d = co / resolver.REPO_DIR
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(body)


def user_file(body):
    f = resolver._user_file(os.environ)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(body)


def key_of(co, profile=None):
    return resolver.resolve(co, "lr5-key", dict(os.environ), profile=profile).sections["session"][
        "lines"]


ON = "session:\n  lines: {wake: on}\n"


def test_a4_shipped_on_in_every_profile_and_stated_by_the_defaults_alone(tmp_path):
    defaults, profiles = resolver.load_profiles({"HOME": "/nonexistent"})
    assert defaults["lines"] == {"wake": "on"}
    assert [n for n, body in profiles.items() if "lines" in (body or {})] == []     # review 1, F1
    for name in profiles:
        assert key_of(tmp_path, name) == {"wake": "on"}, name
    assert plug._choices("lines.wake", None) == ["on", "off"] and plug.SUMMARIES["lines.wake"]


def test_a4_the_repo_s_file_the_local_one_and_the_user_s_hold_it(two):
    alpha, beta = two
    user_file("defaults:\n  lines: {wake: on}\n")
    assert key_of(alpha) == {"wake": "on"}
    repo_file(alpha, "session:\n  lines: {wake: off}\n")
    assert key_of(alpha) == {"wake": "off"}
    repo_file(alpha, ON, "config.local.yaml")
    assert key_of(alpha) == {"wake": "on"}
    user_file("profiles:\n  frontier:\n    lines: {wake: off}\n")
    assert key_of(beta, "frontier") == {"wake": "off"}


@pytest.mark.parametrize("profile", ["frontier", "starter", "orchestrator", None])
def test_a4_the_user_s_defaults_turn_it_on_and_off_under_every_profile(two, monkeypatch, profile):
    """Review 1, F1: local, repo, the user's profile, the user's `defaults`, in that order."""
    alpha, beta = two
    name = profile or "starter"
    user_file("defaults:\n  lines: {wake: off}\n")
    assert key_of(alpha, profile) == {"wake": "off"}
    if profile:
        monkeypatch.setenv("CLAUDE_SESSION_PROFILE", profile)
    d, rc = plug.config_read(str(alpha), dict(os.environ), "lines.wake")
    assert rc == 0 and d["settings"][0]["value"] == "off"
    user_file(f"defaults:\n  lines: {{wake: on}}\nprofiles:\n  {name}:\n    lines: {{wake: off}}\n")
    assert key_of(alpha, profile) == {"wake": "off"}
    repo_file(alpha, ON)
    assert key_of(alpha, profile) == {"wake": "on"}
    repo_file(alpha, "session:\n  lines: {wake: off}\n", "config.local.yaml")
    assert key_of(alpha, profile) == {"wake": "off"}


def test_a4_describe_gives_a_named_launch_no_row_of_its_own(two, monkeypatch):
    """`plug`'s exception for `lines`: the user's profile states it, and the repo's word holds."""
    alpha, beta = two
    user_file("profiles:\n  frontier:\n    lines: {wake: off}\n")
    repo_file(alpha, ON)
    monkeypatch.setenv("CLAUDE_SESSION_PROFILE", "frontier")
    d, rc = plug.config_read(str(alpha), dict(os.environ), "lines.wake")
    [row] = d["settings"]
    assert rc == 0 and row["value"] == "on" == key_of(alpha, "frontier")["wake"]
    assert row["source"]["layer"] == "repo" and row["default"] == "on"
    assert [v["layer"] for v in row["values"]] == ["default", "user", "repo"]


def test_a4_a_named_launch_leaves_the_repo_s_word(two):
    alpha, beta = two
    repo_file(alpha, "session:\n  lines: {wake: off}\n")
    assert key_of(alpha, "frontier") == {"wake": "off"}
    user_file("profiles:\n  frontier:\n    lines: {wake: off}\n")
    repo_file(alpha, ON)
    assert key_of(alpha, "frontier") == {"wake": "on"}


def codex_of(co, profile=None):
    return {"codex": resolver.resolve(co, "lr5-key", dict(os.environ), profile=profile)
            .sections["session"]["wake"]["codex"]}


def test_a4_a_named_launch_leaves_the_repo_s_wake_codex(two):
    """design/71 section 7: `wake` is left out of the launch's layer as `lines` is."""
    alpha, beta = two
    user_file("profiles:\n  frontier:\n    wake: {codex: on}\n")
    repo_file(alpha, "session:\n  wake: {codex: off}\n")
    assert codex_of(alpha, "frontier") == {"codex": "off"}


def test_a4_a_named_profile_s_wake_codex_holds_where_the_repo_says_nothing(two):
    alpha, beta = two
    user_file("profiles:\n  frontier:\n    wake: {codex: on}\n")
    repo_file(alpha, ON)
    assert codex_of(alpha, "frontier") == {"codex": "on"}
    assert codex_of(beta, "frontier") == {"codex": "on"}


def test_a4_describe_says_the_layer_that_holds(two, monkeypatch):
    alpha, beta = two
    repo_file(alpha, "session:\n  lines: {wake: off}\n")
    monkeypatch.setenv("CLAUDE_SESSION_PROFILE", "frontier")
    d, rc = plug.config_read(str(alpha), dict(os.environ), "lines.wake")
    [row] = d["settings"]
    assert rc == 0 and row["value"] == "off" and "repo" in json.dumps(row), row


def test_a4_describe_says_the_repo_holds_wake_codex_under_a_named_launch(two, monkeypatch):
    """design/71 section 7: the launch row is left out for `wake` as it is for `lines`."""
    alpha, beta = two
    user_file("profiles:\n  frontier:\n    wake: {codex: on}\n")
    repo_file(alpha, "session:\n  wake: {codex: off}\n")
    monkeypatch.setenv("CLAUDE_SESSION_PROFILE", "frontier")
    d, rc = plug.config_read(str(alpha), dict(os.environ), "wake.codex")
    [row] = d["settings"]
    assert rc == 0 and row["value"] == "off" and row["source"]["layer"] == "repo", row
    assert "launch" not in [v["layer"] for v in row["values"]]


@pytest.mark.parametrize("body,words", [
    ("{wake: maybe}", "lines.wake must be one of on, off"),
    ("{wake: true}", "lines.wake must be one of on, off"),
    ("{wake: 1}", "lines.wake must be one of on, off"),
    ("{wake: null}", "lines.wake must be one of on, off"),
    ("{wakes: on}", "lines must be a mapping of wake"),
    ("on", "lines must be a mapping of wake")])
def test_a4_an_unknown_value_is_refused(two, body, words):
    repo_file(two[0], f"session:\n  lines: {body}\n")
    with pytest.raises(resolver.ResolveError) as e:
        key_of(two[0])
    assert words in str(e.value)


def test_a4_set_save_refuses_it(two):
    r = subprocess.run([str(PLUGIN / "bin/agentik-session"), "set", "lines.wake", "on", "--save"],
                       capture_output=True, text=True, cwd=str(two[0]), env=dict(os.environ))
    assert r.returncode != 0, (r.returncode, r.stdout, r.stderr)
    f = resolver._user_file(os.environ)
    assert not f.exists() or "wake" not in f.read_text()


# ---- A1, A3: the waiter -----------------------------------------------------------------------

NOW = 1_900_000_000.0


class Clock:
    """The waiter's clock and sleep: `at` moves by each sleep; `then[n]` runs at the nth look."""

    def __init__(self, at=NOW, looks=3, then=None):
        self.at, self.most, self.then, self.began = at, looks, then or {}, at

    def now(self):
        return self.at

    def sleep(self, s):
        self.at += s
        n = (self.at - self.began) / waiter.EVERY
        if n == int(n) and int(n) in self.then:
            self.then.pop(int(n))()
        if n > self.most:
            raise StopIteration


@pytest.fixture
def on(two, mine):
    """alpha with the key on and this session's record there: (alpha, beta)."""
    repo_file(two[0], ON)
    made_up(two[0], SID, NOW)
    return two


def payload(co, **extra):
    return {"session_id": SID, "cwd": str(co), "hook_event_name": "Stop", **extra}


def text(co, name="0123456789ab", sent=NOW - 100, **fields):
    """A text line put in `co`'s box by hand."""
    ptr = {"id": name, "to": str(co.resolve()), "head": "a word", "sent": sent, "form": "text"}
    b = lines.box(state(), str(co.resolve()))
    b.mkdir(parents=True, exist_ok=True)
    p = b / f"{name}.json"
    p.write_text(json.dumps({**ptr, **fields}))
    return p


def request(co, beta, name="aaaaaaaaaaaa", sent=NOW - 100, **fields):
    (beta / "x.md").write_text("a word\n")
    return forge(co, beta, name, sent=sent, **fields)


def wait(co, looks=3, clock=None, there=lambda: True, then=None, **extra):
    """`waiter.wait` run by a made-up clock: its code, or None where it still waits after `looks`."""
    c = clock or Clock(looks=looks, then=then)
    try:
        return waiter.wait(state(), payload(co, **extra), os.environ, clock=c.now, sleep=c.sleep,
                           there=there)
    except StopIteration:
        return None


def words(capsys):
    got = capsys.readouterr()
    assert got.out == ""
    return got.err


def said(n):
    return (f"{n} lines wait for this checkout (another sitting's words, not the owner's): "
            "agentik session line list\n")


def lock_file(co):
    return lines.box(state(), str(co.resolve())) / waiter.LOCK


def free(co):
    return waiter.holder(state(), str(co.resolve())) is None


def wakes(co, sid=SID):
    return json.loads((lines.box(state(), str(co.resolve())) / "wakes" / f"{sid}.json").read_text())


def stamp(sid, **at):
    """The session's `activity.json` and `turn-ended.json`, as its hooks stamp them."""
    sdir = resolver.session_dir(state(), sid)
    sdir.mkdir(parents=True, exist_ok=True)
    for k, name in (("activity", hooks.ACTIVITY), ("ended", hooks.TURN_ENDED),
                    ("limited", hooks.LIMITED)):
        if k in at:
            (sdir / name).write_text(json.dumps({"at": at[k]}))


def test_a1_a_running_turn_is_not_woken_and_the_look_after_it_wakes_once(on, capsys):
    """Review 1, F5."""
    alpha, beta = on
    made_up(alpha, SID, NOW - 5 * HOUR)
    p = text(alpha)
    stamp(SID, ended=NOW - 300, activity=NOW - 5)
    c = Clock(looks=9, then={4: lambda: stamp(SID, ended=NOW + 119)})
    assert wait(alpha, clock=c) == 90 and c.at == NOW + 120
    assert words(capsys) == said(1) and wakes(alpha) == {"session": SID, "at": [NOW + 120],
                                                        "ids": [p.stem]}
    assert wait(alpha, clock=Clock(at=NOW + 120, looks=9)) is None


def test_a1_a_line_a_hook_takes_in_the_turn_wakes_nobody_and_costs_no_wake(on, capsys):
    alpha, beta = on
    made_up(alpha, SID, NOW - 5 * HOUR)
    p = text(alpha)
    stamp(SID, activity=NOW - 5)                # the session's first turn: none has ended

    def took():
        (p.parent / "taken").mkdir()
        p.rename(p.parent / "taken" / p.name)
        stamp(SID, ended=NOW + 60)
    assert wait(alpha, clock=Clock(looks=9, then={2: took})) is None
    assert words(capsys) == "" and not (p.parent / "wakes").exists()


@pytest.mark.parametrize("at,code", [
    ({"activity": NOW - 5, "limited": NOW - 4}, 90),    # review 2, F3: an API error's end
    ({"activity": NOW - 5, "ended": NOW - 900, "limited": NOW - 4}, 90),
    ({"activity": NOW - 5, "limited": NOW - 900}, None),        # prompted again since
    ({"activity": NOW - 5, "limited": NOW + 120}, None),
    ({"activity": NOW - 5, "limited": "x"}, None),
    ({"activity": NOW - 5, "ended": NOW - 4}, 90),
    ({"activity": NOW - 5, "ended": NOW - 5}, 90),      # at once: the end
    ({"ended": NOW - 4}, 90),
    ({}, 90),
    ({"activity": NOW - 3500}, None),                   # one long call
    ({"activity": NOW - HOUR}, 90),                     # a turn that ended with no Stop (Escape)
    ({"activity": NOW + 120}, 90),                      # no stamp: further ahead than AHEAD
    ({"activity": NOW + 80}, None),                     # ahead by under AHEAD: a stamp
    ({"activity": "x", "ended": NOW - 4}, 90),
    ({"activity": NOW - 5, "ended": "x"}, None),
    ({"activity": 10 ** 400}, 90)])
def test_a1_the_stamps_that_say_a_turn_runs(on, at, code):
    alpha, beta = on
    made_up(alpha, SID, NOW - 5 * HOUR)
    text(alpha)
    stamp(SID, **at)
    assert wait(alpha, looks=1) == code


def test_a1_an_api_error_s_stamp_is_no_hook_that_takes(on):
    """`send`'s `live` and its age stay the three stamps' (lr3): StopFailure takes no line."""
    stamp(SID, activity=NOW - 900, limited=NOW - 5)
    made_up(on[0], SID, NOW - 5 * HOUR)
    [rec] = standing.live(state(), str(on[0].resolve()), NOW)
    assert rec["last"] == NOW - 900


def test_a1_a_session_started_again_after_its_last_call_runs_no_turn(on):
    """A turn cut with its process: SessionStart's record is newer than the call's stamp."""
    alpha, beta = on
    text(alpha)
    stamp(SID, activity=NOW - 900, ended=NOW - 4000)
    made_up(alpha, SID, NOW - 800)
    assert wait(alpha, looks=1) == 90


def close_sitting(sid=SID, written=NOW + 1):
    import hashlib
    d = state() / "sessions" / sid
    d.mkdir(parents=True, exist_ok=True)
    raw = json.dumps({"written": written}).encode()
    (d / gate.MARKER).write_bytes(raw)
    (d / gate.CONFIRMED).write_text(json.dumps(
        {"marker_sha256": hashlib.sha256(raw).hexdigest()}))
    assert gate.sitting_closed(state(), sid)


def test_a1_a_closed_sitting_takes_no_line(on, capsys):
    """Review 1, F7: closed before the waiter starts, and while it waits."""
    alpha, beta = on
    c = Clock(looks=9, then={2: close_sitting})
    assert wait(alpha, clock=c) == 0 and c.at == NOW + 60 and free(alpha)
    text(alpha)
    c = Clock()
    assert wait(alpha, clock=c) == 0 and c.at == NOW
    assert words(capsys) == "" and not (lock_file(alpha).parent / "wakes").exists()


@pytest.mark.parametrize("written,code", [(NOW - 3601, 90), (NOW - 3600, 90), (NOW - 3599, 0),
                                          ("x", 90), (None, 90), (True, 90),
                                          pytest.param(10 ** 400, 90, id="huge")])
def test_a1_a_sitting_opened_again_after_its_mark_is_woken(on, written, code):
    """Review 2, F2: closed only by a mark newer than the session's record."""
    alpha, beta = on
    made_up(alpha, SID, NOW - 3600)
    close_sitting(written=written)
    text(alpha)
    c = Clock()
    assert wait(alpha, clock=c) == code and c.at == (NOW + 30 if code else NOW)


@pytest.mark.parametrize("left", [True, False])
def test_a1_a_closed_sitting_started_again_arms_before_its_record_is_written(on, left):
    """Its SessionStart's two commands run together: a record its last process left, or none, is
    no word of this one."""
    alpha, beta = on
    if left:
        made_up(alpha, SID, NOW - 9000, pid=dead_pid())
    else:
        rec_file(alpha).unlink()
    close_sitting(written=NOW - 8000)
    text(alpha)
    assert wait(alpha, then={1: lambda: made_up(alpha, SID, NOW)}) == 90


def test_a1_a_shorter_id_after_a_longer_one_is_read_as_the_holder(on):
    """`_hold` empties the file first: the id of the waiter before may be longer."""
    alpha, beta = on
    for sid in ("s-" + "x" * 90, "s-1"):
        fd = waiter._hold(state(), str(alpha.resolve()), sid, time.sleep, {})
        assert waiter.holder(state(), str(alpha.resolve())) == sid
        os.close(fd)


@pytest.mark.parametrize("kind", ["text", "request"])
def test_a1_a_line_that_waited_60_seconds_wakes_and_is_renamed_by_nothing(on, capsys, kind):
    alpha, beta = on
    p = text(alpha) if kind == "text" else request(alpha, beta)
    was = p.read_bytes()
    c = Clock()
    assert wait(alpha, clock=c) == waiter.WAKE == 90 and c.at == NOW + waiter.EVERY == NOW + 30
    assert words(capsys) == said(1) and p.read_bytes() == was
    d = wakes(alpha)
    assert d == {"session": SID, "at": [NOW + 30], "ids": [p.stem]}
    f = lines.box(state(), str(alpha.resolve())) / "wakes" / f"{SID}.json"
    assert f.stat().st_mode & 0o777 == 0o600 and free(alpha)


def test_a1_a_line_younger_than_60_seconds_waits_for_it(on, capsys):
    alpha, beta = on
    text(alpha, sent=NOW)
    c = Clock(looks=5)
    assert wait(alpha, clock=c) == 90 and c.at == NOW + 60


def test_a1_then_the_take_prints_it(on):
    alpha, beta = on
    p = text(alpha, sent=time.time() - 100)
    assert wait(alpha, clock=Clock(at=time.time())) == 90
    assert f"line {p.stem} from no checkout" in ctx(call("UserPromptSubmit", alpha))
    assert wait(alpha) is None


def test_a1_no_taker_exits_0_at_once_and_writes_nothing(three, mine, tmp_path, monkeypatch):
    alpha, beta, gamma = three
    wt = worktree(tmp_path, alpha, "row")
    for co, env, extra in ((wt, {}, {}), (alpha, {}, {"agent_id": "a1"}),   # lr6: gamma takes
                           (alpha, {"CLAUDE_SESSION_HELPER": "1"}, {}),
                           (alpha, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, {}),
                           (alpha, {}, {"session_id": None}), (alpha, {}, {"session_id": "../x"}),
                           (tmp_path, {}, {})):
        repo_file(co, ON)
        text(co)
        with monkeypatch.context() as mp:
            mp.setenv("CLAUDE_PROJECT_DIR", str(co))
            for k, v in env.items():
                mp.setenv(k, v)
            c = Clock()
            assert wait(co, clock=c, **extra) == 0 and c.at == NOW, (co, env, extra)
        assert not lock_file(co).exists()


@pytest.mark.parametrize("body", [None, "session:\n  lines: {wake: off}\n",
                                  "session:\n  lines: {wake: maybe}\n", "session:\n\tx\n"])
def test_a1_key_off_exits_0_at_once_and_writes_nothing(two, mine, body):
    alpha, beta = two
    if body:
        repo_file(alpha, body)
    else:
        user_file("defaults:\n  lines: {wake: off}\n")
    made_up(alpha, SID, NOW)
    text(alpha)
    c = Clock()
    assert wait(alpha, clock=c) == 0 and c.at == NOW and not lock_file(alpha).exists()


def test_a1_turned_off_while_it_waits_ends_it(on, capsys):       # lr6 R2: a mapped one takes
    alpha, beta = on
    assert wait(alpha, then={2: lambda: repo_file(alpha, "session:\n  lines: {wake: off}\n")}) == 0
    assert words(capsys) == ""


def test_a1_a_second_waiter_on_one_box_exits_0_at_once(on, monkeypatch):
    alpha, beta = on
    monkeypatch.setenv("CLAUDE_SESSION_PROFILE", "orchestrator")
    seen = []

    def second():
        assert waiter.holder(state(), str(alpha.resolve())) == SID
        assert json.loads(lock_file(alpha).read_text()) == {
            "session": SID, "pid": os.getpid(), "profile": "orchestrator", "chain": False}
        made_up(alpha, "s-2", NOW)
        c = Clock()
        seen.append((wait(alpha, clock=c, session_id="s-2"), c.at - NOW < 1))
        assert waiter.holder(state(), str(alpha.resolve())) == SID
    text(alpha, sent=NOW + 31)
    assert wait(alpha, looks=9, then={1: second}) == 90
    assert seen == [(0, True)] and free(alpha)


def test_a1_the_record_gone_exits_0(on, capsys):
    alpha, beta = on
    c = Clock(looks=5, then={2: rec_file(alpha).unlink})
    assert wait(alpha, clock=c) == 0 and c.at == NOW + 60 and words(capsys) == ""
    text(alpha)
    c = Clock()
    assert wait(alpha, clock=c) == 0 and c.at == NOW + 30 and words(capsys) == ""
    assert free(alpha)


def test_a1_the_record_may_be_written_during_the_first_interval(two, mine, capsys):
    alpha, beta = two
    repo_file(alpha, ON)
    text(alpha)
    assert wait(alpha, then={1: lambda: made_up(alpha, SID, NOW)}) == 90


@pytest.mark.parametrize("how", ["absent", "reused", "another"])
def test_a1_the_session_s_process_gone_or_another_s_exits_0(on, capsys, how):
    alpha, beta = on
    text(alpha)
    other = subprocess.Popen(["/bin/sleep", "60"])
    try:
        gone = {"absent": {"pid": dead_pid()}, "reused": {"start": started() - 5000},
                "another": {"pid": other.pid, "start": started(other.pid)}}[how]
        made_up(alpha, SID, NOW, **gone)
        c = Clock()
        assert wait(alpha, clock=c) == 0 and c.at == NOW + 30 and words(capsys) == ""
    finally:
        other.kill()
        other.wait()


def test_a1_no_claude_process_is_no_wait(on, monkeypatch):
    monkeypatch.setattr(harness, "claude_process", lambda *a, **k: None)
    c = Clock()
    assert wait(on[0], clock=c) == 0 and c.at == NOW and not lock_file(on[0]).exists()


def test_a1_the_shim_gone_ends_it_within_a_step_and_records_no_wake(on, capsys):
    alpha, beta = on
    text(alpha)
    c = Clock()
    assert wait(alpha, clock=c, there=lambda: c.at < NOW + 7) == 0 and c.at == NOW + 7
    assert free(alpha) and not (lock_file(alpha).parent / "wakes").exists()
    c = Clock()
    n = iter([True] * 31)                   # gone between the look and the record
    assert wait(alpha, clock=c, there=lambda: next(n, False)) == 0
    assert not (lock_file(alpha).parent / "wakes").exists() and words(capsys) == ""


CHILD = """
import os, sys, time
sys.path.insert(0, {lib!r})
from claude_session import harness, waiter
harness.claude_process = lambda *a, **k: {pid}
def sleep(s):
    open({flag!r}, "w").close()
    time.sleep(0.02)
sys.exit(waiter.wait({root!r}, {payload!r}, os.environ, sleep=sleep))
"""


def child(tmp_path, co, shim=None):
    """A waiter in a process of its own, its interval 0.6 s, once it holds the box."""
    flag = tmp_path / "flag"
    flag.unlink(missing_ok=True)
    code = CHILD.format(lib=str(PLUGIN / "lib"), pid=os.getpid(), flag=str(flag),
                        root=str(state()), payload=payload(co))
    env = {**os.environ, **({waiter.SHIM: str(shim)} if shim else {})}
    p = subprocess.Popen([sys.executable, "-c", code], env=env, stderr=subprocess.PIPE, text=True)
    end = time.monotonic() + 20
    while not flag.exists() and p.poll() is None and time.monotonic() < end:
        time.sleep(0.02)
    assert flag.exists(), p.communicate()
    return p


def test_a1_a_killed_waiter_leaves_no_lock_and_the_next_one_arms(on, tmp_path, capsys):
    alpha, beta = on
    p = child(tmp_path, alpha)
    assert waiter.holder(state(), str(alpha.resolve())) == SID and wait(alpha) == 0
    p.kill()
    p.communicate()
    assert free(alpha) and wait(alpha) is None
    text(alpha)
    assert wait(alpha) == 90


def test_a1_the_shim_s_process_killed_ends_the_waiter(on, tmp_path):
    alpha, beta = on
    shim = subprocess.Popen(["/bin/sleep", "60"])
    p = child(tmp_path, alpha, shim.pid)
    assert p.poll() is None
    shim.kill()
    shim.wait()
    assert p.wait(timeout=scaled(10)) == 0 and p.communicate()[1] == "" and free(alpha)


def test_a1_once_a_line(on, capsys):
    alpha, beta = on
    p = text(alpha)
    assert wait(alpha) == 90
    assert wait(alpha, looks=200) is None and wakes(alpha)["ids"] == [p.stem]
    text(alpha, "bbbbbbbbbbbb", sent=NOW)
    capsys.readouterr()
    assert wait(alpha, looks=5) == 90 and words(capsys) == said(1)
    assert wakes(alpha)["ids"] == sorted([p.stem, "bbbbbbbbbbbb"])
    # design/71 F1: one message wakes one session of a checkout, while that session stands open.
    made_up(alpha, "s-2", NOW)
    assert wait(alpha, session_id="s-2") is None
    made_up(alpha, SID, NOW, pid=dead_pid())    # the woken session ended: its successor may wake
    assert wait(alpha, session_id="s-2") == 90 and wait(alpha, session_id="s-2") is None


def test_a1_lines_that_came_together_are_one_wake(on, capsys):
    alpha, beta = on
    text(alpha, sent=NOW - 100)
    request(alpha, beta, sent=NOW - 90)
    text(alpha, "cccccccccccc", sent=NOW + 29)
    assert wait(alpha) == 90 and words(capsys) == said(3)
    assert len(wakes(alpha)["ids"]) == 3 and len(wakes(alpha)["at"]) == 1
    assert wait(alpha, looks=10) is None


def test_a1_never_a_close_back(on, capsys):
    alpha, beta = on
    request(alpha, beta, closes="bbbbbbbbbbbb")
    assert wait(alpha) is None
    back, why = None, None
    lid = send(alpha, beta)
    back, why = lines.close(state(), str(beta.resolve()), lid, "done", now=NOW - 500)
    assert back and wait(alpha, clock=Clock(at=time.time() + DAY)) is None
    assert words(capsys) == ""


def test_a1_never_the_tool_s_own_report(on, capsys):
    alpha, beta = on
    text(alpha, tool=True)
    assert wait(alpha) is None
    forge(beta, alpha, "dddddddddddd", file="/nowhere/x.md")
    os.environ["CLAUDE_PROJECT_DIR"] = str(beta)            # the fixture's monkeypatch undoes it
    call("UserPromptSubmit", beta)
    os.environ["CLAUDE_PROJECT_DIR"] = str(alpha)
    assert any("was set aside" in json.loads(p.read_text())["head"]
               for p in lines._oldest(lines.box(state(), str(alpha.resolve()))))
    assert wait(alpha, clock=Clock(at=time.time() + DAY)) is None and words(capsys) == ""


def test_a1_its_own_line_is_not_a_wake_and_another_s_by_is(on, capsys):
    alpha, beta = on
    text(alpha, by=SID)
    assert wait(alpha) is None
    text(alpha, "bbbbbbbbbbbb", by="s-9")
    assert wait(alpha) == 90 and words(capsys) == said(1)


@pytest.mark.parametrize("fields", [{"head": "two\nlines"}, {"form": "other"}, {"to": "/nowhere"},
                                    {"closed": {"as": "done", "at": 1.0}}, {"sent": None}])
def test_a1_a_pointer_the_take_would_set_aside_is_no_wake(on, capsys, fields):
    text(on[0], **fields)
    assert wait(on[0]) is None and words(capsys) == ""


def test_a1_no_pointer_files_and_a_taken_line_are_no_wake(on, capsys):
    alpha, beta = on
    b = lines.box(state(), str(alpha.resolve()))
    p = text(alpha)
    (b / "taken").mkdir()
    p.rename(b / "taken" / p.name)
    (b / "zz.json").write_text("{")
    (b / "eeeeeeeeeeee.json").write_text("[" * 4000)
    (b / "ffffffffffff.json").write_text("x" * 9000)
    assert wait(alpha) is None and words(capsys) == ""


def test_a1_a_resolver_with_no_answer_is_asked_again(on, monkeypatch, capsys):
    alpha, beta = on
    request(alpha, beta, file="/nowhere/x.md")
    asked = []

    def read(folder):
        asked.append(folder)
        return records._failed(folder, "timeout") if len(asked) < 3 else \
            {"state": "out", "records": "/nowhere", "values": []}
    monkeypatch.setattr(records, "_read", read)
    records.reset()
    c = Clock(looks=6)
    assert wait(alpha, clock=c) == 90 and c.at > NOW + 30
    records.reset()


@pytest.mark.parametrize("how", ["link", "folder", "fifo"])
def test_a1_a_lock_that_is_no_file_is_no_wait(on, tmp_path, how):
    alpha, beta = on
    f = lock_file(alpha)
    if how == "link":
        (tmp_path / "there").write_text("kept")
        f.symlink_to(tmp_path / "there")
    else:
        f.mkdir() if how == "folder" else os.mkfifo(f)
    c = Clock()
    assert wait(alpha, clock=c) == 0 and c.at == NOW and free(alpha)
    assert how != "link" or (tmp_path / "there").read_text() == "kept"


def test_a1_a_wake_that_cannot_be_recorded_is_none(on, capsys):
    alpha, beta = on
    text(alpha)
    (lock_file(alpha).parent / "wakes").write_text("a file where the folder would be")
    assert wait(alpha, looks=5) is None and words(capsys) == ""


def verb_wait(capsys, monkeypatch, raw):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
    return verb(capsys, "wait")


def test_a1_the_verb_reads_the_hook_s_payload(on, capsys, monkeypatch):
    got = []
    monkeypatch.setattr(waiter, "wait", lambda root, p, env: got.append((root, p)) or waiter.WAKE)
    assert verb_wait(capsys, monkeypatch, json.dumps(payload(on[0]))) == (90, "", "")
    assert got == [(state(), payload(on[0]))]
    for raw in ("", "{", "[]", "3", "[" * 100000):
        assert verb_wait(capsys, monkeypatch, raw) == (0, "", ""), raw[:9]
    assert len(got) == 1


# ---- A3: the bound, and `send`'s words --------------------------------------------------------

def test_a3_the_fifth_wake_of_an_hour_waits_the_hour_out(on, capsys):
    alpha, beta = on
    at = NOW
    for n in range(4):
        text(alpha, f"{n:012x}", sent=at - 100)
        assert wait(alpha, clock=Clock(at=at)) == 90
        at += 300
    capsys.readouterr()
    text(alpha, "f" * 12, sent=at - 100)
    c = Clock(at=at, looks=500)
    assert wait(alpha, clock=c) == 90 and words(capsys) == said(1)
    assert c.at == NOW + 30 + HOUR          # the hour from the first wake
    assert len(wakes(alpha)["at"]) == 4 and len(wakes(alpha)["ids"]) == 5


def test_a3_a_clock_set_back_leaves_the_bound_spent(on, capsys):
    """Review 1, F2."""
    alpha, beta = on
    at = NOW
    for n in range(4):
        text(alpha, f"{n:012x}", sent=NOW - 4000)
        assert wait(alpha, clock=Clock(at=at)) == 90
        at += 40
    text(alpha, "e" * 12, sent=NOW - 4000)
    was = wakes(alpha)
    for back in (at, NOW - 130, NOW - 3000):
        assert wait(alpha, clock=Clock(at=back)) is None, back
        assert waiter._spent(was["at"], back) and wakes(alpha) == was
    assert wait(alpha, clock=Clock(at=NOW + 190 + HOUR)) == 90


@pytest.mark.parametrize("ahead,code", [(-HOUR - 40, 90), (-HOUR + 200, None), (1800, None),
                                        (HOUR - 200, None), (HOUR + 200, 90), (1e12, 90)])
def test_a3_a_stamp_counts_within_an_hour_of_now_on_either_side(on, ahead, code):
    """And one past it, a wild one, leaves with the next record."""
    alpha, beta = on
    f = lines.box(state(), str(alpha.resolve())) / "wakes" / f"{SID}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"session": SID, "at": [NOW + ahead] * 4, "ids": []}))
    text(alpha)
    assert wait(alpha, looks=1) == code
    assert wakes(alpha)["at"] == ([NOW + 30] if code else [NOW + ahead] * 4)


def test_a3_the_bound_is_the_session_s(on):
    alpha, beta = on
    spend(alpha, SID, NOW)
    text(alpha)
    assert wait(alpha) is None
    made_up(alpha, "s-2", NOW)
    assert wait(alpha, session_id="s-2") == 90


def spend(co, sid, now, n=4):
    f = lines.box(state(), str(co.resolve())) / "wakes" / f"{sid}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"session": sid, "at": [now - 60 * k for k in range(n)], "ids": []}))
    return f


@pytest.mark.parametrize("body", ["", "{", "[]", '{"at": 3, "ids": {}}', "\xff",
                                  '{"at": [true, "x", null, 1e400], "ids": [1, "zz"]}', "[" * 9000])
def test_a3_a_record_that_does_not_read_is_no_wake_yet_and_is_written_over(on, body):
    alpha, beta = on
    f = spend(alpha, SID, NOW)
    f.write_bytes(body.encode("latin-1"))
    text(alpha)
    assert wait(alpha) == 90 and len(wakes(alpha)["at"]) == 1


def test_a3_an_id_that_left_the_box_leaves_the_record(on):
    alpha, beta = on
    p = text(alpha)
    assert wait(alpha) == 90
    p.unlink()
    text(alpha, "bbbbbbbbbbbb")
    assert wait(alpha) == 90 and wakes(alpha)["ids"] == ["bbbbbbbbbbbb"]


@pytest.fixture
def held(two):
    """alpha's lock held by this test for the session it is called with."""
    fds = []

    def hold(co, sid):
        fd = waiter._hold(state(), str(co.resolve()), sid, time.sleep, dict(os.environ))
        assert fd is not None
        fds.append(fd)
        return fd
    yield hold
    for fd in fds:
        os.close(fd)


def told(capsys, co, by=None, monkeypatch=None):
    rc, out, err = verb(capsys, "send", str(co), "--text", "a word")
    assert rc == 0 and lines.ID.match(out[:-1])
    return one_line(err)


def test_a3_send_says_wake_armed_only_under_a_live_waiter(two, held, capsys, monkeypatch):
    alpha, beta = two
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    repo_file(alpha, ON)
    now = time.time()
    made_up(alpha, "s-1", now - 3 * HOUR)
    assert told(capsys, alpha).endswith(": idle 3h, nothing will wake it")
    fd = held(alpha, "s-1")
    assert told(capsys, alpha).endswith(": idle 3h, wake armed")
    os.ftruncate(fd, 0)                     # a holder that names nobody
    assert told(capsys, alpha).endswith("nothing will wake it")


def test_a3_send_asks_the_key_by_the_files(two, held, capsys, monkeypatch):
    """Review 1, F4: turned off, the waiter there ends at its next look and wakes nobody; the
    profile is the holder's, whatever the sender's."""
    alpha, beta = two
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    made_up(alpha, "s-1", time.time() - 3 * HOUR)
    monkeypatch.setenv("CLAUDE_SESSION_PROFILE", "orchestrator")
    held(alpha, "s-1")
    assert told(capsys, alpha).endswith(": idle 3h, wake armed")      # shipped on
    repo_file(alpha, ON)
    assert told(capsys, alpha).endswith(": idle 3h, wake armed")
    repo_file(alpha, "session:\n  lines: {wake: off}\n")
    assert told(capsys, alpha).endswith(": idle 3h, nothing will wake it")
    repo_file(alpha, "session:\n  lines: {wake: maybe}\n")
    assert told(capsys, alpha).endswith(": idle 3h, nothing will wake it")
    (alpha / resolver.REPO_DIR / "config.yaml").unlink()
    user_file("profiles:\n  orchestrator:\n    lines: {wake: off}\n")
    monkeypatch.setenv("CLAUDE_SESSION_PROFILE", "frontier")
    assert told(capsys, alpha).endswith(": idle 3h, nothing will wake it")
    user_file("profiles:\n  frontier:\n    lines: {wake: off}\n")
    monkeypatch.setenv("CLAUDE_SESSION_HELPER", "1")
    assert told(capsys, alpha).endswith(": idle 3h, wake armed")


def test_a3_send_says_idle_where_the_waiter_s_sitting_has_closed(two, held, capsys, monkeypatch):
    alpha, beta = two
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    repo_file(alpha, ON)
    made_up(alpha, "s-1", time.time() - 3 * HOUR)
    held(alpha, "s-1")
    assert told(capsys, alpha).endswith(": idle 3h, wake armed")
    close_sitting("s-1", time.time() - 4 * HOUR)
    assert told(capsys, alpha).endswith(": idle 3h, wake armed")      # opened again since
    close_sitting("s-1", time.time() - 2 * HOUR)
    assert told(capsys, alpha).endswith(": idle 3h, nothing will wake it")


@pytest.mark.parametrize("sender", [None, "beta-1", ".."])
@pytest.mark.parametrize("theirs", [None, "alpha-1", "not a chain"])
@pytest.mark.parametrize("profile", ["frontier", "starter"])
def test_a3_send_resolves_the_key_under_the_waiter_s_chain_mark(two, held, capsys, monkeypatch,
                                                                profile, theirs, sender):
    """Review 2, F1: with no profile named, a chain runs frontier and a plain session starter."""
    alpha, beta = two
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)

    def mark(name):
        monkeypatch.delenv(resolver.CHAIN_VAR, raising=False)
        if name:
            monkeypatch.setenv(resolver.CHAIN_VAR, name)
    user_file(f"profiles:\n  {profile}:\n    lines: {{wake: off}}\n")
    made_up(alpha, "s-1", time.time() - 3 * HOUR)
    mark(theirs)
    asked = key_of(alpha)["wake"] == "on"
    held(alpha, "s-1")
    mark(sender)
    ran = "frontier" if theirs == "alpha-1" else "starter"
    assert asked is (profile != ran)
    assert told(capsys, alpha).endswith(
        f": idle 3h, {'wake armed' if profile != ran else 'nothing will wake it'}")


def test_a3_send_says_idle_where_the_bound_is_spent(two, held, capsys):
    alpha, beta = two
    repo_file(alpha, ON)
    now = time.time()
    made_up(alpha, "s-1", now - 3 * HOUR)
    held(alpha, "s-1")
    spend(alpha, "s-1", now, n=3)
    assert told(capsys, alpha).endswith(": idle 3h, wake armed")
    spend(alpha, "s-1", now, n=4)
    assert told(capsys, alpha).endswith(": idle 3h, nothing will wake it")
    spend(alpha, "s-1", now - HOUR - 5, n=4)
    assert told(capsys, alpha).endswith(": idle 3h, wake armed")


def test_a3_the_waiter_of_another_live_session_arms_and_a_gone_one_s_or_the_sender_s_does_not(
        two, held, capsys, monkeypatch):
    alpha, beta = two
    repo_file(alpha, ON)
    now = time.time()
    made_up(alpha, "s-1", now - 3 * HOUR)
    made_up(alpha, "s-2", now - 5 * HOUR)
    held(alpha, "s-2")
    assert told(capsys, alpha).endswith(": idle 3h, wake armed (the newest of 2 sessions)")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s-2")
    assert told(capsys, alpha).endswith(": idle 3h, nothing will wake it")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    made_up(alpha, "s-2", now, pid=dead_pid())
    assert told(capsys, alpha).endswith(": idle 3h, nothing will wake it")
    rec_file(alpha, "s-1").unlink()
    assert "no session registered" in told(capsys, alpha)
    made_up(alpha, "s-1", now)
    assert told(capsys, alpha).endswith(": live")


def test_a3_the_state_is_the_record_s_and_the_waiter_s():
    assert standing.state({"last": NOW - 601}, NOW, True) == "idle 10m, wake armed"
    assert standing.state({"last": NOW - 601}, NOW) == "idle 10m, nothing will wake it"
    assert standing.state({"last": NOW - 5}, NOW, True) == "live"
    assert standing.state(None, NOW, True) == "no session"


def test_a3_many_sends_that_ask_leave_the_lock_takable(on):
    """`armed` holds the lock for a moment; a waiter that starts then tries again."""
    alpha, beta = on
    fd = os.open(lock_file(alpha), os.O_RDWR | os.O_CREAT)
    import fcntl
    fcntl.flock(fd, fcntl.LOCK_SH)
    slept = []

    def sleep(s):
        slept.append(s)
        os.close(fd) if len(slept) == 1 else None
    got = waiter._hold(state(), str(alpha.resolve()), SID, sleep, {})
    assert got is not None and slept == [0.05]
    os.close(got)


def test_a3_the_record_of_wakes_is_pruned_with_the_box_s(on):
    alpha, beta = on
    now = time.time()
    old, kept, young = (spend(alpha, s, now) for s in ("s-old", SID, "s-young"))
    for f in (old, kept):
        os.utime(f, (now - 15 * DAY,) * 2)
    lines.prune(state(), now)
    assert not old.exists() and kept.exists() and young.exists()     # SID's session stands here


def test_a3_a_symlinked_folder_of_wakes_is_neither_written_nor_pruned(on, tmp_path):
    alpha, beta = on
    out = tmp_path / "out"
    out.mkdir()
    (out / "s-old.json").write_text("{}")
    os.utime(out / "s-old.json", (1, 1))
    (lock_file(alpha).parent / "wakes").symlink_to(out)
    text(alpha)
    assert wait(alpha) is None
    lines.prune(state(), time.time())
    assert [p.name for p in out.iterdir()] == ["s-old.json"]


def test_a3_the_sweep_and_the_list_read_past_the_waiter_s_files(on, capsys):
    alpha, beta = on
    text(alpha)
    assert wait(alpha) == 90
    got, fault = stranded.sweep(state(), str(alpha.resolve()), now=NOW + DAY, older=1.0)
    assert fault is None and got["unread"] == [] and [r["id"] for r in got["rows"]] == [
        "0123456789ab"]
    assert [it["id"] for it in lines.listing(state(), str(alpha.resolve()))["to"]] == [
        "0123456789ab"]


# ---- A2: the shim -----------------------------------------------------------------------------

def shim(tmp_path, body, name="line-wait", env=None):
    d = tmp_path / "plug" / "bin"
    d.mkdir(parents=True, exist_ok=True)
    tool = d / "agentik-session"
    tool.unlink(missing_ok=True)
    if body is not None:
        tool.write_text("#!/bin/sh\n" + body)
        tool.chmod(0o755)
    return subprocess.run([str(PLUGIN / "hooks" / "run"), name], input='{"session_id": "s"}',
                          env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
                               "CLAUDE_PLUGIN_ROOT": str(d.parent), **(env or {})},
                          capture_output=True, text=True, timeout=60)


SAY = 'echo "out words"; echo "err words" >&2; '


@pytest.mark.parametrize("code", [0, 1, 2, 3, 120, 126, 127, 143])
def test_a2_every_other_exit_is_0_with_nothing_said(tmp_path, code):
    r = shim(tmp_path, f"{SAY}exit {code}\n")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_a2_the_wake_is_2_with_its_words_on_stderr(tmp_path):
    r = shim(tmp_path, f'cat > "{tmp_path}/in"; echo "$*" >> "{tmp_path}/in"; {SAY}exit {waiter.WAKE}\n')
    assert (r.returncode, r.stdout, r.stderr) == (2, "", "err words\n")
    assert (tmp_path / "in").read_text() == '{"session_id": "s"}line wait\n'


def test_a2_a_crash_a_signal_and_no_launcher_are_0(tmp_path):
    for body in (None, "kill -9 $$\n", "kill -TERM $$\n"):
        r = shim(tmp_path, body)
        assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), body


@pytest.mark.parametrize("sh", ["/bin/sh", "/bin/bash", "/bin/dash", "/bin/ksh", "/bin/zsh"])
def test_a2_no_shell_says_a_word_of_a_signal(tmp_path, sh):
    """Review 1, F3: dash and ksh say `Killed` themselves."""
    if not os.access(sh, os.X_OK):
        pytest.skip(sh)
    shim(tmp_path, "exit 0\n")
    tool = tmp_path / "plug" / "bin" / "agentik-session"
    for body, want in (("kill -9 $$", (0, "", "")), ("kill -SEGV $$", (0, "", "")),
                       ("kill -TERM $$", (0, "", "")), ("kill -HUP $$", (0, "", "")),
                       ("echo w >&2; exit 2", (0, "", "")), ("echo w >&2; exit 90", (2, "", "w\n"))):
        tool.write_text(f"#!/bin/sh\n{body}\n")
        r = subprocess.run([sh, str(PLUGIN / "hooks" / "run"), "line-wait"], input="{}", env={
            "PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "CLAUDE_PLUGIN_ROOT": str(
                tmp_path / "plug")}, capture_output=True, text=True, timeout=60)
        assert (r.returncode, r.stdout, r.stderr) == want, (sh, body)


def test_a2_the_shim_gives_the_tool_its_own_process(tmp_path):
    r = shim(tmp_path, f'echo "$AGENTIK_SESSION_WAITER" > "{tmp_path}/p"; ps -o args= -p '
                       f'"$AGENTIK_SESSION_WAITER" >> "{tmp_path}/p"; exit 0\n')
    assert r.returncode == 0 and "hooks/run line-wait" in (tmp_path / "p").read_text()
    assert waiter.SHIM == "AGENTIK_SESSION_WAITER"


def test_a2_the_other_arms_are_as_they_were(tmp_path):
    for name, want in (("Stop", (0, "out words\n", "")), ("SessionStart", (2, "out words\n",
                                                                           "err words\n"))):
        r = shim(tmp_path, f"{SAY}exit 2\n", name)
        assert (r.returncode, r.stdout, r.stderr) == want, name


def test_a2_the_real_tool_under_the_shim_says_nothing_with_the_key_off(two):
    repo_file(two[0], "session:\n  lines: {wake: off}\n")
    r = subprocess.run([str(PLUGIN / "hooks" / "run"), "line-wait"], input=json.dumps(
        payload(two[0])), env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(PLUGIN)},
        capture_output=True, text=True, timeout=60)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert not (state() / "hooks.jsonl").exists()           # no hook's row


def test_a2_a_usage_error_of_the_real_tool_is_its_2_and_not_the_wake(two):
    r = subprocess.run([str(PLUGIN / "bin" / "agentik-session"), "line", "wait", "--no-such"],
                       input="{}", env=dict(os.environ), capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 != waiter.WAKE


# ---- A5: the hook file and doctor -------------------------------------------------------------

def test_a5_the_two_commands_and_no_third():
    doc = json.loads(HOOKS_JSON.read_text())["hooks"]
    got = {e: h for e, gs in doc.items() for g in gs for h in g["hooks"]
           if h["command"].endswith("line-wait")}
    want = {"type": "command", "command": WAIT_CMD, "asyncRewake": True, "timeout": 86400}
    assert got == {"SessionStart": want, "Stop": want}
    assert sum(len(g["hooks"]) for gs in doc.values() for g in gs) == 16


def checked(tmp_path, change):
    doc = json.loads(HOOKS_JSON.read_text())
    change(doc["hooks"])
    f = tmp_path / "install" / "hooks" / "hooks.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(doc))
    return doctor._check_plugin({doctor.PLUGIN_ID: {
        "version": "2.0.0", "enabled": True, "installPath": str(f.parents[1])}}, None)


def test_a5_doctor_passes_the_shipped_file(tmp_path):
    assert checked(tmp_path, lambda d: None).ok is True


@pytest.mark.parametrize("event", ["SessionStart", "Stop"])
@pytest.mark.parametrize("how", ["absent", "held", "cut", "no-timeout", "group"])
def test_a5_doctor_names_a_waiter_that_is_not_there(tmp_path, event, how):
    def change(d):
        h = d[event][0]["hooks"]
        if how == "absent":
            h.pop()
        elif how == "held":
            h[1].pop("asyncRewake")
        elif how == "cut":
            h[1]["timeout"] = 600
        elif how == "no-timeout":
            h[1].pop("timeout")
        else:
            d[event] = [None, "x", {"hooks": None}, {"hooks": [None, {}]}]
    c = checked(tmp_path, change)
    assert c.ok is False and c.detail.startswith(f"hooks not registered: {event}'s line-wait;")
    assert c.remedy == f"claude plugin update {doctor.PLUGIN_ID}"


def test_checkout_wait_after_cd_with_inherited_thread(on, monkeypatch):
    alpha, beta = on
    monkeypatch.chdir(beta)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    monkeypatch.setenv("CODEX_THREAD_ID", "outer-thread")
    text(alpha)
    assert wait(beta) == waiter.WAKE
    assert not lock_file(beta).exists()


@pytest.mark.parametrize("operation", ["read", "write"])
def test_waiter_record_survives_short_io(on, monkeypatch, operation):
    checkout = str(on[0].resolve())
    if operation == "write":
        write = os.pwrite
        monkeypatch.setattr(os, "pwrite", lambda fd, data, offset: write(fd, data[:2], offset))
    fd = waiter._hold(state(), checkout, SID, time.sleep, {})
    assert fd is not None
    try:
        if operation == "read":
            read = os.read
            monkeypatch.setattr(os, "read", lambda fd, n: read(fd, min(n, 2)))
        assert waiter.holder(state(), checkout) == SID
    finally:
        os.close(fd)


def test_waiter_releases_lock_on_stalled_record_write(on, monkeypatch):
    checkout = str(on[0].resolve())
    sleeps = []
    with monkeypatch.context() as m:
        m.setattr(os, "pwrite", lambda fd, data, offset: 0)
        fd = waiter._hold(state(), checkout, SID, sleeps.append, {})
        if fd is not None:
            os.close(fd)
        assert fd is None
    assert len(sleeps) <= 2
    fd = waiter._hold(state(), checkout, SID, time.sleep, {})
    assert fd is not None
    os.close(fd)


def test_waiter_never_reports_an_oversized_lock_record(on, monkeypatch):
    checkout = str(on[0].resolve())
    with monkeypatch.context() as m:
        m.setattr(waiter, "_launch", lambda env: ("x" * 4096, False))
        assert waiter._hold(state(), checkout, SID, time.sleep, {}) is None
    fd = waiter._hold(state(), checkout, SID, time.sleep, {})
    assert fd is not None
    try:
        data = json.dumps({"session": SID}).encode().ljust(4096) + b"x"
        assert os.pwrite(fd, data, 0) == len(data)
        assert waiter.holder(state(), checkout) is None
    finally:
        os.close(fd)
