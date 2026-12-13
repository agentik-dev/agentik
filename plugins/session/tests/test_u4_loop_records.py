"""Packet u4-loop-records: the unattended loop runs a repo whose records live outside its
clone, reading its queue and packets under the records folder.

D1 the base, read once before any write or `ps`; D2 the queue under it; D3 a row's packet
relative to it and inside it, every packet read from it; D4 the worktree, branch and land stay
the repo's. The fake `claude` and gate of tests/fixtures/unattended/ stand in, through
test_unattended's Box; every name is made up and every repository is the test's own.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from claude_session import records, unattended
from test_unattended import ACCEPT, OK, _git, _land, box  # noqa: F401


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    records.reset()
    yield
    records.reset()


def _real(p) -> str:
    return os.path.realpath(str(p))


def _out(box) -> Path:
    """The box's queue and packets moved under a records folder in another repository; the
    repo keeps neither, and names the folder in its config."""
    hold = box.tmp / "hold"
    rec = hold / "repos" / box.repo.name           # the records folder bears the repo's name
    rec.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(hold)], check=True)
    _git(box.repo, "rm", "-r", "-q", "--cached", "relay", "design")
    shutil.move(str(box.repo / "relay"), str(rec / "relay"))
    shutil.move(str(box.repo / "design"), str(rec / "design"))
    _git(box.repo, "commit", "-q", "-m", "the records go out")
    _git(box.repo, "config", records.KEY, str(rec))
    records.reset()
    return rec


def _fx(seen):
    def ps():
        seen.append("ps")
        return ""

    def popen(*a, **k):
        seen.append("popen")
        raise AssertionError("no process of a run starts")
    return unattended.Fx(ps=ps, popen=popen, env=dict(os.environ), say=seen.append)


# ---- D1, D2: the base and the queue (acceptance 1 to 3) ----------------------------------

def test_d1_out_reads_the_records_queue(box):
    rec = _out(box)
    assert records.state(records.answer(str(box.repo))) == "out"
    box.go([{"stream": "green.jsonl", "commit": True}], ["green-row"])
    assert box.rc == 0
    queue = os.path.join(_real(rec), "relay", "queue.yaml")
    assert f" rows from {queue}; ledger " in box.said[0]
    (row,) = box.kind("row")
    assert row["state"] == "built"
    assert not (box.repo / "relay").exists() and not (box.repo / "design").exists()


@pytest.mark.parametrize("how", ["missing", "unreadable"])
def test_d1_failed_refuses_naming_the_key_and_the_state(box, how):
    rec = _out(box)
    if how == "missing":
        shutil.rmtree(box.tmp / "hold")
    else:
        rec.chmod(0)
    try:
        records.reset()
        state = records.state(records.answer(str(box.repo)))
        assert state != "own"
        seen = []
        with pytest.raises(unattended.UnattendedError) as e:
            unattended.run(box.repo, None, fx=_fx(seen))
    finally:
        if rec.exists():
            rec.chmod(0o755)
    said = str(e.value)
    assert said == unattended.RECORDS_REFUSAL.format(state=state)
    assert records.KEY in said and f"records state is {state} " in said
    if how == "missing":
        assert state == "broken"
    assert seen == [] and not unattended.runs_dir(dict(os.environ)).exists()


@pytest.mark.parametrize("state", ["unset", "broken"])
def test_d1_failed_other_states_keep_the_refusal(box, state):
    if state == "unset":
        (box.repo / ".hygiene-allow").write_text("records: out\n")
        _git(box.repo, "add", ".hygiene-allow")
        _git(box.repo, "commit", "-q", "-m", "declare")
    else:
        _git(box.repo, "config", records.KEY, str(box.tmp / "nowhere" / "demo"))
    records.reset()
    seen = []
    with pytest.raises(unattended.UnattendedError) as e:
        unattended.run(box.repo, None, fx=_fx(seen))
    assert records.KEY in str(e.value) and f"records state is {state} " in str(e.value)
    assert seen == [] and not unattended.runs_dir(dict(os.environ)).exists()


def test_d1_own_reads_the_repo(box):
    box.go([{"stream": "green.jsonl", "commit": True}], ["green-row"])
    assert box.rc == 0
    queue = os.path.join(str(box.repo), "relay", "queue.yaml")
    assert any(f" rows from {_real(queue)}; " in s or f" rows from {queue}; " in s
               for s in box.said[:1])
    (row,) = box.kind("row")
    assert row["state"] == "built"
    (start,) = box.starts
    assert start["stdin"] == unattended.prompt("# Packet green-row\n" + ACCEPT)


# ---- D3: the packet inside the base (acceptance 4) ---------------------------------------

def test_d3_inside_a_packet_leaving_the_records_is_refused(box):
    rec = _out(box)
    (rec.parent / "outside.md").write_text("# Packet outside\n" + ACCEPT)
    (box.tmp / "elsewhere.md").write_text("# Packet elsewhere\n" + ACCEPT)
    os.symlink(box.tmp / "elsewhere.md", rec / "design" / "packets" / "link.md")
    (box.repo / "notes").mkdir()
    (box.repo / "notes" / "only-here.md").write_text("# Packet only-here\n" + ACCEPT)
    q = rec / "relay" / "queue.yaml"
    text = q.read_text()
    for rid, pk in (("green-row", str(rec / "design" / "packets" / "green-row.md")),
                    ("max-row", "../outside.md"),
                    ("limit-row", "design/packets/link.md"),
                    ("dep-row", "notes/only-here.md")):
        old = f"packet: design/packets/{rid}.md"
        assert old in text
        text = text.replace(old, f"packet: {pk}", 1)
    q.write_text(text)
    box.go([], ["green-row", "max-row", "limit-row", "dep-row"])
    got = [(r["row"], r["state"], r["reason"]) for r in box.kind("row")]
    assert got == [(rid, "refused", "packet")
                   for rid in ("green-row", "max-row", "limit-row", "dep-row")]
    assert box.starts == []
    assert not (box.repo / ".claude" / "worktrees").exists() or \
        list((box.repo / ".claude" / "worktrees").iterdir()) == []


def test_d3_inside_judge_row_takes_the_base(tmp_path):
    base = tmp_path / "rec"
    (base / "p").mkdir(parents=True)
    (base / "p" / "a.md").write_text("# Packet a\n")
    assert unattended._packet_file(base, "p/a.md") == _real(base / "p" / "a.md")
    assert unattended._packet_file(base, "../rec/p/a.md") == _real(base / "p" / "a.md")
    assert unattended._packet_file(base, "../x.md") is None


# ---- D3, D4: every packet read from the base; the worktree the repo's (acceptance 5) -------

def test_d3_reads_heading_prompt_and_lines_from_the_records(box):
    rec = _out(box)
    q = rec / "relay" / "queue.yaml"
    q.write_text(q.read_text().replace("merge: branch-only, device", "merge: merge-on-green, device"))
    packet = rec / "design" / "packets" / "limit-row.md"
    packet.write_text("# Packet limit-row: the land step from the records\n"
                      "\n| item | value |\n|---|---|\n"
                      "| acceptance | `echo from-records` reads from-records |\n")
    stale = box.repo / "design" / "packets" / "limit-row.md"   # a stale copy in the clone
    stale.parent.mkdir(parents=True)
    stale.write_text("# Packet limit-row: from-clone heading\n"
                     "\nfrom-clone prompt\n\n| item | value |\n|---|---|\n"
                     "| acceptance | `echo from-clone` reads from-clone |\n")
    _git(box.repo, "add", "design")
    _git(box.repo, "commit", "-q", "-m", "a stale copy at the same path")
    box.go([{"stream": "green.jsonl", "commit": True}], ["limit-row"], land=_land(box), gate=[OK])
    assert box.rc == 0
    repo = _real(box.repo)
    (start,) = box.starts
    assert start["stdin"] == unattended.prompt(packet.read_text())
    assert "from-clone" not in start["stdin"]
    assert start["cwd"] == str(box.repo / ".claude" / "worktrees" / "limit-row")
    (row,) = box.kind("row")
    assert (row["row"], row["state"]) == ("limit-row", "landed")
    merge = (box.dir / "limit-row.merge.txt").read_text()
    assert merge.startswith("Merge limit-row: the land step from the records\n\n"
                            "Row limit-row, packet design/packets/limit-row.md, built by ")
    led = (box.dir / "ledger.jsonl").read_text()
    assert "echo from-records" in led and "from-clone" not in led
    assert "from-clone" not in merge
    (call,) = box.gates
    assert call["argv"][:3] == ["run", "--wait", repo] and call["cwd"] == repo


def test_d3_reads_the_early_word_from_the_records(box):
    """The early word judges the records folder's packet: one with no acceptance table is
    refused before its turn, though the clone holds none."""
    rec = _out(box)
    (rec / "design" / "packets" / "green-row.md").write_text("# Packet green-row\n\nno table here\n")
    box.go([], ["green-row"])
    assert any(s.startswith("green-row: its turn refuses it, acceptance") for s in box.said)
    (row,) = box.kind("row")
    assert (row["row"], row["state"], row["reason"]) == ("green-row", "refused", "acceptance")
