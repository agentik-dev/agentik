"""Row s2aa-gate-checkout, packet 2, part B: the runner removes the checkout a job left and sweeps
its own folder at its start; `gate publish` checks main's head in a checkout where
`gate.checkout: commit` stands at it, and takes no other `make check` as its proof there.

Every repository, queue, home, cache and virtualenv is made up, under the test's temp folder, as
in `test_s2aa_check_job.py`."""
import json
import os
import shutil
import signal
import time
from pathlib import Path

import pytest

from agentik_runner import checkout
from claude_session import gate, land, publish
import test_nw5_check_proof as nw5
from test_nw5_check_proof import git, run
from test_pp1_publish_proof import here, held, publish_, red_proof
from test_s2aa_check_job import (  # noqa: F401  (box, on: the fixtures)
    CONFIG, FORM_KEYS, OFF, ON, box, on, one_word, queued, words)
from test_sq4_tree_proof import bare_main, forward, make_check, pub, pushed, side_at  # noqa: F401

DEAD = "20261219-010203-900"
FIRST = "20261219-010203-901"


# ---- C1 to C3: the runner ---------------------------------------------------------------------

def top(box, env=None, root=None):
    return Path(checkout.root_for(str(root or box.root), os.environ if env is None else env))


def stand(at, name):
    """A checkout that a job left: `<at>/<name>` with something in it."""
    for path in (at.parent.parent, at.parent, at):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    (at / name / "tree" / "d").mkdir(parents=True)
    (at / name / "tree" / "d" / "f").write_text("f\n")
    return at / name


def put(box, *command, env=None, caller=None):
    return gate.enqueue(box.root, str(box.path), list(command) or ["true"],
                        dict(os.environ) if env is None else env, [], 600, "", caller, time.time())


def fx(logs=None, **kw):
    if logs is not None:
        kw["log"] = logs.append
    return gate.Fx(**{"idle": 0, "poll": 0.02, "grace": 0.05, **kw})


def about(logs, word="checkout"):
    return [ln for ln in logs if word in ln]


def test_c1_the_folder_goes_after_the_result_the_inbox_and_the_entry(box, monkeypatch):
    e = put(box, caller="sess-1")
    place, seen, real = stand(top(box), e["id"]), [], checkout.remove

    def remove(root, name, note=None):
        seen.append((name, gate.result_path(box.root, name).exists(),
                     (box.root / "sessions" / "sess-1" / "inbox" / (name + ".json")).exists(),
                     [x["id"] for x in gate.entries(box.root)]))
        return real(root, name, note)

    monkeypatch.setattr(checkout, "remove", remove)
    gate.serve(box.root, fx())
    assert seen == [(e["id"], True, True, [])]
    assert not place.exists() and box.result(e["id"])["exit"] == 0


def test_c1_the_folder_is_the_entrys_own_environments(box):
    theirs = {**os.environ, "XDG_CACHE_HOME": str(box.tmp / "theirs")}
    mine = {**os.environ, "XDG_CACHE_HOME": str(box.tmp / "mine")}
    e = put(box, env=theirs)
    place = stand(top(box, theirs), e["id"])
    gate._finish(box.root, fx(env=mine), {}, e, 0, 1.0, 2.0, None)
    assert not place.exists() and place.parent.is_dir() and not (box.tmp / "mine").exists()


def test_c1_a_job_that_made_none_costs_one_look(box, monkeypatch):
    e, looks, real = put(box), [], os.path.lexists

    def lexists(path):
        if os.path.basename(os.fspath(path)) == e["id"]:
            looks.append(path)
        return real(path)

    monkeypatch.setattr(os.path, "lexists", lexists)
    monkeypatch.setattr(checkout, "remove", lambda *a: pytest.fail("nothing is there"))
    logs = []
    gate.serve(box.root, fx(logs))
    assert looks == [str(top(box) / e["id"])] and logs == []


@pytest.mark.parametrize("how", ["a link", "an error", "no root"])
def test_c1_a_removal_that_fails_is_one_line_and_changes_nothing(box, monkeypatch, how):
    e, apart = put(box, "sh", "-c", "exit 3", caller="sess-1"), box.tmp / "apart"
    place = stand(top(box), e["id"])
    if how == "a link":
        place.rename(apart)
        place.symlink_to(apart)
    elif how == "an error":
        monkeypatch.setattr(checkout, "_rmtree", lambda *a: (_ for _ in ()).throw(OSError("x")))
    else:
        real = checkout.root_for
        monkeypatch.setattr(checkout, "root_for", lambda *a: (_ for _ in ()).throw(OSError("x"))
                            if gate.result_path(box.root, e["id"]).exists() else real(*a))
    logs = []
    assert gate.serve(box.root, fx(logs)) == 0
    line = json.loads((box.root / "sessions" / "sess-1" / "inbox" / (e["id"] + ".json"))
                      .read_text())
    assert (box.result(e["id"])["exit"], line["exit"]) == (3, 3)
    assert len(about(logs)) == 1 and e["id"] in about(logs)[0], logs
    assert (apart / "tree" / "d" / "f").exists() if how == "a link" else place.exists()


@pytest.mark.parametrize("looks", [3, None])
def test_c1_the_folder_stays_until_the_jobs_group_is_gone(box, monkeypatch, looks):
    """`looks`: how often the group still answers; None, always: the next start sweeps it."""
    e, asked, at_removal, real = put(box), [], [], checkout.remove
    place = stand(top(box), e["id"])

    def killpg(pgid, sig):
        if sig != 0:
            return os.killpg(pgid, sig)
        asked.append(pgid)
        if looks is not None and len(asked) > looks:
            raise ProcessLookupError

    def remove(*a):
        at_removal.append(len(asked))
        return real(*a)

    monkeypatch.setattr(checkout, "remove", remove)
    logs = []
    gate.serve(box.root, fx(logs, killpg=killpg, sleep=lambda s: time.sleep(0.001)))
    assert box.result(e["id"])["exit"] == 0 and len(set(asked)) == 1
    if looks is None:
        assert place.exists() and not at_removal and len(about(logs)) == 1, logs
        gate.serve(box.root, fx())
        assert not place.exists()
    else:
        assert at_removal == [looks + 1] and not place.exists() and not about(logs)


def test_c1_a_dropped_entry(box):
    """Its folder alone is looked at, in the dropper's own process."""
    e, other = put(box), put(box)
    mine, kept = stand(top(box), e["id"]), stand(top(box), other["id"])
    code, line = gate.drop(box.root, e["id"], fx())
    r = box.result(e["id"])
    assert code == 0 and e["id"] in line
    assert (r["exit"], r["cut"], r["dropped"]) == (130, gate.CUT_CALLER, True)
    assert not mine.exists() and kept.exists()


def test_c1_a_flakes_folder_goes_and_its_rerun_never_ran(box, monkeypatch):
    e, kept = put(box), stand(top(box), FIRST)
    place = stand(top(box), e["id"])
    first = gate._finish(box.root, fx(), {}, e, 2, 1.0, 2.0, None, flake=True)
    assert first["flake"] == gate.FLAKE and not place.exists()
    rerun = next(x for x in gate.entries(box.root) if x["id"] == first["rerun"])
    monkeypatch.setattr(checkout, "remove", lambda *a: pytest.fail("it made no checkout"))
    gate._not_rerun(box.root, fx(), {}, rerun)
    assert box.result(rerun["id"])["flake"] == gate.NOT_RERUN
    assert kept.exists() and gate.entries(box.root) == []


KILLED = ("touch %s/started", "kill -9 $(ps -o pgid= -p $$)", "sleep 60")


def killed_hook(box):
    box.hook(*[ln % box.out if "%s" in ln else ln for ln in KILLED])


def test_c2_a_job_killed_in_its_check_leaves_a_folder_and_the_runner_removes_it(
        on, monkeypatch):
    killed_hook(on)
    entry, _ = queued(on, monkeypatch)
    stood, real = [], checkout.remove

    def remove(root, name, note=None):
        stood.append((name, os.path.exists(os.path.join(root, name, "tree", "Makefile"))))
        return real(root, name, note)

    monkeypatch.setattr(checkout, "remove", remove)
    gate.serve(on.root, fx())
    assert stood == [(entry["id"], True)], on.log(entry["id"])
    assert on.result(entry["id"])["exit"] == 137 and on.record(entry["id"])["exit"] is None
    assert on.folders() == []


class Died(Exception):
    """The runner's own end, as a kill of it: nothing after it runs."""


@pytest.mark.parametrize("left", ["its entry", "its id alone", "its result"])
def test_c2_a_runner_that_died_is_followed_by_one_that_removes_it(on, monkeypatch, left):
    killed_hook(on)
    entry, _ = queued(on, monkeypatch)
    gid, jobs, popen = entry["id"], [], gate.Fx().popen

    def spawn(argv, **kw):
        jobs.append(popen(argv, **kw))
        return jobs[-1]

    def reap(proc):
        if (on.out / "started").exists():
            raise Died
        return gate._reap_child(proc)

    with pytest.raises(Died):
        gate.serve(on.root, fx(popen=spawn, reap=reap))
    assert jobs[0].wait(timeout=60) == -signal.SIGKILL
    assert on.folders() == [gid] and gate.runner_info(on.root)["running"][0]["id"] == gid
    if left == "its id alone":
        (gate._queue(on.root) / (gid + ".json")).unlink()
    elif left == "its result":
        gate.result_path(on.root, gid).write_text(json.dumps({"id": gid, "exit": 5}))
    # With no sweep, so that `_recover` is what removes it.
    monkeypatch.setattr(checkout, "sweep", lambda *a: [])
    gate.serve(on.root, fx())
    r = on.result(gid)
    assert (r["exit"], r.get("cut")) == ((5, None) if left == "its result" else
                                         (125, gate.CUT_DIED))
    assert on.folders() == [] and gate.entries(on.root) == []


def test_c3_the_start_sweeps_its_own_folder_alone(box):
    theirs = {**os.environ, "XDG_CACHE_HOME": str(box.tmp / "theirs")}
    e = put(box)
    live = stand(top(box), e["id"])
    queue = gate._queue(box.root) / (e["id"] + ".json")
    entry = {**json.loads(queue.read_text()), "command": ["test", "-d", str(live)]}
    queue.write_text(json.dumps(entry))
    dead, noname = stand(top(box), DEAD), stand(top(box), "notes")
    apart = [stand(top(box, root=box.tmp / "another"), DEAD), stand(top(box, theirs), DEAD)]
    logs = []
    gate.serve(box.root, fx(logs))
    assert not dead.exists() and noname.exists() and all(p.exists() for p in apart)
    assert box.result(e["id"])["exit"] == 0 and not live.exists() and logs == []


def test_c3_the_sweep_reads_the_runners_environment(box):
    mine = {**os.environ, "XDG_CACHE_HOME": str(box.tmp / "mine")}
    ours, not_ours = stand(top(box, mine), DEAD), stand(top(box), DEAD)
    gate.serve(box.root, fx(env=mine))
    assert not ours.exists() and not_ours.exists()


def test_c3_an_entry_queued_while_it_sweeps_keeps_its_folder(box, monkeypatch):
    e = put(box)
    place, path = stand(top(box), e["id"]), gate._queue(box.root) / (e["id"] + ".json")
    entry = {**json.loads(path.read_text()), "command": ["test", "-d", str(place)]}
    path.unlink()
    real, swept = checkout.sweep, []

    def sweep(root, live, note=None, made=None):
        def late():
            path.write_text(json.dumps(entry))
            return live()
        swept.append(real(root, late, note, made))
        return swept[-1]

    monkeypatch.setattr(checkout, "sweep", sweep)
    gate.serve(box.root, fx())
    assert swept == [[]] and box.result(e["id"])["exit"] == 0


@pytest.mark.parametrize("how", ["a link", "an error", "an unreadable queue"])
def test_c3_a_sweep_that_fails_is_one_line_and_the_queue_runs(box, monkeypatch, how):
    e, dead = put(box), stand(top(box), DEAD)
    if how == "a link":
        apart = box.tmp / "apart"
        dead.parent.rename(apart)
        dead.parent.symlink_to(apart)
    elif how == "an error":
        monkeypatch.setattr(checkout, "sweep", lambda *a: (_ for _ in ()).throw(OSError("x")))
    else:
        real = os.listdir
        told = []

        def listdir(path="."):
            if str(path) == str(gate._queue(box.root)) and not told:
                told.append(path)
                raise PermissionError(13, "denied")
            return real(path)
        monkeypatch.setattr(gate.os, "listdir", listdir)
    logs = []
    assert gate.serve(box.root, fx(logs)) == 0
    assert box.result(e["id"])["exit"] == 0 and dead.exists()
    assert len(about(logs)) == 1, logs


# ---- C4 to C7: publish --------------------------------------------------------------------------

def ready(pub, key=ON, *more):
    """main's head S, the branch's, with `key` at it; the remote's main is behind."""
    pub.key(key)
    pub.join_main()
    for rel, text in more:
        (pub.tree / rel).parent.mkdir(parents=True, exist_ok=True)
        pub.sha = pub.commit(rel, text)
    s = forward(pub)
    assert s == pub.sha
    return s


def proved(pub, s=None):
    return publish.proof(pub.root, str(pub.path), "scratch", s or pub.main())


def held_job(pub, capsys):
    rc, out, err = here(capsys, str(pub.path))
    assert rc == 1, err
    return held(pub, out), err


def remote_main(pub):
    """What a check of an unpublished S is pinned at (P4-2): the remote's own main, behind S."""
    at = git(pub.path, "rev-parse", "refs/remotes/origin/main")
    assert at != pub.main()
    return at


def unserved(pub, monkeypatch, capsys):
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    gid, _ = held_job(pub, capsys)
    monkeypatch.setattr(gate, "spawn_serve", pub.serve)
    return gid


COMPONENT = (("components.tsv", "one\tsub\tx\n"), ("sub/f", "f\n"))


def test_c4_the_check_runs_in_a_checkout_and_the_next_publish_takes_it(pub, capsys):
    s = ready(pub, ON, *COMPONENT)
    base = remote_main(pub)
    pub.venv()
    pub.venv(at=pub.path / "sub")
    listed = git(pub.path, "worktree", "list", "--porcelain")
    beside = sorted(os.listdir(pub.path / ".claude" / "worktrees"))
    pub.hook("ls -a %s/.claude/worktrees > %s/beside" % (pub.path, pub.out))
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert gate.publish_check(pub.result(gid)["command"]) == (str(pub.path), s)
    assert pub.said("pwd") == [str(top(pub) / gid / "tree")] and pub.said("revs") == [s, base]
    rec = pub.record(gid)
    assert set(rec) == FORM_KEYS and rec["checkout"]["form"] == 1
    assert sorted(rec["checkout"]["venvs"]) == [".venv", "sub/.venv"]
    assert (rec["head"], rec["main"], rec["worktree"]) == (s, base, os.path.realpath(pub.path))
    assert (rec["exit"], rec["clean"]) == (0, True)
    assert sorted(pub.said("beside")) == sorted([".", "..", *beside]) and pub.folders() == []
    assert sorted(os.listdir(pub.path / ".claude" / "worktrees")) == beside
    assert git(pub.path, "worktree", "list", "--porcelain") == listed
    rc, out, err = publish_(pub)
    assert rc == 0 and pushed(pub, s, out, err) and pub.count() == 1, err
    assert "the check record %s of main's tree, main's head its checked head" % gid in err


def test_c4_main_is_pinned_behind_the_sha_though_it_moved(pub, monkeypatch, capsys):
    s = ready(pub)
    base = remote_main(pub)
    gid = unserved(pub, monkeypatch, capsys)
    assert pub.commit("later", "x\n", cwd=pub.path) != s
    gate.serve(pub.root, fx())
    assert pub.said("revs") == [s, base] and pub.record(gid)["main"] == base


def test_c4_the_key_is_read_at_the_sha(pub, monkeypatch, capsys):
    s = ready(pub)
    gid = unserved(pub, monkeypatch, capsys)
    pub.key(OFF)
    gate.serve(pub.root, fx())
    assert pub.result(gid)["exit"] == 0 and pub.record(gid)["head"] == s
    assert set(pub.record(gid)) == FORM_KEYS


def test_c4_a_bad_key_at_the_sha_queues_nothing(pub, monkeypatch, capsys):
    s = ready(pub, "gate:\n  checkout: no\n")
    before = bare_main(pub)
    for flags in ((), ("--dry-run",)):
        rc, out, err = here(capsys, *flags, str(pub.path))
        assert (rc, out) == (2, "publish scratch: red proof exit 2\n") and CONFIG in err
    assert gate.entries(pub.root) == [] and list(publish.results(pub.root)) == []
    monkeypatch.setenv(gate.JOB_MARK, FIRST)
    rc, _, err = run("gate", "publish", "--in-job", str(pub.path), s)
    assert rc == 2 and "check: red checkout exit 2: " in err and CONFIG in err
    assert pub.count() == 0 and bare_main(pub) == before


def test_c4_a_red_one_is_red_proof_and_names_the_form_that_proves(pub, capsys):
    ready(pub)
    before = bare_main(pub)
    pub.hook("exit 3")
    gid, _ = held_job(pub, capsys)
    (pub.out / "hook").unlink()
    assert publish.ran_red(pub.root, gid, pub.result(gid)) is True
    rc, out, err = here(capsys, str(pub.path))
    assert rc == 1 and red_proof(pub, out, before) and gid in err and pub.count() == 1
    line = "agentik session gate run %s --check" % pub.path
    assert line in err and "-- make check" not in err
    again = pub.check(pub.path)                         # what the line says
    assert proved(pub).startswith("the check record %s " % again)


def test_c5_the_key_off_links_what_the_checkouts_components_name(pub, capsys):
    s = ready(pub, OFF, *COMPONENT, ("gone.txt", "x\n"))
    (pub.path / "components.tsv").write_text("one\tother\tx\n")     # the disk says nothing
    git(pub.path, "update-index", "--assume-unchanged", "components.tsv")
    pub.venv()
    pub.venv(at=pub.path / "sub")
    pub.hook("test -x sub/.venv/bin/python || exit 4", "ls -la .venv sub/.venv > %s/links"
             % pub.out)
    gid, _ = held_job(pub, capsys)
    rec = pub.record(gid)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert set(rec) == nw5.KEYS and (rec["head"], rec["clean"]) == (s, True)
    assert rec["links"] == {".venv": True, ".venv-floor": False, "sub/.venv": True,
                            "sub/.venv-floor": False}
    where = rec["worktree"]
    assert os.path.dirname(where) == str(pub.path / ".claude" / "worktrees")
    assert os.path.basename(where).startswith("publish-check-") and pub.said("pwd") == [where]
    assert not os.path.exists(where) and (pub.path / "sub" / ".venv" / "pyvenv.cfg").exists()
    assert proved(pub).startswith("the check record %s " % gid)


def test_c5_a_component_whose_folder_is_no_folder_of_the_checkout_is_not_linked(pub, capsys):
    """One that the commit lacks, and one that a link leads out of it."""
    ready(pub, OFF, ("components.tsv", "one\tsub\tx\ntwo\tout\tx\n"))
    (pub.tmp / "apart").mkdir()
    (pub.tree / "out").symlink_to(pub.tmp / "apart")
    git(pub.tree, "add", "out")
    git(pub.tree, "commit", "-qm", "work: a link")
    forward(pub)
    pub.venv(at=pub.path / "sub")
    pub.venv(at=pub.tmp / "apart")
    shutil.rmtree(pub.tmp / "apart" / ".venv" / "bin")
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert (pub.tmp / "apart" / ".venv" / "pyvenv.cfg").exists()


def test_c5_a_component_reached_through_a_link_of_the_checkout_is_not_linked(pub, capsys):
    """The link leads to a folder of the checkout itself, which is no component's."""
    ready(pub, OFF, ("components.tsv", "two\tout\tx\n"), ("sub/f", "f\n"))
    (pub.tree / "out").symlink_to("sub")
    git(pub.tree, "add", "out")
    git(pub.tree, "commit", "-qm", "work: a link")
    forward(pub)
    pub.venv(at=pub.path / "sub")
    pub.hook("ls -a sub > %s/sub" % pub.out)
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] == 0, pub.log(gid)
    assert sorted(pub.said("sub")) == [".", "..", "f"]
    assert pub.record(gid)["links"]["out/.venv"] is False


def bare_check(pub):
    return make_check(pub, pub.path)


def one_word_check(pub):
    """A check of main's head queued in today's form, as one from before the key was."""
    e = gate.enqueue(pub.root, str(pub.path), [*gate.self_argv(), *gate.CHECK_JOB,
                                               str(pub.path)], dict(os.environ), [], 600, "",
                     None, time.time())
    pub.serve(pub.root)
    gate.serve(pub.root, fx()) if gate.entries(pub.root) else None
    return e["id"]


def no_form(pub):
    gid = pub.check(pub.path)
    path = gate.entry_dir(pub.root, gid) / "check.json"
    rec = pub.record(gid)
    rec.pop("checkout", None)
    path.write_text(json.dumps(rec))
    return gid


def another_number(pub):
    gid = pub.check(pub.path)
    pub.rewrite(gid, checkout={"form": 2, "venvs": {}})
    return gid


@pytest.mark.parametrize("shape", [bare_check, one_word_check, no_form, another_number],
                         ids=lambda f: f.__name__)
def test_c6_with_the_key_on_no_other_make_check_is_a_proof(pub, capsys, shape):
    ready(pub)
    before = bare_main(pub)
    gid = shape(pub)
    assert pub.result(gid)["exit"] == 0 and pub.result(gid)["make_env"] == []
    assert proved(pub) is None
    rc, out, err = here(capsys, "--dry-run", str(pub.path))
    assert rc == 1 and red_proof(pub, out, before), err
    assert "agentik session gate run %s --check" % pub.path in err


@pytest.mark.parametrize("shape", [bare_check, one_word_check], ids=lambda f: f.__name__)
def test_c6_with_the_key_off_they_are_as_today(pub, shape):
    s = ready(pub, OFF)
    gid = shape(pub)
    assert proved(pub) == ("the check %s on %s" % (gid, s) if shape is bare_check else
                           "the check record %s of main's tree, main's head its checked head"
                           % gid)


def test_c6_with_the_key_off_a_checkouts_record_is_none(pub):
    pub.key(ON)
    pub.join_main()
    gid = pub.check()
    s = forward(pub)
    assert proved(pub, s).startswith("the check record %s " % gid)
    git(pub.path, "commit", "-q", "--allow-empty", "-m", "x")
    pub.key(OFF)
    assert proved(pub) is None
    off = pub.check(pub.path)
    assert set(pub.record(off)) == nw5.KEYS and proved(pub) is not None
    pub.rewrite(off, checkout={"form": 1, "venvs": {}})
    assert proved(pub) is None


ATTRIBUTES = "d=$(git rev-parse --git-common-dir); mkdir -p $d/info; "
CHANGED = {
    "nothing": "true",
    "a link in the index alone": "git update-index --add --cacheinfo 120000,$(printf x | "
                                 "git hash-object -w --stdin),plugins/x/spec",
    "a staged edit, the bytes put back": "cp new.txt ../k; echo more >> new.txt; "
                                         "git add new.txt; cp ../k new.txt; rm ../k",
    "an edit under a clean filter": ATTRIBUTES + "echo 'new.txt filter=x' > $d/info/attributes; "
                                    "git config filter.x.clean 'git show HEAD:new.txt'; "
                                    "echo edited > new.txt",
    "a line end under text": ATTRIBUTES + "echo '* text' > $d/info/attributes; "
                             "printf 'new\\r\\n' > new.txt",
}


@pytest.mark.parametrize("key", [ON, OFF], ids=["key-on", "key-off"])
@pytest.mark.parametrize("case", sorted(CHANGED))
def test_c6_a_recipe_that_changed_the_index_proves_nothing(pub, case, key):
    """P2-13: `clean` reads the index against HEAD too, in both forms."""
    s = ready(pub, key)
    pub.hook(CHANGED[case])
    gid = pub.check()
    rec = pub.record(gid)
    assert (rec["exit"], set(rec)) == (0, FORM_KEYS if key == ON else nw5.KEYS), pub.log(gid)
    if case == "nothing":
        assert rec["clean"] is True and pub.kept(main=False) == (gid, "")
        assert proved(pub, s).startswith("the check record %s " % gid)
    else:
        assert rec["clean"] is False
        assert pub.kept(main=False) == (None, "%s is not clean" % gid)
        assert proved(pub, s) is None


def test_c6_a_landing_and_a_batch_merge_still_prove_it(pub, monkeypatch):
    pub.key(ON)
    pub.join_main()
    rc, _, err = pub.land()
    assert rc == 0, err
    (lid, _), = [(n, d) for n, d in publish.results(pub.root)
                 if gate.land_branch(d.get("command"))]
    assert proved(pub) == "the landing %s, main's head its merge" % lid
    monkeypatch.setattr(publish, "landing_proves", lambda *a: False)
    assert proved(pub) is None
    monkeypatch.setattr(publish, "train_proves", lambda doc, repo, name, s: doc["id"] == lid)
    assert proved(pub) == "the train %s, main's head its last merge" % lid


def test_c6_a_bad_key_takes_the_stricter_form(pub):
    """A landing that repairs nothing yet still proves its merge; a bare `make check` does not."""
    ready(pub, "gate:\n  checkout: no\n")
    bare_check(pub)
    assert proved(pub) is None


@pytest.mark.parametrize("case", ["its record", "no record", "a runner that died"])
def test_c7_a_newer_red_of_the_new_form_voids_a_proof_its_folder_gone(pub, case):
    pub.key(ON)
    pub.join_main()
    gid = pub.check()
    side = side_at(pub, pub.sha)
    pub.hook("exit 3")
    red = pub.check(side)
    (pub.out / "hook").unlink()
    s = forward(pub)
    git(pub.path, "worktree", "remove", "--force", str(side))
    assert gate.commit_check(pub.result(red)["command"])[1] == s and pub.result(red)["exit"] == 2
    if case != "its record":
        (gate.entry_dir(pub.root, red) / "check.json").unlink()
    if case == "a runner that died":        # `_recover`'s result: no head and no tree of its own
        r = {**pub.result(red), "exit": 125, "cut": gate.CUT_DIED, "head": None, "tree": None}
        gate.result_path(pub.root, red).write_text(json.dumps(r))
    assert proved(pub) is None
    assert publish.main_red(pub.root, gid, str(pub.path), s,
                            git(pub.path, "rev-parse", s + "^{tree}")) == red
    shutil.rmtree(gate.entry_dir(pub.root, red))
    assert proved(pub).startswith("the check record %s " % gid)


def test_c7_a_newer_red_of_another_commit_in_the_new_form_voids_nothing(pub):
    pub.key(ON)
    pub.join_main()
    gid = pub.check()
    side = side_at(pub, pub.sha)
    pub.commit("other.txt", "other\n", cwd=side)
    pub.hook("exit 3")
    pub.check(side)
    (pub.out / "hook").unlink()
    forward(pub)
    assert proved(pub).startswith("the check record %s " % gid)


def test_c7_a_green_record_whose_folder_is_gone_proves_its_sha(pub, monkeypatch):
    pub.key(ON)
    pub.join_main()
    monkeypatch.setenv("KEPT", "x")
    gid = pub.check()
    s = forward(pub)
    git(pub.path, "worktree", "remove", "--force", str(pub.tree))
    assert not pub.tree.exists()
    want = "the check record %s of main's tree, main's head its checked head" % gid
    assert proved(pub, s) == want
    monkeypatch.setenv("GOFLAGS", "-run=none")          # it reaches no check in a checkout
    assert proved(pub, s) == want
    monkeypatch.setenv("KEPT", "y")                     # this one does
    assert proved(pub, s) is None


def test_c7_a_red_checkout_is_no_verdict_and_is_queued_again(pub, monkeypatch, capsys):
    ready(pub)
    (pub.tmp / "apart").mkdir()
    share = pub.venv() / "share"
    share.symlink_to(pub.tmp / "apart")                 # P2-5: no checkout is made
    gid, _ = held_job(pub, capsys)
    assert pub.result(gid)["exit"] == 1 and "check: red checkout exit 1: " in pub.log(gid)
    assert publish.ran_red(pub.root, gid, pub.result(gid)) is False and pub.count() == 0
    share.unlink()
    again, _ = held_job(pub, capsys)
    assert again != gid and pub.result(again)["exit"] == 0 and pub.count() == 1


@pytest.mark.parametrize("key", [ON, OFF])
def test_c7_an_open_check_of_the_sha_is_the_lines_with_the_key_on(pub, monkeypatch, capsys, key):
    s = ready(pub, key)
    entry, _ = queued(pub, monkeypatch)
    assert entry["command"] == (words(pub, s) if key == ON else one_word(pub))
    gid = unserved(pub, monkeypatch, capsys)
    assert (gid == entry["id"]) is (key == ON)
    assert len(gate.entries(pub.root)) == (1 if key == ON else 2)
    command = gate.entries(pub.root)[-1]["command"]
    assert publish._job_of(command, str(pub.path), "0" * 40) is False
    other = words(pub, s)[:-1] + [str(pub.bare)]
    assert publish._job_of(other, str(pub.path), s, str(pub.path / ".git")) is False
