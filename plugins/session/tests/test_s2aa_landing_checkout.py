"""Row s2aa-gate-checkout, packet 3: with `gate.checkout: commit` at the main a landing or a
batch-merge read first, its scans and its check run in one checkout the gate makes, its record is
one of a check in a checkout, and nothing of it is left.

Every repository, queue, home, cache and virtualenv is made up, under the test's temp folder, as
in `test_s2aa_check_job.py`; each landing is a job of the gate's own runner, in this process."""
import os
import time

import pytest

from agentik_runner import checkout
from claude_session import gate, land, publish
import test_nw5_check_proof as nw5
from test_nw5_check_proof import git, run
from test_s2aa_check_job import (  # noqa: F401  (box, on: the fixtures)
    CONFIG, FLOW, FORM_KEYS, OFF, ON, box, on)
from test_s2aa_runner_publish import held_job, proved, ready
from test_sq4_tree_proof import pub  # noqa: F401  (a fixture)

KILL = "kill -9 $(ps -o pgid= -p $$)"
LANDING = ["range", "check", "hygiene", "range", "range"]
BATCH = ["hygiene", "range", "check"]
MAKEFILE = """.PHONY: check hygiene hygiene-range
check:
\t@sh ./say.sh check
hygiene:
\t@sh ./say.sh hygiene
hygiene-range:
\t@sh ./say.sh range
"""
SAY = """echo "$1|$(pwd -P)|$(git rev-parse refs/heads/main)|$(git rev-parse HEAD)" >> {out}/steps
[ ! -e {out}/$1-hook ] || . {out}/$1-hook
"""
UNGUARDED = """.PHONY: check hygiene-range
check:
\t@true
hygiene-range:
\t@git diff --check $(RANGE)
"""
HIDES = "*.txt -whitespace\n"     # settle refuses `-diff`, and not this one


def steps_of(box):
    """The branch's recipes tell where each step ran; main is merged in, as a landing asks."""
    (box.tree / "Makefile").write_text(MAKEFILE)
    (box.tree / "say.sh").write_text(SAY.format(out=box.out))
    git(box.tree, "add", "Makefile", "say.sh")
    git(box.tree, "commit", "-qm", "work: the steps")
    box.join_main()
    return box


@pytest.fixture
def lands(on):
    return steps_of(on)


def step_hook(box, step, *lines):
    path = box.out / (step + "-hook")
    path.write_text("\n".join(lines) + "\n") if lines else path.unlink()


def steps(box, clear=True):
    path = box.out / "steps"
    got = [ln.split("|") for ln in path.read_text().splitlines()] if path.exists() else []
    if clear and got:
        path.unlink()
    return got


def top(box):
    return os.path.realpath(checkout.root_for(str(box.root), os.environ))


def in_checkout(box, gid, kinds, sha, main):
    tree = os.path.join(top(box), gid, "tree")
    assert steps(box) == [[kind, tree, main, sha] for kind in kinds]


def newest(box):
    return max((n for n in os.listdir(gate.gate_dir(box.root)) if gate.ID.match(n)),
               key=lambda n: (n[:15], int(n[16:])))


def key_lines(box, gid, opens="land-step: checkout: gate.checkout"):
    return [ln for ln in box.log(gid).splitlines() if ln.startswith(opens)]


def second(box):
    """The branches `work` and `two`, both on main, and the words of their batch-merge."""
    two = box.path / ".claude" / "worktrees" / "two"
    git(box.path, "worktree", "add", "-q", "-b", "two", str(two), "main")
    sha = box.commit("two.txt", "two\n", cwd=two)
    (box.tmp / "msg2").write_text("Merge two: land the second\n")
    return [str(box.path), "work", box.sha, str(box.message), "two", sha, str(box.tmp / "msg2")]


def refs(box):
    return git(box.path, "for-each-ref", "--format=%(refname) %(objectname)")


# ---- G2 and G5: a landing ---------------------------------------------------------------------

def test_a_landing_runs_in_one_checkout_and_its_record_is_of_that_form(lands):
    lands.venv()
    main, worktree = lands.main(), os.path.realpath(lands.tree)
    rc, out, err = lands.land()
    gid = newest(lands)
    assert (rc, out) == (0, "land scratch: ok %s, main readied\n" % lands.sha), err
    in_checkout(lands, gid, LANDING, lands.sha, main)
    rec = lands.record(gid)
    assert set(rec) == FORM_KEYS
    assert (rec["worktree"], rec["main"], rec["head"]) == (worktree, main, lands.sha)
    assert rec["checkout"]["form"] == 1 and list(rec["checkout"]["venvs"]) == [".venv"]
    assert (rec["exit"], rec["cut"], rec["clean"]) == (0, None, True)
    assert lands.folders() == [] and not lands.tree.exists()
    assert proved(lands) == "the landing %s, main's head its merge" % gid


def test_a_kept_check_saves_the_check_alone(lands):
    main = lands.main()
    kept = lands.check()
    steps(lands)
    rc, out, err = lands.land()
    assert (rc, out) == (0, "land scratch: ok %s, main readied, check %s\n" % (lands.sha, kept)), err
    in_checkout(lands, newest(lands), [k for k in LANDING if k != "check"], lands.sha, main)
    assert lands.folders() == []


def test_a_landings_own_check_is_kept_for_the_next(lands):
    step_hook(lands, "hygiene", "exit 3")
    rc, out, err = lands.land()
    first = newest(lands)
    assert (rc, out) == (2, "land scratch: red hygiene exit 2\n"), err
    assert lands.record(first)["exit"] == 0 and lands.folders() == []
    assert lands.kept(ours=lands.main()) == (first, "")
    step_hook(lands, "hygiene")
    steps(lands)
    rc, out, err = lands.land()
    assert (rc, out) == (0, "land scratch: ok %s, main readied, check %s\n"
                         % (lands.sha, first)), err


def test_a_red_landing_voids_a_kept_check(lands):
    kept, main = lands.check(), lands.main()
    assert lands.kept() == (kept, "")
    step_hook(lands, "check", "exit 3")
    rc, out, err = lands.land("--fresh")
    red = newest(lands)
    assert (rc, out, lands.main()) == (2, "land scratch: red check exit 2\n", main), err
    rec = lands.record(red)
    assert (rec["exit"], set(rec)) == (2, FORM_KEYS)
    assert lands.kept() == (None, "%s exit 2" % red)
    lands.rewrite(red, tree="0" * 40)           # by its worktree, the builder's
    assert lands.kept() == (None, "%s is red after %s" % (red, kept))


def test_a_dry_landing_makes_none(lands):
    kept = lands.check()
    steps(lands)
    rc, out, err = lands.land("--dry-run")
    assert rc == 0 and "check: would take %s\n" % kept in out, err
    assert steps(lands) == [] and lands.folders() == []


@pytest.mark.parametrize("step", ["range", "check", "hygiene"])
def test_a_landing_that_is_killed_leaves_none(lands, step):
    main = lands.main()
    step_hook(lands, step, "ls %s > %s/stood" % (top(lands), lands.out), KILL)
    lands.land()
    gid = newest(lands)
    assert lands.result(gid)["exit"] == 137, lands.log(gid)
    assert lands.said("stood") == [gid] and lands.folders() == []
    assert (lands.main(), lands.tree.is_dir()) == (main, True)


def wall(box, *words):
    """A job whose wall falls once the check's recipe runs: its id."""
    step_hook(box, "check", "touch %s/started" % box.out, "sleep 30")
    e = gate.enqueue(box.root, os.path.realpath(box.path), [*gate.self_argv(), "gate", *words],
                     dict(os.environ), [], 600, "", None, time.time())
    now, begun = gate.Fx().now, time.monotonic()

    def clock():
        late = time.monotonic() - begun > 60
        done = not box.folders() and any(r["exit"] == 124 for _, r in land.check_records(box.root))
        return now() + (1000 if late or (box.out / "started").exists() else 0) \
            + (3000 if late or done else 0)

    gate.serve(box.root, gate.Fx(idle=0, poll=0.05, now=clock, grace=2000))
    return e["id"]


def test_the_wall_leaves_none(lands):
    main = lands.main()
    gid = wall(lands, "land", "--in-job", str(lands.path), "work", lands.sha, str(lands.message))
    result, rec = lands.result(gid), lands.record(gid)
    assert (result["exit"], result["cut"]) == (124, gate.CUT_WALL), lands.log(gid)
    assert "land scratch: red cut exit 124" in lands.log(gid)
    assert (set(rec), rec["exit"], rec["cut"]) == (FORM_KEYS, 124, gate.CUT_WALL)
    assert lands.folders() == [] and lands.main() == main


def test_the_record_holds_the_pinned_main_and_not_the_one_that_is_there(lands):
    """Main moves between the checkout's making and the check."""
    main = lands.main()
    step_hook(lands, "range", "git -C %s -c user.name=t -c user.email=t commit -q --allow-empty "
              "-m moved" % lands.path)
    rc, out, err = lands.land()
    assert (rc, out) == (1, "land scratch: red sha exit 1\n"), err
    rec = lands.record(newest(lands))
    assert lands.main() != main and (rec["main"], rec["exit"], rec["clean"]) == (main, 0, True)


# ---- K1 and K2 (P3-10): what is judged stays what was made ------------------------------------

JUDGED = """.PHONY: check hygiene hygiene-range
check:
\t@%s
hygiene:
\t@grep -q '^allowed$$' .hygiene-allow
hygiene-range:
\t@git diff --check $(RANGE)
"""
ALLOW = "echo allowed > .hygiene-allow"
# A check's recipe, the tracked allow list, a file's text, and the red where nothing was done or,
# in the checkout, the line of the log that says what was.
DOES = {
    "control: the tree's scan is red": ("true", "clean\n", "x\n", None),
    "edits the tracked allow list": (ALLOW, "clean\n", "x\n", ".hygiene-allow"),
    "commits that edit": (ALLOW + "; git add .hygiene-allow; git -c user.name=t -c user.email=t "
                          "commit -qm z", "clean\n", "x\n", "HEAD is "),
    "control: the range's scan is red": ("true", "allowed\n", "a space \n", None),
    "moves main to HEAD": ("git update-ref refs/heads/main HEAD", "allowed\n", "a space \n",
                           "refs/heads/main is "),
    "edits a tracked file": ("echo x > more.txt", "allowed\n", "x\n", "more.txt"),
    "leaves an untracked file": ("echo x > left", "allowed\n", "x\n", "left"),
    "leaves an entry of the index": ("echo x > left; git add left; rm left", "allowed\n", "x\n",
                                     "AD left"),
}


def branch_of(box, files):
    for name, text in files.items():
        (box.tree / name).write_text(text)
    git(box.tree, "add", *files)
    git(box.tree, "commit", "-qm", "work: the recipes")
    box.join_main()


@pytest.mark.parametrize("case", list(DOES))
def test_what_the_check_does_to_the_commit_lands_nothing(on, case):
    recipe, allow, text, why = DOES[case]
    branch_of(on, {"Makefile": JUDGED % recipe, ".hygiene-allow": allow, "f.txt": text})
    main = on.main()
    rc, out, err = on.land()
    gid = newest(on)
    assert (rc, out) == ((2, "land scratch: red hygiene exit 2\n") if why is None else
                         (1, "land scratch: red checkout exit 1\n")), err
    assert why is None or why in on.log(gid)
    rec = on.record(gid)
    assert (rec["exit"], rec["clean"]) == (0, why is None)      # one rule: the record's too
    assert on.main() == main and on.folders() == [] and on.tree.is_dir()
    assert proved(on) is None and proved(on, on.sha) is None
    assert on.kept(ours=main)[0] == (gid if why is None else None)


@pytest.mark.parametrize("writes", [False, True], ids=["control", "writes"])
def test_what_the_messages_scan_does_never_reaches_the_check(on, writes):
    branch_of(on, {"state": "bad\n", "Makefile":
                   ".PHONY: check hygiene-range\ncheck:\n\t@grep -q good state\nhygiene-range:\n"
                   "\t@%s\n" % ("echo good > state" if writes else "true")})
    main = on.main()
    rc, out, err = on.land()
    gid = newest(on)
    assert (rc, out) == ((1, "land scratch: red checkout exit 1\n") if writes else
                         (2, "land scratch: red check exit 2\n")), err
    assert (gate.entry_dir(on.root, gid) / "check.json").exists() is not writes
    assert on.main() == main and on.folders() == [] and proved(on) is None


@pytest.mark.parametrize("step", ["range", "hygiene"])
def test_a_change_with_a_kept_check(lands, step):
    kept, main = lands.check(), lands.main()
    steps(lands)
    step_hook(lands, step, "echo x > left")
    rc, out, err = lands.land()
    said = ", check " + kept if step == "hygiene" else ""       # taken by then, and said
    assert (rc, out) == (1, "land scratch: red checkout exit 1%s\n" % said), err
    assert [x[0] for x in steps(lands)] == LANDING[:1] + ["hygiene"] * (step == "hygiene")
    assert lands.main() == main and lands.folders() == [] and proved(lands) is None


def test_a_check_job_that_moves_main_or_head_is_not_clean(lands):
    """`gate run --check` reads the same rule."""
    for line in ("git update-ref refs/heads/main HEAD",
                 "git -c user.name=t -c user.email=t commit -q --allow-empty -m z"):
        step_hook(lands, "check", line)
        rec = lands.record(lands.check())
        assert (rec["exit"], rec["clean"]) == (0, False), line
    assert lands.kept()[0] is None


@pytest.mark.parametrize("step", BATCH)
def test_a_change_in_a_batch_merge_lands_nothing(lands, step):
    words, before = second(lands), refs(lands)
    step_hook(lands, step, "echo '# more' >> Makefile")
    rc, out, err = run("gate", "train", *words)
    assert (rc, out) == (1, "train scratch: red checkout exit 1, none landed\n"), err
    assert [x[0] for x in steps(lands)] == BATCH[:BATCH.index(step) + 1]
    assert refs(lands) == before and lands.folders() == [] and proved(lands) is None


# ---- G3 and G5: a batch-merge -----------------------------------------------------------------

def test_a_batch_merge_runs_in_one_checkout(lands):
    words, m0 = second(lands), lands.main()
    rc, out, err = run("gate", "train", *words)
    gid, s = newest(lands), lands.main()
    assert (rc, out.splitlines()[-1]) == (0, "train scratch: ok %s, 2 cars, check %s" % (s, gid)), \
        lands.log(gid)
    in_checkout(lands, gid, BATCH, s, m0)
    rec = lands.record(gid)
    assert set(rec) == FORM_KEYS and rec["checkout"] == {"form": 1, "venvs": {}}
    assert (rec["worktree"], rec["main"], rec["head"]) == (os.path.realpath(lands.path), m0, s)
    assert (rec["exit"], rec["clean"]) == (0, True)
    assert lands.folders() == []
    who = "--format=%cn <%ce>"                  # the user's, in the linked worktree
    assert git(lands.path, "log", "-1", who, s) == git(lands.path, "log", "-1", who, lands.sha)
    assert proved(lands) == "the train %s, main's head its last merge" % gid
    assert publish.record_proves(lands.root, str(lands.path), s, True) is not None
    assert publish.record_proves(lands.root, str(lands.path), s, False) is None


SHALLOW ="git rev-parse HEAD > \"$(git rev-parse --git-common-dir)/shallow\""


def test_a_check_that_makes_the_repository_shallow_lands_nothing(on):
    """P3-13, review 6's F1: with the key on, a shallow file would narrow the range's scan to
    one commit of those the landing brings, and the landing merged."""
    counts = on.out / "range-count"
    branch_of(on, {"Makefile": ".PHONY: check hygiene hygiene-range\ncheck:\n\t@%s\nhygiene:\n"
                   "\t@true\nhygiene-range:\n\t@git rev-list --count $(RANGE) >> %s\n"
                   % (SHALLOW.replace("$", "$$"), counts)})
    main = on.main()
    rc, out, err = on.land()
    gid = newest(on)
    assert (rc, out) == (1, "land scratch: red checkout exit 1\n"), err
    assert "shallow" in on.log(gid)
    assert on.record(gid)["clean"] is False
    assert len(counts.read_text().split()) == 1           # the message's scan alone ran
    assert on.main() == main and on.folders() == [] and proved(on) is None


@pytest.mark.parametrize("step", BATCH)
def test_a_batch_merge_whose_repository_is_made_shallow_lands_nothing(lands, step):
    words, before = second(lands), refs(lands)
    step_hook(lands, step, SHALLOW)
    rc, out, err = run("gate", "train", *words)
    assert (rc, out) == (1, "train scratch: red checkout exit 1, none landed\n"), err
    assert "shallow" in lands.log(newest(lands))
    assert [x[0] for x in steps(lands)] == BATCH[:BATCH.index(step) + 1]
    assert refs(lands) == before and lands.folders() == [] and proved(lands) is None


@pytest.mark.parametrize("step", ["range", "check"])
def test_a_red_batch_merge_moves_nothing(lands, step):
    words, before = second(lands), refs(lands)
    step_hook(lands, step, "exit 3")
    rc, out, err = run("gate", "train", *words)
    assert (rc, out) == (2, "train scratch: red %s exit 2, none landed\n"
                         % ("check" if step == "check" else "hygiene")), err
    tree = os.path.join(top(lands), newest(lands), "tree")
    assert {x[1] for x in steps(lands)} == {tree}
    assert refs(lands) == before and lands.folders() == []


def test_a_killed_batch_merge_leaves_no_checkout(lands):
    words, before = second(lands), refs(lands)
    step_hook(lands, "check", KILL)
    run("gate", "train", *words)
    gid = newest(lands)
    assert lands.result(gid)["exit"] == 137, lands.log(gid)
    assert [x[1] for x in steps(lands)] == [os.path.join(top(lands), gid, "tree")] * 3
    assert lands.folders() == [] and refs(lands) == before


# ---- G4: whose key ----------------------------------------------------------------------------

def branch_key(box, text):
    path = box.tree / CONFIG
    if text is None:
        git(box.tree, "rm", "-qf", CONFIG)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        git(box.tree, "add", "-f", CONFIG)
    git(box.tree, "commit", "-qm", "work: the key")
    box.sha = git(box.tree, "rev-parse", "HEAD")


BROKEN = "gate:\n  checkout: commit\n  checkout: [\n"


@pytest.mark.parametrize("text", [None, OFF, BROKEN, "gate:\n  checkout: no\n"],
                         ids=["no file", "no key", "broken", "another value"])
def test_a_branch_cannot_turn_its_own_checkout_off(lands, text):
    main = lands.main()
    branch_key(lands, text)
    rc, out, err = lands.land()
    gid = newest(lands)
    assert rc == 0, err
    in_checkout(lands, gid, LANDING, lands.sha, main)
    assert set(lands.record(gid)) == FORM_KEYS and key_lines(lands, gid) == []


@pytest.mark.parametrize("by", ["landing", "batch-merge"])
def test_a_main_whose_file_is_broken_lets_its_repair_through(lands, by):
    lands.key(BROKEN)
    lands.join_main()
    branch_key(lands, ON)
    main = lands.main()
    with pytest.raises(checkout.CheckoutError):
        land.commit_form(str(lands.path), main)
    if by == "landing":
        rc, _, err = lands.land()
        kinds, sha = LANDING, lands.sha
    else:
        rc, _, err = run("gate", "train", *second(lands))
        kinds, sha = BATCH, lands.main()
    gid = newest(lands)
    assert rc == 0, err
    in_checkout(lands, gid, kinds, sha, main)
    line, = key_lines(lands, gid)
    assert "gate.checkout in %s at main %s: " % (CONFIG, main[:12]) in line
    assert land.commit_form(str(lands.path), lands.main()) is True
    assert set(lands.record(gid)) == FORM_KEYS and lands.folders() == []


def test_the_branch_that_adds_the_key_is_judged_in_place(box):
    steps_of(box)
    branch_key(box, ON)
    main = box.main()
    rc, out, err = box.land()
    gid = newest(box)
    assert rc == 0, err
    assert steps(box) == [[k, os.path.realpath(box.tree), main, box.sha] for k in LANDING]
    assert set(box.record(gid)) == nw5.KEYS and not os.path.lexists(top(box))
    assert land.commit_form(str(box.path), box.main()) is True
    assert proved(box) == "the landing %s, main's head its merge" % gid


# ---- K7 (P2-17): a file session reads is never refused for its form ---------------------------

@pytest.mark.parametrize("more", ["", ON], ids=["no key", "key on"])
@pytest.mark.parametrize("by", ["landing", "batch-merge"])
def test_a_flow_value_at_main_does_not_turn_the_form(box, by, more):
    box.key(FLOW + more)
    steps_of(box)
    if by == "landing":
        rc, out, err = box.land()
        kinds, where = LANDING, os.path.realpath(box.tree)
    else:
        rc, out, err = run("gate", "train", *second(box))
        kinds, where = BATCH, None
    gid = newest(box)
    assert rc == 0, box.log(gid)
    if by == "batch-merge":
        where = os.path.join(os.path.realpath(box.path), ".claude", "worktrees", "train-" + gid)
    if more:
        where = os.path.join(top(box), gid, "tree")
    assert [x[:2] for x in steps(box)] == [[kind, where] for kind in kinds]
    assert set(box.record(gid)) == (FORM_KEYS if more else nw5.KEYS)
    assert key_lines(box, gid) == [] and box.folders() == []
    assert os.path.isdir(top(box)) is bool(more)


def test_a_flow_value_at_main_leaves_publish_as_it_was(pub, capsys):  # noqa: F811
    s = ready(pub, FLOW)
    gid, err = held_job(pub, capsys)
    rec = pub.record(gid)
    assert (pub.result(gid)["exit"], rec["head"]) == (0, s), pub.log(gid)
    assert set(rec) == nw5.KEYS and "gate.checkout" not in err + pub.log(gid)
    assert os.path.basename(rec["worktree"]).startswith("publish-check-")
    assert proved(pub) is not None and pub.folders() == []


# ---- G7: a checkout that cannot be made -------------------------------------------------------

@pytest.mark.parametrize("by", ["landing", "batch-merge"])
@pytest.mark.parametrize("code", [1, 2])
def test_a_checkout_that_cannot_be_made_is_red_checkout(lands, monkeypatch, code, by):
    if code == 2:
        monkeypatch.setenv("XDG_CACHE_HOME", str(lands.path / ".claude" / "worktrees" / "cache"))
        why = "set XDG_CACHE_HOME outside it"
    else:
        (lands.tmp / "apart").mkdir()
        (lands.venv() / "share").symlink_to(lands.tmp / "apart")
        why = "share"
    if by == "landing":
        before = refs(lands)
        rc, out, err = lands.land()
        line = "land scratch: red checkout exit %d\n" % code
    else:
        words, before = second(lands), refs(lands)
        rc, out, err = run("gate", "train", *words)
        line = "train scratch: red checkout exit %d, none landed\n" % code
    gid = newest(lands)
    assert (rc, out) == (code, line), err
    assert why in lands.log(gid) and steps(lands) == []
    assert refs(lands) == before and lands.folders() == []
    assert not (gate.entry_dir(lands.root, gid) / "check.json").exists()


# ---- G6: what no commit holds -----------------------------------------------------------------

def info(box):
    path = box.path / ".git" / "info" / "attributes"
    path.parent.mkdir(exist_ok=True)
    path.write_text(HIDES)


def hidden(box):
    (box.tmp / "ignore").write_text(".gitattributes\n")
    with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as fh:
        fh.write("[core]\n\texcludesFile = %s\n" % (box.tmp / "ignore"))
    (box.tree / ".gitattributes").write_text(HIDES)


def everywhere(box):
    (box.tmp / "attributes").write_text(HIDES)
    with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as fh:
        fh.write("[core]\n\tattributesFile = %s\n" % (box.tmp / "attributes"))


def spaced(box):
    """A branch that its own range scan refuses, for a space at a line's end."""
    (box.tree / "Makefile").write_text(UNGUARDED)
    (box.tree / "f.txt").write_text("a space at the end \n")
    git(box.tree, "add", "Makefile", "f.txt")
    git(box.tree, "commit", "-qm", "work: a space")
    box.join_main()


@pytest.mark.parametrize("key", [ON, OFF], ids=["key-on", "key-off"])
@pytest.mark.parametrize("split", [None, info, hidden, everywhere],
                         ids=lambda f: f.__name__ if f else "none")
def test_what_no_commit_holds_changes_the_scan_in_place_alone(box, split, key):
    box.key(key)
    spaced(box)
    if split:
        split(box)
    assert git(box.tree, "status", "--porcelain") == ""
    rc, out, err = box.land()
    if split and key == OFF:
        assert (rc, out) == (0, "land scratch: ok %s, main readied\n" % box.sha), err
    else:
        assert (rc, out) == (2, "land scratch: red hygiene exit 2\n"), err
    assert box.folders() == []
