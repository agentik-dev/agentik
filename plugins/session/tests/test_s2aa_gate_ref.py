"""Row s2aa-gate-checkout, packet 4, at the session's level: the ref by which a job holds the commit
it checks in the source (`refs/agentik/gate/<job>/<state>`), and the first run of the checkout's
form.

The ref keeps the commit's objects through a `git gc --prune=now` in the source in the middle of a
check, whatever became of the branch; it is gone after every end of the job, a SIGKILL among them
once the runner has swept; and no scan and nothing sent to the remote reads it. While main holds no
`gate.checkout`, the queue gives today's form; the job of the other form is then queued by hand.

Every repository, remote, queue, home and cache is made up, under the test's temp folder, as in
`test_s2aa_check_job.py`."""
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from agentik_runner import checkout
from claude_session import gate, land
from test_nw5_check_proof import git, run
from test_s2aa_check_job import (  # noqa: F401  (box, on: the fixtures)
    BAD, CONFIG, FORM_KEYS, GOOD, OFF, ON, box, entry_at, on, one_word, other_owner,
    words)
from test_s2aa_landing_checkout import (  # noqa: F401  (lands: the fixture)
    KILL, lands, newest, second, step_hook, steps, wall)
from test_s2aa_runner_publish import fx
from test_s2aa_split_cases import PY, TERM, TOP, real, step, write  # noqa: F401
from test_sq4_tree_proof import bare_main, pub, publish_  # noqa: F401  (pub: the fixture)

HELD = "refs/agentik/gate/"


def source(box, *args):
    """A line of sh, in the job's recipe: git in the source, as its user runs it."""
    return "git -C %s %s" % (box.path, " ".join(args))


def looks(box, name="refs"):
    """A line of sh that writes which commits the source's gate refs hold."""
    return source(box, "for-each-ref", "'--format=%(refname) %(objectname)'", HELD,
                  ">> %s/%s" % (box.out, name))


def held(box):
    return git(box.path, "for-each-ref", "--format=%(refname) %(objectname)", HELD)


def ref(box, gid, sha):
    """The line of `looks` and `held` of job `gid`'s ref: its name ends in the state root's key."""
    return "%s%s/%s %s" % (HELD, gid, os.path.basename(checkout.root_for(str(box.root))), sha)


def queued(box, command, env=None):
    return gate.enqueue(box.root, os.path.realpath(box.tree), command, env or dict(os.environ), [],
                        600, "", None, time.time())["id"]


def there(box, sha):
    return subprocess.run(["git", "cat-file", "-e", sha], cwd=box.path,
                          stderr=subprocess.DEVNULL).returncode == 0


GONE = ("worktree remove --force %s", "branch -q -D work", "reflog expire --expire=now --all",
        "gc -q --prune=now")
READ = ("git rev-list --objects refs/heads/main..HEAD > %s/objects",
        "git show HEAD:new.txt > %s/shown")


# ---- the objects --------------------------------------------------------------------------------

@pytest.mark.parametrize("last, code", [("true", 0), ("exit 3", 2)], ids=["green", "red"])
def test_a_gc_in_the_middle_of_a_check_takes_nothing_of_it(lands, last, code):
    """The branch, its worktree and its reflog go, and the source is packed and pruned; the check
    reads the commit after it and ends as it would have. A second gc, the job over, takes the
    commit: the ref alone held it."""
    sha, main = lands.sha, lands.main()
    step_hook(lands, "check", "set -e", looks(lands),
              *[source(lands, ln % lands.tree if "%s" in ln else ln) for ln in GONE],
              looks(lands, "after"), *[ln % lands.out for ln in READ], "set +e", last)
    gid = queued(lands, words(lands))
    gate.serve(lands.root, fx())
    assert lands.said("refs") == lands.said("after") == [ref(lands, gid, sha)], lands.log(gid)
    assert (lands.out / "shown").read_text() == "new\n" and lands.said("objects")[0] == sha
    rec = lands.record(gid)
    assert (lands.result(gid)["exit"], rec["exit"], rec["clean"]) == (code, code, True)
    assert (rec["head"], rec["main"], set(rec)) == (sha, main, FORM_KEYS)
    assert held(lands) == "" and lands.folders() == []
    assert there(lands, sha)
    git(lands.path, "gc", "-q", "--prune=now")
    assert not there(lands, sha)


# ---- the ref's end ------------------------------------------------------------------------------

@pytest.mark.parametrize("last, code", [("true", 0), ("exit 3", 2), (KILL, 137)],
                         ids=["green", "red", "SIGKILL"])
def test_a_checks_ref_stands_while_it_runs_and_is_gone_after(lands, last, code):
    step_hook(lands, "check", looks(lands), last)
    gid = queued(lands, words(lands))
    gate.serve(lands.root, fx())
    assert lands.result(gid)["exit"] == code, lands.log(gid)
    assert lands.said("refs") == [ref(lands, gid, lands.sha)]
    assert held(lands) == "" and lands.folders() == []


def test_a_cut_checks_ref_is_gone(lands):
    command = words(lands)[len(gate.self_argv()) + 1:]
    gid = wall(lands, *command)
    assert lands.result(gid)["cut"] == gate.CUT_WALL, lands.log(gid)
    assert (lands.out / "started").exists() and held(lands) == ""


def test_a_killed_jobs_ref_goes_with_the_next_runners_sweep(lands, monkeypatch):
    """The runner that saw the job killed took nothing away; the next one sweeps at its start."""
    step_hook(lands, "check", KILL)
    gid = queued(lands, words(lands))
    with monkeypatch.context() as m:
        m.setattr(checkout, "remove", lambda *a: False)
        gate.serve(lands.root, fx())
    assert lands.result(gid)["exit"] == 137 and gate.entries(lands.root) == []
    assert held(lands) == ref(lands, gid, lands.sha) and lands.folders() == [gid]
    gate.serve(lands.root, fx())
    assert held(lands) == "" and lands.folders() == []


@pytest.mark.parametrize("last", ["true", "exit 3", KILL], ids=["green", "red", "SIGKILL"])
@pytest.mark.parametrize("by", ["a landing", "a batch-merge"])
def test_a_landings_ref_stands_while_it_runs_and_is_gone_after(lands, by, last):
    main = lands.main()
    batch = second(lands) if by == "a batch-merge" else None
    step_hook(lands, "check", looks(lands), last)
    if batch:
        run("gate", "train", *batch)
    else:
        lands.land()
    gid = newest(lands)
    checked = [x[3] for x in steps(lands) if x[0] == "check"]
    assert lands.said("refs") == [ref(lands, gid, checked[0])], lands.log(gid)
    assert (checked[0] == lands.sha) is (batch is None)
    assert held(lands) == "" and lands.folders() == []
    assert (lands.main() == main) is (last != "true")


# ---- the runner's start, whatever the cache folder is --------------------------------------------

@pytest.fixture
def cache(box, request):  # noqa: F811
    """`<cache>/agentik` as the test's `what`, what was there moved away."""
    agentik = Path(os.environ["XDG_CACHE_HOME"], "agentik")
    assert box.tmp in agentik.parents
    agentik.parent.mkdir(exist_ok=True)
    real = box.tmp / "real"
    real.mkdir()
    if agentik.exists():
        agentik.rename(box.tmp / "moved")
    if request.param == "a link":
        agentik.symlink_to(real)
    elif request.param == "a file":
        agentik.write_text("")
    elif request.param == "unreadable":
        agentik.mkdir(mode=0)
    yield request.param
    if request.param == "unreadable":
        agentik.chmod(0o700)
    assert {p.name for p in real.iterdir()} <= {"pycache"}       # the job's own python writes it


CACHES = pytest.mark.parametrize("cache", ["absent", "a link", "a file", "unreadable"],
                                 indirect=True)


def starts(box, command):
    """Two starts of a runner, one job each: [(its exit, the runner's lines, its log)]."""
    out = []
    for _ in range(2):
        logs, gid = [], queued(box, command)
        gate.serve(box.root, fx(logs))
        out.append((box.result(gid)["exit"], logs, box.log(gid)))
    return out


@CACHES
def test_with_the_key_off_a_runners_start_says_nothing(box, cache):  # noqa: F811
    assert [x[:2] for x in starts(box, one_word(box))] == [(0, [])] * 2
    assert held(box) == ""


@CACHES
def test_with_the_key_on_a_cache_that_is_refused_is_one_line_of_its_job(on, cache):  # noqa: F811
    """And one of the runner's own where the folder cannot be entered: what a kill left may be
    behind it. Nothing is behind the link or the file."""
    for code, logs, log in starts(on, words(on)):
        red = [ln for ln in log.splitlines() if "red checkout" in ln]
        assert (code != 0, len(red)) == ((False, 0) if cache == "absent" else (True, 1)), log
        assert not_entered(logs, cache == "unreadable"), logs
    assert held(on) == ""


def not_entered(logs, said=True):
    """Whether a runner's lines are the one of a sweep that was refused, or none at all."""
    return len(logs) == said and all("not swept: " in ln and "Permission denied" in ln
                                     for ln in logs)


@pytest.mark.parametrize("cache", ["unreadable"], indirect=True)
@pytest.mark.parametrize("key, said", [(ON, True), (OFF, False), (None, False),
                                       ("gate:\n  checkout: other\n", False)],
                         ids=["on", "off", "no file", "a value it does not take"])
def test_the_key_is_read_at_the_main_of_a_queued_jobs_repository(box, cache, key, said):  # noqa: F811
    """A job of any command: its words do not say the key."""
    if key:
        box.key(key)
    for code, logs, _ in starts(box, ["true"]):
        assert code == 0 and not_entered(logs, said), logs


@pytest.mark.parametrize("at", ["agentik", "agentik/gate-checkouts"])
def test_what_a_kill_left_behind_a_folder_that_cannot_be_entered_is_said(lands, monkeypatch, at):
    """Block 1 of review 11: one line at each start, and the first start after the mend sweeps."""
    step_hook(lands, "check", KILL)
    gid = queued(lands, words(lands))
    with monkeypatch.context() as m:
        m.setattr(checkout, "remove", lambda *a: False)
        gate.serve(lands.root, fx())
    step_hook(lands, "check")
    left = ref(lands, gid, lands.sha)
    assert held(lands) == left and lands.folders() == [gid]
    folder = Path(os.environ["XDG_CACHE_HOME"], at)
    assert lands.tmp in folder.parents
    folder.chmod(0)
    try:
        for code, logs, _ in starts(lands, words(lands)):
            assert code != 0 and not_entered(logs), logs
            assert held(lands) == left
    finally:
        folder.chmod(0o700)
    logs = []
    gate.serve(lands.root, fx(logs))
    assert (logs, held(lands), lands.folders()) == ([], "", [])


# ---- the read of the key at a start whose look at the cache is refused (review 12, block 1) -----

@pytest.fixture
def slow(box, monkeypatch):  # noqa: F811
    """`slow()` puts a git that never answers first on PATH and gives the test that it did not
    have to: after 12 s every such git ends, so that a read with no limit is a red and no hang.
    With `verb`, the calls of that verb alone never answer, and `box.tmp / "asked"` says one was
    made; every other call is the real git's."""
    end, over, late = box.tmp / "end", threading.Event(), []

    def release():
        if not over.wait(12):
            late.append(1)
        end.touch()

    def put(verb=None, wait=0.5):
        fake = box.tmp / "slow"
        fake.mkdir()
        others = "case \" $* \" in *' %s '*) : > '%s';; *) exec '%s' \"$@\";; esac\n" % (
            verb, box.tmp / "asked", shutil.which("git")) if verb else ""
        (fake / "git").write_text("#!/bin/sh\n%swhile [ ! -e '%s' ]; do sleep 0.1; done\nexit 1\n"
                                  % (others, end))
        (fake / "git").chmod(0o755)
        monkeypatch.setenv("PATH", "%s:%s" % (fake, os.environ["PATH"]))
        monkeypatch.setattr(gate, "GIT_WAIT", wait)
        thread.start()
        return late
    thread = threading.Thread(target=release, daemon=True)
    yield put
    over.set()
    if thread.ident:
        thread.join()


def other(box, name, files=()):
    """One more repository, of one commit: `files`, (path, text) each, and else its key off."""
    top = box.tmp / name
    top.mkdir()
    git(top, "init", "-q", "-b", "main")
    for path, text in files:
        (top / path).parent.mkdir(parents=True, exist_ok=True)
        (top / path).write_text(text)
        git(top, "add", "-f", path)
    git(top, "commit", "-q", "--allow-empty", "-m", "x")
    return str(top)


def waits(box, *repos):
    """A job of any command in each of `repos`, in that order."""
    return [gate.enqueue(box.root, repo, ["true"], dict(os.environ), [], 600, "", None,
                         time.time())["id"] for repo in repos]


def test_the_limit_of_that_read_is_ten_seconds_at_most():
    assert 0 < gate.GIT_WAIT <= 10


@pytest.mark.parametrize("cache", ["unreadable"], indirect=True)
@pytest.mark.parametrize("key", [ON, OFF], ids=["on", "off"])
def test_a_git_that_never_answers_ends_no_start(box, cache, slow, key):  # noqa: F811
    box.key(key)
    [gid] = waits(box, os.path.realpath(box.tree))
    late, logs = slow(), []
    gate.serve(box.root, fx(logs))
    assert (late, logs, box.result(gid)["exit"]) == ([], [], 0)


@pytest.mark.parametrize("cache", ["unreadable"], indirect=True)
@pytest.mark.parametrize("verb", ["for-each-ref", "cat-file"])
def test_each_read_of_the_repository_itself_is_in_that_limit(box, cache, slow, verb):  # noqa: F811
    """The read of the user's safe directories answers, and the one of main, or of its file, does
    not (review 13, note 2)."""
    box.key(ON)
    [gid] = waits(box, os.path.realpath(box.tree))
    late, logs, begin = slow(verb, 3), [], time.monotonic()
    assert gate._makes_checkouts(box.root) is False
    assert late == [] and time.monotonic() - begin < 9 and (box.tmp / "asked").exists()
    gate.serve(box.root, fx(logs))
    assert (late, logs, box.result(gid)["exit"]) == ([], [], 0)


def test_the_limit_is_one_for_all_the_queued_repositories(box, slow):  # noqa: F811
    waits(box, *(other(box, "r%d" % n) for n in range(4)))
    late, begin = slow(), time.monotonic()
    assert gate._makes_checkouts(box.root) is False
    assert late == [] and time.monotonic() - begin < 3 * gate.GIT_WAIT
    queued(box, words(box))                     # its command says it, whatever git does
    assert gate._makes_checkouts(box.root) is True and late == []


def test_that_read_is_two_git_processes_a_repository_at_most(box, monkeypatch):  # noqa: F811
    """And one more for them all, which reads the user's safe directories."""
    box.key(OFF)
    fake, count = box.tmp / "counted", box.tmp / "count"
    fake.mkdir()
    (fake / "git").write_text("#!/bin/sh\necho x >> '%s'\nexec '%s' \"$@\"\n"
                              % (count, shutil.which("git")))
    (fake / "git").chmod(0o755)
    repos = [os.path.realpath(box.tree), other(box, "r1"), other(box, "r2")]
    with monkeypatch.context() as m:
        m.setenv("PATH", "%s:%s" % (fake, os.environ["PATH"]))
        for n, repo in enumerate(repos, 1):
            waits(box, repo, repo)
            count.write_text("")
            assert gate._makes_checkouts(box.root) is False
            assert 0 < len(count.read_text().split()) <= 2 * n + 1


@pytest.mark.parametrize("cache", ["absent", "a link", "a file"], indirect=True)
def test_the_key_is_not_read_where_the_look_is_not_refused(on, cache, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(gate, "_makes_checkouts", asked.append)
    assert [x[:2] for x in starts(on, ["true"])] == [(0, [])] * 2 and asked == []


def test_that_read_says_what_the_jobs_own_read_says(box):  # noqa: F811
    """`land.commit_form` at main, a refusal being not on; and a repository with no main."""
    waits(box, os.path.realpath(box.tree))
    cases = {name: (("100644", data), want) for name, (data, want) in GOOD.items()}
    cases.update((name, (what, False)) for name, what in BAD.items())
    cases.update({"no entry": (None, False), "executable": (("100755", ON.encode()), True)})
    for name, (what, want) in cases.items():
        git(box.path, "update-ref", "refs/heads/main", entry_at(box, what))
        assert gate._makes_checkouts(box.root) is want, name
    git(box.path, "update-ref", "refs/heads/main", entry_at(box, ("100644", ON.encode())))
    git(box.path, "update-ref", "refs/heads/main-x", "refs/heads/main")
    assert gate._makes_checkouts(box.root) is True
    git(box.path, "update-ref", "-d", "refs/heads/main")
    assert gate._makes_checkouts(box.root) is False


def test_that_read_finds_the_file_among_others(box):  # noqa: F811
    """Whatever is beside it in its folder, before it and after it (review 13, note 3)."""
    top = Path(CONFIG).parent
    beside = [(str(top / name), "x\n") for name in ("a.yaml", "config", "config.yaml.old",
                                                    "config.yam/x", "z/config.yaml")]
    waits(box, other(box, "off", beside + [(CONFIG, OFF)]), other(box, "none", beside))
    assert gate._makes_checkouts(box.root) is False
    waits(box, other(box, "on", beside + [(CONFIG, ON)]))
    assert gate._makes_checkouts(box.root) is True


@pytest.mark.parametrize("cache", ["unreadable"], indirect=True)
@pytest.mark.parametrize("name, broken", [
    ("refs/heads/refs/heads/main", False), ("refs/tags/refs/heads/main", False),
    ("refs/refs/heads/main", False), ("refs/remotes/refs/heads/main", False),
    ("refs/tags/refs/heads/main", True)], ids=["branch", "tag", "ref", "remote", "broken main"])
def test_that_read_takes_main_by_its_full_name_alone(box, cache, name, broken):  # noqa: F811
    """Where a repository has no `refs/heads/main`, or one that holds no sha, git reads that name
    as another ref whose name ends in it. The key there is not main's (review 13, block 1)."""
    repo = other(box, "r", [(CONFIG, ON)])
    [gid] = waits(box, repo)
    assert gate._makes_checkouts(box.root) is True
    git(repo, "checkout", "-q", "-b", "trunk")
    git(repo, "update-ref", "-d", "refs/heads/main")
    git(repo, "update-ref", name, "HEAD")
    if broken:
        Path(repo, ".git", "refs", "heads", "main").write_text("garbage\n")
        with pytest.raises(checkout.CheckoutError):
            land.main_commit(repo)
    else:
        assert land.main_commit(repo) is None
    assert gate._makes_checkouts(box.root) is False
    logs = []
    gate.serve(box.root, fx(logs))
    assert (logs, box.result(gid)["exit"]) == ([], 0)


def test_that_read_takes_the_users_safe_directories(on, monkeypatch):  # noqa: F811
    """Another user's repository is read where the user allows it, and is else not on."""
    waits(on, os.path.realpath(on.tree))
    other_owner(on, monkeypatch)
    assert gate._makes_checkouts(on.root) is False
    with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as fh:
        fh.write("[safe]\n\tdirectory = %s\n" % os.path.realpath(on.tree))
    assert gate._makes_checkouts(on.root) is True


# ---- who reads it -------------------------------------------------------------------------------

def test_neither_scan_nor_the_remote_reads_a_ref(real, pub):  # noqa: F811
    """A ref of another job holds a commit whose tree and message are refused. The landing's two
    scans are the root's own, and what main's head is sent as brings nothing of it."""
    box = real
    note = {"notes.md": "a %s note\n" % TERM}
    refused = step(box, note)
    git(box.path, "update-ref", HELD + "20261219-101112-7", refused)
    git(box.tree, "reset", "-q", "--hard", "HEAD^")
    (box.out / "scan").write_text("exec %s -B %s/scripts/root-hygiene --require-private \"$@\"\n"
                                  % (PY, TOP))
    text = (box.tree / "Makefile").read_text().split("hygiene:\n")[0]
    write(box.tree, {"Makefile": text + "hygiene:\n\t@sh {0}\nhygiene-range:\n"
                     "\t@sh {0} --range \"$(RANGE)\"\n".format(box.out / "scan")})
    git(box.tree, "commit", "-qm", "work: the root's scans", "--", "Makefile")
    box.key(ON)
    box.join_main()
    make = ["make", "hygiene-range", "RANGE=main..%s" % refused]
    red = subprocess.run(make, cwd=box.tree, env=land.bare_env(), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    assert red.returncode == 2 and "notes.md  person" in red.stdout       # read, it is refused
    box.hook("git for-each-ref '--format=%%(refname)' > %s/own" % box.out, looks(box))
    rc, out, err = box.land()
    assert (rc, out) == (0, "land scratch: ok %s, main readied\n" % box.sha), err
    mine = ref(box, newest(box), box.sha)
    other = "%s20261219-101112-7 %s" % (HELD, refused)
    assert sorted(box.said("refs")) == sorted([mine, other])
    assert box.said("own") == ["refs/heads/main"] and held(box) == other
    rc, out, err = publish_(box)
    assert (rc, out) == (0, "publish scratch: ok %s, pushed to origin\n" % box.main()), err
    assert bare_main(box) == box.main() and held(box) == other
    assert git(box.bare, "for-each-ref", "refs/agentik/") == ""
    assert subprocess.run(["git", "cat-file", "-e", refused], cwd=box.bare,
                          stderr=subprocess.DEVNULL).returncode != 0


# ---- the first run in the checkout's form, by hand ----------------------------------------------

@pytest.mark.parametrize("key", [None, OFF], ids=["no file", "no key"])
def test_the_three_words_by_hand_run_one_check_in_a_checkout(box, key):  # noqa: F811
    """main holds no key, so `gate run --check` queues today's form. The job of the other form is a
    command of `gate run`, by the branch's own launcher, and its record is of form 1."""
    if key:
        box.key(key)
    main, tree = box.main(), os.path.realpath(box.tree)
    assert box.record(box.check())["worktree"] == tree and box.said("pwd") == [tree]
    box.hook(looks(box))
    rc, out, err = run("gate", "run", tree, "--label", "s2aa", "--", *words(box))
    assert rc == 0, err
    gid = out.split()[1]
    assert box.result(gid)["exit"] == 0, box.log(gid)
    assert box.said("revs") == [box.sha, main] and box.count() == 2
    assert box.said("pwd")[0].endswith("/%s/tree" % gid)
    assert box.said("refs") == [ref(box, gid, box.sha)]
    rec = box.record(gid)
    assert set(rec) == FORM_KEYS and rec["checkout"] == {"form": 1, "venvs": {}}
    assert (rec["worktree"], rec["head"], rec["main"]) == (tree, box.sha, main)
    assert (rec["exit"], rec["cut"], rec["clean"]) == (0, None, True)
    assert box.folders() == [] and held(box) == ""
