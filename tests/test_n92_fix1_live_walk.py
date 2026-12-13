"""Row n92-update-hold, fix 1: the live read walks the run folders newest first and answers
the first run that is live (F1); a start pid no process can hold reads as not live, with no
traceback (F4); a run whose ledger is there and cannot be read is taken as live (F5)."""
import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout

import pytest

from claude_session import cli, gate, resolver, unattended

LIVE = ["unattended", "status", "--live", "--json"]


@pytest.fixture
def root(monkeypatch):
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    return resolver.state_dir(os.environ)


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


def read():
    rc, out, err = run_cli(*LIVE)
    assert (rc, err) == (0, "")
    return json.loads(out)


def ledger(run, pid, stop=None):
    """Run `run`'s ledger: its start line with `pid`, one row spawned, and `stop` when given."""
    d = unattended.runs_dir(os.environ) / run
    d.mkdir(parents=True, exist_ok=True)
    lines = [{"ts": "2026-11-14T10:00:00Z", "kind": "start", "pid": pid},
             {"ts": "2026-11-14T10:00:01Z", "kind": "spawn", "row": "r1-crate", "part": 1}]
    if stop:
        lines.append({"ts": "2026-11-14T10:30:01Z", "kind": "stop", "reason": stop,
                      "cost": 1.25, "rows": {}})
    (d / "ledger.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    return d


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_a_live_run_behind_a_newer_ended_run_is_the_older_runs_object(root):
    ledger("2026-11-14-1", os.getpid())
    ledger("2026-11-14-2", dead_pid(), stop="queue-spent")
    o = read()
    assert o is not None and o["run"] == "2026-11-14-1" and o["pid"] == os.getpid()
    assert o["stop"] is None and o["running"]["row"] == "r1-crate"


def test_two_live_runs_answer_the_newer(root):
    ledger("2026-11-14-1", os.getpid())
    ledger("2026-11-14-2", os.getpid())
    assert read()["run"] == "2026-11-14-2"


def test_the_oldest_of_three_is_live_behind_an_ended_and_a_dead_run(root):
    ledger("2026-11-13-7", os.getpid())                          # the oldest: live
    ledger("2026-11-14-2", os.getpid(), stop="queue-spent")      # ended, its pid alive
    ledger("2026-11-14-10", dead_pid())                          # the newest: died
    assert read()["run"] == "2026-11-13-7"


def test_none_live_of_several_is_null(root):
    ledger("2026-11-14-1", dead_pid())
    ledger("2026-11-14-2", os.getpid(), stop="queue-spent")
    assert read() is None


@pytest.mark.parametrize("pid", [2**31, 2**63, 0, -1, "4242", 1.5])
def test_a_pid_no_process_can_hold_is_not_live(root, pid):
    ledger("2026-11-14-1", pid)
    rc, out, err = run_cli(*LIVE)
    assert (rc, out.strip(), err) == (0, "null", "")


def test_a_bad_pid_does_not_hide_an_older_live_run(root):
    ledger("2026-11-14-1", os.getpid())
    ledger("2026-11-14-2", 2**31)
    assert read()["run"] == "2026-11-14-1"


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="root reads a mode-000 file")
def test_an_unreadable_ledger_is_taken_as_live(root):
    d = ledger("2026-11-14-1", os.getpid())
    ledger("2026-11-13-1", dead_pid(), stop="queue-spent")
    (d / "ledger.jsonl").chmod(0)
    try:
        o = read()
        rc, text, err = run_cli("unattended", "status", "--live")
    finally:
        (d / "ledger.jsonl").chmod(0o600)
    assert o is not None and o["schema"] == "agentik.session.unattended/1" and o["ok"] is True
    assert o["run"] == "2026-11-14-1" and o["dir"] == str(d)
    assert o["unreadable"] == "PermissionError"
    assert (o["rows"], o["running"], o["stop"], o["pid"]) == ({}, None, None, None)
    assert rc == 0 and err == "" and "ledger unreadable (PermissionError)" in text


def test_a_run_folder_with_no_ledger_is_not_live(root):
    (unattended.runs_dir(os.environ) / "2026-11-14-1").mkdir(parents=True)
    assert read() is None


def test_the_report_still_reads_the_newest_run_alone(root):
    ledger("2026-11-14-1", os.getpid())
    ledger("2026-11-14-2", dead_pid(), stop="queue-spent")
    rc, out, _ = run_cli("unattended", "status", "--json")
    o = json.loads(out)
    assert rc == 0 and o["run"] == "2026-11-14-2" and "unreadable" not in o
