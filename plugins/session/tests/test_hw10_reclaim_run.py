"""Packet hw10-reclaim-run: `machine reclaim` queues the cleanups the owner unlocked as one gate
job, light and priority, which the disk and pressure guards never hold, and the gate queues it
itself when the disk guard holds an entry. Each test builds its world in a temp folder: the
worktrees are a temp repo's, the gate's queue a temp state root's, `go` a fake runner's; no test
reads the live state, sizes a live folder or removes anything outside its temp folder."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from claude_session import cli, gate, machine, resolver
from conftest import calm_snapshot
from test_gate import ENV
from test_hw8_reclaim_print import OLD, _probe, _world, run, verb  # noqa: F401 - the fixture
from test_s47 import T0, W

LOW = [{"mount": "/", "free_gb": 10.0, "holds": ["job"]}]


def _root():
    return resolver.state_dir(dict(os.environ))


def _branches(repo):
    out = subprocess.run(["git", "-C", str(repo), "branch", "--format=%(refname:short)"],
                         capture_output=True, text=True, check=True).stdout
    return set(out.split())


@pytest.fixture
def queued(verb, monkeypatch):
    spawned = []
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: spawned.append(root))
    monkeypatch.delenv(gate.JOB_MARK, raising=False)
    verb["spawned"] = spawned
    return verb


# ---- R1: the verb --------------------------------------------------------------------------

def test_r1_empty(queued):
    rc, out, err = run("machine", "reclaim")
    assert rc == 0, err
    lines = out.splitlines()
    assert lines[-1] == "nothing unlocked: gate.reclaim_unattended is empty"
    assert "by hand: go-cache: go clean -cache" in lines
    assert any(x.startswith("by hand: merged-worktree: git -C ") for x in lines)
    assert gate.entries(_root()) == [] and queued["spawned"] == []


def test_r1_queue(queued):
    queued["key"]("[merged-worktree]")
    rc, out, err = run("machine", "reclaim")
    assert rc == 0, err
    lines = out.splitlines()
    assert lines[-1].startswith("queued ")
    gid = lines[-1].split()[1]
    assert "by hand: go-cache: go clean -cache" in lines
    assert any(x.startswith("by hand: gate-results: rm -rf ") for x in lines)
    assert not any(x.startswith("by hand: merged-worktree") for x in lines)
    (e,) = gate.entries(_root())
    assert e["id"] == gid and e["light"] is True and e["priority"] is True
    assert e["reclaim"] is True and tuple(e["command"][-3:]) == gate.RECLAIM_WORDS
    assert e["wall"] == gate.RECLAIM_WALL and len(queued["spawned"]) == 1
    rc, out, err = run("machine", "reclaim")
    assert rc == 0 and out.splitlines()[-1] == f"open {gid}", err
    assert [x["id"] for x in gate.entries(_root())] == [gid]
    for p in ("landed", "ahead", "dirty"):
        assert (queued["wts"] / p).exists()
    rc, _, err = run("machine", "reclaim", "--run", "--dry-run")
    assert rc == 2


# ---- R2: --run -----------------------------------------------------------------------------

def test_r2_outside(queued, monkeypatch):
    queued["key"]("[merged-worktree, gate-results]")
    rc, out, err = run("machine", "reclaim", "--run")
    assert rc == 2 and out == "" and "gate" in err
    plain = gate.enqueue(_root(), str(queued["repo"]), ["a", "x"], ENV, [], 60, "", None, T0)
    monkeypatch.setenv(gate.JOB_MARK, plain["id"])           # a job, not the reclaim job
    rc, out, _ = run("machine", "reclaim", "--run")
    assert rc == 2 and out == ""
    for p in (queued["wts"] / "landed", queued["old"]):
        assert p.exists()


def test_r2_only_unlocked(queued, monkeypatch):
    queued["key"]("[merged-worktree]")
    e, state = gate.reclaim_enqueue(_root(), {}, T0)
    assert state == "queued"
    monkeypatch.setenv(gate.JOB_MARK, e["id"])
    rc, out, err = run("machine", "reclaim", "--run")
    assert rc == 0, err
    wts = queued["wts"]
    assert not (wts / "landed").exists()
    for p in (wts / "ahead", wts / "dirty", queued["old"], queued["new"], queued["cache"],
              queued["transcripts"]):
        assert p.exists(), p
    assert "landed" in _branches(queued["repo"])
    lines = out.splitlines()
    assert lines[0].startswith(f"merged-worktree {wts / 'landed'} ")
    assert lines[0].endswith(" removed") and len(lines) == 2
    assert lines[-1].startswith("reclaim: 1 removed, 0 refused, ") and lines[-1].endswith(
        " GB freed")


# ---- R3: checked at the act ----------------------------------------------------------------

def test_r3_race(tmp_path):
    w = _world(tmp_path)
    probe = _probe(tmp_path, w["now"])
    rows = machine.consumers(w["roots"], probe=probe, cleanups=True)
    (w["wts"] / "landed" / "late.txt").write_text("late\n")
    said, pruned = [], []
    rc = machine.reclaim_run(w["roots"], ["merged-worktree"], prune=lambda: pruned.append(1),
                             probe=probe, rows=rows, log=said.append)
    assert rc == 0 and (w["wts"] / "landed").exists() and pruned == []
    assert said[0].startswith(f"merged-worktree {w['wts'] / 'landed'} ")
    assert " refused: " in said[0] and "dirty" in said[0]
    assert said[-1].startswith("reclaim: 0 removed, 1 refused, ")


def test_r3_kinds(tmp_path):
    w = _world(tmp_path)
    root = w["gate"].parent
    for d, ended in ((w["old"], w["now"] - OLD), (w["new"], w["now"])):
        (d / "result.json").write_text(json.dumps({"id": d.name, "ended": ended, "exit": 0}))
    for p in (w["old"] / "result.json", w["old"]):
        os.utime(p, (w["now"] - OLD, w["now"] - OLD))
    calls, said = [], []

    def runner(argv, timeout):
        calls.append(list(argv))
        return 0, ""
    rc = machine.reclaim_run(w["roots"], ["gate-results", "go-cache"],
                             prune=lambda: gate._prune(root, w["now"]),
                             probe=_probe(tmp_path, w["now"]), runner=runner, log=said.append)
    assert rc == 0, said
    assert not w["old"].exists() and w["new"].exists() and w["cache"].exists()
    assert calls == [["go", "clean", "-cache"]]
    assert (w["wts"] / "landed").exists()
    assert sorted(x.split()[0] for x in said[:-1]) == ["gate-results", "go-cache"]
    assert said[-1].startswith("reclaim: 2 removed, 0 refused, ")
    said.clear()
    rc = machine.reclaim_run(w["roots"], ["go-cache"], prune=lambda: None,
                             probe=_probe(tmp_path, w["now"]),
                             runner=lambda argv, timeout: (1, "no go here\n"), log=said.append)
    assert rc == 1 and said[-1].startswith("reclaim: 0 removed, 0 refused, ")


# ---- R5: the guards ------------------------------------------------------------------------

@pytest.fixture
def ww(tmp_path):
    return W(tmp_path)


def _snap(**over):
    return lambda paths: calm_snapshot(**over)


def test_r5_guards(ww):
    ww.plan = {"a": (10, 0)}
    r, _ = gate.reclaim_enqueue(ww.root, ENV, ww.t)
    a = gate.enqueue(ww.root, ww.dir("one"), ["a", "x"], ENV, [], 5400, "", None, ww.t)
    gate.serve(ww.root, ww.fx(snapshot=_snap(
        disks=LOW, memory={"total_mb": 65536, "pressure": "warn"})))
    got = ww.result(r["id"])
    assert got["started"] == T0 and got["exit"] == 0 and "over" not in got
    held = ww.result(a["id"])
    assert held["started"] == T0 + gate.HOLD_MAX and "disk" in held["over"]
    assert "pressure" in held["over"]


# ---- R6: the gate queues it ----------------------------------------------------------------

def _reclaims(w):
    return [s for s in w.spawned if tuple(s[0][-3:]) == gate.RECLAIM_WORDS]


def test_r6_trigger(ww):
    ww.user("gate:\n  reclaim_unattended: [merged-worktree]\n")
    ww.plan = {"a": (10, 0)}
    a = gate.enqueue(ww.root, ww.dir("one"), ["a", "x"], ENV, [], 5400, "", None, ww.t)
    gate.serve(ww.root, ww.fx(snapshot=_snap(disks=LOW)))
    assert len(_reclaims(ww)) == 1
    said = [x for x in ww.logs if x.startswith("reclaim queued ")]
    assert len(said) == 1 and said[0].endswith(f": the disk guard holds {a['id']}")
    assert ww.result(a["id"])["started"] == T0 + gate.HOLD_MAX


def test_r6_trigger_none_with_the_list_empty(ww):
    ww.plan = {"a": (10, 0)}
    gate.enqueue(ww.root, ww.dir("one"), ["a", "x"], ENV, [], 5400, "", None, ww.t)
    gate.serve(ww.root, ww.fx(snapshot=_snap(disks=LOW)))
    assert _reclaims(ww) == [] and not [x for x in ww.logs if x.startswith("reclaim")]


def test_r6_trigger_none_after_a_recent_reclaim(ww):
    ww.user("gate:\n  reclaim_unattended: [merged-worktree]\n")
    ww.plan = {"a": (10, 0)}
    gid = "20270115-080000-90"
    gate.entry_dir(ww.root, gid).mkdir(parents=True)
    gate.result_path(ww.root, gid).write_text(json.dumps({
        "id": gid, "command": ["agentik-session", *gate.RECLAIM_WORDS], "exit": 0,
        "started": T0 - 200, "ended": T0 - 100, "reclaim": True}))
    gate.enqueue(ww.root, ww.dir("one"), ["a", "x"], ENV, [], 5400, "", None, ww.t)
    gate.serve(ww.root, ww.fx(snapshot=_snap(disks=LOW)))
    assert _reclaims(ww) == []


def test_r6_trigger_once_more_after_the_hour(ww):
    ww.user("gate:\n  reclaim_unattended: [merged-worktree]\n  disk_hold_max: 4000\n")
    ww.plan = {"a": (10, 0)}
    gate.enqueue(ww.root, ww.dir("one"), ["a", "x"], ENV, [], 5400, "", None, ww.t)
    gate.serve(ww.root, ww.fx(snapshot=_snap(disks=LOW)))
    assert len(_reclaims(ww)) == 2


# ---- R7: the words -------------------------------------------------------------------------

def test_r7_words():
    rc, out, _ = run("machine", "reclaim", "--help")
    flat = " ".join(out.split())
    assert rc == 0 and "--run" in flat and "one gate job" in flat
    skill = (Path(__file__).resolve().parents[1] / "plugin" / "skills" / "machine"
             / "SKILL.md").read_text()
    flat = " ".join(skill.split())
    assert "one gate job" in flat and "disk floor" in flat and len(skill.encode()) < 1200


# ---- build 2: review 1's findings ----------------------------------------------------------

LIB = str(Path(__file__).resolve().parents[1] / "plugin" / "lib")
AT_ONCE = """
import sys, time
sys.path.insert(0, sys.argv[1])
from claude_session import gate
at = float(sys.argv[3])
while time.time() < at:
    pass
e, s = gate.reclaim_enqueue(sys.argv[2], {}, time.time())
print(s, e["id"])
"""


def test_f1_never_two_interleaved(tmp_path, monkeypatch):
    """A second caller between the first one's open-entry read and its write."""
    root = tmp_path / "state"
    root.mkdir()
    real, inner = gate.top_level, []

    def top(repo):
        if not inner:
            inner.append(None)                      # the second caller enters once
            inner[0] = gate.reclaim_enqueue(root, {}, T0)
        return real(repo)
    monkeypatch.setattr(gate, "top_level", top)
    first = gate.reclaim_enqueue(root, {}, T0)
    marks = [e for e in gate.entries(root) if gate.is_reclaim(e)]
    assert len(marks) == 1 and inner[0][1] == "queued"
    assert first == (marks[0], "open")


def test_f1_never_two_processes(tmp_path):
    """Two `machine reclaim` callers at once, as two processes on one temp state root."""
    for k in range(3):
        root = tmp_path / f"state{k}"
        root.mkdir()
        at = time.time() + 1.0
        ps = [subprocess.Popen([sys.executable, "-c", AT_ONCE, LIB, str(root), str(at)],
                               stdout=subprocess.PIPE, text=True,
                               env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
              for _ in range(2)]
        outs = sorted(p.communicate(timeout=30)[0].split()[0] for p in ps)
        marks = [e for e in gate.entries(root) if gate.is_reclaim(e)]
        assert len(marks) == 1 and outs == ["open", "queued"], (k, outs)


def _sparse(d, gb, now, ended=None):
    """An old gate folder holding a sparse file of `gb` (no disk spent), and a result.json
    ended at `ended` where given; every mtime past the gate's keep."""
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "log", "wb") as fh:
        fh.truncate(int(gb * machine.GB))
    paths = [d / "log", d]
    if ended is not None:
        (d / "result.json").write_text(json.dumps({"id": d.name, "ended": ended, "exit": 0}))
        paths.insert(0, d / "result.json")
    for p in paths:
        os.utime(p, (now - OLD, now - OLD))


def test_f2_gate_results_kept_are_refused(tmp_path):
    """A folder the gate's prune keeps (no result.json, as a full disk leaves one) is logged
    refused and counted in no GB freed; one it removes is logged removed with its size."""
    w = _world(tmp_path)
    root = w["gate"].parent
    _sparse(w["old"], 0.3, w["now"])                           # no result.json: kept
    gone = w["gate"] / "20260101-000000-3"
    _sparse(gone, 0.2, w["now"], ended=w["now"] - OLD)
    said = []
    rc = machine.reclaim_run(w["roots"], ["gate-results"],
                             prune=lambda: gate._prune(root, w["now"]),
                             probe=_probe(tmp_path, w["now"]), log=said.append)
    assert rc == 0 and w["old"].exists() and not gone.exists(), said
    assert said[0] == f"gate-results {w['gate']} 0.2 GB removed", said
    assert said[1].startswith(f"gate-results {w['gate']} 0.3 GB refused: 1 folder "), said
    assert said[-1] == "reclaim: 1 removed, 1 refused, 0.2 GB freed"
    said.clear()
    rc = machine.reclaim_run(w["roots"], ["gate-results"], prune=lambda: None,
                             probe=_probe(tmp_path, w["now"]), log=said.append)
    assert rc == 0 and said[-1] == "reclaim: 0 removed, 1 refused, 0 GB freed", said


def test_f3_a_persons_refused_job_is_no_reclaim(ww):
    """A person's own `gate run ... -- agentik session machine reclaim --run`, refused by R2
    with exit 2 ten minutes ago, carries no reclaim mark: R6 still queues one."""
    ww.user("gate:\n  reclaim_unattended: [merged-worktree]\n")
    ww.plan = {"a": (10, 0)}
    gid = "20270115-080000-90"
    gate.entry_dir(ww.root, gid).mkdir(parents=True)
    gate.result_path(ww.root, gid).write_text(json.dumps({
        "id": gid, "command": ["agentik", "session", *gate.RECLAIM_WORDS], "exit": 2,
        "started": T0 - 700, "ended": T0 - 600}))
    a = gate.enqueue(ww.root, ww.dir("one"), ["a", "x"], ENV, [], 5400, "", None, ww.t)
    gate.serve(ww.root, ww.fx(snapshot=_snap(disks=LOW)))
    (r,) = _reclaims(ww)
    ran = [ww.result(n) for n in os.listdir(gate.gate_dir(ww.root)) if gate.ID.match(n)]
    marked = [x for x in ran if x and x.get("reclaim") is True]
    assert len(marked) == 1 and "reclaim" not in ww.result(a["id"])


def test_f4_not_queued_said_once(ww):
    """The queue cannot take the reclaim entry for a hold of twenty minutes: one line."""
    ww.user("gate:\n  reclaim_unattended: [merged-worktree]\n")
    ww.plan = {"a": (10, 0)}
    a = gate.enqueue(ww.root, ww.dir("one"), ["a", "x"], ENV, [], 5400, "", None, ww.t)
    c = gate.gate_dir(ww.root) / "counter"
    c.unlink()
    c.mkdir()                                       # the counter cannot be written
    (c / "x").write_text("x")
    gate.serve(ww.root, ww.fx(snapshot=_snap(disks=LOW)))
    said = [x for x in ww.logs if x.startswith("reclaim not queued")]
    assert ww.result(a["id"])["started"] == T0 + gate.HOLD_MAX and len(said) == 1, len(said)


def test_f5_the_remove_has_no_force(tmp_path):
    """The argv the act runs, not the printed command: `git worktree remove` with no --force."""
    w = _world(tmp_path)
    calls = []

    def runner(argv, timeout):
        calls.append(list(argv))
        return 0, ""
    rc = machine.reclaim_run(w["roots"], ["merged-worktree"], prune=lambda: None,
                             probe=_probe(tmp_path, w["now"]), runner=runner, log=lambda x: 0)
    assert rc == 0 and len(calls) == 1 and "--force" not in calls[0]
    assert calls[0][-3:] == ["worktree", "remove", str(w["wts"] / "landed")]


def test_f6_run_prunes_the_cli_state_root(queued, monkeypatch):
    """`--run` binds the gate's own prune to the CLI's state root: a result there past KEEP
    goes, one inside it stays."""
    queued["key"]("[gate-results]")
    e, _ = gate.reclaim_enqueue(_root(), {}, T0)
    g = gate.gate_dir(_root())
    roots = dict(queued["roots"], gate=str(g))
    monkeypatch.setattr(cli, "_machine_roots", lambda env, root: dict(roots))
    now = time.time()
    old, new = g / "20260101-000000-7", g / "20260101-000000-8"
    for d, ended in ((old, now - OLD), (new, now)):
        d.mkdir()
        (d / "result.json").write_text(json.dumps({"id": d.name, "ended": ended, "exit": 0}))
    for p in (old / "result.json", old):
        os.utime(p, (now - OLD, now - OLD))
    monkeypatch.setenv(gate.JOB_MARK, e["id"])
    rc, out, err = run("machine", "reclaim", "--run")
    assert rc == 0, err
    assert not old.exists() and new.exists()
    lines = out.splitlines()
    assert lines[0].startswith(f"gate-results {g} ") and lines[0].endswith(" removed"), lines
    assert lines[-1].startswith("reclaim: 1 removed, 0 refused, ")


def test_f7_a_pressure_hold_queues_none(ww):
    """R6 reads the disk guard alone: a hold for memory pressure queues no reclaim."""
    ww.user("gate:\n  reclaim_unattended: [merged-worktree]\n")
    ww.plan = {"a": (10, 0)}
    a = gate.enqueue(ww.root, ww.dir("one"), ["a", "x"], ENV, [], 5400, "", None, ww.t)
    gate.serve(ww.root, ww.fx(snapshot=_snap(memory={"total_mb": 65536, "pressure": "warn"})))
    assert "pressure" in ww.result(a["id"])["over"]
    assert _reclaims(ww) == [] and not [x for x in ww.logs if x.startswith("reclaim")]
