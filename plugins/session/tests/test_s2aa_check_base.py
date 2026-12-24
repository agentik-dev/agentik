"""Row s2aa-gate-checkout, packet 4, part A: the base of a check (P4-2) and the empty comparison
that proves nothing (P4-3).

Where the checked sha is the commit main would be pinned at, or behind it, the check pins main at
the remote-tracking main where that is a proper ancestor of the sha, else at the sha's first
parent; a sha with neither is `red checkout exit 2` and no `make` runs. A record of a check in a
checkout whose `main` is its head, a descendant of it, or no commit proves nothing and clears no
red. Each case reads the `refs/heads/main` the recipe saw.

Every repository, queue, home, cache and virtualenv is made up, under the test's temp folder, as
in `test_s2aa_check_job.py`."""
import json
import os
import shutil
import stat
from pathlib import Path

import pytest

from claude_session import gate, land, publish
from test_nw5_check_proof import git
from test_pp1_publish_proof import here
from test_s2aa_check_job import ON, box, on, queued  # noqa: F401  (box, on: the fixtures)
from test_s2aa_runner_publish import fx, held_job, ready, unserved
from test_sq4_tree_proof import pub  # noqa: F401  (the fixture)

TOP = Path(__file__).resolve().parents[3]


def origin_main(pub):
    return git(pub.path, "rev-parse", "refs/remotes/origin/main")


def set_origin(pub, at):
    git(pub.path, "update-ref", "refs/remotes/origin/main", at)


def no_remote(pub):
    git(pub.path, "remote", "remove", "origin")


def in_job(pub, monkeypatch, s):
    """Publish's own check job of `s`, run here: `gate publish --in-job`, which publish's queue
    starts, with no remote for publish itself to read first."""
    gid = "20261219-010203-901"
    monkeypatch.setenv(gate.JOB_MARK, gid)
    return publish.check_job([str(pub.path), s], pub.root, gid), pub.out


def seen_main(pub):
    """The `refs/heads/main` the recipe saw."""
    return pub.said("revs")[1]


def publish_check(pub, capsys):
    gid, _ = held_job(pub, capsys)
    return gid


def parent(pub, rev, n=1):
    return git(pub.path, "rev-parse", "%s^%d" % (rev, n))


# ---- L1: P4-2, one test a row ------------------------------------------------------------------

def test_l1_publish_with_a_remote_main_behind_the_sha_pins_it(pub, capsys):
    s = ready(pub, ON, ("x.txt", "x\n"))
    behind = origin_main(pub)
    assert behind != s and git(pub.path, "merge-base", "--is-ancestor", behind, s) == ""
    gid = publish_check(pub, capsys)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert pub.said("revs") == [s, behind] and pub.record(gid)["main"] == behind


def test_l1_publish_with_no_remote_pins_the_first_parent(pub, monkeypatch):
    s = ready(pub, ON, ("x.txt", "x\n"))
    no_remote(pub)
    code, err = in_job(pub, monkeypatch, s)
    assert code == 0, err
    assert seen_main(pub) == parent(pub, s)


def test_l1_publish_with_a_remote_main_equal_to_the_sha_pins_the_first_parent(pub, monkeypatch):
    s = ready(pub, ON, ("x.txt", "x\n"))
    set_origin(pub, s)
    code, err = in_job(pub, monkeypatch, s)
    assert code == 0, err
    assert seen_main(pub) == parent(pub, s)


def test_l1_publish_with_a_remote_main_that_is_no_ancestor_pins_the_first_parent(pub, capsys):
    s = ready(pub, ON, ("x.txt", "x\n"))
    side = git(pub.path, "commit-tree", "-m", "side", git(pub.path, "rev-parse", s + "^{tree}"))
    set_origin(pub, side)
    gid = publish_check(pub, capsys)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert seen_main(pub) == parent(pub, s)


def test_l1_gate_run_check_by_hand_on_mains_commit(pub):
    s = ready(pub, ON, ("x.txt", "x\n"))
    behind = origin_main(pub)
    gid = pub.check(pub.path)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert pub.said("revs") == [s, behind] and pub.record(gid)["main"] == behind


def test_l1_a_main_that_moved_past_the_sha_while_the_job_waited(pub, monkeypatch):
    pub.key(ON)
    pub.join_main()
    sha = pub.sha
    behind = origin_main(pub)
    entry, _ = queued(pub, monkeypatch)
    assert entry["command"][-2] == sha
    git(pub.path, "merge", "-q", "--ff-only", "work")
    pub.commit("later.txt", "later\n", cwd=pub.path)
    assert git(pub.path, "merge-base", "--is-ancestor", sha, "main") == ""
    gate.serve(pub.root, fx())
    assert pub.result(entry["id"])["exit"] == 0, pub.log(entry["id"])
    assert pub.said("revs") == [sha, behind]


def test_l1_a_merge_commit_pins_its_first_parent(pub, monkeypatch):
    s = ready(pub, ON)                      # main's head is the merge of main into work
    assert len(git(pub.path, "rev-list", "--parents", "-n", "1", s).split()) == 3
    no_remote(pub)
    code, err = in_job(pub, monkeypatch, s)
    assert code == 0, err
    assert seen_main(pub) == parent(pub, s, 1) != parent(pub, s, 2)


def test_l1_a_sha_with_no_parent_and_no_remote_is_red_checkout_exit_2(on):
    root = git(on.path, "commit-tree", "-m", "alone", git(on.path, "rev-parse", "main^{tree}"))
    git(on.path, "update-ref", "refs/heads/main", root)
    assert git(on.path, "status", "--porcelain") == ""
    gid = on.check(on.path)
    assert on.result(gid)["exit"] == 2
    assert "check: red checkout exit 2: " in on.log(gid) and root in on.log(gid)
    assert on.count() == 0 and on.folders() == []


def test_l1_a_landings_own_main_is_unchanged(on):
    """A landing and a batch-merge give their own pinned main: `check_commit` with a main that is
    no descendant of the sha keeps it."""
    assert land.check_base(str(on.path / ".git"), on.sha, on.main()) == on.main()


# ---- L2: this repository's check-affected over two components ------------------------------------

def two_components(pub):
    """`scripts/check-affected` and its `importlock.py`, two components; `two` breaks where its
    folder holds `broken`."""
    scripts = pub.tree / "scripts"
    scripts.mkdir()
    for name in ("check-affected", "importlock.py"):
        shutil.copy2(TOP / "scripts" / name, scripts / name)
        (scripts / name).chmod(stat.S_IRWXU)
    (pub.tree / "components.tsv").write_text("# name\tprefix\tsource\ncommons\tone\tx\n"
                                             "runner\ttwo\ty\n")
    (pub.tree / "depends.tsv").write_text("# name\tdepends on\ncommons\nrunner\n")
    for name in ("one", "two"):
        (pub.tree / name).mkdir()
        (pub.tree / name / "Makefile").write_text(
            "check:\n\t@echo %s >> %s/ran\n\t@test ! -e broken\n" % (name, pub.out))
    text = (pub.tree / "Makefile").read_text().replace(
        "check:\n", "check:\n\t@/usr/bin/python3 scripts/check-affected --run\n", 1)
    (pub.tree / "Makefile").write_text(text)
    git(pub.tree, "add", "scripts", "components.tsv", "depends.tsv", "one", "two", "Makefile")
    git(pub.tree, "commit", "-qm", "work: two components")


def test_l2_a_commit_that_breaks_one_component_is_red(pub, capsys):
    pub.key(ON)
    two_components(pub)
    pub.join_main()
    git(pub.path, "merge", "-q", "--ff-only", "work")
    git(pub.path, "push", "-q", "origin", "main")
    git(pub.path, "fetch", "-q", "origin")
    pub.sha = pub.commit("two/broken", "x\n")
    git(pub.path, "merge", "-q", "--ff-only", "work")
    s = pub.main()
    assert s == pub.sha
    gid = publish_check(pub, capsys)
    assert pub.result(gid)["exit"] != 0, pub.log(gid)
    assert (pub.out / "ran").read_text().split() == ["two"]


# ---- L3: P4-3, an empty comparison proves nothing ------------------------------------------------

def green_by_hand(pub):
    s = ready(pub, ON, ("x.txt", "x\n"))
    gid = pub.check(pub.path)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    return s, gid


@pytest.mark.parametrize("main", ["head", "descendant", "unreadable", "no commit"])
def test_l3_record_proves_refuses_an_empty_comparison(pub, capsys, main):
    s, gid = green_by_hand(pub)
    assert publish.proof(pub.root, str(pub.path), "scratch", s), pub.log(gid)
    later = git(pub.path, "commit-tree", "-p", s, "-m", "later",
                git(pub.path, "rev-parse", s + "^{tree}"))
    pub.rewrite(gid, main={"head": s, "descendant": later, "unreadable": "f" * 40,
                           "no commit": None}[main])
    capsys.readouterr()
    assert publish.proof(pub.root, str(pub.path), "scratch", s) is None
    assert "proof: %s compares %s with nothing: " % (gid, s[:12]) in capsys.readouterr().err


@pytest.mark.parametrize("main", ["head", "descendant", "unreadable"])
def test_l3_kept_check_refuses_an_empty_comparison(on, main):
    gid = on.check()
    assert on.kept(main=False) == (gid, "")
    later = git(on.path, "commit-tree", "-p", on.sha, "-m", "later",
                git(on.path, "rev-parse", on.sha + "^{tree}"))
    on.rewrite(gid, main={"head": on.sha, "descendant": later, "unreadable": "f" * 40}[main])
    kept, why = on.kept(main=False)
    assert kept is None and why.startswith("%s compares %s with nothing" % (gid, on.sha[:12]))


def test_l3_a_red_of_the_sha_stands_after_it(pub, capsys):
    s = ready(pub, ON, ("x.txt", "x\n"))
    pub.hook("exit 3")
    red = publish_check(pub, capsys)
    (pub.out / "hook").unlink()
    green = pub.check(pub.path)
    pub.rewrite(green, main=s)
    rc, out, err = here(capsys, str(pub.path))
    assert (rc, out) == (1, "publish scratch: red proof exit 1\n") and red in err, err
    assert json.loads(Path(gate.result_path(pub.root, green)).read_text())["exit"] == 0
