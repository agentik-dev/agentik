"""Row s2-run-restart-sends-prompt: the launcher's two restart bugs.

R1 to R5: a chain whose `run` left `run.prompt` out, the repo having no charter folder, looks
again at each restart and sends it once the folder is there, after `--rejoin` too. R6 to R9: a
sitting that closed on RESPAWN and exits 0 by itself under the floor is restarted once the floor
has passed, and every other end is as it was.

Every case runs in the per-test temp HOME and state root (conftest) on test_chain's fake
effects, whose clock costs no real wait, so no test starts claude or a real chain."""
import json
import signal
import subprocess

import pytest

from claude_session import chain, cli, hooks, resolver

from test_chain import (DONE_TEXT, G, T0, _chain, _cli, _frun, _fx, _held, _lines, _state,
                        _stops, end, fake, respawn_seq, touch, write)  # noqa: F401
from test_rj2_rejoin import closed, doc, home, line, plain  # noqa: F401
from test_rs2_start_launcher import PROMPT, _start, desk  # noqa: F401
from test_sd1_draft_hold import draft

RUN = ("run", "--chain", "c1", "--profile", "balanced")
FAST = ("--floor", "0", "--settle", "0")
KEY = "unsent_prompt"
FLOOR = {**G, "floor": 600}


# ---- R1 to R3: the restart looks again ---------------------------------------------------------

def make(desk, at=5):                                                          # noqa: F811
    """The first charter's folder, made `at` seconds into a sitting."""
    return (at, lambda fx, p: (desk.work / "history" / "sittings").mkdir(parents=True))


@pytest.fixture
def repo(desk, tmp_path):                                                      # noqa: F811
    """A git repo with no charter folder; its sittings' charter lies outside it, uncommitted."""
    subprocess.run(["git", "init", "-q", str(desk.work)], check=True, capture_output=True)
    desk.charter = tmp_path / "charter.md"
    return desk


def closes(desk, *before):                                                     # noqa: F811
    return list(before) + respawn_seq(desk.charter) + [end(7200)]


def sent(fx):
    return [p.argv[3:] for p in fx.procs]


def test_r5_the_report_a_charter_made_in_the_first_sitting(repo):
    fx = repo.plans(closes(repo, make(repo)), [end(1)])
    rc, _, err = _cli(*RUN, *FAST)
    assert rc == 0, err
    first, second = sent(fx)
    assert PROMPT not in first and second == [*first, PROMPT]
    said = [s for s in fx.said if "run.prompt" in s]
    assert len(said) == 2 and "is not sent" in said[0] and "looks again" in said[0], fx.said
    assert "charter folder now" in said[1]
    assert len(_lines("restart")) == 1


def test_r1_each_restart_looks_again(repo):
    """The folder still absent at the first restart, there at the second, sent from then on."""
    fx = repo.plans(closes(repo), closes(repo, make(repo)), closes(repo), [end(1)])
    assert _cli(*RUN, *FAST)[0] == 0
    first, second, third, fourth = sent(fx)
    assert second == first and PROMPT not in first
    assert third == fourth == [*first, PROMPT]
    assert len([s for s in fx.said if "still no charter folder" in s]) == 1


def test_r1_a_records_answer_of_the_first_look_is_not_kept(repo, monkeypatch):
    """The launcher lives for days: a repo whose records moved out since is read anew."""
    from claude_session import records
    got = {"state": "unset", "records": None, "values": []}
    monkeypatch.setattr(records, "_read", lambda key: dict(got))
    monkeypatch.setattr(cli, "_rules_section", lambda cwd: None)
    out = repo.charter.parent / "records"

    def moved(fx, p):
        (out / "history" / "sittings").mkdir(parents=True)
        got.update(state="out", records=str(out))
    fx = repo.plans(closes(repo, (5, moved)), [end(1)])
    records.reset()
    try:
        assert _cli(*RUN, *FAST)[0] == 0
    finally:
        records.reset()
    first, second = sent(fx)
    assert PROMPT not in first and second == [*first, PROMPT]


def test_r1_a_look_that_fails_sends_none_and_stops_nothing(desk, monkeypatch):   # noqa: F811
    looks = []

    def look(cwd):
        looks.append(cwd)
        if len(looks) > 1:
            raise OSError("gone")
        return False
    monkeypatch.setattr(cli, "agentik_setup", look)
    fx = desk.plans(closes(desk), [end(1)])
    assert _cli(*RUN, *FAST)[0] == 0
    first, second = sent(fx)
    assert len(looks) == 2 and second == first and PROMPT not in first


def test_r1_a_carried_model_goes_with_the_prompt(repo):
    from test_chain import OPUS, meter_says
    fx = repo.plans(closes(repo, make(repo), (6, meter_says(OPUS))), [end(1)])
    assert _cli(*RUN, *FAST, "--", "--model", "fable")[0] == 0
    first, second = sent(fx)
    assert first[:2] == ["--model", "fable"] and PROMPT not in first
    assert OPUS in second[1] and second[2:] == [*first[2:], PROMPT]


def test_r3_a_prompt_given_is_never_changed(repo):
    fx = repo.plans(closes(repo, make(repo)), [end(1)])
    assert _cli(*RUN, *FAST, "--", "do the one thing")[0] == 0
    first, second = sent(fx)
    assert first == second and first[-1] == "do the one thing"
    assert KEY not in doc("start.json") and not any("run.prompt" in s for s in fx.said)


def test_r3_a_start_with_no_prompt_of_its_own_is_never_changed(repo):
    """A chain that nothing was left out of: no look, no line, the same arguments."""
    fx = repo.plans(closes(repo, make(repo)), [end(1)])
    assert _chain(fx, dict(G)).run() == 0
    assert sent(fx) == [["--model", "m"]] * 2 and KEY not in doc("start.json")
    assert not any("charter folder" in s for s in fx.said)


def test_r3_start_s_restart_is_as_it_was(repo):
    fx = repo.plans(closes(repo, make(repo)), [end(1)])
    rc, _, err = _start("orchestrator-opus")
    assert rc == 0, err
    saved = doc("start.json", repo.chains[0].name)
    assert KEY not in saved and sent(fx)[1:] == [saved["args_again"]] * (len(fx.procs) - 1)


# ---- R4: the saved start, and --rejoin -------------------------------------------------------

def test_r4_the_saved_start_holds_the_prompt_left_out(repo):
    repo.plans([end(1)])
    assert _cli(*RUN)[0] == 0
    d = doc("start.json")
    assert d[KEY] == PROMPT and d["format"] == 1 and PROMPT not in d["args_again"]
    assert chain.saved_start(_state(), "c1") == d
    (home() / "start.json").write_text(json.dumps({**d, KEY: 5}))
    assert chain.saved_start(_state(), "c1") is None


def rejoined(line, change=None, made=True):                                    # noqa: F811
    """A chain of no prompt whose window closed, its start.json changed, then rejoined: the
    sitting had closed on RESPAWN, so it restarts after the floor. (said, the fake effects)."""
    sid = line.lost(verb=lambda: _cli(*RUN, "--floor", "600"))
    d = doc("start.json")
    (change or (lambda d: None))(d)
    (home() / "start.json").write_text(json.dumps(d))
    closed(sid, line.desk, T0 + 5)
    fx = line.plans([make(line.desk), end(9000)] if made else [end(9000)], [end(1)], at=T0 + 3600)
    rc, said, fx = line.rejoin(sid, fx=fx)
    assert rc == 0 and len(fx.procs) == 2, said
    assert fx.procs[0].argv[1:3] == ["--resume", sid] and PROMPT not in fx.procs[0].argv
    return said, fx


@pytest.fixture
def lines(line, repo):                                                         # noqa: F811
    return line


@pytest.mark.parametrize("older", [False, True])
def test_r4_a_rejoined_chain_looks_again(lines, older):
    """`older`: a start.json with no word on the prompt; its own `run` line shows it."""
    said, fx = rejoined(lines, (lambda d: d.pop(KEY)) if older else None)
    assert fx.procs[1].argv[-1] == PROMPT, said
    assert doc("start.json")[KEY] == PROMPT                   # and the next rejoin knows it
    assert "does not show" not in said


@pytest.mark.parametrize("older", [False, True])
def test_r4_a_rejoined_chain_with_the_folder_still_absent(lines, older):
    said, fx = rejoined(lines, (lambda d: d.pop(KEY)) if older else None, made=False)
    assert PROMPT not in fx.procs[1].argv and "still no charter folder" in said


def test_r4_a_record_that_cannot_show_it_is_said_and_sends_none(lines):
    def other(d):
        d.pop(KEY, None)
        d["argv"] = ["agentik", "session", "another", "--chain", "c1"]
    said, fx = rejoined(lines, other)
    assert PROMPT not in fx.procs[1].argv
    assert len([s for s in said.splitlines() if "does not show" in s]) == 1, said


def test_r4_a_rejoined_prompt_of_the_person_s_is_never_changed(lines):
    sid = lines.lost(flags=["--floor", "600"])
    closed(sid, lines.desk, T0 + 5)
    fx = lines.plans([make(lines.desk), end(9000)], [end(1)], at=T0 + 3600)
    rc, said, fx = lines.rejoin(sid, fx=fx)
    assert rc == 0 and fx.procs[1].argv[-1] == "first words" and "run.prompt" not in said


# ---- R6 to R9: a short sitting that closed on RESPAWN ----------------------------------------

def kinds():
    return [r["kind"] for r in _lines()]


def spied(fx):
    """`fx`, with the time each line was said."""
    fx.at, real = [], fx.say

    def say(text):
        fx.at.append((fx.t - T0, text))
        real(text)
    fx.say = say
    return fx


def grace_lines(fx):
    return [(t, s) for t, s in fx.at if "ended on RESPAWN" in s]


@pytest.mark.parametrize("exit_at,poll,least", [
    (439, 2, 600),            # inside the hold
    (50, 100, 600),           # between two polls: no poll ever saw the marker
    (597, 2, 608),            # the floor nearer than the grace: the grace stays whole
])
def test_r6_the_rest_of_the_floor_is_waited_out(fake, monkeypatch, exit_at, poll,   # noqa: F811
                                                least):
    seen = []
    fx = spied(_fx(monkeypatch, [respawn_seq(fake.charter) + [end(exit_at)],
                                 [(0, lambda fx, p: seen.append((kinds(), _held()))), end(1)]]))
    assert _frun(fx, FLOOR, poll=poll) == 0
    old, new = fx.procs
    assert old.signals == [] and least <= new.start - T0 <= least + 2
    assert seen == [(["restart"], None)]                       # one restart line and no stop
    (r,) = _lines("restart")
    assert (r["from_session"], r["to_session"], r["ended_by"]) == (old.sid, new.sid, "exit")
    assert exit_at <= r["sitting_seconds"] <= exit_at + poll   # the sitting's, not the wait's
    assert [s["session"] for s in _lines("stop")] == [new.sid]
    ((t, said),) = grace_lines(fx)
    assert t <= exit_at + poll                                 # said at once, in one line
    assert f"in {round(new.start - T0 - t)} s" in said and "the floor, 600 s" in said
    assert "STOP" in said and "Ctrl-C" in said


def test_r6_the_ordinary_grace_line_is_as_it_was(fake, monkeypatch):           # noqa: F811
    fx = spied(_fx(monkeypatch, [respawn_seq(fake.charter) + [end(900)], [end(1)]]))
    assert _frun(fx, {**G, "floor": 600, "settle": 5000}) == 0
    ((_, said),) = grace_lines(fx)
    assert "in 24 h in 10 s; touch" in said and "floor" not in said
    assert fx.procs[1].start - T0 == 910


def test_r6_a_rejoined_sitting_counts_its_floor_from_the_rejoin(line):         # noqa: F811
    sid = line.lost(flags=["--floor", "600"])
    closed(sid, line.desk, T0 + 5)
    rc, said, fx = line.rejoin(sid, plans=[[end(30)], [end(1)]])
    assert rc == 0 and len(fx.procs) == 2, said
    assert 600 <= fx.procs[1].start - (T0 + 3600) <= 602


def during(fx, at, act):
    """`act` once, at the first sleep that ends past T0 + `at`: the wait alone sleeps."""
    real, done = fx.sleep, []

    def sleep(s):
        real(s)
        if not done and fx.t >= T0 + at:
            done.append(fx.t)
            act()
    fx.sleep = sleep
    return done


SIGNALS = {"sigint": ("interrupted", signal.SIGINT), "sigquit": ("interrupted", signal.SIGQUIT),
           "sigterm": ("terminated", signal.SIGTERM), "sighup": ("hangup", signal.SIGHUP)}


@pytest.mark.parametrize("how", [*sorted(SIGNALS), "stop-file"])
def test_r7_an_end_in_the_wait_ends_the_chain_at_once(fake, monkeypatch, how):   # noqa: F811
    fx = _fx(monkeypatch, [respawn_seq(fake.charter) + [end(100)], [end(1)]])
    c = _chain(fx, dict(FLOOR))
    if how == "stop-file":
        reason, act = how, lambda: touch(_state() / "respawn" / "c1" / "STOP")(fx, None)
    else:
        reason, sig = SIGNALS[how]

        def act():
            c.got.append(sig)
    done = during(fx, 300, act)
    assert c.run() == 0
    assert len(fx.procs) == 1 and kinds() == ["stop"] and _stops() == [reason]
    assert fx.t - done[0] <= 2 and fx.t - T0 < 310


def test_r7_a_ctrl_c_the_sitting_took_is_dropped(fake, monkeypatch):           # noqa: F811
    fx = _fx(monkeypatch, [respawn_seq(fake.charter) + [end(100)], [end(1)]])
    c = _chain(fx, dict(FLOOR))
    real = fx.wait

    def wait(proc, timeout):
        if signal.SIGINT not in c.got and len(fx.procs) == 1:
            c.got.append(signal.SIGINT)
        return real(proc, timeout)
    fx.wait = wait
    assert c.run() == 0 and len(fx.procs) == 2 and _stops() == ["no-marker"]


def files(fx, p):
    return resolver.session_dir(_state(), p.sid)


def call(fx, p):
    """A helper's call, open since now."""
    (files(fx, p) / "calls").mkdir(parents=True, exist_ok=True)
    (files(fx, p) / "calls" / "t1").write_text(json.dumps({"at": fx.t, "agent_id": "a1"}))


def stamp(fx, p):
    """The helpers' last activity, now, with no call open."""
    files(fx, p).mkdir(parents=True, exist_ok=True)
    (files(fx, p) / hooks.HELPER_ACTIVITY).write_text(json.dumps({"at": fx.t, "agent_id": "a1"}))


AS_TODAY = {
    "no-marker": (lambda f: [end(439)], "no-marker", 0),
    "crash": (lambda f: respawn_seq(f.charter) + [end(439, 1)], "crash", 1),
    "unconfirmed": (lambda f: respawn_seq(f.charter, helper=True) + [end(439)], "not-main", 0),
    # past the last poll that saw the floor alone, so only the exit's own look sees it
    "stop-file": (lambda f: respawn_seq(f.charter) + [
        (438.5, touch(_state() / "respawn" / "c1" / "STOP")), end(439)], "stop-file", 0),
    "not-respawn": (lambda f: respawn_seq(f.charter) + [
        (438.5, write(f.charter, DONE_TEXT)), end(439)], "not-respawn", 0),
}


@pytest.mark.parametrize("case", sorted(AS_TODAY))
def test_r8_every_other_end_is_as_it_was(fake, monkeypatch, case):             # noqa: F811
    plan, reason, code = AS_TODAY[case]
    fx = _fx(monkeypatch, [plan(fake), [end(1)]])
    assert _frun(fx, FLOOR) == code
    assert len(fx.procs) == 1 and kinds() == ["stop"] and _stops() == [reason]
    assert fx.t - T0 <= 442                                    # and waits for nothing


WORK = {"stamp": stamp, "call": call, "draft": draft(5)}


@pytest.mark.parametrize("work", sorted(WORK))
def test_r15_no_helper_and_no_draft_holds_an_exited_sitting(fake, monkeypatch, work):   # noqa: F811
    """Each 5 s old at an exit under the floor: one restart at the floor, and no stop."""
    seen = []
    fx = _fx(monkeypatch, [respawn_seq(fake.charter) + [(434, WORK[work]), end(439)],
                           [(0, lambda fx, p: seen.append(kinds())), end(1)]])
    assert _frun(fx, FLOOR) == 0
    assert seen == [["restart"]], _stops()
    old, new = fx.procs
    assert old.signals == [] and 600 <= new.start - T0 <= 602


@pytest.mark.parametrize("work", sorted(WORK))
def test_r15_both_hold_the_launcher_s_own_end_while_the_child_lives(fake, monkeypatch,   # noqa: F811
                                                                    work):
    """Past the floor the sitting is never signalled while they stand; its own exit restarts."""
    at_work = [(t, WORK[work]) for t in range(550, 900, 50)]
    fx = _fx(monkeypatch, [respawn_seq(fake.charter) + at_work + [end(899)], [end(1)]])
    assert _frun(fx, FLOOR) == 0
    old, new = fx.procs
    assert old.signals == [] and 909 <= new.start - T0 <= 912
    assert [r["ended_by"] for r in _lines("restart")] == ["exit"]


def broken():
    raise resolver.ResolveError("a bad layer")


@pytest.mark.parametrize("when", ["at-the-exit", "in-the-wait"])
@pytest.mark.parametrize("case", ["cap", "config", "not-respawn"])
def test_r8_what_holds_is_judged_again(fake, monkeypatch, case, when):         # noqa: F811
    box = {"g": lambda: dict(FLOOR)}
    change = {"cap": lambda: box.update(g=lambda: {**FLOOR, "cap": 0}),
              "config": lambda: box.update(g=broken),
              "not-respawn": lambda: write(fake.charter, DONE_TEXT)(fx, None)}[case]
    late = [(438.5, lambda fx, p: change())] if when == "at-the-exit" else []
    fx = _fx(monkeypatch, [respawn_seq(fake.charter) + late + [end(439)], [end(1)]])
    c = _chain(fx, lambda: box["g"]())
    if not late:
        during(fx, 500, change)
    assert c.run() == 0
    if case == "config":                     # row 287 R2: the last good read's guards hold
        assert len(fx.procs) == 2 and kinds() == ["restart", "stop"], (fx.said, _stops())
        assert 600 <= fx.procs[1].start - T0 <= 602 and _stops() == ["no-marker"]
        assert sum("a bad layer" in s for s in fx.said) == 1, fx.said
        return
    assert len(fx.procs) == 1 and kinds() == ["stop"] and _stops() == [case]
    assert (fx.t - T0 <= 442) if late else (600 <= fx.t - T0 <= 602)


def test_r7_a_floor_raised_in_the_wait_is_waited_for(fake, monkeypatch):       # noqa: F811
    box = dict(FLOOR)
    fx = spied(_fx(monkeypatch, [respawn_seq(fake.charter) + [end(439)], [end(1)]]))
    during(fx, 500, lambda: box.update(floor=900))
    assert _chain(fx, lambda: dict(box)).run() == 0
    assert 900 <= fx.procs[1].start - T0 <= 902
    assert ["600 s" in grace_lines(fx)[0][1], "900 s" in grace_lines(fx)[1][1]] == [True, True]


@pytest.mark.parametrize("child_took", [False, True])
@pytest.mark.parametrize("where", ["after-the-wait", "judge", "after-the-judge"])
def test_r17_a_ctrl_c_between_two_waits_ends_the_chain(fake, monkeypatch, where,  # noqa: F811
                                                       child_took):
    """Taken after a wait, while everything is judged again, or before the raised floor's wait;
    with a Ctrl-C that the child took before its exit, which alone is dropped, and without."""
    fx = _fx(monkeypatch, [respawn_seq(fake.charter) + [
        (400, lambda fx, p: child_took and c.got.append(signal.SIGINT)), end(439)], [end(1)]])
    took = []

    def ctrl_c(at):
        if at == where and fx.t >= T0 + 600 and not took:
            took.append(fx.t)
            c.got.append(signal.SIGINT)

    def guards():
        ctrl_c("judge")
        return dict(FLOOR) if fx.t < T0 + 600 else {**FLOOR, "floor": 900}
    c = _chain(fx, guards)
    grace, judge = c._grace, c._judge

    def after(name, call):
        def run(*a):
            out = call(*a)
            ctrl_c(name)
            return out
        return run
    c._grace, c._judge = after("after-the-wait", grace), after("after-the-judge", judge)
    assert c.run() == 0
    assert took and len(fx.procs) == 1
    assert kinds() == ["stop"] and _stops() == ["interrupted"]
    assert 600 <= fx.t - T0 <= 602


def test_r7_the_cap_counts_a_short_sitting_s_restart(fake, monkeypatch):       # noqa: F811
    """A loop of short sittings restarts once a floor and ends at the cap."""
    fx = _fx(monkeypatch, [respawn_seq(fake.charter) + [end(100)]])
    assert _frun(fx, {**FLOOR, "cap": 2}) == 0
    starts = [p.start - T0 for p in fx.procs]
    assert len(starts) == 3 and all(b - a >= 600 for a, b in zip(starts, starts[1:]))
    assert kinds() == ["restart", "restart", "stop"] and _stops() == ["cap"]
