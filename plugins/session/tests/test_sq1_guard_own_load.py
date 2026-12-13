"""Packet sq1-guard-own-load (hq design/36 section 3 A): the load guard judges the one-minute
load less the cores granted to the gate's running heavy jobs, never below zero; each hold for
load is written down, its seconds and its highest judged load, in holds.json and the result;
the flake rule reads the judged start load. Every queue and runner is under the test's temp
roots; the load, the cores (16, a ceiling of 12) and the clock are passed in through `Fx`,
and none is this machine's."""
import re

import pytest

from claude_session import gate

from test_gate import ENV
from test_s47 import T0, W as W47

POLL = 10.0        # the runner's pass every 10 s, so a 1,200 s hold is 120 passes


class W(W47):
    def fx(self, **over):
        over.setdefault("poll", POLL)
        load = over.get("load") or (lambda: self.load)
        over.setdefault("loads", lambda: (load(),) * 3)      # the start's three, never this Mac's
        return super().fx(**over)


@pytest.fixture
def w(tmp_path):
    return W(tmp_path)


def put(w, name, first, wall=5400, **kw):
    return gate.enqueue(w.root, w.dir(name), [first, "x"], ENV, [], wall, "", None, w.t, **kw)


def after(n, high, low=2.0):
    """The load: `low` until `n` jobs were spawned, then `high` (a number or a function)."""
    return lambda w: (lambda: (high() if callable(high) else high)
                      if len(w.spawned) >= n else low)


HOLD = ("load_held", "load_most")      # the result's two keys after the pin's (I2)


def held_keys(r):
    return {k: r[k] for k in HOLD if k in r}


# ---- I1: the judged load ---------------------------------------------------------------------

def test_sq1_i1_none_running_the_judged_load_is_the_raw_one(w):
    w.load = 12.5
    w.plan = {"a": (10, 0)}
    a = put(w, "one", "a")
    gate.serve(w.root, w.fx())
    r = w.result(a["id"])
    assert r["started"] == T0 + gate.HOLD_MAX and r["over"] == "load"
    assert r["load_most"] == 12.5 and abs(r["load_held"] - gate.HOLD_MAX) <= POLL


def test_sq1_i1_one_heavy_running_a_second_starts_at_the_settle(w):
    w.plan = {"a": (2000, 0), "b": (10, 0)}
    a, b = put(w, "one", "a"), put(w, "two", "b")
    gate.serve(w.root, w.fx(load=after(1, 14.0)(w)))
    ra, rb = w.result(a["id"]), w.result(b["id"])
    assert ra["started"] == T0 and ra["cpu"] == 4
    assert rb["started"] == T0 + gate.START_SETTLE and "over" not in rb and held_keys(rb) == {}


def test_sq1_i1_three_running_a_fourth_starts_at_twenty_and_is_held_at_twenty_five(w, tmp_path):
    w.user("gate:\n  max_running: 4\n")
    w.plan = {x: (3000, 0) for x in "abcd"}
    es = [put(w, n, x) for n, x in zip(("r1", "r2", "r3", "r4"), "abcd")]
    gate.serve(w.root, w.fx(load=after(3, 20.0)(w)))
    rd = w.result(es[3]["id"])
    assert rd["started"] == T0 + 3 * gate.START_SETTLE and held_keys(rd) == {}
    (tmp_path / "again").mkdir()
    w2 = W(tmp_path / "again")
    w2.user("gate:\n  max_running: 4\n")
    w2.plan = {x: (3000, 0) for x in "abcd"}
    es = [put(w2, n, x) for n, x in zip(("r1", "r2", "r3", "r4"), "abcd")]
    gate.serve(w2.root, w2.fx(load=after(3, 25.0)(w2)))
    rd = w2.result(es[3]["id"])
    assert rd["started"] == T0 + gate.HOLD_MAX and rd["over"] == "load"
    assert rd["load_most"] == 13.0


def test_sq1_i1_floor_a_judged_load_under_zero_reads_as_zero(w):
    w.user("gate:\n  max_running: 4\n")
    w.load = 2.0
    w.plan = {x: (3000, 0) for x in "abcd"}
    es = [put(w, n, x) for n, x in zip(("r1", "r2", "r3", "r4"), "abcd")]
    gate.serve(w.root, w.fx())
    rd = w.result(es[3]["id"])
    assert rd["started"] == T0 + 3 * gate.START_SETTLE
    assert "guard_unread" not in rd and "over" not in rd


def test_sq1_i1_excess_a_job_over_its_grant_counts_for_the_excess(w):
    w.plan = {"a": (3000, 0), "b": (10, 0)}
    a, b = put(w, "one", "a"), put(w, "two", "b")
    seen = []
    w.hooks.append(lambda world: seen.append(
        (gate._load(gate.gate_dir(w.root) / gate.HOLDS) or {}).get(b["id"], {}).get("what")))
    gate.serve(w.root, w.fx(load=after(1, 17.0)(w)))
    rb = w.result(b["id"])
    assert rb["started"] == T0 + gate.HOLD_MAX and rb["over"] == "load"
    assert rb["load_most"] == 13.0
    assert "load 13.00 at or over the ceiling 12.00" in seen


def test_sq1_i1_landing_running_its_class_is_subtracted(w):
    repo = w.dir("one")
    landing = [*gate.self_argv(), *gate.LAND_JOB, repo, "feature", "a" * 40, "/m"]
    land = gate.enqueue(w.root, repo, landing, ENV, [], 5400, "", None, w.t)
    w.plan = {landing[0]: (3000, 0), "b": (10, 0)}
    b = put(w, "two", "b")
    gate.serve(w.root, w.fx(load=after(1, 14.0)(w)))
    rl, rb = w.result(land["id"]), w.result(b["id"])
    assert rl["started"] == T0 and rl["cpu"] == 4
    assert rb["started"] == T0 + gate.START_SETTLE and "over" not in rb


# ---- I4: the light entry and the rerun skip the load ------------------------------------------

def test_sq1_i4_light_rerun_skip_the_load_and_a_light_grant_is_not_subtracted(w, tmp_path):
    w.plan = {"a": (3000, 0), "s": (10, 0)}
    a = put(w, "one", "a")
    s = put(w, "two", "s", wall=60, light=True)
    gate.serve(w.root, w.fx(load=after(1, 30.0)(w)))
    ra, rs = w.result(a["id"]), w.result(s["id"])
    assert rs["started"] <= ra["started"] + gate.START_SETTLE and "over" not in rs
    assert held_keys(rs) == {}
    (tmp_path / "rerun").mkdir()
    w2 = W(tmp_path / "rerun")
    w2.load = 30.0
    w2.plan = {"a": (10, 0)}
    first = put(w2, "one", "a")
    again = gate._requeue(w2.root, first, w2.t)
    (gate._queue(w2.root) / f"{first['id']}.json").unlink()
    gate.serve(w2.root, w2.fx())
    r = w2.result(again["id"])
    assert r["started"] == T0 and "over" not in r and held_keys(r) == {}
    (tmp_path / "light").mkdir()
    w3 = W(tmp_path / "light")
    w3.load = 12.5                     # less the light job's core it is 11.5, under the ceiling
    w3.plan = {"s": (100, 0), "b": (10, 0)}
    put(w3, "one", "s", wall=120, light=True)
    b = put(w3, "two", "b")
    whats = []
    w3.hooks.append(lambda world: whats.append(
        (gate._load(gate.gate_dir(w3.root) / gate.HOLDS) or {}).get(b["id"], {}).get("what"))
        if T0 + gate.START_SETTLE < world.t < T0 + 100 else None)
    gate.serve(w3.root, w3.fx())
    assert any(x and x.startswith("load 12.50 at or over") for x in whats)


# ---- I2: the hold written down ---------------------------------------------------------------

def _record(w, mode=None):
    if mode:
        w.user(f"gate:\n  budget: {mode}\n")
    w.plan = {"a": (10, 0)}
    a = put(w, "one", "a")
    path = gate._queue(w.root) / f"{a['id']}.json"
    body = path.read_bytes()

    def load():
        t = w.t - T0
        return 13.0 if t < 100 else 15.0 if t < 200 else 12.5 if t < 300 else 5.0
    lines, bodies = [], []

    def look(world):
        if world.t == T0 + 250:
            lines.extend(gate.status_lines(gate.status(w.root, world.t, fx=w.fx(load=load))))
            bodies.append(path.read_bytes())
    w.hooks.append(look)
    gate.serve(w.root, w.fx(load=load))
    return a, body, bodies, lines


@pytest.mark.parametrize("mode", [None, "observe", "hold"])
def test_sq1_i2_record_the_seconds_and_the_highest_load(w, mode):
    a, body, bodies, lines = _record(w, mode)
    r = w.result(a["id"])
    assert r["started"] == T0 + 300 and "over" not in r
    assert abs(r["load_held"] - 300) <= POLL and r["load_most"] == 15.0
    assert list(r)[-2:] == list(HOLD) == list(gate.HOLD_KEYS)
    assert bodies == [body]                                   # the entry's file untouched
    q = [x for x in lines if x.startswith("queued ") and x.endswith(f"; id {a['id']}")]
    m = re.search(r"; held (\d+) s for load 15\.00,", q[0]) if len(q) == 1 else None
    assert m and 250 - POLL <= int(m.group(1)) <= 250, q
    done = gate.status_lines(gate.status(w.root, w.t, fx=w.fx()))
    d = [x for x in done if x.endswith(f"; id {a['id']}")]                   # ux10 R3
    assert len(d) == 1 and d[0].endswith(
        f", held {round(r['load_held'])} s for load 15.00; id {a['id']}"), d
    repo = gate.status_lines(gate.status(w.root, w.t, fx=w.fx(), repo=w.dir("one")))
    d = [x for x in repo if x.startswith(f"done {a['id']}")]
    assert len(d) == 1 and d[0].endswith(f"held {round(r['load_held'])} s for load 15.00"), d


@pytest.mark.parametrize("mode", [None, "observe", "hold"])
def test_sq1_i2_postures_the_bound_of_a_load_that_never_drops(w, tmp_path, mode):
    budget = f"  budget: {mode}\n" if mode else ""
    if budget:
        w.user("gate:\n" + budget)
    w.load = 30.0
    w.plan = {"a": (10, 0)}
    a = put(w, "one", "a")
    gate.serve(w.root, w.fx())
    r = w.result(a["id"])
    assert r["started"] == T0 + gate.HOLD_MAX and r["over"] == "load"
    assert abs(r["load_held"] - gate.HOLD_MAX) <= POLL and r["load_most"] == 30.0
    (tmp_path / "short").mkdir()
    w2 = W(tmp_path / "short")
    w2.user("gate:\n  load_hold_max: 300\n" + budget)
    w2.load = 30.0
    w2.plan = {"a": (10, 0)}
    a2 = put(w2, "one", "a")
    gate.serve(w2.root, w2.fx())
    r2 = w2.result(a2["id"])
    assert r2["started"] == T0 + 300 and r2["over"] == "load"
    assert abs(r2["load_held"] - 300) <= POLL and r2["load_most"] == 30.0


def test_sq1_i4_bound_with_the_default_posture(w, tmp_path):
    test_sq1_i2_postures_the_bound_of_a_load_that_never_drops(w, tmp_path, None)


def test_sq1_i2_drop_of_an_entry_held_for_load_stays_dropped(w):
    w.load = 30.0
    w.plan = {"a": (10, 0)}
    a = put(w, "one", "a")
    got = []

    def drop(world):
        if world.t == T0 + POLL and not got:
            got.append(gate.drop(w.root, a["id"], fx=w.fx(), alive=lambda pid: True))
    w.hooks.append(drop)
    gate.serve(w.root, w.fx())
    assert got and got[0][0] == 0
    r = w.result(a["id"])
    assert r["exit"] == 130 and r["dropped"] is True and held_keys(r) == {}
    assert w.spawned == [] and gate.entries(w.root) == []


# ---- I3: the flake rule ----------------------------------------------------------------------

def test_sq1_i3_flake_reads_the_judged_start_load(tmp_path):
    log = tmp_path / "log"
    log.write_bytes(b"make: stopped\n")

    def e(judged, along=()):
        return {"id": "20991231-000000-1", "command": ["make", "check"], "may_rerun": True,
                "load": {"start": [13.0, 13.0, 13.0], "end": None}, "load_judged": judged,
                "ceiling": 12.0, "alongside": list(along)}
    assert gate.is_flake(e(9.0), 124, log) is False
    assert gate.is_flake(e(12.0), 124, log) is True
    assert gate.is_flake(e(9.0, ["20991231-000000-2"]), 124, log) is True


def test_sq1_i3_start_keeps_the_judged_load_beside_the_raw_one(w, monkeypatch):
    w.plan = {"a": (3000, 0), "b": (10, 0)}
    a, b = put(w, "one", "a"), put(w, "two", "b")
    kept = {}
    real = gate._close

    def close(root, fx, cfg, e, *rest, **kw):
        kept[e["id"]] = (e["load"]["start"], e.get("load_judged"))
        return real(root, fx, cfg, e, *rest, **kw)
    monkeypatch.setattr(gate, "_close", close)
    gate.serve(w.root, w.fx(load=after(1, 14.0)(w)))
    assert kept[a["id"]][1] == 2.0
    assert kept[b["id"]][1] == 10.0 and w.result(b["id"])["load"]["start"][0] == 14.0


# ---- I4: the cap and the settle --------------------------------------------------------------

def test_sq1_i4_cap_settle_three_running_hold_a_fourth_at_load_zero(w):
    w.load = 0.0
    w.plan = {x: (1000, 0) for x in "abcd"}
    es = [put(w, n, x) for n, x in zip(("r1", "r2", "r3", "r4"), "abcd")]
    whys = []
    w.hooks.append(lambda world: whys.append(gate._bar(
        {}, None, es[3], [{"id": x["id"]} for x in es[:3]], T0, world.t))
        if world.t == T0 + 500 else None)
    gate.serve(w.root, w.fx())
    rs = [w.result(e["id"]) for e in es]
    assert [r["started"] - T0 for r in rs[:3]] == [0, 60, 120]
    assert rs[3]["started"] >= T0 + 1000 and w.peak == 3
    assert whys == [("running", 3, 3)]
