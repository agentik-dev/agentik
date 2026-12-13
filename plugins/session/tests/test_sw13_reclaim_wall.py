"""Row sw13-reclaim-wall: the gate's reclaim job has its own wall, `RECLAIM_WALL`, and only an
entry marked `reclaim` is exempt from the light job's cap, `LIGHT_WALL`. Each test builds its
world in a temp folder: a temp state root and a temp HOME, a fake clock and a fake spawn; no
test reads the live state or runs `machine reclaim`."""
import pytest

from claude_session import gate
from test_gate import ENV, World
from test_hw5_flake_rerun import fx, other
from test_nw5_check_proof import box, run  # noqa: F401  (box is a fixture)


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv(gate.JOB_MARK, raising=False)
    return h


# ---- D1: the constant and the entry ----------------------------------------------------------

def test_d1_reclaim_enqueue_queues_with_its_own_wall(tmp_path, home):
    root = tmp_path / "state"
    e, state = gate.reclaim_enqueue(root, dict(ENV), 1_800_000_000.0)
    assert state == "queued"
    assert gate.RECLAIM_WALL == 900 and e["wall"] == gate.RECLAIM_WALL
    assert e["light"] is True and e["priority"] is True and e["reclaim"] is True
    assert tuple(e["command"][-3:]) == gate.RECLAIM_WORDS
    (kept,) = gate.entries(root)
    assert kept["wall"] == gate.RECLAIM_WALL


# ---- D2: the light cap, and the reclaim entry's own --------------------------------------------

def test_d2_a_light_entry_that_is_no_reclaim_keeps_the_cap(tmp_path, home):
    root, repo = tmp_path / "state", tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(gate.GateError) as got:
        gate.enqueue(root, str(repo), ["true"], ENV, [], gate.LIGHT_WALL + 1, "", None, 1.0,
                     light=True)
    assert str(got.value) == (f"a light job's wall is at most {gate.LIGHT_WALL} seconds, "
                              f"not {gate.LIGHT_WALL + 1}")


def test_d2_a_reclaim_entry_is_held_to_reclaim_wall(tmp_path, home):
    root, repo = tmp_path / "state", tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(gate.GateError) as got:
        gate.enqueue(root, str(repo), ["true"], ENV, [], gate.RECLAIM_WALL + 1, "", None, 1.0,
                     light=True, reclaim=True)
    assert str(gate.RECLAIM_WALL) in str(got.value)
    assert str(got.value) == (f"the reclaim job's wall is at most {gate.RECLAIM_WALL} seconds, "
                              f"not {gate.RECLAIM_WALL + 1}")
    e = gate.enqueue(root, str(repo), ["true"], ENV, [], gate.RECLAIM_WALL, "", None, 1.0,
                     light=True, reclaim=True)
    assert e["wall"] == gate.RECLAIM_WALL and e["light"] is True


def test_d2_the_verb_still_refuses_light_wall_121(box, monkeypatch):
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    rc, out, err = run("gate", "run", str(box.tree), "--light", "--wall", "121", "--", "true")
    assert (rc, out) == (2, "")
    assert err.strip().endswith(f"gate run: --light runs at most {gate.LIGHT_WALL} s, "
                                "not --wall 121")


# ---- the runner cuts at the entry's own wall --------------------------------------------------

def test_the_runner_cuts_a_reclaim_entry_at_its_own_wall(tmp_path):
    w = World(tmp_path)
    w.plan.update({"r": (300, 0), "p": (300, 0)})
    r = gate.enqueue(w.root, str(w.repo), ["r", "x"], ENV, [], gate.RECLAIM_WALL, "", None, w.t,
                     priority=True, light=True, reclaim=True)
    p = gate.enqueue(w.root, str(other(w)), ["p", "x"], ENV, [], gate.LIGHT_WALL, "", None, w.t,
                     light=True)
    gate.serve(w.root, fx(w))
    rr, rp = w.result(r["id"]), w.result(p["id"])
    assert rr["exit"] == 0 and rr.get("cut") is None
    assert rr["ended"] - rr["started"] > gate.LIGHT_WALL
    assert (rp["exit"], rp["cut"]) == (124, gate.CUT_WALL)
