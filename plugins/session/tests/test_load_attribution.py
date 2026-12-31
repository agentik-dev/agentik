"""Gate wait attribution under a virtual clock. No process or live queue."""
from datetime import datetime, timezone

import pytest

from claude_session import gate, schedule
from test_hw6_budget import snap_of
from test_sq1_guard_own_load import POLL, T0, W, put


def timing(record):
    return record["load_held"], record["load_alone"], record["load_alone_no_jobs"]


@pytest.mark.parametrize("start,end,alone", [(300, 360, 240), (180, 360, 120), (120, 420, 0)])
def test_same_total_different_overlap(tmp_path, start, end, alone):
    w = W(tmp_path)
    w.cores = 12
    w.plan = {"a": (120, 0), "b": (10, 0)}
    a = put(w, "one", "a")
    b = put(w, "one", "b")
    holds = {}

    def load():
        t = w.t - T0
        return 10.0 if 120 <= t < 300 or 360 <= t < 420 else 2.0

    def snapshot(paths):
        level = "warn" if start <= w.t - T0 < end else "normal"
        return snap_of(memory={"total_mb": 65536, "pressure": level})(paths)

    def observe(world):
        if world.t == T0 + 420:  # Last observation was at 410, before admission.
            holds.update(gate._load(gate.gate_dir(w.root) / gate.HOLDS)[b["id"]])

    w.hooks.append(observe)
    fx = w.fx(load=load, snapshot=snapshot)
    gate.serve(w.root, fx)
    first, result = (w.result(job["id"]) for job in (a, b))
    assert [argv[0] for argv, _, _ in w.spawned] == ["a", "b"]
    assert first["started"] == T0 and first["ended"] == T0 + 120
    assert result["started"] == T0 + 420 and result["waited"] == 420
    assert result["ended"] == T0 + 430 and result["exit"] == 0 and "over" not in result
    assert result["cpu"] == first["cpu"] == 4 and result["mem_mb"] == first["mem_mb"]
    assert result["load_most"] == 10 and "load_held" not in first
    assert timing(result) == (240, alone, alone)
    previous = max(0, alone - POLL)
    assert timing(holds) == (240 - POLL, previous, previous)
    done = gate.status(w.root, w.t, fx=fx)["done"]
    assert timing(next(row for row in done if row["id"] == b["id"])) == timing(result)
    queue = schedule._queue(w.root, datetime.fromtimestamp(w.t, timezone.utc), timezone.utc)
    assert timing(queue["held"][0]) == timing(result)


def test_only_the_previous_running_set_counts(tmp_path):
    w = W(tmp_path)
    w.plan = {"a": (120, 0), "b": (10, 0)}
    put(w, "one", "a")
    job = put(w, "two", "b")

    def load():
        return 18.0 if w.spawned and w.t < T0 + 180 else 2.0

    gate.serve(w.root, w.fx(load=load))
    result = w.result(job["id"])
    assert result["started"] == T0 + 180
    elapsed = 180 - gate.START_SETTLE
    assert timing(result) == (elapsed, elapsed, 60)


def test_runner_replacement_does_not_credit_unseen_time(tmp_path):
    w = W(tmp_path)
    w.load = 30.0
    job = put(w, "one", "a")
    w.user("gate:\n  load_hold_max: 180\n")
    fx = w.fx()
    runner = gate._Set(w.t)
    for _ in range(10):
        assert not gate._step(w.root, fx, gate._config(fx.env), runner)
        w.sleep(POLL)
    saved = gate._load(gate.gate_dir(w.root) / gate.HOLDS)[job["id"]]
    assert timing(saved) == (90, 90, 90)
    waiting, = gate.status(w.root, w.t, fx=fx)["queued"]
    assert timing(waiting) == timing(saved)
    queue = schedule._queue(w.root, datetime.fromtimestamp(w.t, timezone.utc), timezone.utc)
    assert timing(queue["holds"][0]) == timing(saved)
    gate.serve(w.root, fx)
    result = w.result(job["id"])
    assert result["started"] == T0 + 180 and result["waited"] == 180
    assert result["over"] == "load" and result["exit"] == 0
    assert timing(result) == (80, 80, 80)


def test_light_job_has_no_load_counters(tmp_path):
    w = W(tmp_path)
    w.load = 30.0
    job = put(w, "one", "a", wall=60, light=True)
    gate.serve(w.root, w.fx())
    result = w.result(job["id"])
    assert result["started"] == T0 and result["exit"] == 0
    assert not {"load_held", "load_most", "load_alone", "load_alone_no_jobs"} & result.keys()


def test_earlier_refusal_and_clock_reversal_end_the_interval():
    runner = gate._Set(T0)
    gate._load_pass(runner, "job", T0, 15.0, alone=True)
    gate._load_pass(runner, "job", T0 + 10)  # key or lock
    gate._load_pass(runner, "job", T0 + 40, 16.0, alone=False)
    gate._load_pass(runner, "job", T0 + 50, 17.0, alone=True)
    gate._load_pass(runner, "job", T0 + 45)  # reversed clock
    assert timing(gate._load_record(runner.load_holds["job"])) == (20, 10, 10)


def test_drop_does_not_reconstruct_load_from_a_stale_hold(tmp_path):
    w = W(tmp_path)
    w.load = 30.0
    job = put(w, "one", "a")
    fx = w.fx()
    runner = gate._Set(w.t)
    for _ in range(2):
        assert not gate._step(w.root, fx, gate._config(fx.env), runner)
        w.sleep(POLL)
    assert timing(runner.holds[job["id"]]) == (POLL, POLL, POLL)
    assert gate.drop(w.root, job["id"], fx=fx, alive=lambda pid: True)[0] == 0
    result = w.result(job["id"])
    assert result["exit"] == 130 and result["dropped"] is True and not w.spawned
    assert not {"load_held", "load_most", "load_alone", "load_alone_no_jobs"} & result.keys()
