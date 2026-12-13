"""Row sq5-test-load: no test leans on this machine's load, memory or disk.

A runner a test starts in a child process reads the machine, which conftest's patches never
reach; conftest's `quiet_gate` gives every default test root a gate section under which the
load guard, the memory guard and the disk guard hold nothing (T1). This file takes the root as
every test gets it and passes the machine in: a one-minute load far over the cores, memory
pressure critical and a full disk (T4). A test whose subject is a guard keeps its own figures
(T3): `quiet_gate` leaves a file that has a `gate:` section as it is.
"""
import os
from pathlib import Path

import pytest

from claude_session import gate, resolver

from conftest import calm_snapshot

CORES = 16
FULL = {"mount": "/", "total_gb": 1000.0, "free_gb": 0.0, "holds": ["job"]}
MACHINES = {
    "load": dict(load=[1000.0, 1000.0, 1000.0]),
    "pressure": dict(memory={"total_mb": 262144, "free_mb": 0, "pressure": "critical"}),
    "disk": dict(disks=[FULL]),
}
MACHINES["all"] = {k: v for m in MACHINES.values() for k, v in m.items()}


def _fx(machine: dict) -> gate.Fx:
    """The runner's effects with the machine made up: nothing here reads this Mac's figures."""
    snap = calm_snapshot(cores={"total": CORES}, **machine)
    return gate.Fx(env=dict(os.environ), load=lambda: snap["load"][0], cores=lambda: CORES,
                   snapshot=lambda paths: snap, sample=lambda pgids: {},
                   loads=lambda: tuple(snap["load"]), log=lambda line: None)


@pytest.mark.parametrize("part", sorted(MACHINES))
def test_sq5_a_default_root_admits_a_job_whatever_the_machine(part, tmp_path):
    root = resolver.state_dir(os.environ)
    fx = _fx(MACHINES[part])
    now = 1_800_000_000.0
    e = gate.enqueue(root, str(tmp_path), ["/bin/echo", "x"], {}, [], 60, "sq5", None, now)
    cfg = gate._config(fx.env)
    held = gate._admit(root, fx, cfg, e, gate._Set(now), now, {})
    assert held is None and "over" not in e and "guard_unread" not in e, (part, held, e)


def test_sq5_the_root_is_the_one_the_runner_reads():
    from conftest import QUIET_GATE
    f = Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml"
    assert f.read_text() == QUIET_GATE
    cfg = gate._config(dict(os.environ))
    assert (cfg["load_ceiling"], cfg["disk_floor_gb"], cfg["budget"]) == (1000000, 0, "observe")


def test_sq5_a_root_with_its_own_gate_figures_keeps_them(tmp_path):
    from conftest import QUIET_GATE, quiet_gate
    own = "profiles:\n  builder:\n    effort: medium\ngate:\n  load_ceiling: 4\n"
    f = tmp_path / ".claude" / "agentik" / "profiles.yaml"
    f.parent.mkdir(parents=True)
    f.write_text(own)
    assert quiet_gate(tmp_path).read_text() == own
    g = tmp_path / "bare"
    quiet_gate(g)
    assert quiet_gate(g).read_text() == QUIET_GATE                  # once, however often called


def test_sq5_the_bare_proof_home_carries_the_quiet_gate(tmp_path):
    """Build 2, T5 and T7: `scripts/bare-proof` gives its children a HOME no test reaches, so
    its HOME-making step writes the same gate section `quiet_gate` writes. Its setup alone runs
    here (`Proof.assemble`), never its two long runs."""
    import argparse
    import importlib.machinery
    import shutil
    from conftest import QUIET_GATE
    root = Path(__file__).resolve().parent.parent
    script = root / "scripts" / "bare-proof"
    mod = importlib.machinery.SourceFileLoader("bare_proof_sq5", str(script)).load_module()
    args = argparse.Namespace(transcript=str(root / "tests/fixtures/meter/under-80.jsonl"),
                              runs=1, keep=False)
    proof = mod.Proof(args)
    try:
        proof.assemble()
        f = Path(proof.t) / ".claude" / "agentik" / "profiles.yaml"
        assert f.is_file() and f.read_text() == QUIET_GATE, f
        cfg = gate._config(dict(proof.env))
        assert (cfg["load_ceiling"], cfg["disk_floor_gb"], cfg["budget"]) == (1000000, 0, "observe")
    finally:
        shutil.rmtree(proof.t, ignore_errors=True)


def _quiet(env: dict) -> None:
    from conftest import QUIET_GATE
    f = Path(env["HOME"]) / ".claude" / "agentik" / "profiles.yaml"
    assert f.is_file() and f.read_text() == QUIET_GATE, f
    cfg = gate._config(dict(env))
    assert (cfg["load_ceiling"], cfg["disk_floor_gb"], cfg["budget"]) == (1000000, 0, "observe")


def test_sq5_a_land_case_root_carries_the_quiet_gate():
    """hw10-reclaim-run build 3: `LandCase` sets its own HOME and XDG dirs, so the runner its
    `TestGate` drives read no gate section and held a job for this Mac's load past the test's
    600 s wait; its setup writes the quiet gate into that HOME."""
    import test_land
    case = test_land.TestGate("test_f4_a_wall_cut_in_a_merge_hook_aborts_and_says_cut")
    case.setUp()
    try:
        assert case.env["HOME"] == case.tmp
        _quiet(case.env)
    finally:
        case.doCleanups()


def test_sq5_a_publish_root_carries_the_quiet_gate(tmp_path):
    """The same for the publish harness's `Crate`, which `Box` and `lc` of the land5b tests
    build on: its HOME is the test's temp folder."""
    from test_land5_publish import Crate
    c = Crate(tmp_path.resolve())
    assert c.env["HOME"] == str(tmp_path.resolve())
    _quiet(c.env)
