"""Packet rr5c R7, as packet u4-loop-records D1 moved it: the unattended loop refuses a repo
whose records are neither `own` nor `out`, before any write and before any process of a run,
in one line that names the state and the key; an `out` repo goes on to read its records
folder. Every name is made up and every repository is the test's own."""

import os
import subprocess
from pathlib import Path

import pytest

from claude_session import records, unattended

from test_rr5b_two_commits import KEY, git, run  # noqa: F401



@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = Path(os.path.realpath(tmp_path))
    r = root / "demo"
    (r / "relay").mkdir(parents=True)
    git(r, "init", "-q", "-b", "main")
    (r / "relay" / "queue.yaml").write_text("rows: []\n")
    git(r, "add", ".")
    git(r, "commit", "-qm", "the queue")

    def to(state):
        if state == "out":
            rec = root / "hold" / "repos" / "demo"
            rec.mkdir(parents=True)
            git(root / "hold", "init", "-q", "-b", "main")
            git(r, "config", KEY, str(rec))
        elif state == "unset":
            (r / ".hygiene-allow").write_text("records: out\n")
            git(r, "add", ".hygiene-allow")
            git(r, "commit", "-qm", "declare")
        elif state == "broken":
            git(r, "config", KEY, str(root / "nowhere" / "demo"))
        records.reset()
        return r
    yield to
    records.reset()


def fx(seen):
    def ps():
        seen.append("ps")
        return ""

    def popen(*a, **k):
        seen.append("popen")
        raise AssertionError("no process of a run starts")
    return unattended.Fx(ps=ps, popen=popen, env=dict(os.environ), say=seen.append)


def test_rr5c_a6_the_line_names_the_state_and_the_key():
    said = unattended.RECORDS_REFUSAL.format(state="broken")
    assert records.KEY in said and "records state is broken " in said


@pytest.mark.parametrize("state", ["unset", "broken"])
def test_rr5c_a6_run_refuses_before_any_write_or_process(repo, state):
    r = repo(state)
    seen = []
    env = dict(os.environ)
    with pytest.raises(unattended.UnattendedError) as e:
        unattended.run(r, None, fx=fx(seen))
    assert str(e.value) == unattended.RECORDS_REFUSAL.format(state=state) and seen == []
    assert not unattended.runs_dir(env).exists()


@pytest.mark.parametrize("state", ["unset", "broken"])
def test_rr5c_a6_the_cli_says_one_line_exit_2(repo, state):
    r = repo(state)
    rc, out, err = run("unattended", "run", str(r))
    assert rc == 2 and out == ""
    assert err.strip().endswith(f"unattended run: {unattended.RECORDS_REFUSAL.format(state=state)}")
    assert len(err.strip().splitlines()) == 1


def test_u4_d1_out_goes_on_past_the_refusal(repo):
    """u4 D1: an `out` repo is not refused for its state; this one's records folder holds no
    queue, so the run stops at the queue's read, under that folder."""
    r = repo("out")
    seen = []
    with pytest.raises(unattended.UnattendedError) as e:
        unattended.run(r, None, fx=fx(seen))
    rec = os.path.realpath(r.parent / "hold" / "repos" / "demo")
    assert str(e.value) == f"queue: {rec}/relay/queue.yaml: FileNotFoundError"
    assert seen == ["ps"] and not unattended.runs_dir(dict(os.environ)).exists()


def test_rr5c_a6_own_goes_on_to_the_pins_refusals(repo):
    r = repo("own")
    seen = []
    with pytest.raises(unattended.UnattendedError) as e:
        unattended.run(r, None, fx=unattended.Fx(ps=lambda: seen.append("ps") or None,
                                                 env=dict(os.environ)))
    assert str(e.value).startswith("ps: ") and seen == ["ps"]
