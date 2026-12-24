"""train: two or more ready branches of one repo landed as one gate job (packet sq2a-train; hq
design/36 items 5 to 7 and 9).

  agentik session gate train <repo> <branch> <sha> <merge-file> <branch> <sha> <merge-file>...
  agentik session gate train --in-job <repo> <branch> <sha> <merge-file> ...   the job itself

Each car is a branch, its head's sha and its merge file, in the order given; a train of one is
`gate land` of that car. The job calls land.py's functions and edits none of them. Its steps:

1. The reads, each red naming its car: each merge file (`require_merge_text`); main
   (`require_main`), then its commit, M0; each car's worktree, on one `worktrees` read, and its
   sha (`require_sha`: the branch's head, not on main, and no earlier car's).
2. A scratch worktree, `git worktree add -q --detach <repo>/.claude/worktrees/train-<job id> M0`,
   and in it a link to each name of `check_links` the main checkout holds; a name it lacks is
   not linked, and the check record's `links` say so. At the job's end, green, red or cut, the
   links go, then `git worktree remove --force`, the folder if it stays, `git worktree prune`.
3. Each car readied as a detached copy C, T the scratch head (M0 for car 1, the last merge
   after): where the main checkout's Makefile has `stamp`, the car's sha checked out detached,
   `plan_merge` and `do_merge` against T, then `do_stamp` with `STAMP_BASE` T, so car k is
   stamped above car k-1; C is the head that gives. Its commits are a landing's, closing
   `Gate-Land: <sha>`. No commit is made on a car's branch and no ref is written. With no
   `stamp` target C is the car's sha and the merge is a true merge: none of a ready step's
   work is done there, so a conflict is red merge and a version that does not step is the
   check's red; the cars then land one at a time.
   Before the merge, settle on `T..C`, T given by its commit id (`land.require_settle`): red
   `settle` at the car, none landed (row s2-live-wiring-settle-landing, R5); a linked `refs`,
   `refs/heads` or `refs/heads/main` is red `refs` before main's first read, before each
   settle and before the fast-forward (R6).
4. The merge, in the scratch at T: `git merge --no-ff --commit -F <merge-file> C`, confirmed as
   `land.merge` confirms one; in a stamped repo its tree must be C's, else red merge.
5. Once, after the last merge, in the scratch: `scripts/plugin-version-check` where the tree
   holds it and the manifest (stamped repos), the tree's scan and the range's of
   `M0..<scratch head>`, then `run_check` once, the note `check: runs its own (a train)`; no kept
   check is looked for, and a train is never a flake. Where the seam's `place` gives a checkout
   of the scratch head, main pinned at M0 (row s2aa-gate-checkout), the scans and the check run
   there, as a landing's do, each followed by the same look at whether it changed the checkout
   (`land.unchanged`, red `checkout`), and it is removed before step 6; the commits are made in
   the scratch all the same.
6. Green: `require_main`, main still M0, each car's branch at its sha and its worktree clean,
   `require_no_overlap` of the scratch head, then `git merge --ff-only <scratch head>` in the
   main checkout, which refuses a moved main and loses no commit. Then main's tree must be the
   last car's verdict tree, else red `settle-tree` at that car, main reset to M0 by `git reset
   --merge` only where main is still S with nothing staged beyond it, and none landed; a main
   left at S keeps every car as it is (R5).
7. Each car's `.venv` link, worktree and branch go, as a landing's.

Stdout, green: one line a car, then the train's, exit 0:

  land <repo>: ok <sha>, main readied[, as <C>[, plugin <v>]], check <job id>
  train <repo>: ok <S>, <n> cars[, range not scanned], check <job id>

A red before the fast-forward lands nothing: main, every branch, ref and worktree as they were,
the copies objects no ref names, the scratch worktree gone whatever `worktree add` gave. Its
one line, exit its code; a cut's names no car:

  train <repo>: red <step> exit <code>[, unrun <why>][, at <branch>], none landed

A red after it (a car's `remove` or `branch`, or a cut) leaves main at S: that car's line is
`land <repo>: red remove|branch exit <code>`, the others' land lines stand, and the train's line
is `train <repo>: red <step> exit <code>, at <branch>, main at <S>, check <job id>`, the first
such red's, exit its code. Whether main moved is read again where a cut lands in the read, and
a red there before the cleanup still runs each car's. Notes go to stderr as `train-step: ...`, land's own as `land-step:`.
"""

import os
import signal
import subprocess
import sys

from . import land

USAGE = ("usage: agentik session gate train <repo> <branch> <sha> <merge-file> <branch> <sha> "
         "<merge-file> [<branch> <sha> <merge-file>]...")
STEP = "usage"      # the step reached, for an error that is no Red
CAR = ""            # the car that step is of, for `, at <branch>`
MOVED = ""          # S, once main is fast-forwarded to it: a red then says main stands there
FIRST = ""          # the first car's branch, for a red after the fast-forward that names none
TRIED = ""          # S, once the fast-forward to it is tried: a red then reads main again (T2)
CLEANING = False    # once R8's cleanup has begun: a red after the fast-forward before it runs it
REPO, CARS = "", []


class Car:
    def __init__(self, branch, sha, message):
        self.branch, self.sha, self.message = branch, sha, message
        self.full = self.tree = self.copy = None
        self.plugin = ""


def note(text):
    print("train-step: " + text, file=sys.stderr, flush=True)


def at(step, car=None):
    global STEP, CAR
    STEP, CAR = step, car.branch if car else ""
    land.at(step)


def shape(words):
    """R1: why `words` (repo, then triples) are no train's, or "": a count other than 1 + 3n,
    an empty word, or a branch named twice."""
    if len(words) < 4 or (len(words) - 1) % 3:
        return "%d words, not a repo and triples of branch, sha and merge file" % len(words)
    if not all(isinstance(w, str) and w for w in words):
        return "an empty word"
    branches = words[1::3]
    twice = sorted({b for b in branches if branches.count(b) > 1})
    return "a branch named twice: " + ", ".join(twice) if twice else ""


def head_of(tree):
    return land.read(tree, "rev-parse", "-q", "--verify", "HEAD")[1]


def reads(repo, cars):
    """R3's reads, in order; M0, main's commit."""
    for car in cars:
        at("merge-file", car)
        if not (os.path.isfile(car.message) and os.access(car.message, os.R_OK)):
            raise land.Red("merge-file", note="cannot read " + car.message)
        land.require_merge_text(car.message, car.branch)
    at("refs")
    land.require_refs(repo)
    at("main")
    land.require_main(repo)
    code, m0 = land.read(repo, "rev-parse", "--verify", "-q", land.MAIN + "^{commit}")
    if code != 0:
        raise land.Red("main", note="cannot read " + land.MAIN)
    blocks = land.worktrees(repo)
    for car in cars:
        at("worktree", car)
        car.tree = land.require_worktree(blocks, car.branch)
    seen = {}
    for car in cars:
        at("sha", car)
        car.full = land.require_sha(repo, car.branch, car.sha)
        if car.full in seen:
            raise land.Red("sha", note="%s is %s's sha too: one commit lands once"
                           % (car.full, seen[car.full]))
        seen[car.full] = car.branch
    return m0


def scratch_path(repo, gid):
    """R3: the scratch worktree's path, known before `git worktree add` runs (T1); red where
    something is there already, which is then no train's to remove."""
    at("worktree")
    word = gid if isinstance(gid, str) and gid else "pid-%d" % os.getpid()
    path = os.path.join(repo, ".claude", "worktrees", "train-" + word)
    if os.path.lexists(path):
        raise land.Red("worktree", note="%s is there already" % path)
    return path


def _safe_link_parent(base, name):
    if not isinstance(name, str) or not name or os.path.isabs(name) or "\\" in name \
            or "\0" in name:
        return False
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    cur = base
    for part in parts[:-1]:
        cur = os.path.join(cur, part)
        if os.path.islink(cur) or not os.path.isdir(cur):
            return False
    return True


def scratch_add(repo, path, m0, linked, checks=None):
    """R3: the scratch worktree at M0, then the safe, ignored links the main checkout holds,
    each name put in `linked` once made (ss1 R1)."""
    if checks is None:
        checks = land.PlainChecks()
    at("worktree")
    code = land.run(repo, "git", "worktree", "add", "-q", "--detach", path, m0)
    if code != 0:
        raise land.Red("worktree", code, "git worktree add exit %d: no scratch worktree" % code)
    for name in checks.links(repo):
        try:
            if not _safe_link_parent(path, name):
                note("links: %s not linked (parent folder absent in %s)" % (name, path))
                continue
            src, dst = os.path.join(repo, name), os.path.join(path, name)
            if not os.path.lexists(src):
                note("links: %s not linked (absent in %s)" % (name, repo))
                continue
            if os.path.lexists(dst):
                note("links: %s not linked (already present in %s)" % (name, path))
                continue
            if land.read(path, "check-ignore", "-q", "--", name)[0] != 0:
                note("links: %s not linked (not ignored in %s)" % (name, path))
                continue
            os.symlink(os.path.realpath(src), dst)
            linked.append(name)
        except Exception as err:
            note("links: %s not linked (%s: %s)" % (name, type(err).__name__, err))


def listed(repo, path):
    """Whether git lists `path` among the repo's worktrees."""
    want = os.path.realpath(path)
    return any(ln.startswith("worktree ") and os.path.realpath(ln[9:]) == want
               for ln in land.read(repo, "worktree", "list", "--porcelain")[1].splitlines())


def unlink(path, linked):
    for name in linked:
        if os.path.islink(os.path.join(path, name)):
            os.unlink(os.path.join(path, name))


def scratch_remove(repo, path, linked):
    """R3, T1: the links, the worktree, the folder if it stays, then the prune (rerun's
    finally), whatever `worktree add` or the links gave. A failure is a note, never a line;
    a cut in it lets the rest run (`on_cut` sets SIGTERM aside) and is given back."""
    cut = None
    for step in (lambda: unlink(path, linked),
                 lambda: land.read(repo, "worktree", "remove", "--force", path),
                 lambda: os.path.isdir(path) and subprocess.run(("rm", "-rf", "--", path),
                                                                stdin=land.DEVNULL),
                 lambda: land.read(repo, "worktree", "prune"),
                 lambda: (os.path.lexists(path) or listed(repo, path))
                 and note("scratch: %s stays; remove it and prune by hand" % path)):
        try:
            step()
        except land.Red as red:
            cut = cut or red
        except Exception as err:
            note("scratch: %s: %s" % (type(err).__name__, err))
    if cut:
        note("scratch: a cut came while %s was removed; the removal ran out" % path)
    return cut


def ready_car(scratch, car, ours, stamped):
    """R4: the car as a detached copy above T, its head C; no ref written."""
    if not stamped:
        car.copy = car.full
        return
    at("behind", car)
    code = land.run(scratch, "git", "checkout", "-q", "--detach", car.full)
    if code != 0:
        raise land.Red("behind", code, "git checkout exit %d in %s" % (code, scratch))
    plan = land.plan_merge(scratch, car.full, ours)
    for text in (plan or {}).get("notes", []):
        note(text)
    if plan is not None:
        note("ready: merge %s into a copy of %s in %s" % (ours, car.branch, scratch))
        land.do_merge(scratch, car.branch, car.full, ours, plan)
    land.do_stamp(scratch, car.branch, car.full, ours,
                  land.branch_floor(scratch, car.full, ours, plan))
    car.copy = head_of(scratch)
    if car.copy != car.full:
        car.plugin = land.version_in(scratch)


def merge_car(scratch, car, ours, stamped):
    """R5: the copy merged --no-ff at T with the car's merge file, confirmed; the new head."""
    at("merge", car)
    code = land.run(scratch, "git", "checkout", "-q", "--detach", ours)
    if code != 0:
        raise land.Red("merge", code, "git checkout exit %d in %s" % (code, scratch))
    note("merge: %s into %s in %s" % (car.copy, ours, scratch))
    land.merge(scratch, car.copy, car.message)
    new = head_of(scratch)
    if stamped and land.read(scratch, "rev-parse", new + "^{tree}")[1] != \
            land.read(scratch, "rev-parse", car.copy + "^{tree}")[1]:
        raise land.Red("merge", note="the merge of %s makes a tree other than its own" % car.copy)
    return new


def version_step(scratch):
    """R6: the version check once, under `ready`'s rule."""
    at("version")
    script = os.path.join(scratch, land.VERSION_CHECK)
    if os.path.lexists(script) and not os.path.lexists(os.path.join(scratch, land.MANIFEST)):
        note("version: skipped, no %s in %s" % (land.MANIFEST, scratch))
    elif os.path.lexists(script):
        note("version: %s in %s" % (land.VERSION_CHECK, scratch))
        code = land.run(scratch, script)
        if code != 0:
            raise land.Red("version", code)


def scans(scratch, span, env=None, made=None):
    """R6: the tree's scan, then the range's; "range not scanned" where it has no road.
    `made` is the checkout they run in (`land.place`) and `env` the scans' there, each None in
    the scratch worktree."""
    at("hygiene")
    scan = land.tree_scan(scratch, env)
    if scan is not None:
        shown, argv, its_env = scan
        note("hygiene: %s in %s" % (shown, scratch))
        code = land.run_scan(scratch, "hygiene", argv, its_env)
        if code != 0:
            raise land.Red("hygiene", code)
        land.unchanged(made)
    road = land.range_scan(scratch, env)
    if road is not None:
        shown, argv, its_env = road(span)
        note("hygiene: %s in %s" % (shown, scratch))
        code = land.run_scan(scratch, "hygiene", argv, its_env)
        if code != 0:
            raise land.Red("hygiene", code)
    land.unchanged(made)
    if road is None and scan is not None:
        note(land.unscanned(scratch, span))
        return "range not scanned"
    return ""


def after_check(repo, cars, m0, s):
    """R7's reads, nothing written."""
    at("main")
    land.require_main(repo)
    at("sha")
    land.require_main_unmoved(repo, m0, s, cars[0].branch)
    blocks = land.worktrees(repo)
    for car in cars:
        at("sha", car)
        land.require_sha(repo, car.branch, car.full)
        at("worktree", car)
        land.require_worktree(blocks, car.branch)
    at("main")
    ours, _ = land.require_no_overlap(repo, s, cars[0].branch)
    at("sha")
    if ours != m0:
        land.require_main_unmoved(repo, m0, s, cars[0].branch)
    at("refs")
    land.require_refs(repo)


def settle_car(repo, car, ours):
    """R5 (s2-live-wiring-settle-landing): settle on `T..C`, T the scratch head as a commit id,
    before the car's merge; red `settle` at the car. The tree settle screened."""
    at("settle", car)
    note("settle: %s..%s in %s" % (ours, car.copy, repo))
    return land.require_settle(repo, car.copy, ours)


def merged_tree(scratch, car, new, screened):
    """Review 1, B2: the scratch head after the car's merge has the tree settle screened for
    that car, every car and not the last alone; else red `settle-tree` at the car, before the
    check, and none landed (main is not yet moved)."""
    at("settle-tree", car)
    code, now = land.read(scratch, "rev-parse", "--verify", "-q", new + "^{tree}")
    if code == 0 and now == screened:
        return
    raise land.Red("settle-tree", 1, "the merge of %s at %s makes tree %s, not %s, the tree "
                   "settle screened for %s" % (car.copy, new, now or "(unread)", screened,
                                               car.branch))


def settled_tree(repo, car, m0, s, screened):
    """R5: after the fast-forward, main's tree is the last car's verdict tree; else red
    `settle-tree` at that car, main reset to M0 only where main is still the scratch head and
    nothing is staged beyond it (`land.take_back`), and then none landed. Where main stays at S
    the cars are left as they are, for a person."""
    global MOVED, TRIED, CLEANING
    at("settle-tree", car)
    code, now = land.read(repo, "rev-parse", "--verify", "-q", land.MAIN + "^{tree}")
    if code == 0 and now == screened:
        return
    why = "main's new tree %s is not %s, the tree settle screened for %s" \
        % (now or "(unread)", screened, car.branch)
    took = land.take_back(repo, m0, s)
    if land.read(repo, "rev-parse", "-q", "--verify", land.MAIN)[1] == m0:
        MOVED = TRIED = ""
    else:
        CLEANING = True
    raise land.Red("settle-tree", 1, why + "; " + took)


def forward(repo, s):
    """R7: main fast-forwarded to the scratch head; True once main is there."""
    at("merge")
    note("merge: main fast-forwarded to %s in %s" % (s, repo))
    code = land.run(repo, "git", "merge", "--ff-only", "-q", s)
    if code != 0 or head_of(repo) != s:
        raise land.Red("merge", code or 1, "git merge --ff-only %s exit %d; main as it was"
                       % (s, code))


def cleanup(repo, car, name, gid):
    """R8: one car's worktree and branch, as a landing's; its land line."""
    at("remove", car)
    land.drop_venv_link(car.tree)
    code = land.run(repo, "git", "worktree", "remove", car.tree)
    if code != 0:
        raise land.Red("remove", code, car.tree + " stays")
    at("branch", car)
    if land.read(repo, "merge-base", "--is-ancestor", car.full, land.MAIN)[0] != 0:
        raise land.Red("branch", note="%s is not on main; %s stays" % (car.full, car.branch))
    if land.read(repo, "rev-parse", "--verify", "-q", "refs/heads/" + car.branch)[1] != car.full:
        raise land.Red("branch", note="%s has moved past %s; it stays" % (car.branch, car.full))
    code = land.run(repo, "git", "branch", "-D", car.branch)
    if code != 0:
        raise land.Red("branch", code, car.branch + " stays")
    copy = ", as %s%s" % (car.copy, car.plugin and ", plugin " + car.plugin) \
        if car.copy != car.full else ""
    print("land %s: ok %s, main readied%s%s" % (name, car.sha, copy,
                                                ", check %s" % gid if gid else ""), flush=True)


def main_at(repo):
    """T2: main's commit, and the cut where one lands in the read: `on_cut` has then set SIGTERM
    aside, so the read again runs out."""
    try:
        return land.read(repo, "rev-parse", "-q", "--verify", land.MAIN)[1], None
    except land.Red as cut:
        return land.read(repo, "rev-parse", "-q", "--verify", land.MAIN)[1], cut


def land_cars(repo, cars, name, gid, first=None):
    """R8: each car's cleanup in order, whatever an earlier car's gave; the first red and its
    car, or None. A cut in a car's cleanup (sq2b R5) is that car's red line; `on_cut` has set
    SIGTERM aside, so every later car's cleanup still runs, and the cut is raised after the loop,
    at its car, so the train's line is the last."""
    global CLEANING, CAR
    CLEANING = True
    cut = None
    for car in cars:
        try:
            cleanup(repo, car, name, gid)
        except land.Red as red:
            if red.note:
                note(red.note)
            print("land %s: red %s exit %d" % (name, red.step, red.code), flush=True)
            first = first or (red, car.branch)
            if red.step == "cut" and not cut:
                cut = (red, car.branch)
    if cut:
        CAR = cut[1]
        raise cut[0]
    return first


def train(repo, cars, name, log=None, root=None, gid=None, checks=None):
    """The steps; the exit."""
    global MOVED, TRIED, REPO, CARS
    if checks is None:
        checks = land.PlainChecks()
    REPO, CARS = repo, cars
    m0 = reads(repo, cars)
    stamped = land.stamps(repo)
    scratch, linked, s, cut = None, [], m0, None
    try:
        scratch = scratch_path(repo, gid)
        scratch_add(repo, scratch, m0, linked, checks=checks)
        screened = None
        for car in cars:
            ready_car(scratch, car, s, stamped)
            screened = settle_car(repo, car, s)
            s = merge_car(scratch, car, s, stamped)
            merged_tree(scratch, car, s, screened)
        if stamped:
            version_step(scratch)
        at("checkout")
        made = None
        try:
            made = land.place(checks, repo, s, m0, root, gid, log)
            where, env = (scratch, None) if made is None else (made.tree, checks.scan_env(made))
            unscanned = scans(where, "%s..%s" % (m0, s), env, made)
            at("check")
            note("check: runs its own (a train)")
            # A placed check's record names the main checkout: the scratch is gone with the job.
            land.check(checks, scratch if made is None else repo, root, gid, log, made)
            land.unchanged(made)
        finally:
            land.unplace(made)
        after_check(repo, cars, m0, s)
        TRIED = s
        try:
            forward(repo, s)
        finally:
            here, cut = main_at(repo)
            if here == s:
                MOVED = s
            if cut:
                raise cut
        settled_tree(repo, cars[-1], m0, s, screened)
    finally:
        if scratch:
            cut = scratch_remove(repo, scratch, linked)
    if cut:
        raise cut
    first = land_cars(repo, cars, name, gid)
    if first:
        red, branch = first
        print("train %s: red %s exit %d, at %s, main at %s, check %s"
              % (name, red.step, red.code, branch, s, gid), flush=True)
        return red.code
    print("train %s: ok %s, %d cars%s, check %s" % (
        name, s, len(cars), unscanned and ", " + unscanned, gid), flush=True)
    return 0


def red_after(name, red, branch, s, gid):
    """R8: a red once main has moved; main stands at S."""
    if red.note:
        note(red.note)
    print("train %s: red %s exit %d, at %s, main at %s, check %s"
          % (name, red.step, red.code, branch, s, gid), flush=True)


def log_lines(path, gid, name):
    """R8: the job log's lines that open `land <name>: ` or `train <name>: `, in order, from
    its last 64 KiB, the gate's own `gate <gid>: ` lines skipped; [] where it is unreadable."""
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - 65536))
            lines = [ln.strip() for ln in fh.read().decode(errors="replace").splitlines()]
    except (OSError, ValueError, TypeError):
        return []
    skip, opens = "gate %s: " % gid, ("land %s: " % name, "train %s: " % name)
    return [ln for ln in lines if ln.startswith(opens) and not ln.startswith(skip)]


def main(argv, log=None, root=None, gid=None, checks=None):
    global FIRST, MOVED
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")
    signal.signal(signal.SIGTERM, land.on_cut)
    for drop in land.DROPPED:
        os.environ.pop(drop, None)
    name = "?"
    try:
        why = shape(argv)
        if why or len(argv) < 7:
            raise land.Red("usage", 2, (why or "one car: gate land lands it") + "; " + USAGE)
        at("repo")
        name = os.path.basename(os.path.normpath(argv[0]))
        repo = land.resolve_repo(argv[0])
        name = os.path.basename(repo)
        cars = [Car(argv[i], argv[i + 1], os.path.abspath(argv[i + 2]))
                for i in range(1, len(argv), 3)]
        FIRST = cars[0].branch
        return train(repo, cars, name, log, root, gid, checks=checks)
    except Exception as err:
        red = err if isinstance(err, land.Red) else land.Red(STEP, 1, "%s: %s"
                                                             % (type(err).__name__, err))
        if TRIED and not MOVED and main_at(REPO)[0] == TRIED:
            MOVED = TRIED           # T2: main holds the train's merges, whatever cut the read
        if MOVED:
            note("main stands at %s, fast-forwarded before this red" % MOVED)
            branch = CAR or FIRST
            if not CLEANING:
                try:
                    land_cars(REPO, CARS, name, gid)
                except Exception as err:
                    note("cleanup: %s: %s" % (type(err).__name__, err))
            red_after(name, red, branch, MOVED, gid)
            return red.code
        if red.note:
            note(red.note)
        print("train %s: red %s exit %d%s%s, none landed"
              % (name, red.step, red.code, red.unrun and ", unrun " + red.unrun,
                 red.step != "cut" and CAR and ", at " + CAR or ""), flush=True)
        return red.code
