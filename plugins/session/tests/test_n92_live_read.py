"""Row n92-update-hold: the read the describe names for `unattended` answers the JSON value
null, exit 0, when no unattended run is live, and the run's object when one is (R2, R3). A run
is live where its ledger names no stop and its process, the `start` line's pid, is alive."""
import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout

import pytest

from claude_session import cli, gate, resolver, unattended

RUN = "2026-11-14-1"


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


def named_argv():
    """The argv the describe names for the `unattended` read, as the suite's reader takes it."""
    rc, out, _ = run_cli("describe", "--json")
    assert rc == 0
    (read,) = [r for r in json.loads(out)["reads"] if r["name"] == "unattended"]
    return read["argv"]


def ledger(pid=None, stop=None):
    """A run's ledger: its start line with `pid`, one row spawned and not ended (so the run's
    `running` names it), and `stop` when given."""
    d = unattended.runs_dir(os.environ) / RUN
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


def test_no_run_at_all_is_null(root):
    rc, out, err = run_cli(*named_argv())
    assert (rc, out.strip(), err) == (0, "null", "")


def test_a_run_that_ended_is_null(root):
    ledger(pid=os.getpid(), stop="queue-spent")      # its pid alive, its ledger names the stop
    rc, out, _ = run_cli(*named_argv())
    assert rc == 0 and json.loads(out) is None


def test_a_run_that_died_is_null(root):
    ledger(pid=dead_pid())
    assert unattended.status(os.environ, 0)["running"]    # the ledger alone reads it running
    rc, out, _ = run_cli(*named_argv())
    assert rc == 0 and json.loads(out) is None


@pytest.mark.parametrize("pid", [None, 0, -1, True, "4242"])
def test_a_run_whose_pid_is_none_or_not_an_int_is_null(root, pid):
    ledger(pid=pid)
    rc, out, _ = run_cli(*named_argv())
    assert rc == 0 and json.loads(out) is None


def test_a_live_run_is_the_runs_object(root):
    d = ledger(pid=os.getpid())
    rc, out, _ = run_cli(*named_argv())
    o = json.loads(out)
    assert rc == 0 and list(o)[:2] == ["schema", "ok"]
    assert o["schema"] == "agentik.session.unattended/1" and o["ok"] is True
    assert o["run"] == RUN and o["dir"] == str(d) and o["pid"] == os.getpid()
    assert o["stop"] is None and o["running"]["row"] == "r1-crate"


def test_the_describe_names_the_live_read():
    assert named_argv() == ["unattended", "status", "--live", "--json"]


def test_the_report_is_unchanged_by_the_live_read(root):
    ledger(pid=os.getpid(), stop="queue-spent")
    rc, out, _ = run_cli("unattended", "status", "--json")
    assert rc == 0 and json.loads(out)["stop"] == {"reason": "queue-spent", "cost": 1.25}


def test_the_text_form_of_the_live_read(root):
    ledger(pid=dead_pid())
    assert run_cli("unattended", "status", "--live") == (0, "no live run\n", "")
    ledger(pid=os.getpid())
    rc, out, _ = run_cli("unattended", "status", "--live")
    assert rc == 0 and out.startswith(f"{RUN}: ")
