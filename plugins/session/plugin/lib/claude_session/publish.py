"""publish: main's head, proven checked green by the gate, scanned and pushed (packet land5-publish).

  agentik session gate publish <repo>... [--install] [--dry-run]
  agentik session gate land --push [--install] [--dry-run] <repo> <branch> <sha> <merge-file>

It runs in the caller's own process, never in a gate job, since only a main sitting may push;
the push queues nothing. `--install` (packet land5b-install, deliver.py) follows each ok
publish line with that repo's install line, after the caller refusal below has held; its `make
install` alone is a gate job. Each <repo> is resolved as `land.resolve_repo` does (a bare name is that checkout in ~/code, else the one a folder below; a name with a slash is a
path) and taken in turn. Notes go to stderr as `publish-step: ...`; stdout is one line a repo,
each the last of its turn:

  publish <repo>: ok <S>, pushed to <remote>[, range not scanned]    exit 0
  publish <repo>: ok <S>, already pushed                              exit 0
  publish <repo>: would push <S> to <remote>[, range not scanned]     exit 0, --dry-run
  publish <repo>: held proof: queued <id>                             exit 1, the check queued
  publish <repo>: red <step> exit <code>                              exit <code>

Every repo gets its line, a red one too, and the exit is the first non-zero code, else 0. No
repo, or an unknown flag, is `publish ?: red usage exit 2`.

The caller (step `caller`, before any read of a repo, `--dry-run` too): inside a gate job
(`CLAUDE_SESSION_GATE_JOB` set), a sitting `state.main_sitting` reads as no main one (a helper, a
started or a relay sitting), or `CLAUDE_SESSION_PROFILE=builder` is `publish ?: red caller exit
1`, the note saying which.

A repo's turn. S is the sha of `refs/heads/main`, read once at its start and used by every later
step. `repo`: not the top of a main checkout. `main`: `land.require_main`'s reads (main checked
out; no merge, cherry-pick, revert or rebase under way; nothing staged). `remote`: no
`branch.main.remote`, a `branch.main.merge` other than `refs/heads/main`, a remote whose name
opens with `-`, or one that is no name `git remote` lists (a path or a URL, review 1 lead 2).
R is `refs/remotes/<remote>/main`, read once with S: where it exists and S is R or its
ancestor, nothing more runs and the line is `already pushed`. No fetch is ever made.

`proof`: S is proven checked green by a gate result under the state root (`<root>/gate/<id>/
result.json`), the first of these that holds; a result that is no JSON object, or whose keys are
of the wrong type, is no proof and no error:
- a landing: `exit` 0, `repo` this checkout, `command` the one `gate land` queues, whole:
  this runner's argv (`gate.self_argv()`), then `gate land --in-job <repo> <branch> <sha>
  <merge>` and nothing after, `<repo>` this checkout; and its log's last land line of this repo
  (`gate.last_line`) opens `ok <sha>`, that same `<sha>` (review 1, F1); `make_env` a list
  that holds no `MAKEFILES`, so a landing older than the key proves none (review 2, F1:
  `land.main` drops that name and the other three itself). The sha it proves is
  the one after `, as ` when the line has that part (the head readied from `<sha>`), else
  `<sha>` itself, a prefix allowed, resolved as an object name alone: `git rev-parse
  --disambiguate=<it>` gives exactly one object, S's second parent, so an ambiguous or unknown
  prefix proves nothing (review 1, F3) and a branch or tag of that name changes nothing
  (review 2, F2); S has exactly two parents, its first is the result's `head`, and the proved
  sha's tree is S's.
- a check: `exit` 0, `repo` this checkout, `head` S, `dirty` 0 at the start and at the end,
  `make_env` there and empty (none of `gate.MAKE_ENV` set in the job's environment, review 1
  F2, so a result older than the key proves no check), and
  `command` `make check` alone, or `sh -c` (or `/bin/sh -c`) of the one simple command `make
  check` with redirections (`>`, `>>`, `>|`, `<`, each to a plain word, `N>&M`) and nothing else.
Where no result proves S, a check record (packet sq4-tree-proof, P1 to P5): the newest
`check.json` of this repo's key (`gate.repo_key`) whose `tree` is S's, that one alone, so a
newer record of the tree, red or with no exit yet, decides. It proves S where its `exit` is 0,
`cut` null, `clean` true, `ended` inside `check_age` of now (`land.check_config`), and S is its
`head`; its job's result holds
`make_env` empty; its `env` equals, name for name, `land.env_digest(land.check_env(<its
worktree>, drop))` in this process, `land.env_differs`'s exceptions aside; and no newer red voids it: `land.newer_red` with its id,
its key, its worktree, S's tree and that worktree's branch, as a kept check reads it, nor a
newer result whose exit is not 0 of a `make check` (the form above) or a `--check` job in any
folder whose own `tree` is S's or whose head's tree, read here, is. A merge of the record's
`head` is no proof, though its tree is the same: `make check` reads the first-parent line, so
its verdict is the commit's and never the tree's alone (review 2's ruling). Packet
pp1-publish-proof, R1 (n461): the record's `head` may also be a commit of S's tree whose
parents are S's, in order (`same_line`), so its first-parent line is S's: a record of a merge
with main's first-parent line, as the merge has it, proves that merge made again by hand. Build 2 (review 1)
adds two: an `ended` after now is no proof (R2), and the record's job result holds exit 0
(R3). An in-place check must cover the repository root. A missing worktree needs either
an explicit root marker or the result of publish's own detached check of the recorded
head. A surviving legacy worktree must be a root of this repository. The note is
`the check record <id> of main's tree, main's head its checked head` (`... of its checked head's tree and parents` under R1's second form). A read that fails is no
proof.
With none (packet pp1-publish-proof, R2, n249), `make check` of S is queued as a gate job,
`<runner> gate publish --in-job <repo> <S>` (`check_job`): a worktree of S, detached, under
`<repo>/.claude/worktrees/publish-check-*`, each of `check_links` the checkout has linked in,
`land.run_check` there, so its record is a `--check` record of S, and the worktree removed
after. Its environment is the caller's less those four names. The line is `publish <repo>:
held proof: queued <id>`, exit 1, as a held install's, and the verb never waits: a second
publish after its green takes its record. An open job of the repo and S is the line's, not a
second; where the newest such job is a check that ran and failed (its result and its
`check.json` an exit not 0, no cut, review 1 F1) the line is `red proof exit 1`, its id and log
in the note, nothing queued; one dropped, cut, cancelled or with no record is no verdict, and
S's check is queued again. `--dry-run` queues nothing: `red proof exit 1`, the note
giving the line that makes one, `agentik session gate run <repo> -- make check` on a clean
main, none of those four names set.

Where S itself holds `gate.checkout: commit` in `.claude/agentik/config.yaml` (row
s2aa-gate-checkout; `land.commit_form`, read from S's own blob), a push is proved by a check in a
checkout the gate made and by nothing less: `proof` takes a landing, a batch-merge or a check
record of `checkout.form` 1, and no other `make check`, neither a bare one's result nor a record
made in a worktree. Such a record's environment is compared with what a checkout would be given
now (`land.commit_env`), less `PWD`, and its virtualenvs' digests, as `links`, are not compared;
its folder is never read, so one that is gone moves nothing. `check_job` then runs
`land.check_commit`: S in a checkout under the gate's cache, main pinned at S, the virtualenvs
that the checkout's `components.tsv` names copied from the main checkout, which the record names
as its `worktree`; nothing is made under `.claude/worktrees/`. An open `gate run --check` job of S
is the line's too, and a red one's, and the line that makes a proof by hand is `agentik session
gate run <repo> --check`. A key at S that is refused queues nothing, `red proof exit 2`, and
`proof` then takes what it takes with the key on. Without the key all is as above, the names of
the virtualenvs read from the worktree that `check_job` made, and a record of a checkout proves
nothing.

Where S's `make check` selects components (item 1.4b; `land.components_of`), a proof also covers
every unpublished commit: each component changed over R to S, or that depends on one, not those
over S's first parent alone; every component where R is unknown, unreadable, absent or no ancestor
of S (`land.published`). What the landing, the batch-merge or the check completed is in its record
(`land.COVERAGE`; a landing's that took a kept check, in the record its line names), and one that
is short of what S needs is no proof, `<id> is not taken: <why>` in a note: a second landing on an
unpublished first is held for a check of both. A proof from before the record said so is taken
where what it compared selects every component. `check_job`, and `gate run <repo> --check` by hand,
check those components with the key on and off; a bare `make check` of main compares main with
itself, so it proves nothing there.

`main` again: a tracked file of the working tree that differs from S, read before the scans and
after them, since the tree's scan would read another tree. `hygiene`, by land's roads (packet
lh1-land-hygiene): a repo with no `scripts/hygiene` and no `hygiene:` or `hygiene-range:` line in
the makefile make reads is not scanned; a `scripts/hygiene` that is there and is no executable file is `red
hygiene exit 126` (a shell's code for a file it may not run), before any push (review 2, lead 1).
Else the tree's scan runs in the checkout (`make hygiene` where the target is, else the bare
script), then the range's of `<R's sha>..<S>` (`make hygiene-range RANGE=<span>` where the target
is, else `scripts/hygiene --require-private --commits <span>` when its --help names `--commits`,
as land's own step reads it), each one's output on stderr; a non-zero exit is the line's code,
make's own on a make road, which first passes land's `make -q` read (`land.run_scan`). With no R, or no range road, the range is not scanned and the ok line
ends `, range not scanned`. `push`: `git
push --no-follow-tags <remote> <S>:refs/heads/main` (so no tag rides it where `push.followTags`
is set, review 1 lead 1), the sha and never main's name, never forced, never `--no-verify`, no
other argument; git's lines on stderr, its exit the line's code. `--dry-run`
runs every step but the push (the scans write nothing) and writes no ref.

`gate land --push` refuses as the caller step above before it queues, as `land ?: red caller
exit 1`; `--in-job` with `--push` is `land ?: red usage exit 2`. The job is `gate land`'s,
unchanged. After its ok land line the caller runs a repo's turn here for that repo, and the
publish line follows the land line; the exit is the land's when it is red, else the publish's.
After a red land line nothing is pushed. With `--dry-run` too, land's dry lines, then the dry
publish line. Any other error is `red <step> exit 1` at the step reached, its reason a note.

A train (packet sq2b-train-publish) proves S as well, read first in `proof`'s loop: `exit` 0,
`repo` this checkout, `make_env` a list that holds no `MAKEFILES`, `command` the one `gate
train` queues, whole (`gate.self_argv()`, `gate train --in-job`, this checkout, then two or
more triples of branch, sha and merge file), and its log's last train line of this repo
(`gate.last_line` with `train <name>: `, so every land line is skipped) is `train <name>: ok
<S>, <n> cars[, range not scanned], check <id>`, S whole and never a prefix, n the triples'
count, id the result's. Then n first-parent steps down from S: each commit has exactly two
parents, the n-th's first parent is the result's `head`, and the second parent of the k-th
merge from the bottom is car k's sha or descends from it (`merge-base --is-ancestor`, the sha
resolved as an object name alone). A train's red line, after its fast-forward too, proves
nothing. The note is `the train <id>, main's head its last merge`. `gate train --push
[--install]` refuses as `gate land --push` does, as `train ?: red caller exit 1` or `train ?:
red usage exit 2` with `--in-job`, before it queues; after its ok train line the caller runs one
turn here for that repo, the publish line after the train's, the exit the train's when red,
else the publish's or the install's. A train of one is `gate land`, the flags passed to it.
"""

from __future__ import annotations

import os
import re
import sys

from . import gate, land, state

USAGE = "usage: agentik session gate publish <repo>... [--install] [--dry-run]"
MAIN = land.MAIN
FULL = re.compile(r"\A(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
PREFIX = re.compile(r"\A[0-9a-f]{4,64}\Z")
WORD = r"[A-Za-z0-9_./~+,:@%=-]+"
REDIRECT = r"(?:[0-9]*(?:>>|>\||>|<)[ \t]*%s|[0-9]*[<>]&[ \t]*(?:[0-9]+|-))" % WORD
CHECK_SCRIPT = re.compile(r"\A[ \t\n]*make[ \t]+check(?:[ \t]+%s)*[ \t\n]*\Z" % REDIRECT)
SHELLS = ("sh", "/bin/sh")
NOT_EXECUTABLE = 126        # a shell's exit for a file it found and may not run


def note(text):
    print("publish-step: " + text, file=sys.stderr, flush=True)


def refusal(env):
    """Why this caller may not push, or None (R2)."""
    if gate.JOB_MARK in env:
        return ("this is gate job %s: a push runs in a main sitting's own process, never in a "
                "job" % (env.get(gate.JOB_MARK) or "")[:40])
    if not state.main_sitting(env):
        return ("this is no main sitting (a helper, a started or a relay sitting: "
                "CLAUDE_SESSION_HELPER, CLAUDE_SESSION_DEPTH or RELAY_ROW): only a main sitting "
                "pushes")
    if env.get("CLAUDE_SESSION_PROFILE") == "builder":
        return "the builder profile: a builder never pushes"
    return None


def _zero(x):
    return isinstance(x, int) and not isinstance(x, bool) and x == 0


def _same(path, repo):
    return isinstance(path, str) and bool(path) and os.path.realpath(path) == repo


def _strs(x):
    return isinstance(x, list) and all(isinstance(a, str) for a in x)


def _tree(repo, rev):
    code, out = land.read(repo, "rev-parse", "--verify", "-q", rev + "^{tree}")
    return out if code == 0 and out else None


def is_check_command(command):
    """`make check` alone, or `sh -c` of that one simple command with redirections alone."""
    if not _strs(command):
        return False
    if command == ["make", "check"]:
        return True
    return (len(command) == 3 and command[0] in SHELLS and command[1] == "-c"
            and CHECK_SCRIPT.match(command[2]) is not None)


def landing_proves(doc, repo, name, s, parents):
    """A landing's result proves S: see the docstring's `proof`."""
    command, log, gid, head = (doc.get(k) for k in ("command", "log", "id", "head"))
    if not (_zero(doc.get("exit")) and _same(doc.get("repo"), repo) and _strs(command)
            and isinstance(log, str) and isinstance(gid, str) and isinstance(head, str)):
        return False
    # Review 2, F1: a land.main older than the fix read MAKEFILES; it drops the other three.
    made = doc.get("make_env")
    if not (_strs(made) and "MAKEFILES" not in made):
        return False
    own = [*gate.self_argv(), "gate", "land", "--in-job"]
    if not (len(command) == len(own) + 4 and command[:len(own)] == own
            and _same(command[-4], repo)):
        return False
    given = command[-2]
    prefix = "land %s: " % name
    line = gate.last_line(log, gid, prefix) or ""
    if not line.startswith(prefix + "ok "):
        return False
    rest = line[len(prefix + "ok "):]
    if rest.split(",", 1)[0] != given:
        return False
    if ", as " in rest:
        rest = rest.split(", as ", 1)[1]
    proved = rest.split(",", 1)[0].strip().lower()
    if len(parents) != 2 or not PREFIX.match(proved):
        return False
    first, second = parents
    # An object name alone (review 2, F2): a ref named as the word is never read.
    code, named = land.read(repo, "rev-parse", "--disambiguate=" + proved)
    return (first == head and code == 0 and named.split() == [second]
            and second.startswith(proved)
            and _tree(repo, second) is not None and _tree(repo, second) == _tree(repo, s))


def train_proves(doc, repo, name, s):
    """A train's result proves S (packet sq2b-train-publish, R2): see the docstring's `gate
    train --push` paragraph."""
    command, log, gid, head = (doc.get(k) for k in ("command", "log", "id", "head"))
    if not (_zero(doc.get("exit")) and _same(doc.get("repo"), repo) and _strs(command)
            and isinstance(log, str) and isinstance(gid, str) and isinstance(head, str)):
        return False
    made = doc.get("make_env")
    if not (_strs(made) and "MAKEFILES" not in made):
        return False
    own = [*gate.self_argv(), *gate.TRAIN_JOB]
    words = command[len(own):]
    if not (command[:len(own)] == own and len(words) >= 7 and (len(words) - 1) % 3 == 0
            and _same(words[0], repo)):
        return False
    shas = words[2::3]
    prefix = "train %s: " % name
    parts = (gate.last_line(log, gid, prefix) or "")[len(prefix):].split(", ")
    if len(parts) == 4 and parts[2] == "range not scanned":
        del parts[2]
    if parts != ["ok " + s, "%d cars" % len(shas), "check " + gid]:
        return False
    at = s
    for car in reversed(shas):
        code, out = land.read(repo, "rev-list", "--parents", "-n", "1", at)
        parents = out.split()[1:] if code == 0 else []
        if len(parents) != 2:
            return False
        car = car.lower()
        # An object name alone, as a landing's: a ref named as the word is never read.
        code, named = land.read(repo, "rev-parse", "--disambiguate=" + car) \
            if PREFIX.match(car) else (1, "")
        if code != 0 or len(named.split()) != 1 or land.read(
                repo, "merge-base", "--is-ancestor", named.split()[0], parents[1])[0] != 0:
            return False
        at = parents[0]
    return at == head


def strict_form(repo, s):
    """(whether a check of S is one in a checkout of the commit, "" or why S's key is refused):
    S's own `gate.checkout`. A refused key is the stricter form: no other check proves S."""
    from agentik_runner.checkout import CheckoutError
    try:
        return land.commit_form(repo, s), ""
    except CheckoutError as err:
        return True, err.note


def by_hand(repo, form, s):
    """The command whose green proves a clean main, by the form of S's check. A bare `make check`
    of main compares main with itself, so it checks no component where S selects them."""
    try:
        form = form or land.components_of(repo, s) is not None
    except ValueError:
        form = True
    return "agentik session gate run %s %s" % (repo, "--check" if form else "-- make check")


def check_proves(doc, repo, s):
    """A check's result proves S: see the docstring's `proof`."""
    dirty = doc.get("dirty")
    return (_zero(doc.get("exit")) and _same(doc.get("repo"), repo) and doc.get("head") == s
            and isinstance(dirty, dict) and _zero(dirty.get("start")) and _zero(dirty.get("end"))
            and doc.get("make_env") == [] and is_check_command(doc.get("command")))


def results(root):
    """Each result under the gate that reads as a JSON object, newest id first."""
    try:
        names = [n for n in os.listdir(gate.gate_dir(root)) if gate.ID.match(n)]
    except OSError:
        return
    for n in sorted(names, key=lambda n: (n[:15], int(n[16:])), reverse=True):
        doc = gate._load(gate.result_path(root, n))     # the gate's own reader: a dict or None
        if doc is not None:
            yield n, doc


def main_red(root, gid, repo, s, want):
    """P2's last voiding (packet sq4-tree-proof; build 2, R5): a result newer than `gid` whose
    exit is not 0, of a `make check` or of a `--check` job in any folder, whose own `tree` is
    S's (build 3, S2: so its head need be no object here) or on a head whose tree, read in this
    checkout, is S's (so S itself, or another head of its tree in a third worktree); its id,
    or None. The head of a check in a checkout is the sha its command names, which a result
    written for a runner that died lacks."""
    for n, doc in results(root):
        if not land._newer(n, gid):
            break
        if land._green(doc.get("exit")):
            continue
        command, head = doc.get("command"), doc.get("head")
        if not (is_check_command(command) or gate.check_worktree(command)):
            continue
        commit = gate.commit_check(command)
        head = commit[1] if commit else head
        if doc.get("tree") == want or (isinstance(head, str) and head
                                        and _tree(repo, head) == want):
            return n
    return None


def same_line(repo, head, s):
    """pp1 R1 (n461): `head` is a commit of S's tree whose parents are S's, in order, so its
    first-parent line is S's and so is every second parent: `make check` reads the two alike.
    A branch head's record is no proof of its `--no-ff` merge, whose parents are not its own;
    a record of a merge with main's first-parent line, as the merge has it, is. Read from git
    (a commit's parents are part of its name); a read that fails is False."""
    if not (isinstance(head, str) and FULL.match(head)):
        return False
    lines = []
    for rev in (head, s):
        code, out = land.read(repo, "rev-list", "--parents", "-n", "1", rev)
        words = out.split() if code == 0 else []
        if len(words) < 2 or words[0] != rev:
            return False
        lines.append(words[1:])
    tree = _tree(repo, s)
    return lines[0] == lines[1] and tree is not None and _tree(repo, head) == tree


KEPT = re.compile(r", check (\d{8}-\d{6}-[1-9]\d{0,11})\Z")     # the last words of a landing's line


def covers(repo, s, gid, rec):
    """Whether `rec`, job `gid`'s green record or result, completes every component that is
    unpublished at S (`land.uncovered`); a note where it does not."""
    why = land.uncovered(repo, s, rec, land.published(repo, s)[0])
    if why:
        note("proof: %s is not taken: %s" % (gid, why))
    return not why


def landed(root, gid, doc, prefix, s):
    """What says which components the landing or batch-merge `gid` checked: its result, else its own
    check's record, else the kept check's that its line, opened by `prefix`, names; where none is
    kept, main as the result has it and S."""
    if land.coverage(doc) != {}:
        return doc
    named = KEPT.search(gate.last_line(doc["log"], gid, prefix) or "")
    for at in (gid, named and named.group(1)):
        path = land.check_path(root, at)
        rec = land._regular_record(path) if path is not None else None
        if isinstance(rec, dict):
            return rec
    return {"main": doc.get("head"), "head": s}


def _root_check(repo, gid, rec, doc):
    """Scope of an in-place check. Only publish's own job identifies a removed
    worktree as a root when the record predates the boolean marker."""
    where = rec["worktree"]
    if (rec.get("subdirectory", False) is not False or not os.path.isabs(where)
            or rec.get("id") != gid or doc.get("id") != gid or doc.get("key") != rec["key"]):
        return False
    marked = "subdirectory" in rec
    command = doc.get("command")
    detached = gate.publish_check(command) is not None
    if detached and not (_job_of(command, repo, rec["head"]) and _same(doc.get("repo"), repo)
                         and doc.get("head") == rec["head"]):
        return False
    checked = gate.check_worktree(command)
    if checked and not (_same(checked, where) and _same(doc.get("repo"), where)
                        and doc.get("head") == rec["head"] and gate.commit_check(command) is None):
        return False
    if not os.path.lexists(where):
        return marked or detached
    if not os.path.isdir(where) or land._below_top(where):
        return False
    if marked:
        return True
    common = land.common_dir(where)
    return common is not None and gate._stat_key(common) == rec["key"]


def record_proves(root, repo, s, form=False):
    """A check record of S's tree proves S: see the docstring's `proof`. With `form`, only one of
    a check in a checkout (`land.FORM`); without, none of those. Its note's text, or None; a
    read that fails is no proof."""
    import functools
    import time
    from agentik_runner import checkout
    try:
        want = _tree(repo, s)
        key = gate.repo_key(repo)
        found = next(((n, r) for n, r in land.check_records(root)
                      if want and r.get("key") == key and r.get("tree") == want), None)
        if found is None:
            return None
        gid, rec = found
        if (land._form_venvs(rec) is None) if form else ("checkout" in rec):
            return None
        why = land.empty_base(repo, dict(rec, id=gid)) if form else ""
        if why:                                         # P4-3
            note("proof: " + why)
            return None
        drop, _, age = land.check_config()
        head, ended, where, env = (rec.get(k) for k in ("head", "ended", "worktree", "env"))
        now = time.time()
        # Build 2, R2: an `ended` after now is no proof.
        if not (_zero(rec.get("exit")) and rec.get("cut") is None and rec.get("clean") is True
                and isinstance(ended, (int, float)) and not isinstance(ended, bool)
                and 0 <= now - ended <= age and isinstance(head, str) and head
                and isinstance(where, str) and where and isinstance(env, dict)):
            return None
        # Build 3, S1 (review 2, F1): S is the record's head; a merge of it is no proof.
        # pp1 R1 (n461): or a commit of S's tree and S's parents, in order (`same_line`).
        if head != s and not same_line(repo, head, s):
            return None
        # Build 2, R3: the record's own job result holds exit 0, and `make_env` empty (P5).
        doc = gate._load(gate.result_path(root, gid))
        if doc is None or not _zero(doc.get("exit")) or doc.get("make_env") != []:
            return None
        if not form and not _root_check(repo, gid, rec, doc):
            return None
        # The hardening round, B1: update 19 Part 1.2 (b) holds here as at the kept check.
        if land.substituted(gid, env, repo):
            return None
        # No checkout's environment is read from `where`, which may be gone.
        now_env = land.commit_digest(land.commit_env(
            functools.partial(checkout.environment_now, repo), drop)) if form \
            else land.env_digest(land.check_env(where, drop))
        if land.env_differs(env, now_env, land.held_digest()) is not None:
            return None
        if land.newer_red(root, gid, key, where, want, gate._branch(where) or "") \
                or main_red(root, gid, repo, s, want):
            return None
        if not covers(repo, s, gid, rec):
            return None
        return ("the check record %s of main's tree, main's head %s" % (
            gid, "its checked head" if head == s else "of its checked head's tree and parents"))
    except Exception:                                   # noqa: BLE001 - then no proof
        return None


def proof(root, repo, name, s):
    """What proves S, as a note's text, or None. Where S's check is one in a checkout, a bare
    `make check` proves nothing (design/62, F3)."""
    form = strict_form(repo, s)[0]
    code, out = land.read(repo, "rev-list", "--parents", "-n", "1", s)
    parents = out.split()[1:] if code == 0 else []
    for gid, doc in results(root):
        if train_proves(doc, repo, name, s) \
                and covers(repo, s, gid, landed(root, gid, doc, "train %s: " % name, s)):
            return "the train %s, main's head its last merge" % gid
        if landing_proves(doc, repo, name, s, parents) \
                and covers(repo, s, gid, landed(root, gid, doc, "land %s: " % name, s)):
            return "the landing %s, main's head its merge" % gid
        if not form and check_proves(doc, repo, s) and covers(repo, s, gid, doc):
            return "the check %s on %s" % (gid, s)
    return record_proves(root, repo, s, form)


def _job_of(command, repo, s, common=None):
    """Whether `command` is publish's check of `s` in `repo` (R2), or, with `common`, the
    repository's common directory, given where S's check is one in a checkout, a `gate run
    --check` job of `s`, whose record proves S as well."""
    got = gate.publish_check(command)
    if got is not None:
        return got[1] == s and _same(got[0], repo)
    got = gate.commit_check(command) if common else None
    return got is not None and got[1] == s and _same(got[2], common)


# Review 1, F1: a job's exit that says make never ran or did not finish: the wall's cut, a
# runner that died, a lock held past the wall, a command that could not start, a caller's cut;
# n561: and make itself killed by SIGKILL or SIGTERM (`land.run`'s 128 + n), as an OOM kill or a
# hand's `kill` leaves it, with no cut.
UNRUN = frozenset((124, 125, 126, 127, 130, 137, 143))


def _empty(root, repo, gid):
    """P4-3: whether job `gid` kept a record of `land.FORM` that compares its head with nothing,
    and so clears no red."""
    path = land.check_path(root, gid)
    rec = land._regular_record(path) if path is not None else None
    return isinstance(rec, dict) and land._form_venvs(rec) is not None \
        and bool(land.empty_base(repo, dict(rec, id=gid)))


def ran_red(root, gid, doc):
    """Review 1, F1: whether publish's job `gid`, its result `doc`, is a check that ran and
    failed: the result's `cut` null and its exit an int, not 0 and none of `UNRUN`; its
    `check.json` there, its `exit` an int, not 0, not the cut's and none of `UNRUN`, its `cut`
    null. A job dropped, cut, cancelled, killed (n561), or with no record (no `make` run) is
    no verdict."""
    code = doc.get("exit")
    if doc.get("cut") is not None or not isinstance(code, int) or isinstance(code, bool) \
            or code == 0 or code in UNRUN:
        return False
    path = land.check_path(root, gid)
    rec = land._regular_record(path) if path is not None else None
    got = rec.get("exit") if isinstance(rec, dict) else None
    return (isinstance(got, int) and not isinstance(got, bool) and got != 0
            and got != land.CUT and got not in UNRUN and rec.get("cut") is None)


def queue_check(repo, name, s, root):
    """pp1 R2 (n249): with no proof and no `--dry-run`, `make check` of S in a detached
    worktree, a gate job (`check_job`); (its line, 1), as a held install. An open job of this
    repo and S is the line's, not a second; where the newest such job is a check that ran and
    failed (`ran_red`, review 1 F1), `red proof`, nothing queued, so a red is never run again
    by a loop of publishes; a job dropped, cut or never run is no verdict, and S's check is
    queued again. A key at S that is refused queues nothing (P2-1)."""
    import time
    form, refused = strict_form(repo, s)
    if refused:
        raise land.Red("proof", 2, refused)
    common = land.common_dir(repo) if form else None
    e = next((e for e in gate.entries(root) if _job_of(e.get("command"), repo, s, common)
              and not gate.result_path(root, e["id"]).exists()), None)
    if e is None:
        last = next(((n, d) for n, d in results(root)
                     if _job_of(d.get("command"), repo, s, common)
                     and not (form and _empty(root, repo, n))), None)
        if last is not None and ran_red(root, *last):
            raise land.Red("proof", note="the check %s of %s is red (exit %s); its log: %s; "
                           "on a clean main: %s"
                           % (last[0], s, last[1].get("exit"),
                              gate.entry_dir(root, last[0]) / "log", by_hand(repo, form, s)))
        env = {k: v for k, v in os.environ.items() if k not in gate.MAKE_ENV}
        cfg = gate._config(env)
        sid = env.get("CLAUDE_CODE_SESSION_ID") or ""
        try:
            e = gate.enqueue(root, repo, [*gate.self_argv(), *gate.PUBLISH_CHECK, repo, s], env,
                             [], cfg["wall"], "publish check " + name,
                             sid if gate._SID.match(sid) else None, time.time(),
                             classes=cfg.get("classes"))
        except gate.GateError as err:
            raise land.Red("proof", note="gate: %s" % err)
        gate.spawn_serve(root)
    note("proof: none; make check of %s in a %s, gate job %s; result %s; when "
         "it is green: agentik session gate publish %s"
         % (s, "checkout of it" if form else "detached worktree", e["id"],
            gate.result_path(root, e["id"]), repo))
    return "publish %s: held proof: queued %s" % (name, e["id"]), 1


def check_job(argv, root, gid):
    """`gate publish --in-job <repo> <sha>`, R2's job: a worktree of the sha, detached, under
    `<repo>/.claude/worktrees/publish-check-*`, each of `check_links` the checkout has linked
    in, as the worktree's own `components.tsv` names them (P2-6), `land.run_check` there (so its
    record is a `--check` record) and the worktree removed; make's code. Where the sha holds
    `gate.checkout: commit`, `land.check_commit` in their place, main pinned by `land.check_base`
    as for the sha itself (P4-2), and `red checkout` where no checkout was made. Refused (2) outside a job, or with other words."""
    import shutil
    import signal
    import tempfile
    from agentik_runner.checkout import CheckoutError
    if not gate.ID.match(str(gid or "")) or len(argv) != 2 or not FULL.match(argv[1]):
        note("gate publish --in-job <repo> <sha> is publish's own check job, only inside a gate "
             "job, which sets %s" % gate.JOB_MARK)
        return 2
    signal.signal(signal.SIGTERM, land.on_cut)
    for name in land.DROPPED:
        os.environ.pop(name, None)
    repo, s = os.path.realpath(argv[0]), argv[1]
    place, made = None, []
    try:
        if land.commit_form(repo, s):
            common = land.common_dir(repo)
            if common is None:
                raise CheckoutError(2, "cannot read the common directory of " + repo)
            code, _ = land.check_commit(repo, s, common, root, gid, main=s)
            return code
        top = os.path.join(repo, ".claude", "worktrees")
        os.makedirs(top, exist_ok=True)
        place = os.path.realpath(tempfile.mkdtemp(prefix="publish-check-", dir=top))
        if land.read(repo, "worktree", "add", "-q", "--detach", place, s)[0] != 0:
            note("check: cannot add a worktree of %s at %s" % (s, place))
            return 1
        for link in land.check_config(place)[1]:
            src, dst = os.path.join(repo, link), os.path.join(place, link)
            up = os.path.normpath(os.path.dirname(dst))     # a real folder of the worktree's own
            if isinstance(link, str) and os.path.lexists(src) and not os.path.lexists(dst) \
                    and os.path.isdir(up) and os.path.realpath(up) == up:
                os.symlink(os.path.realpath(src), dst)
                made.append(dst)
        code, _ = land.run_check(place, root, gid)
        return code
    except CheckoutError as err:
        note("check: red checkout exit %d: %s" % (err.code, err.note))
        return err.code
    except land.Red as red:
        note("check: red %s exit %d" % (red.step, red.code))
        return red.code
    finally:
        for dst in made:
            if os.path.islink(dst):
                os.unlink(dst)
        if place is not None:
            land.read(repo, "worktree", "remove", "--force", place)
            if os.path.isdir(place):
                shutil.rmtree(place, ignore_errors=True)
            land.read(repo, "worktree", "prune")


def require_tree(repo, s):
    """The working tree holds S in every tracked file, or Red at main."""
    code, paths = land.read_z(repo, "diff", "--no-ext-diff", "--name-only", "-z",
                              "--ignore-submodules=none", s, "--")
    if code != 0 or paths:
        raise land.Red("main", note="the working tree differs from %s, so a scan would read "
                       "another tree:\n%s" % (s, "\n".join(paths) or "git diff failed"))


def remote_of(repo):
    """branch.main.remote, its merge refs/heads/main, or Red at remote."""
    code, remote = land.read(repo, "config", "--get", "branch.main.remote")
    if code != 0 or not remote:
        raise land.Red("remote", note="main has no branch.main.remote; set its upstream: git "
                       "branch -u <remote>/main main")
    if remote.startswith("-"):
        raise land.Red("remote", note="branch.main.remote %r opens with -" % remote)
    code, names = land.read(repo, "remote")
    if code != 0 or remote not in names.splitlines():
        raise land.Red("remote", note="branch.main.remote %r is no remote `git remote` lists (a "
                       "path or a URL is refused): git remote add <name> <url>" % remote)
    code, merge = land.read(repo, "config", "--get", "branch.main.merge")
    if code != 0 or merge != MAIN:
        raise land.Red("remote", note="branch.main.merge is %s, not %s" % (merge or "unset", MAIN))
    return remote


def scans(repo, r, s):
    """The hygiene step; what the ok line adds ("" or "range not scanned"). Each scan's road is
    land's (packet lh1-land-hygiene): the Makefile's `hygiene` and `hygiene-range` targets where
    it has them, else the bare scripts/hygiene."""
    script = os.path.join(repo, "scripts", "hygiene")
    there = os.path.lexists(script)
    if not there and not land.has_target(repo, "hygiene") \
            and not land.has_target(repo, "hygiene-range"):
        note("hygiene: no scripts/hygiene in %s, so no scan" % repo)
        return ""
    if there and not (os.path.isfile(script) and os.access(script, os.X_OK)):  # review 2, lead 1
        raise land.Red("hygiene", NOT_EXECUTABLE, "scripts/hygiene in %s is there but not "
                       "executable, so the scan cannot run and nothing is pushed: chmod +x "
                       "scripts/hygiene and commit its mode" % repo)
    scan = land.tree_scan(repo)
    if scan is not None:
        shown, argv, env = scan
        note("hygiene: %s in %s" % (shown, repo))
        code = land.run_scan(repo, "hygiene", argv, env)
        if code != 0:
            raise land.Red("hygiene", code)
    if r is None:
        note("hygiene: no remote main, so no range is scanned")
        return "range not scanned"
    span = "%s..%s" % (r, s)
    road = land.range_scan(repo)
    if road is None:
        note(land.unscanned(repo, span))
        return "range not scanned"
    shown, argv, env = road(span)
    note("hygiene: %s in %s" % (shown, repo))
    code = land.run_scan(repo, "hygiene", argv, env)
    if code != 0:
        raise land.Red("hygiene", code)
    return ""


def turn(arg: str, root, dry: bool = False) -> tuple[str, int]:
    """One repo's turn: (its line, its code)."""
    name, step = os.path.basename(os.path.normpath(arg)) or "?", "repo"
    try:
        repo = land.resolve_repo(arg)
        name = os.path.basename(repo)
        land.worktrees(repo)
        step = "main"
        code, s = land.read(repo, "rev-parse", "--verify", "-q", MAIN + "^{commit}")
        if code != 0 or not FULL.match(s):
            raise land.Red("main", note="no %s in %s" % (MAIN, repo))
        land.require_main(repo)
        step = "remote"
        remote = remote_of(repo)
        code, r = land.read(repo, "rev-parse", "--verify", "-q",
                            "refs/remotes/%s/main^{commit}" % remote)
        r = r if code == 0 and FULL.match(r) else None
        if r is not None and (r == s or land.read(repo, "merge-base", "--is-ancestor", s, r)[0] == 0):
            return "publish %s: ok %s, already pushed" % (name, s), 0
        step = "proof"
        why = proof(root, repo, name, s)
        if why is None and not dry:
            return queue_check(repo, name, s, root)
        if why is None:
            form, refused = strict_form(repo, s)
            if refused:
                raise land.Red("proof", 2, refused)
            raise land.Red("proof", note="no gate result proves %s checked green; on a clean main: "
                           "%s, with none of %s set"
                           % (s, by_hand(repo, form, s), ", ".join(gate.MAKE_ENV)))
        note("proof: " + why)
        step = "main"
        require_tree(repo, s)
        step = "hygiene"
        ending = scans(repo, r, s)
        ending = ending and ", " + ending
        step = "main"
        require_tree(repo, s)
        if dry:
            return "publish %s: would push %s to %s%s" % (name, s, remote, ending), 0
        step = "push"
        note("push: git push --no-follow-tags %s %s:%s in %s" % (remote, s, MAIN, repo))
        code = land.run(repo, "git", "push", "--no-follow-tags", remote, "%s:%s" % (s, MAIN))
        if code != 0:
            raise land.Red("push", code)
        return "publish %s: ok %s, pushed to %s%s" % (name, s, remote, ending), 0
    except Exception as err:
        red = err if isinstance(err, land.Red) else land.Red(step, 1, "%s: %s"
                                                             % (type(err).__name__, err))
        if red.note:
            note(red.note)
        return "publish %s: red %s exit %d" % (name, red.step, red.code), red.code


def _clean_env():
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        os.environ.pop(name, None)


def _install(arg, root, env, dry, text, code):
    """The install line after an ok publish line (packet land5b-install R2); its code."""
    if code != 0:
        return 0
    from . import deliver
    line, code = deliver.turn(arg, root, env, dry, would=": would push " in text)
    print(line, flush=True)
    return code


def main(repos: list[str], root, env, dry: bool = False, install: bool = False) -> int:
    """`gate publish`: each repo's line on stdout (and with `install` its install line), the
    first non-zero code."""
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")
    if not repos:
        note(USAGE)
        print("publish ?: red usage exit 2", flush=True)
        return 2
    why = refusal(env)
    if why:
        note(why)
        print("publish ?: red caller exit 1", flush=True)
        return 1
    _clean_env()
    first = 0
    for arg in repos:
        text, code = turn(arg, root, dry)
        print(text, flush=True)
        first = first or code
        if install:
            after = _install(arg, root, env, dry, text, code)
            first = first or after
    return first


def after_land(repo, root, dry: bool = False, install: bool = False, env=None) -> int:
    """`gate land --push`'s half after an ok land line: one turn, its line and code; with
    `install`, the install line after an ok one."""
    _clean_env()
    text, code = turn(repo, root, dry)
    print(text, flush=True)
    if install:
        code = code or _install(repo, root, os.environ if env is None else env, dry, text, code)
    return code
