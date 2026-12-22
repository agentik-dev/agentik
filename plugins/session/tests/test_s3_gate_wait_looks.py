"""Row s3-gate-wait-early-looks: `gate.wait` with no `poll` given looks again after 0.1 s, then
each time 1.5 times later, never more than 5 s apart. P2: a given `poll` is a fixed interval.
P3: `timeout` bounds it. P4: the closer looks start no more runners than looks 5 s apart did.
P5: `follow` and `observe` answer as before. P6: `wait_chain` keeps its 5 s. The clock and the
sleep are the test's own: nothing here measures real time."""
import json

import pytest

from claude_session import gate

from test_gate import World

LOOKS = [0.1, 0.15, 0.225, 0.3375, 0.50625, 0.759375, 1.1390625, 1.70859375, 2.562890625,
         3.8443359375, 5, 5, 5]


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


class Clock:
    """A clock that moves by what is slept; `at` maps a time to what happens then."""

    def __init__(self, at=None):
        self.t, self.slept, self.at = 0.0, [], at or {}

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s
        for when in sorted(k for k in self.at if k <= self.t):
            self.at.pop(when)()


def wait(w, gid, clock, starts=None, alive=lambda pid: True, **kw):
    """`gate.wait` on the test's clock; `starts` takes the time of each runner's start."""
    return gate.wait(w.root, gid, sleep=clock.sleep, clock=clock, alive=alive,
                     spawn=lambda root: starts.append(clock.t) if starts is not None else None,
                     **kw)


def end(w, gid, **more):
    """The job `gid` ends, as the runner writes it: its result, then its entry gone."""
    d = gate.entry_dir(w.root, gid)
    d.mkdir(parents=True, exist_ok=True)
    gate.result_path(w.root, gid).write_text(json.dumps(
        {"id": gid, "repo": str(w.repo), "command": ["a"], "exit": 0, "started": 0.0,
         "ended": 1.0, "seconds": 1.0, "log": str(d / "log"), "caller": None, "cut": None,
         **more}))
    (gate.gate_dir(w.root) / "queue" / f"{gid}.json").unlink()


# ---- P1: no poll given -------------------------------------------------------------------

def test_p1_the_looks_start_close_and_grow_to_five_seconds(w):
    clock, gid = Clock(), w.put("a")["id"]
    assert wait(w, gid, clock, timeout=sum(LOOKS)) == (1, None)
    assert clock.slept == pytest.approx(LOOKS)
    assert max(clock.slept) == 5


def test_p1_a_job_of_a_third_of_a_second_is_read_within_half_a_second(w):
    gid = w.put("a")["id"]
    clock = Clock({0.3: lambda: end(w, gid)})
    rc, r = wait(w, gid, clock)
    assert (rc, r["id"]) == (0, gid) and clock.t == pytest.approx(0.475)


# ---- P2: a poll given --------------------------------------------------------------------

@pytest.mark.parametrize("poll, timeout, slept", [
    (5, 12, [5, 5, 2]), (7, 15, [7, 7, 1]), (0.25, 1, [0.25] * 4), (2, 7, [2, 2, 2, 1])])
def test_p2_a_given_poll_is_a_fixed_interval(w, poll, timeout, slept):
    clock, gid = Clock(), w.put("a")["id"]
    assert wait(w, gid, clock, poll=poll, timeout=timeout) == (1, None)
    assert clock.slept == slept


def test_p2_a_given_poll_restarts_a_dead_runner_at_each_look(w):
    clock, gid, starts = Clock(), w.put("a")["id"], []
    wait(w, gid, clock, starts, alive=lambda pid: False, poll=0.25, timeout=1)
    assert starts == [0, 0.25, 0.5, 0.75, 1]


# ---- P3: the timeout ---------------------------------------------------------------------

@pytest.mark.parametrize("timeout, slept", [
    (0.05, [0.05]), (0.2, [0.1, 0.1]), (1, [0.1, 0.15, 0.225, 0.3375, 0.1875])])
def test_p3_no_sleep_runs_past_the_timeout(w, timeout, slept):
    clock, gid = Clock(), w.put("a")["id"]
    assert wait(w, gid, clock, timeout=timeout) == (1, None)
    assert clock.slept == pytest.approx(slept) and clock.t == pytest.approx(timeout)


def test_p3_a_timeout_of_0_looks_once(w):
    clock, gid, starts = Clock(), w.put("a")["id"], []
    assert wait(w, gid, clock, starts, timeout=0) == (1, None)
    assert (clock.slept, starts) == ([], [0])
    end(w, gid)
    assert wait(w, gid, clock, timeout=0)[0] == 0 and clock.slept == []


# ---- P4: the runner's start --------------------------------------------------------------

@pytest.mark.parametrize("named", [0.05, 0.3, 1, 2, 4.9])
def test_p4_one_start_while_the_first_runner_is_still_writing_its_name(w, named):
    clock, gid, starts = Clock(), w.put("a")["id"], []
    wait(w, gid, clock, starts, alive=lambda pid: clock.t >= named, timeout=30)
    assert starts == [0]


def test_p4_a_runner_never_named_is_started_no_more_often_than_every_five_seconds(w):
    gid = w.put("a")["id"]
    clock, starts, before, old = Clock(), [], Clock(), []
    wait(w, gid, clock, starts, alive=lambda pid: False, timeout=60)
    wait(w, gid, before, old, alive=lambda pid: False, poll=5, timeout=60)
    assert old == [5 * n for n in range(13)]            # what looks 5 s apart start
    assert len(starts) > 2 and all(b - a >= 5 for a, b in zip(starts, starts[1:]))
    assert all(sum(s <= t for s in starts) <= sum(s <= t for s in old) for t in range(61))


def test_p4_a_runner_that_dies_later_is_started_again_at_the_next_look(w):
    clock, gid, starts = Clock(), w.put("a")["id"], []
    dead = []

    def alive(pid):
        if clock.t >= 20 and not dead:
            dead.append(clock.t)
            return False
        return True
    wait(w, gid, clock, starts, alive=alive, timeout=60)
    assert len(dead) == 1 and starts == [0, dead[0]] and dead[0] < 25


# ---- P5: observe and follow --------------------------------------------------------------

def test_p5_observe_starts_no_runner_and_looks_alike(w):
    clock, gid, starts = Clock(), w.put("a")["id"], []
    assert wait(w, gid, clock, starts, alive=lambda pid: False, observe=True,
                timeout=sum(LOOKS)) == (1, None)
    assert starts == [] and clock.slept == pytest.approx(LOOKS)


def test_p5_follow_takes_a_flakes_rerun_and_no_follow_its_own(w):
    a, b = w.put("a")["id"], w.put("b")["id"]
    clock = Clock({0.2: lambda: end(w, a, exit=1, flake=gate.FLAKE, rerun=b),
                   2: lambda: end(w, b)})
    rc, r = wait(w, a, clock, follow=True)
    assert (rc, r["id"]) == (0, b) and clock.t == pytest.approx(sum(LOOKS[:6]))
    assert wait(w, a, Clock())[1]["id"] == a
    assert wait(w, "20261029-120000-99", Clock()) == (2, None)


# ---- P6: a chain's wait ------------------------------------------------------------------

def test_p6_a_chains_wait_keeps_its_five_seconds(w, monkeypatch):
    monkeypatch.setattr(gate, "open_jobs", lambda root, name: ["a"])
    clock = Clock()
    assert gate.wait_chain(w.root, "c1", "s1", timeout=12, sleep=clock.sleep, clock=clock,
                           spawn=lambda root: None, alive=lambda pid: True) == (1, 0)
    assert clock.slept == [5, 5, 2]
