"""Packet pp1-publish-proof: `gate publish`'s proof of a merge (R1, NICE n461) and the check it
queues where nothing proves main's head (R2, NICE n249). R1: a check record proves S where its
head is S, or a commit of S's tree whose parents are S's, in order, so `make check` reads its
first-parent line as S's; a branch head's record never proves its `--no-ff` merge (sq4 review 2,
F1). R2: with no proof, a `make check` of S in a detached worktree, removed after, is queued,
the line `held proof: queued <id>`, exit 1; a second publish takes its record. Each record is a
real gate job in the test's temp state root, run by the gate's made-up runner (`box`'s
`spawn_serve`); each push goes to a bare repo in the test's temp folder."""
import json
import os
import subprocess
import sys

import pytest

from claude_session import cli, gate, publish

from test_nw5_check_proof import RUNNER, box, git, run   # noqa: F401  (box: the fixture)
from test_sq4_tree_proof import bare_main, forward, merge, pub, pushed, side_at  # noqa: F401


def publish_(box, *flags):
    """`gate publish` in its own process, as a main sitting's shell starts it."""
    p = subprocess.run([sys.executable, str(RUNNER), "gate", "publish", *flags, str(box.path)],
                       capture_output=True, text=True, cwd=str(box.tmp), env=dict(os.environ),
                       timeout=100)
    return p.returncode, p.stdout, p.stderr


def here(capsys, *flags):
    """`gate publish` in this process, so its job runs on the made-up runner at once."""
    capsys.readouterr()
    try:
        rc = cli.main(["gate", "publish", *flags])
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    got = capsys.readouterr()
    return rc, got.out, got.err


def red_proof(box, out, before):
    return out == "publish scratch: red proof exit 1\n" and bare_main(box) == before


def parents(box, sha):
    return git(box.path, "rev-list", "--parents", "-n", "1", sha).split()[1:]


def tree(box, sha):
    return git(box.path, "rev-parse", sha + "^{tree}")


# R1 (n461). A record of a merge with main's first-parent line, as the merge has it, proves it.

def test_r1_a_record_of_s_tree_and_parents_proves_the_hand_merge(pub):
    m = pub.main()
    side = side_at(pub, m)
    git(side, "merge", "-q", "--no-ff", "-m", "Merge work: the checked merge", "work")
    x = git(side, "rev-parse", "HEAD")
    gid = pub.check(side)
    assert pub.record(gid)["head"] == x
    s = merge(pub)
    assert s != x and parents(pub, s) == parents(pub, x) == [m, pub.sha]
    assert tree(pub, s) == tree(pub, x)
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err
    assert ("publish-step: proof: the check record %s of main's tree, main's head of its "
            "checked head's tree and parents\n" % gid) in err


def test_r1_f1_a_branch_heads_record_never_proves_its_merge(pub):
    """sq4 review 2, F1's shape: main moves, the branch takes main in, main merges the branch
    with `--no-ff`; S has H's tree and M is inside H, but S's first-parent line is not H's."""
    pub.commit("main.txt", "main\n", cwd=pub.path)
    m = pub.main()
    git(pub.tree, "merge", "-q", "--no-edit", "main")
    h = git(pub.tree, "rev-parse", "HEAD")
    gid = pub.check()
    assert pub.record(gid)["head"] == h
    assert subprocess.run(["git", "-C", str(pub.path), "merge-base", "--is-ancestor", m,
                           h]).returncode == 0
    before, s = bare_main(pub), merge(pub)
    assert parents(pub, s) == [m, h] and tree(pub, s) == tree(pub, h)
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


@pytest.mark.parametrize("form", ["one_parent", "parents_swapped"])
def test_r1_a_commit_of_s_tree_with_other_parents_proves_nothing(pub, form):
    m = pub.main()
    s_parents = ["-p", pub.sha] if form == "one_parent" else ["-p", pub.sha, "-p", m]
    x = git(pub.path, "commit-tree", pub.sha + "^{tree}", *s_parents, "-m", "twin")
    side = side_at(pub, x)
    gid = pub.check(side)
    assert pub.record(gid)["head"] == x
    before, s = bare_main(pub), merge(pub)
    assert tree(pub, s) == tree(pub, x) and parents(pub, s) != parents(pub, x)
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


def test_r1_a_fast_forward_of_a_checked_head_still_publishes(pub):
    gid = pub.check()
    s = forward(pub)
    assert s == pub.sha
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err
    assert ("the check record %s of main's tree, main's head its checked head\n" % gid) in err


# R2 (n249). With no proof, the check is queued in a detached worktree of S, removed after.

def held(box, out):
    words = out.split()
    assert out == "publish scratch: held proof: queued %s\n" % words[-1], out
    return words[-1]


def worktrees(box):
    return git(box.path, "worktree", "list", "--porcelain")


def test_r2_no_proof_queues_the_check_then_the_second_publish_pushes(pub, capsys):
    s, before = forward(pub), bare_main(pub)
    rc, out, err = here(capsys, str(pub.path))
    gid = held(pub, out)
    assert rc == 1 and bare_main(pub) == before, err
    e = json.loads(gate.result_path(pub.root, gid).read_text())
    assert e["exit"] == 0 and gate.publish_check(e["command"]) == (str(pub.path), s)
    assert e["make_env"] == []
    rec = pub.record(gid)
    assert rec["head"] == s and rec["exit"] == 0 and rec["clean"] is True
    where = rec["worktree"]
    assert os.path.basename(where).startswith("publish-check-")
    assert not os.path.exists(where) and where not in worktrees(pub)
    assert pub.count() == 1
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err
    assert "the check record %s of main's tree" % gid in err
    assert pub.count() == 1


def test_r2_an_open_job_is_not_queued_twice(pub, capsys, monkeypatch):
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    forward(pub)
    rc, out, err = here(capsys, str(pub.path))
    gid = held(pub, out)
    rc2, out2, err2 = here(capsys, str(pub.path))
    assert (rc, rc2) == (1, 1) and held(pub, out2) == gid, err2
    assert [e["id"] for e in gate.entries(pub.root)] == [gid]


def test_r2_a_red_job_is_red_proof_and_queues_nothing_more(pub, capsys):
    before = bare_main(pub)
    forward(pub)
    pub.flag("red")
    rc, out, err = here(capsys, str(pub.path))
    pub.flag("red", False)
    gid = held(pub, out)
    assert rc == 1 and json.loads(gate.result_path(pub.root, gid).read_text())["exit"] != 0
    rc, out, err = here(capsys, str(pub.path))
    assert rc == 1 and red_proof(pub, out, before), err
    assert gid in err and pub.count() == 1 and gate.entries(pub.root) == []


def test_r2_dry_run_queues_nothing(pub, capsys):
    before = bare_main(pub)
    forward(pub)
    rc, out, err = here(capsys, "--dry-run", str(pub.path))
    assert rc == 1 and red_proof(pub, out, before), err
    assert pub.count() == 0 and gate.entries(pub.root) == []
    assert list(publish.results(pub.root)) == []


def test_r2_in_job_outside_a_job_is_refused(pub, capsys):
    s = forward(pub)
    rc, out, err = here(capsys, "--in-job", str(pub.path), s)
    assert rc == 2 and pub.count() == 0, err


def test_r2_the_job_reads_as_a_make_check():
    cmd = [*gate.self_argv(), *gate.PUBLISH_CHECK, "/x/repo", "a" * 40]
    assert gate.publish_check(cmd) == ("/x/repo", "a" * 40)
    assert gate.command_kind(cmd) == "make check" and gate._check_like(cmd)
    assert gate.publish_check([*gate.self_argv(), *gate.PUBLISH_CHECK, "/x/repo"]) is None
    assert gate.publish_check(["gate", "publish", "--in-job", "/x/repo", "a" * 40]) is None


# Review 1, F1. A check that was dropped, cut or never ran is no proof and no red: the next
# publish queues S's check again. Only a check that ran and failed is `red proof`.

def test_f1_a_cancelled_unrun_check_is_queued_again(pub, capsys, monkeypatch):
    s, before = forward(pub), bare_main(pub)
    real = gate.spawn_serve
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    rc, out, err = here(capsys, str(pub.path))
    gid = held(pub, out)
    gate.cancel(pub.root, gid)
    monkeypatch.setattr(gate, "spawn_serve", real)
    gate.spawn_serve(pub.root)                          # the made-up runner closes it unrun
    res = json.loads(gate.result_path(pub.root, gid).read_text())
    assert (res["exit"], res["cut"], pub.count()) == (130, gate.CUT_CALLER, 0), res
    rc, out, err = here(capsys, str(pub.path))
    again = held(pub, out)
    assert rc == 1 and again != gid and bare_main(pub) == before, err
    assert pub.count() == 1 and pub.record(again)["exit"] == 0
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err


@pytest.mark.parametrize("case", ["wall cut", "runner died", "no make run"])
def test_f1_a_cut_or_unrun_check_is_no_red(pub, capsys, case):
    s, before = forward(pub), bare_main(pub)
    pub.flag("red")
    rc, out, err = here(capsys, str(pub.path))
    pub.flag("red", False)
    gid = held(pub, out)
    path, rec = gate.result_path(pub.root, gid), pub.record(gid)
    res = json.loads(path.read_text())
    check = gate.entry_dir(pub.root, gid) / "check.json"
    if case == "wall cut":                              # run_check's record of a cut, as written
        res.update(exit=124, cut=gate.CUT_WALL)
        rec.update(exit=124, cut=gate.CUT_WALL)
    elif case == "runner died":                         # the record's end never written
        res.update(exit=125, cut=gate.CUT_DIED)
        rec.update(exit=None, ended=None)
    if case == "no make run":                           # `worktree add` failed: no record
        res.update(exit=1)
        check.unlink()
    else:
        check.write_text(json.dumps(rec))
    path.write_text(json.dumps(res))
    rc, out, err = here(capsys, str(pub.path))
    again = held(pub, out)
    assert rc == 1 and again != gid and bare_main(pub) == before, err
    assert pub.count() == 2 and pub.record(again)["exit"] == 0
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err


# s2-gate-graft-advice R7: a check record written before the rule set GIT_ADVICE proves a publish.

@pytest.mark.parametrize("lost", [("GIT_ADVICE",),
                                  ("GIT_ADVICE", "GIT_NO_REPLACE_OBJECTS", "GIT_GRAFT_FILE")])
def test_r7_a_record_without_the_advice_name_still_proves(pub, lost):
    gid = pub.check()
    rec = pub.record(gid)
    pub.rewrite(gid, env={k: v for k, v in rec["env"].items() if k not in lost})
    s = forward(pub)
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err
    assert ("the check record %s of main's tree, main's head its checked head\n" % gid) in err
