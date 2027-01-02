"""Row 236 item 3 (n914): `gate run <worktree> --check` of a branch and `gate land --dry-run`
run the landing's settle on `<main>..<head>` first, by `agentik_runner.land.require_settle`. A
refusal queues nothing and exits as the landing would; an error of the screen says so and the
check is queued. Main checked on itself, a detached head and no settle.py behave as before; a
kept or open check answers as before. Every repo and queue is under the test's temp roots; the
runner is served in process with a fake machine (`gate.Fx`)."""
import os
import time

import pytest

from claude_session import gate, land

from test_hw1_gate_within import idle, jobs, queued_id
from test_nw5_check_proof import box, git, run  # noqa: F401  (box is a fixture)


def gate_on(b, path):
    """main lists `path` in its edit-gates, and the branch merges main."""
    (b.path / ".claude").mkdir(exist_ok=True)
    (b.path / ".claude" / "edit-gates").write_text(path + "\n")
    git(b.path, "add", ".claude/edit-gates")
    git(b.path, "commit", "-qm", "gate " + path)


def refused_branch(b):
    gate_on(b, "gated.txt")
    git(b.tree, "merge", "-q", "--no-edit", "main")
    return b.commit("gated.txt", "changed\n")


def spy(monkeypatch, effect=None):
    calls = []

    def fake(repo, tip, base, limit=None):
        calls.append((repo, tip, base))
        if effect is not None:
            raise effect
    monkeypatch.setattr(land, "screen_require", fake)
    return calls


def slow_settle(tmp_path, monkeypatch, limit):
    """A settle.py beside the runner that starts a child and outlives `limit`; the child's pid
    in `kid`."""
    kid = tmp_path / "kid"
    script = tmp_path / "settle.py"
    script.write_text("import subprocess, sys, time\n"
                      "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                      "open(%r, 'w').write(str(p.pid))\n"
                      "time.sleep(60)\n" % str(kid))
    monkeypatch.setattr(land._runner, "settle_script", lambda: str(script))
    monkeypatch.setattr(land, "SCREEN_LIMIT", limit)
    return kid


def gone(pid):
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


# ---- gate run <worktree> --check ------------------------------------------------------------

def test_a_refused_branch_queues_nothing_and_says_settles_lines(box):
    head = refused_branch(box)
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 1, (out, err)
    assert jobs(box) == [] and gate.entries(box.root) == [] and box.count() == 0
    assert "settle: refused: " in err and "gated.txt" in err
    assert out.splitlines()[-1] == ("gate run --check: red settle exit 1, nothing queued: "
                                    "the landing of work at %s would be refused" % head[:12])


def test_the_screen_is_the_landings_function_on_main_and_the_head(box, monkeypatch):
    calls = spy(monkeypatch)
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 0 and out.startswith("queued ") and box.count() == 1, err
    assert calls == [(str(box.tree.resolve()), box.sha, box.main())]


def test_the_screen_runs_the_landings_require_settle_in_its_child(box, tmp_path, monkeypatch):
    script = tmp_path / "settle.py"
    script.write_text("print('settle: accepted, no tree line')\n")
    monkeypatch.setattr(land._runner, "settle_script", lambda: str(script))
    why = land.check_screen(str(box.tree))
    assert why.startswith("settle exit 2: settle exited 0 and named no tree"), why


def test_a_settle_past_the_limit_is_ended_with_its_children_and_queues(box, tmp_path,
                                                                        monkeypatch):
    kid = slow_settle(tmp_path, monkeypatch, 1)
    began = time.monotonic()
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert time.monotonic() - began < 30
    assert rc == 0 and out.startswith("queued ") and box.count() == 1, (out, err)
    said = [ln for ln in err.splitlines() if "settle screen failed" in ln]
    assert said == ["gate run --check: the settle screen failed, so the check is queued and the "
                    "landing screens again: settle ran past 1 s, so it and its children were "
                    "ended"], err
    assert gone(int(kid.read_text()))


def test_the_limit_is_120_s_scaled_by_nothing(monkeypatch):
    monkeypatch.setenv("AGENTIK_TEST_TIME_FACTOR", "50")
    assert land.SCREEN_LIMIT == 120


@pytest.mark.parametrize("within,most", [("10", 9), ("1", 0)])
def test_under_within_the_screens_time_counts_and_an_id_is_printed(box, tmp_path, monkeypatch,
                                                                   within, most):
    idle(monkeypatch)
    slow_settle(tmp_path, monkeypatch, 1)
    waited = []
    real = gate.wait

    def wait(root, gid, **kw):
        waited.append(kw.get("timeout"))
        return real(root, gid, **kw)
    monkeypatch.setattr(gate, "wait", wait)
    rc, out, err = run("gate", "run", str(box.tree), "--check", "--within", within)
    assert rc == gate.QUEUED and queued_id(out), (out, err)
    assert len(waited) == 1 and waited[0] <= most, waited


def test_an_accepted_branch_is_queued_as_before(box):
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 0 and out.startswith("queued ") and box.count() == 1, err


@pytest.mark.parametrize("effect", [land.Red("settle", 2, "settle exit 2, so nothing is "
                                                "screened (fail closed):\nboom"),
                                    OSError("no such file")])
def test_an_error_of_the_screen_says_so_and_queues(box, monkeypatch, effect):
    spy(monkeypatch, effect)
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 0 and out.startswith("queued ") and box.count() == 1, err
    assert "gate run --check: the settle screen failed, so the check is queued and the " \
           "landing screens again: " in err


def test_main_on_itself_is_not_screened(box, monkeypatch):
    calls = spy(monkeypatch, AssertionError("screened"))
    rc, out, err = run("gate", "run", str(box.path), "--check")
    assert rc == 0 and out.startswith("queued ") and calls == [], err


def test_a_detached_head_is_not_screened(box, monkeypatch):
    refused_branch(box)
    git(box.tree, "checkout", "-q", "--detach")
    calls = spy(monkeypatch, AssertionError("screened"))
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 0 and out.startswith("queued ") and calls == [], err


def test_no_settle_beside_the_runner_is_not_screened(box, monkeypatch):
    refused_branch(box)
    monkeypatch.setattr(land._runner, "settle_script", lambda: None)
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 0 and out.startswith("queued ") and "settle" not in err, err


def test_a_kept_check_answers_as_before(box, monkeypatch):
    gid = box.check()
    gate_on(box, "new.txt")             # now main would refuse the branch's own file
    calls = spy(monkeypatch, AssertionError("screened"))
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert (rc, out.splitlines()[0], calls) == (0, f"kept {gid}", []), err


def test_an_open_check_answers_as_before(box, monkeypatch):
    idle(monkeypatch)
    rc, out, _ = run("gate", "run", str(box.tree), "--check")
    gid = queued_id(out)
    calls = spy(monkeypatch, AssertionError("screened"))
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 0 and out.startswith(f"open {gid} queued ") and calls == [], err


# ---- gate land --dry-run --------------------------------------------------------------------

def test_a_dry_run_of_a_refused_branch_is_red_settle(box):
    head = refused_branch(box)
    rc, out, err = box.land("--dry-run", sha=head)
    assert rc == 1, (out, err)
    assert out.splitlines()[-1] == "land scratch: red settle exit 1"
    assert "settle: refused: " in err and "gated.txt" in err and "check: would" not in out


def test_a_dry_run_of_an_accepted_branch_is_as_before(box):
    rc, out, err = box.land("--dry-run")
    assert rc == 0, (out, err)
    assert out.splitlines()[-2:] == ["check: would run its own (no record of this tree)",
                                     "land scratch: dry run, nothing queued"]


def test_a_dry_runs_screen_error_says_so_and_goes_on(box, monkeypatch):
    calls = spy(monkeypatch, land.Red("settle", 2, "settle exit 2:\nboom"))
    line = land.dry_check(box.root, str(box.path), str(box.tree), "work", box.sha, box.sha,
                          False, False)
    assert calls == [(str(box.path), box.sha, box.main())]
    assert line.startswith("check: would run its own")


def test_a_dry_runs_screen_refusal_raises_the_landings_red(box, monkeypatch):
    spy(monkeypatch, land.Red("settle", 1, "settle: refused: gated: x: y"))
    with pytest.raises(land.Red) as got:
        land.dry_check(box.root, str(box.path), str(box.tree), "work", box.sha, box.sha,
                       True, False)
    assert (got.value.step, got.value.code) == ("settle", 1)


# ---- review 1, O7 and O8: a repo not the suite, with a `stamp` rule, main moved on ---------

PARITY = {
    "no gates": (None, {"f": "x\n"}, {"g": "y\n"}, True),
    "main edits a gated file": ("shared.txt", {"f": "x\n"}, {"shared.txt": "main\n"}, True),
    "main gates a file and edits it": (None, {"f": "x\n"}, {".claude/edit-gates": "shared.txt\n",
                                                           "shared.txt": "main\n"}, True),
    "main renames a gated file": ("shared.txt", {"f": "x\n"},
                                  {"shared.txt": None, "moved.txt": "base\n"}, True),
    "the branch edits a gated file": ("shared.txt", {"shared.txt": "branch\n"}, {"g": "y\n"},
                                      False),
    "main gates the branch's file": (None, {"f": "x\n"}, {".claude/edit-gates": "f\n"}, False),
}


@pytest.mark.parametrize("case", list(PARITY))
def test_the_screen_refuses_what_a_stamping_landing_refuses_alone(tmp_path, monkeypatch, case):
    """The landing merges main and stamps before its settle; the screen reads the head as it is,
    and answers as the landing does in each case."""
    from test_land4_ready import Crate
    gated, work, moves, lands = PARITY[case]
    c = Crate(tmp_path)
    if gated:
        c.on_main({".claude/edit-gates": gated + "\n"}, "gate " + gated)
        c.git(c.tree, "merge", "-q", "--no-edit", "main")
    sha = c.work(work)
    c.on_main(moves)
    for name in ("HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL",
                 "GIT_CONFIG_NOSYSTEM"):
        monkeypatch.setenv(name, c.env[name])
    try:
        screened = land.check_screen(str(c.tree)) is None
    except land.Red as red:
        screened = False
        assert (red.step, red.code) == ("settle", 1)
    rc, out, err = c.land(sha)
    assert (screened, rc == 0) == (lands, lands), (out, err)
