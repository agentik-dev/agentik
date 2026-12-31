"""Row s2aa-gate-checkout, item 1.4b: what a publish proves covers every unpublished commit.

In a repository whose `make check` selects components (`components.tsv`, `depends.tsv` and
`scripts/check-affected`), a check of main's commit completes each component changed over the
remote's own main to that commit (G1), or every one where that commit cannot be the base (G2); the
trees, the reason and the components completed are kept with it (G3); one that did not finish is not
among them (G4); a proof with none of these is taken where it was a whole check alone (G5). Each
case runs with the check in a checkout of the commit (`gate.checkout: commit`) and in place.

Every repository, remote, queue, home, cache and store is made up, under the test's temp folder, as
in `test_s2aa_check_base.py`."""
import contextlib
import json
import os
import shutil
import signal
import sqlite3
import stat
import subprocess
from pathlib import Path

import pytest

from agentik_core import state_db
from claude_session import gate, land, publish
from test_nw5_check_proof import git, run
from test_pp1_publish_proof import here
from test_s2aa_check_base import in_job, no_remote, origin_main, set_origin
from test_s2aa_check_job import ON, box, on  # noqa: F401  (the fixtures)
from test_s2aa_runner_publish import held_job
from test_sq4_tree_proof import bare_main, forward, pub, publish_  # noqa: F401  (the fixture)

TOP = Path(__file__).resolve().parents[3]
ALL = ["commons", "runner", "relay"]
FIELDS = {"base_tree", "head_tree", "selection_reason", "completed_components"}
FORMS = pytest.mark.parametrize("key", [ON, None], ids=["checkout", "in-place"])


def components(pub, key):
    local_components(pub, key)
    published(pub)


def local_components(pub, key):
    """main holds three components: `runner` depends on `commons`, `relay` on none.
    Each one's check writes its name and is red where its folder holds `broken`."""
    if key:
        pub.key(key)
    scripts = pub.tree / "scripts"
    scripts.mkdir()
    for name in ("check-affected", "importlock.py"):
        shutil.copy2(TOP / "scripts" / name, scripts / name)
        (scripts / name).chmod(stat.S_IRWXU)
    (pub.tree / ".gitignore").write_text(".claude/worktrees/\n.venv\n.venv-floor\n__pycache__\n")
    (pub.tree / "components.tsv").write_text(
        "# name\tprefix\tsource\ncommons\tone\tx\nrunner\ttwo\ty\nrelay\tthree\tz\n")
    (pub.tree / "depends.tsv").write_text("# name\tdepends on\ncommons\nrunner\tcommons\nrelay\n")
    for name, prefix in zip(ALL, ("one", "two", "three")):
        (pub.tree / prefix).mkdir()
        (pub.tree / prefix / "Makefile").write_text(
            "check:\n\t@echo %s >> %s/ran\n\t@pwd >> %s/cwd\n\t@test ! -e broken\n"
            % (name, pub.out, pub.out))
    text = (pub.tree / "Makefile").read_text()
    (pub.tree / "Makefile").write_text(text.replace(
        "\nhygiene:\n", "\n\t@/usr/bin/python3 scripts/check-affected --run\nhygiene:\n", 1))
    git(pub.tree, "add", "scripts", "components.tsv", "depends.tsv", "one", "two", "three",
        "Makefile", ".gitignore")
    git(pub.tree, "commit", "-qm", "work: three components")
    pub.join_main()
    forward(pub)


def published(pub):
    git(pub.path, "push", "-q", "origin", "main")
    git(pub.path, "fetch", "-q", "origin")
    assert origin_main(pub) == pub.main()


def change(pub, *paths):
    """One commit of main for each path; main's head S."""
    for rel in paths:
        pub.sha = pub.commit(rel, "x\n")
    return forward(pub)


def ran(pub):
    """The components whose checks ran since the last look."""
    path = pub.out / "ran"
    got = path.read_text().split() if path.exists() else []
    if got:
        path.unlink()
    return got


def tree(pub, rev):
    return git(pub.path, "rev-parse", rev + "^{tree}")


def side(pub):
    return git(pub.path, "commit-tree", "-m", "side", tree(pub, "main"))


def proved(pub):
    return publish.proof(pub.root, str(pub.path), "scratch", pub.main())


def fields(doc):
    return {k: doc[k] for k in FIELDS if k in doc}


def strip(pub, gid):
    """The job as this change's parent wrote it: none of the fields, in either file."""
    for path in (gate.entry_dir(pub.root, gid) / "check.json", gate.result_path(pub.root, gid)):
        doc = json.loads(path.read_text())
        path.write_text(json.dumps({k: v for k, v in doc.items() if k not in FIELDS}))


def land_(pub, rel):
    """One landing of a commit of `rel`, by `gate land`; its job's id. A landing before it took
    the branch and its worktree away."""
    if not pub.tree.exists():
        git(pub.path, "worktree", "add", "-q", "-B", "work", str(pub.tree), "main")
    pub.sha = pub.commit(rel, "x\n")
    rc, out, err = pub.land()
    assert rc == 0, out + err
    return err.split()[1]


@pytest.mark.parametrize("branch", [False, True])
def test_component_directory_checks_are_local(pub, branch):
    components(pub, None)
    if branch:
        pub.sha = pub.commit("root.txt", "x")
    root = pub.tree if branch else pub.path
    part = root / "two"
    gid = pub.check(part)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert pub.said("cwd") == [str(part.resolve())]
    assert ran(pub) == ["runner"]
    assert fields(pub.record(gid)) == {}
    assert land.kept_for_run(pub.root, str(part)) == (gid, "")
    assert land.kept_for_run(pub.root, str(root))[0] is None
    assert pub.kept()[0] is None
    if branch:
        forward(pub)
    assert proved(pub) is None
    # Before coverage and explicit scope, a branch changing a root file appeared
    # to select every component. A surviving subdirectory still proves no root.
    unmark(pub, gid)
    assert proved(pub) is None
    whole = pub.check(pub.path)
    assert pub.result(whole)["exit"] == 0, pub.log(whole)
    assert ran(pub) == ALL
    assert proved(pub)


def unmark(box, gid):
    rec = box.record(gid)
    rec.pop("subdirectory", None)
    (gate.entry_dir(box.root, gid) / "check.json").write_text(json.dumps(rec))


def forbid_push(monkeypatch):
    """Intercept the push at publish's boundary, leaving the runner exports intact."""
    class NoPush:
        def __getattr__(self, name):
            return getattr(land, name)

        def run(self, *args, **kwargs):
            pytest.fail("unexpected push")

    monkeypatch.setattr(publish, "remote_of", lambda repo: "origin")
    monkeypatch.setattr(publish, "land", NoPush())


def test_legacy_component_after_move(box, monkeypatch):
    local_components(box, None)
    box.sha = box.commit("root.txt", "x")
    part = box.tree / "two"
    gid = box.check(part)
    assert ran(box) == ["runner"] and box.result(gid)["exit"] == 0
    assert land.kept_for_run(box.root, str(part)) == (gid, "")
    s = forward(box)
    box.rewrite(gid, subdirectory=False)
    assert proved(box) is None  # a surviving component contradicts a root marker
    unmark(box, gid)
    assert proved(box) is None
    git(box.path, "worktree", "move", str(box.tree), str(box.tmp / "moved"))
    assert not part.exists()
    assert publish.record_proves(box.root, str(box.path), s) is None
    assert proved(box) is None

    # No remote. Observe both decisions without running another job or pushing.
    forbid_push(monkeypatch)
    monkeypatch.setattr(gate, "spawn_serve", lambda root: False)
    assert publish.turn(str(box.path), box.root, dry=True) == (
        "publish scratch: red proof exit 1", 1)
    assert gate.entries(box.root) == []
    line, code = publish.turn(str(box.path), box.root)
    entry, = gate.entries(box.root)
    assert (line, code) == ("publish scratch: held proof: queued " + entry["id"], 1)
    assert gate.publish_check(entry["command"]) == (str(box.path), s)


def test_root_scope_before_and_after_move(box, monkeypatch):
    gid = box.check()
    s = forward(box)
    assert proved(box)
    marked = box.record(gid)
    unmark(box, gid)
    assert proved(box)
    assert land.kept_for_run(box.root, str(box.tree)) == (gid, "")
    run_process = subprocess.run
    lookups = []

    def no_prefix(argv, *args, **kw):
        if argv[0] == "git" and "--show-prefix" in argv:
            lookups.append(kw["cwd"])
            return subprocess.CompletedProcess(argv, 1, "", "")
        return run_process(argv, *args, **kw)

    with monkeypatch.context() as m:
        m.setattr(subprocess, "run", no_prefix)
        assert proved(box) is None
        assert str(box.tree) in lookups
    for value in (None, 0, 1, "", "false", [], {}):
        box.rewrite(gid, subdirectory=value)
        assert proved(box) is None, value
        assert land.kept_for_run(box.root, str(box.tree))[0] is None, value
    unmark(box, gid)
    git(box.path, "worktree", "move", str(box.tree), str(box.tmp / "moved"))
    assert proved(box) is None
    assert marked["subdirectory"] is False
    box.rewrite(gid, subdirectory=False)
    assert publish.record_proves(box.root, str(box.path), s) and proved(box)
    unmark(box, gid)
    git(box.path, "init", "-q", str(box.tree))
    assert proved(box) is None  # a different repository reused the path


def test_legacy_detached_publish_requires_its_own_result(box, monkeypatch):
    s = forward(box)
    forbid_push(monkeypatch)
    line, code = publish.turn(str(box.path), box.root)
    gid = line.split()[-1]
    assert code == 1 and "held proof: queued" in line
    doc = box.result(gid)
    assert doc["exit"] == 0, box.log(gid)
    path = gate.result_path(box.root, gid)
    where = box.record(gid)["worktree"]
    assert not os.path.exists(where) and proved(box)
    unmark(box, gid)
    assert proved(box)
    path.unlink()
    assert proved(box) is None
    cmd = doc["command"]
    for bad in ({"id": gid + "1"}, {"repo": str(box.tree)}, {"key": "wrong"},
                {"head": "a" * 40}, {"command": [*cmd[:-1], "a" * 40]},
                {"command": [*cmd[:-2], str(box.tree), s]}, {"command": cmd[5:]},
                {"command": [*gate.self_argv(), *gate.CHECK_JOB, where], "repo": where}):
        path.write_text(json.dumps({**doc, **bad}))
        assert proved(box) is None, bad


def test_newer_red_without_scope_never_revives_an_older_green(box):
    forward(box)
    box.check(box.path)
    assert proved(box)
    later = box.check()
    unmark(box, later)
    box.rewrite(later, exit=2)
    git(box.path, "worktree", "move", str(box.tree), str(box.tmp / "moved"))
    assert proved(box) is None


def test_component_directory_failure_and_commit_mode(pub):
    components(pub, None)
    change(pub, "two/broken")
    part = pub.path / "two"
    gid = pub.check(part)
    assert pub.result(gid)["exit"] == pub.record(gid)["exit"] == 2
    assert pub.said("cwd") == [str(part.resolve())]
    pub.key(ON)
    rc, _, err = run("gate", "run", str(part), "--check")
    assert rc == 2 and "name the top" in err


# ---- G1: every component changed since the remote's main -----------------------------------------

@FORMS
def test_g1_two_unpublished_landings_select_both_components(pub, capsys, key):
    components(pub, key)
    base = origin_main(pub)
    s = change(pub, "two/a", "three/b")
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert ran(pub) == ["runner", "relay"]
    assert pub.record(gid)["completed_components"] == ["runner", "relay"]
    assert pub.record(gid)["base_tree"] == tree(pub, base)
    rc, out, err = publish_(pub)
    assert (rc, out) == (0, "publish scratch: ok %s, pushed to origin\n" % s), err
    assert bare_main(pub) == s and ran(pub) == []


@FORMS
def test_g1_a_dependent_of_the_first_landings_component_is_selected(pub, capsys, key):
    components(pub, key)
    change(pub, "one/a", "three/b")
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert ran(pub) == ALL


@FORMS
def test_g1_the_retry_by_hand_selects_both(pub, capsys, key):
    """The line a red check gives is run on main, and its green proves main's head."""
    components(pub, key)
    s = change(pub, "two/a", "three/b")
    pub.hook("exit 3")
    red, _ = held_job(pub, capsys)
    (pub.out / "hook").unlink()
    assert pub.result(red)["exit"] != 0 and ran(pub) == []
    rc, out, err = here(capsys, str(pub.path))
    assert (rc, out) == (1, "publish scratch: red proof exit 1\n")
    assert "agentik session gate run %s --check" % pub.path in err, err
    gid = pub.check(pub.path)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert ran(pub) == ["runner", "relay"]
    rc, out, err = publish_(pub)
    assert (rc, out) == (0, "publish scratch: ok %s, pushed to origin\n" % s), err


@FORMS
def test_g1_a_component_the_first_landing_broke_is_red(pub, capsys, key):
    components(pub, key)
    change(pub, "two/broken", "three/b")
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] != 0 and ran(pub) == ["runner"]


@FORMS
def test_g1_one_landing_proves_itself_and_the_second_not_the_first(pub, capsys, key):
    components(pub, key)
    first = land_(pub, "two/a")
    assert ran(pub) == ["runner"]
    assert proved(pub) == "the landing %s, main's head its merge" % first
    second = land_(pub, "three/b")
    assert ran(pub) == ["relay"]
    capsys.readouterr()
    assert proved(pub) is None
    err = capsys.readouterr().err
    assert "proof: %s is not taken: it completed no check of runner" % second in err, err
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] == 0 and ran(pub) == ["runner", "relay"]


@FORMS
def test_g1_a_landing_that_took_a_kept_check_is_read_through_it(pub, key):
    components(pub, key)
    pub.sha = pub.commit("two/a", "x\n")
    kept = pub.check()
    rc, out, err = pub.land()
    assert rc == 0 and ", check " + kept in out, out + err
    assert proved(pub) == "the landing %s, main's head its merge" % err.split()[1]
    pub.rewrite(kept, completed_components=[])
    assert proved(pub) is None


def test_g1_a_batch_merge_is_held_to_the_same(pub, monkeypatch, capsys):
    components(pub, None)
    old = origin_main(pub)
    land_(pub, "two/a")
    published(pub)
    gid = land_(pub, "three/b")
    monkeypatch.setattr(publish, "landing_proves", lambda *a: False)
    monkeypatch.setattr(publish, "train_proves", lambda doc, *a: doc["id"] == gid)
    assert proved(pub) == "the train %s, main's head its last merge" % gid
    set_origin(pub, old)
    capsys.readouterr()
    assert proved(pub) is None
    assert "%s is not taken: it completed no check of runner" % gid in capsys.readouterr().err


# ---- G2: no such base, so every component --------------------------------------------------------

@FORMS
@pytest.mark.parametrize("case", ["no remote", "absent", "unreadable", "no ancestor"])
def test_g2_every_component_where_the_base_is_none(pub, monkeypatch, key, case):
    components(pub, key)
    s = change(pub, "three/b")
    if case == "no remote":
        no_remote(pub)
    elif case == "absent":
        git(pub.path, "update-ref", "-d", "refs/remotes/origin/main")
    elif case == "unreadable":
        (pub.path / ".git" / "refs" / "remotes" / "origin" / "main").write_text("f" * 40 + "\n")
    else:
        set_origin(pub, side(pub))
    code, _ = in_job(pub, monkeypatch, s)
    assert code == 0 and set(ran(pub)) == set(ALL)


@FORMS
def test_g2_its_record_names_no_base_and_proves_the_head(pub, capsys, key):
    components(pub, key)
    s = change(pub, "three/b")
    git(pub.path, "update-ref", "-d", "refs/remotes/origin/main")
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert sorted(ran(pub)) == sorted(ALL)      # each once
    rec = pub.record(gid)
    assert rec["base_tree"] is None and rec["head_tree"] == tree(pub, s)
    assert sorted(rec["completed_components"]) == sorted(ALL)
    assert rec["selection_reason"].startswith("every component: refs/remotes/origin/main ")
    assert proved(pub)


@FORMS
def test_g2_a_check_over_less_is_not_taken_where_the_base_is_none(pub, capsys, key):
    components(pub, key)
    change(pub, "three/b")
    held_job(pub, capsys)
    assert proved(pub)
    set_origin(pub, side(pub))
    assert proved(pub) is None
    ran(pub)
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] == 0 and sorted(ran(pub)) == sorted(ALL)
    assert proved(pub)


# ---- G3: kept with the check, and taken where it covers ------------------------------------------

@FORMS
def test_g3_the_record_and_the_result_hold_the_four(pub, capsys, key):
    components(pub, key)
    base = origin_main(pub)
    s = change(pub, "two/a", "three/b")
    gid, _ = held_job(pub, capsys)
    want = {"base_tree": tree(pub, base), "head_tree": tree(pub, s),
            "completed_components": ["runner", "relay"],
            "selection_reason": "changed over refs/remotes/origin/main at " + base[:12]}
    assert fields(pub.record(gid)) == want == fields(pub.result(gid))


@FORMS
def test_g3_a_branchs_check_and_a_landing_hold_the_four(pub, key):
    components(pub, key)
    base = pub.main()
    pub.sha = pub.commit("two/a", "x\n")
    gid = pub.check()
    want = {"base_tree": tree(pub, base), "head_tree": tree(pub, pub.sha),
            "completed_components": ["runner"], "selection_reason": "changed over " + base[:12]}
    assert fields(pub.record(gid)) == want == fields(pub.result(gid))
    lid = land_(pub, "three/b")
    want = {**want, "head_tree": tree(pub, pub.sha), "completed_components": ["runner", "relay"]}
    assert fields(pub.record(lid)) == want == fields(pub.result(lid))


def test_g3_a_repository_with_no_components_keeps_todays_record(pub, capsys):
    pub.sha = pub.commit("x.txt", "x\n")
    forward(pub)
    gid, _ = held_job(pub, capsys)
    assert fields(pub.record(gid)) == {} == fields(pub.result(gid))
    assert proved(pub)


@FORMS
def test_g3_a_remote_main_that_went_back_asks_for_more(pub, capsys, key):
    """The check covered one landing; the remote then stands one landing further back."""
    components(pub, key)
    old = origin_main(pub)
    change(pub, "two/a")
    published(pub)
    change(pub, "three/b")
    gid, _ = held_job(pub, capsys)
    assert ran(pub) == ["relay"] and proved(pub)
    set_origin(pub, old)
    capsys.readouterr()
    assert proved(pub) is None
    assert "%s is not taken: it completed no check of runner" % gid in capsys.readouterr().err
    again, _ = held_job(pub, capsys)
    assert again != gid and ran(pub) == ["runner", "relay"] and proved(pub)


@FORMS
def test_g3_a_kept_check_of_main_by_hand_is_kept_where_it_covers(pub, key):
    components(pub, key)
    old = origin_main(pub)
    change(pub, "two/a")
    published(pub)
    change(pub, "three/b")
    gid = pub.check(pub.path)
    assert land.kept_for_run(pub.root, str(pub.path)) == (gid, "")
    set_origin(pub, old)
    assert land.kept_for_run(pub.root, str(pub.path)) \
        == (None, "%s: it completed no check of runner" % gid)


BAD = {"another head tree": {"head_tree": "a" * 40}, "no head tree": {"head_tree": None},
       "a base of no form": {"base_tree": "main"}, "a reason of no form": {"selection_reason": 1},
       "a list of no form": {"completed_components": "relay"},
       "a name of no form": {"completed_components": ["relay", 1]},
       "none completed": {"completed_components": []}}


@pytest.mark.parametrize("case", sorted(BAD))
def test_g3_what_is_kept_is_read_whole_or_refused(pub, capsys, case):
    components(pub, None)
    change(pub, "three/b")
    gid, _ = held_job(pub, capsys)
    assert proved(pub)
    pub.rewrite(gid, **BAD[case])
    assert proved(pub) is None


@pytest.mark.parametrize("name", sorted(FIELDS))
def test_g3_three_of_the_four_are_refused(pub, capsys, name):
    components(pub, None)
    change(pub, "root.txt", "three/b")          # a root path: a whole check
    gid, _ = held_job(pub, capsys)
    assert sorted(ran(pub)) == sorted(ALL) and proved(pub)
    path = gate.entry_dir(pub.root, gid) / "check.json"
    doc = json.loads(path.read_text())
    del doc[name]
    path.write_text(json.dumps(doc))
    assert proved(pub) is None


def test_g3_the_store_takes_the_longer_result(pub, capsys, monkeypatch):
    db = pub.tmp / "store" / "state.db"
    db.parent.mkdir()
    state_db.open(str(db), create=True).close()
    monkeypatch.setenv("AGENTIK_STATE_DB", str(db))
    components(pub, None)
    change(pub, "three/b")
    gid, _ = held_job(pub, capsys)
    result, path = pub.result(gid), str(gate.result_path(pub.root, gid))
    assert set(fields(result)) == FIELDS and "state.db not written" not in pub.log(gid)
    with contextlib.closing(sqlite3.connect(str(db))) as c:
        got = c.execute("SELECT job_id, state, exit_code, result_json FROM gate_jobs "
                        "WHERE job_id = ?", (gid,)).fetchall()
    assert got == [(gid, "exit", 0, path)]


# ---- G4: what did not finish ---------------------------------------------------------------------

@FORMS
def test_g4_a_red_component_is_not_in_the_list(pub, capsys, key):
    components(pub, key)
    change(pub, "one/a", "two/broken", "three/b")
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] != 0 and ran(pub) == ["commons", "runner"]
    assert pub.record(gid)["completed_components"] == ["commons"]
    assert pub.result(gid)["completed_components"] == ["commons"]
    pub.rewrite(gid, exit=0)
    path = gate.result_path(pub.root, gid)
    path.write_text(json.dumps({**pub.result(gid), "exit": 0}))
    assert proved(pub) is None                     # its exit made 0 by hand, it is still short


@FORMS
def test_g4_a_red_in_what_the_gate_adds_is_red_and_not_in_the_list(pub, capsys, key):
    components(pub, key)
    change(pub, "two/broken", "three/b")
    git(pub.path, "update-ref", "-d", "refs/remotes/origin/main")
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] not in (0, None), pub.log(gid)
    assert pub.record(gid)["exit"] == pub.result(gid)["exit"]
    assert ran(pub)[-1] == "runner"
    assert "runner" not in pub.record(gid)["completed_components"]


@FORMS
def test_g4_the_wall_leaves_what_it_cut_out_of_the_list(pub, monkeypatch, key):
    """The second component's own recipe sends the job the signal the wall sends."""
    components(pub, key)
    (pub.tree / "two" / "Makefile").write_text(
        "check:\n\t@echo runner >> %s/ran\n\t@kill -TERM %d; sleep 5\n" % (pub.out, os.getpid()))
    git(pub.tree, "add", "two/Makefile")
    git(pub.tree, "commit", "-qm", "work: a cut")
    s = change(pub, "one/a", "three/b")
    gid = "20261219-010203-902"
    folder = gate.entry_dir(pub.root, gid)
    folder.mkdir(parents=True)
    monkeypatch.setenv(gate.JOB_MARK, gid)
    was = signal.getsignal(signal.SIGTERM)
    with open(str(folder / "log"), "a") as log:
        monkeypatch.setattr("sys.stderr", log)
        try:
            code = publish.check_job([str(pub.path), s], pub.root, gid)
        finally:
            signal.signal(signal.SIGTERM, was)
    rec = pub.record(gid)
    assert code == rec["exit"] == land.CUT and rec["cut"]
    assert ran(pub) == ["commons", "runner"]
    assert rec["completed_components"] == ["commons"], (folder / "log").read_text()


@FORMS
def test_g4_a_landing_takes_no_kept_check_that_is_short(pub, key):
    components(pub, key)
    pub.sha = pub.commit("two/a", "x\n")
    gid = pub.check()
    assert pub.kept() == (gid, "")
    pub.rewrite(gid, completed_components=[])
    assert pub.kept() == (None, "%s: it completed no check of runner" % gid)


def test_g4_a_line_that_is_not_the_scripts_completes_nothing(tmp_path):
    names = ["commons", "relay"]
    log = tmp_path / "log"

    def got(text, code=0, begin=0):
        log.write_bytes(text.encode())
        return land.completed(str(log), begin, names, code)

    one, two = "check-affected: run 1/2 commons\n", "check-affected: run 2/2 relay\n"
    assert got(one + "x\n" + two) == names
    assert got("noise " + one + two) == []
    assert got(one) == [] and got(two) == [] and got(two + one) == []
    assert got("check-affected: run 1/3 commons\n" + two) == []
    assert got(one + two, 2) == ["commons"] and got(one, 2) == [] and got("", 2) == []
    assert got(one + two, 0, len(one)) == []
    assert land.completed(None, 0, names, 0) == []
    assert land.completed(str(tmp_path / "gone"), 0, names, 0) == []


# ---- G5: a proof from before ---------------------------------------------------------------------

@FORMS
@pytest.mark.parametrize("whole", [True, False])
def test_g5_a_check_from_before_is_taken_where_it_was_whole(pub, capsys, key, whole):
    components(pub, key)
    change(pub, "three/a", *(["root.txt"] if whole else ["three/b"]))
    gid = pub.check(pub.path)
    assert proved(pub)
    strip(pub, gid)
    if not key:                 # in place, main's own commit was compared with itself
        assert proved(pub) is None
        pub.rewrite(gid, main=origin_main(pub))
    capsys.readouterr()
    assert (proved(pub) is not None) == whole
    if not whole:
        assert "%s is not taken: " % gid in capsys.readouterr().err


@FORMS
@pytest.mark.parametrize("whole", [True, False])
def test_g5_a_landing_from_before_is_taken_where_it_was_whole(pub, key, whole):
    components(pub, key)
    gid = land_(pub, "root.txt" if whole else "two/a")
    strip(pub, gid)
    assert (proved(pub) is not None) == whole
    (gate.entry_dir(pub.root, gid) / "check.json").unlink()     # a landing that kept none
    assert (proved(pub) is not None) == whole


def test_g5_a_bare_make_check_of_main_selected_nothing(pub, capsys):
    components(pub, None)
    change(pub, "two/a", "three/b")
    rc, out, _ = run("gate", "run", str(pub.path), "--", "make", "check")
    assert rc == 0 and ran(pub) == []
    capsys.readouterr()
    assert proved(pub) is None
    assert "%s is not taken" % out.split()[1] in capsys.readouterr().err
    _, _, err = here(capsys, "--dry-run", str(pub.path))
    assert "on a clean main: agentik session gate run %s --check," % pub.path in err, err


# ---- the selection is check-affected's own -------------------------------------------------------

PATHS = [("one/a",), ("two/a",), ("three/a",), ("two/a", "three/a"), ("README.md",),
         ("LICENSE",), (".gitignore",), ("other.md",), ("README.md", "three/a"), ("onex/a",),
         ("three/caf\u00e9",), ()]


def test_the_selection_is_the_scripts(pub):
    components(pub, None)
    base = pub.main()
    for paths in PATHS:
        git(pub.tree, "checkout", "-q", "--detach", base)
        for rel in paths:
            (pub.tree / rel).parent.mkdir(exist_ok=True)
            with open(str(pub.tree / rel), "a") as fh:
                fh.write("# x\n")
            git(pub.tree, "add", "-f", rel)
        git(pub.tree, "commit", "-q", "--allow-empty", "-m", "work: a case")
        got = subprocess.run(["/usr/bin/python3", "scripts/check-affected", "--base", base],
                             cwd=str(pub.tree), capture_output=True, text=True)
        assert got.returncode == 0, got.stderr
        want = [n for n in got.stdout.split() if n != "root"]
        assert land.selected(str(pub.path), base, git(pub.tree, "rev-parse", "HEAD")) == want, paths
    assert land.selected(str(pub.path), None, base) == ALL


@pytest.mark.parametrize("table, text", [
    ("components.tsv", "commons\tone\n"), ("components.tsv", "# none\n"),
    ("components.tsv", "commons\tone\tx\ncommons\ttwo\ty\n"), ("depends.tsv", "commons\n"),
    ("depends.tsv", "commons\nrunner\nrelay\tnone\n"), ("depends.tsv", None)])
def test_a_table_that_cannot_be_read_covers_nothing(pub, table, text):
    components(pub, None)
    if text is None:
        git(pub.tree, "rm", "-q", table)
    else:
        (pub.tree / table).write_text(text)
        git(pub.tree, "add", table)
    git(pub.tree, "commit", "-qm", "work: a table")
    s = forward(pub)
    with pytest.raises(ValueError):
        land.selected(str(pub.path), None, s)
    rec = {"exit": 0, "base_tree": None, "head_tree": tree(pub, s), "selection_reason": "",
           "completed_components": ALL}
    assert land.uncovered(str(pub.path), s, rec, None) != ""
