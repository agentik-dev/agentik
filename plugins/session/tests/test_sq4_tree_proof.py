"""Packet sq4-tree-proof (hq design/36 item 12): `gate publish` takes a green check record of
main's head tree where no result proves main's head, bound to the head it checked; a merge of
that head is no proof (build 3, S1: review 2's ruling withdrew the merge form). Line 2 and line
3's last are red at 3ee0cf78
(alpha.193), where nothing reads a record; lines 3 to 8 are red proof at both; lines 9 to 11
are the pin's. Every record is a real `gate run <worktree> --check --fresh` job in the test's
temp state root (`Box`), a field is set by rewriting `check.json`, and the push goes to a bare
repo in the test's temp folder."""
import json
import os
import subprocess
import sys
import time

import pytest

from claude_session import gate, land, publish

from test_nw5_check_proof import RUNNER, Box, box, git, run   # noqa: F401  (box: the fixture)

MARKS = ("CLAUDE_SESSION_HELPER", "CLAUDE_SESSION_DEPTH", "RELAY_ROW", "CLAUDE_SESSION_PROFILE",
         gate.JOB_MARK)


@pytest.fixture
def pub(box, monkeypatch):
    """The box with `scratch.git` beside it as origin, main's upstream; a main sitting."""
    for name in MARKS:
        monkeypatch.delenv(name, raising=False)
    box.bare = box.tmp / "scratch.git"
    git(box.tmp, "clone", "-q", "--bare", str(box.path), str(box.bare))
    git(box.path, "remote", "add", "origin", str(box.bare))
    git(box.path, "fetch", "-q", "origin")
    git(box.path, "branch", "-q", "-u", "origin/main", "main")
    return box


def publish_(box, *flags):
    """`gate publish` in its own process, as a main sitting's shell starts it; a no-proof case
    with `--dry-run`, which reads the proof alone and queues no check (pp1 R2)."""
    p = subprocess.run([sys.executable, str(RUNNER), "gate", "publish", *flags, str(box.path)],
                       capture_output=True, text=True, cwd=str(box.tmp), env=dict(os.environ),
                       timeout=100)
    return p.returncode, p.stdout, p.stderr


def merge(box):
    """Main merges the branch by hand, no landing: S's parents main and the branch's head."""
    git(box.path, "merge", "-q", "--no-ff", "-m", "Merge work by hand", "work")
    return box.main()


def forward(box):
    git(box.path, "merge", "-q", "--ff-only", "work")
    return box.main()


def bare_main(box):
    return git(box.bare, "rev-parse", "refs/heads/main")


def pushed(box, s, out, err):
    return out == "publish scratch: ok %s, pushed to origin\n" % s and bare_main(box) == s


def red_proof(box, out, before):
    return out == "publish scratch: red proof exit 1\n" and bare_main(box) == before


def result(box, gid):
    return json.loads(gate.result_path(box.root, gid).read_text())


# 1 and 2. A green record of main's tree proves main's head where it is the record's head,
# and never that head's merge, though the tree is the same (build 3, S1; review 2, F1).

def test_p1_merge_a_green_record_never_proves_its_heads_merge(pub):
    pub.check()
    before, s = bare_main(pub), merge(pub)
    assert s != pub.sha
    assert git(pub.path, "rev-parse", s + "^{tree}") == git(pub.path, "rev-parse",
                                                           pub.sha + "^{tree}")
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


def test_p1_head_a_green_record_proves_its_head(pub):
    gid = pub.check()
    s = forward(pub)
    assert s == pub.sha
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err
    assert ("publish-step: proof: the check record %s of main's tree, main's head its "
            "checked head\n" % gid) in err


# 3. A newer red voids it; an older red voids nothing.

def test_p2_newest_a_newer_red_record_of_the_tree_in_another_worktree(pub):
    pub.check()
    side = pub.path / ".claude" / "worktrees" / "side"
    git(pub.path, "worktree", "add", "-q", "--detach", str(side), pub.sha)
    later = pub.check(side)
    pub.rewrite(later, exit=2)
    before, _ = bare_main(pub), forward(pub)
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


def test_p2_newest_a_newer_red_result_of_its_worktree(pub):
    pub.check()
    rc, _, _ = run("gate", "run", str(pub.tree), "--", "/bin/sh", "-c", "exit 3")
    before, _ = bare_main(pub), forward(pub)
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


def test_p2_newest_a_newer_red_make_check_of_the_main_checkout_on_s(pub):
    pub.check()
    before, s = bare_main(pub), forward(pub)
    pub.flag("red")
    rc, qout, _ = run("gate", "run", str(pub.path), "--", "make", "check")
    pub.flag("red", False)
    red = qout.split()[1]
    assert result(pub, red)["exit"] != 0 and result(pub, red)["head"] == s
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


def test_p2_newest_an_older_red_before_the_newest_green_voids_nothing(pub):
    pub.flag("red")
    old = pub.check()
    pub.flag("red", False)
    assert pub.record(old)["exit"] != 0
    gid = pub.check()
    s = forward(pub)
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err) and "the check record %s " % gid in err, err


def side_at(box, sha, name="side"):
    side = box.path / ".claude" / "worktrees" / name
    git(box.path, "worktree", "add", "-q", "--detach", str(side), sha)
    return side


def make_check(box, where, red=False):
    """A `make check` job in `where`, its result's id."""
    if red:
        box.flag("red")
    rc, qout, _ = run("gate", "run", str(where), "--", "make", "check")
    if red:
        box.flag("red", False)
    gid = qout.split()[1]
    assert (result(box, gid)["exit"] != 0) == red
    return gid


# Build 2, R5 (review 1, F2): a newer red `make check` of S's tree in a third worktree voids it.

def twin(box):
    """A commit of the branch head's tree on top of it: another head of S's tree."""
    return git(box.path, "commit-tree", box.sha + "^{tree}", "-p", box.sha, "-m", "twin")


def test_p2_newest_a_newer_red_make_check_of_the_tree_in_a_third_worktree(pub):
    pub.check()
    other = twin(pub)
    red = make_check(pub, side_at(pub, other), red=True)
    assert result(pub, red)["head"] == other
    before, s = bare_main(pub), forward(pub)
    assert s == pub.sha != other
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


# Build 2, R4 (review 1, F5): each branch of `main_red`.

def test_p2_newest_a_newer_red_check_job_of_the_main_checkout_with_no_record(pub):
    pub.check()
    before, s = bare_main(pub), forward(pub)
    pub.flag("red")
    red = pub.check(pub.path)
    pub.flag("red", False)
    assert result(pub, red)["exit"] != 0 and result(pub, red)["head"] == s
    assert gate.check_worktree(result(pub, red)["command"])
    (gate.entry_dir(pub.root, red) / "check.json").unlink()
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


@pytest.mark.parametrize("case", ["green_of_the_tree", "red_of_another_tree", "red_no_check"])
def test_p2_newest_a_newer_result_that_voids_nothing(pub, case):
    gid = pub.check()
    s = forward(pub)
    if case == "green_of_the_tree":
        make_check(pub, side_at(pub, pub.sha))
    elif case == "red_of_another_tree":
        side = side_at(pub, pub.sha)
        pub.commit("other.txt", "other\n", cwd=side)
        make_check(pub, side, red=True)
    else:
        rc, qout, _ = run("gate", "run", str(pub.path), "--", "/bin/sh", "-c", "exit 3")
        red = qout.split()[1]
        assert result(pub, red)["exit"] == 3 and result(pub, red)["head"] == s
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err) and "the check record %s " % gid in err, err


# Build 2, R1 (review 1, F1): a merge whose first parent is not inside the head, no proof.

def test_r1_ancestor_a_record_whose_main_is_not_in_its_head(pub):
    (pub.path / "new.txt").write_text("new\n")                # the branch's file, main's commit
    git(pub.path, "add", "new.txt")
    git(pub.path, "commit", "-qm", "main: the same file")
    m = pub.main()
    gid = pub.check()
    assert pub.record(gid)["main"] == m and pub.record(gid)["head"] == pub.sha
    assert subprocess.run(["git", "-C", str(pub.path), "merge-base", "--is-ancestor", m,
                           pub.sha]).returncode == 1
    before, s = bare_main(pub), merge(pub)
    assert git(pub.path, "rev-list", "--parents", "-n", "1", s).split()[1:] == [m, pub.sha]
    assert git(pub.path, "rev-parse", s + "^{tree}") == git(pub.path, "rev-parse",
                                                           pub.sha + "^{tree}")
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


# Build 2, R2 and R3 (review 1, F3 and F4), each alone, all else as line 1.

def test_r2_future_a_record_that_ended_after_now(pub):
    gid = pub.check()
    pub.rewrite(gid, ended=time.time() + 10 ** 7)
    before, _ = bare_main(pub), forward(pub)
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


def test_r3_result_a_green_record_whose_job_result_is_red(pub):
    gid = pub.check()
    assert pub.record(gid)["exit"] == 0
    gate.result_path(pub.root, gid).write_text(json.dumps({**result(pub, gid), "exit": 1}))
    before, _ = bare_main(pub), forward(pub)
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


# Build 3, S2 (review 2, F2): a newer red whose own `tree` is S's voids it, whatever its head.

def test_r5_tree_a_newer_red_of_the_tree_whose_head_is_no_object_here(pub):
    pub.check()
    red = make_check(pub, side_at(pub, pub.sha), red=True)
    gone = "1" * 40
    gate.result_path(pub.root, red).write_text(json.dumps({**result(pub, red), "head": gone}))
    assert subprocess.run(["git", "-C", str(pub.path), "cat-file", "-e", gone],
                          capture_output=True).returncode != 0
    before, s = bare_main(pub), forward(pub)
    assert result(pub, red)["tree"] == git(pub.path, "rev-parse", s + "^{tree}")
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


# 4 to 6. The record's form, its cut and its age.

@pytest.mark.parametrize("case", ["clean", "make_env", "env"])
def test_p1_form(pub, monkeypatch, case):
    gid = pub.check()
    if case == "clean":
        pub.rewrite(gid, clean=False)
    elif case == "make_env":
        gate.result_path(pub.root, gid).write_text(json.dumps(
            {**result(pub, gid), "make_env": ["MAKEFLAGS"]}))
    else:
        monkeypatch.setenv("SQ4_SET_AFTER_THE_CHECK", "later")
    before, _ = bare_main(pub), forward(pub)
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


def test_p1_cut(pub):
    gid = pub.check()
    pub.rewrite(gid, cut=gate.CUT_CALLER)
    assert pub.record(gid)["exit"] == 0
    before, _ = bare_main(pub), forward(pub)
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


def test_p1_age(pub):
    gid = pub.check()
    pub.rewrite(gid, ended=time.time() - land.check_config()[2] - 60)
    before, _ = bare_main(pub), forward(pub)
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


# 7 and 8. The head bound and one file.

@pytest.mark.parametrize("form", ["on_the_branch", "on_main"])
def test_p1_head_bound(pub, form):
    pub.check()
    before = bare_main(pub)
    if form == "on_the_branch":
        git(pub.tree, "commit", "-q", "--allow-empty", "-m", "work: empty")
        s = forward(pub)
        assert git(pub.path, "rev-list", "--parents", "-n", "1", s).split()[1:] == [pub.sha]
    else:
        git(pub.path, "commit", "-q", "--allow-empty", "-m", "main: empty")
        s = merge(pub)
    assert git(pub.path, "rev-parse", s + "^{tree}") == git(pub.path, "rev-parse",
                                                           pub.sha + "^{tree}")
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


def test_p1_one_file(pub):
    pub.commit("more.txt", "more\n", cwd=pub.path)
    gid = pub.check()
    assert pub.record(gid)["main"] == pub.main()
    before = bare_main(pub)
    s = merge(pub)
    assert git(pub.path, "rev-parse", s + "^{tree}") != git(pub.path, "rev-parse",
                                                           pub.sha + "^{tree}")
    rc, out, err = publish_(pub, "--dry-run")
    assert rc == 1 and red_proof(pub, out, before), err


# 9 to 11. Results first, and the pin's red.

def test_p3_landing(pub):
    gid = pub.check()
    rc, out, _ = pub.land()
    assert rc == 0 and out.endswith(", check %s\n" % gid)
    (lid, _), = [(n, d) for n, d in publish.results(pub.root)
                 if gate.land_branch(d.get("command"))]
    s = pub.main()
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err
    assert "publish-step: proof: the landing %s, main's head its merge\n" % lid in err


def test_p3_check_job(pub):
    pub.check()
    s = forward(pub)
    rc, qout, _ = run("gate", "run", str(pub.path), "--", "make", "check")
    cid = qout.split()[1]
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err), err
    assert "publish-step: proof: the check %s on %s\n" % (cid, s) in err


def test_p3_red(pub):
    before, s = bare_main(pub), forward(pub)
    rc, out, err = publish_(pub, "--dry-run")
    assert (rc, out) == (1, "publish scratch: red proof exit 1\n") and bare_main(pub) == before
    assert err == ("publish-step: no gate result proves %s checked green; on a clean main: "
                   "agentik session gate run %s -- make check, with none of MAKEFLAGS, MFLAGS, "
                   "GNUMAKEFLAGS, MAKEFILES set\n" % (s, os.path.realpath(pub.path)))
