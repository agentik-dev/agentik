"""Row sw12a, wish-list n426: a caller handed `open <id>` in place of a second job is matched
on its folder, command and tree, and also on where the job's result line goes (its chain, else
its caller's session) and on its locks, so a caller whose inbox the open job's line would never
reach, or whose lock the open job does not hold, gets a job of its own. A label and a wall are
the open job's (the record's choice). Red at 378ccb53. Every repo and queue is under the test's
temp roots."""
import json

from claude_session import gate

from test_hw1_gate_within import idle, queued_id
from test_nw5_check_proof import box, run  # noqa: F401  (box is a fixture)

A, B = "sw12a-session-a", "sw12a-session-b"


def test_another_session_gets_a_job_of_its_own(box, monkeypatch):
    idle(monkeypatch)
    rc, out, _ = run("gate", "run", str(box.tree), "--session", A, "--", "/bin/echo", "hi")
    gid = queued_id(out)
    rc, out, err = run("gate", "run", str(box.tree), "--session", B, "--", "/bin/echo", "hi")
    assert rc == 0 and out.startswith("queued ") and queued_id(out) != gid, out + err
    assert [e["caller"] for e in gate.entries(box.root)] == [A, B]


def test_the_same_session_and_no_session_still_get_the_open_job(box, monkeypatch):
    idle(monkeypatch)
    rc, out, _ = run("gate", "run", str(box.tree), "--session", A, "--", "/bin/echo", "hi")
    gid = queued_id(out)
    for argv in (("--session", A), ()):
        rc, out, err = run("gate", "run", str(box.tree), *argv, "--", "/bin/echo", "hi")
        assert rc == 0 and out.startswith(f"open {gid} queued position 1 repo "), out + err
    assert [e["id"] for e in gate.entries(box.root)] == [gid]


def test_a_lock_the_open_job_does_not_hold_gets_a_job_of_its_own(box, monkeypatch, tmp_path):
    idle(monkeypatch)
    lock = str(tmp_path / "a.lock")
    rc, out, _ = run("gate", "run", str(box.tree), "--", "/bin/echo", "hi")
    gid = queued_id(out)
    rc, out, err = run("gate", "run", str(box.tree), "--lock", lock, "--", "/bin/echo", "hi")
    assert rc == 0 and out.startswith("queued ") and queued_id(out) != gid, out + err
    held = queued_id(out)
    rc, out, err = run("gate", "run", str(box.tree), "--lock", lock, "--", "/bin/echo", "hi")
    assert rc == 0 and out.startswith(f"open {held} "), out + err     # it holds that lock
    rc, out, err = run("gate", "run", str(box.tree), "--", "/bin/echo", "hi")
    assert rc == 0 and out.startswith(f"open {gid} "), out + err      # no lock asked: oldest


def test_open_entry_reads_the_chain_before_the_caller(box, monkeypatch):
    idle(monkeypatch)
    rc, out, _ = run("gate", "run", str(box.tree), "--session", A, "--", "/bin/echo", "hi")
    gid = queued_id(out)
    p = gate._queue(box.root) / f"{gid}.json"
    e = json.loads(p.read_text())
    p.write_text(json.dumps({**e, "chain": "c1"}))
    tree, cmd = e["tree"], ["/bin/echo", "hi"]
    assert gate.open_entry(box.root, str(box.tree), cmd, tree, to="c1")[0]["id"] == gid
    assert gate.open_entry(box.root, str(box.tree), cmd, tree, to="c2") is None
    assert gate.open_entry(box.root, str(box.tree), cmd, tree, to=A) is None
    assert gate.open_entry(box.root, str(box.tree), cmd, tree)[0]["id"] == gid  # as at the pin
