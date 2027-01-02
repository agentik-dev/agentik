#!/usr/bin/python3
"""A job of several writers read together (row al23): the overlap report and the trial merge.

`overlap(repo, from_sha, helpers)` reads each committed helper's diff from the base at the
repository, never in a helper's worktree, and returns the record's `overlap`: each file two or
more helpers changed, the helpers, whether two of their base ranges meet, and the headings they
share. `run(...)` makes `<repo>/.claude/worktrees/<id>-trial` on a new branch `<id>-trial` at the
base, merges each committed helper's branch in shard order, and runs the job's own check on the
merged tree with no mend turn; it returns the record's `trial`. That check runs the merged code, so
the worktree is compared with what it was at its making before git starts in it again
(`write.same`), and another one ends the trial, `refused:worktree`. Every git here is `write.G`:
hooks and the fsmonitor off. The lane pushes and removes nothing. Nothing here prints.
"""
import contextlib
import os
import re
import shlex
import stat

from apilane.text import argv_text

SUFFIX = "-trial"
# design 3 F20 and the refuter's N5: no colour, no external diff, no text conversion, no renames
DIFF = ("diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
        "--inter-hunk-context=0", "--submodule=short", "--src-prefix=a/", "--dst-prefix=b/")
RAW = ("diff", "--raw", "-z", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames")
# design 3 F21 and N4: no rerere cache, no renormalising filter pass, no signing, no stat
# n172: a submodule is never recursed into, so its own configuration routes no command
NOREC = ("-c", "submodule.recurse=false")
# tw15 N1: `-s ort`, so `pull.twohead` cannot pick `ours`; `_merge_one` empties the trial branch's
# `mergeOptions`, whose `-s` and `-X` git adds to the command line's
MERGE = NOREC + ("-c", "rerere.enabled=false", "-c", "merge.renormalize=false", "merge",
                 "-s", "ort", "--no-ff", "--no-edit", "--no-gpg-sign", "--no-stat",
                 "--no-verify-signatures")
HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@ ?(.*)\Z", re.S)
# tw15 (adv-commit B3): `union`, a driver built into git, joins both sides of a conflict, and an
# attributes file, a helper's or main's, can name it. A driver the configuration defines is found
# before a built-in, so each trial merge defines `union` as git's own three-way text merge; it
# lives on the command line, as `info/attributes` is the repository's, shared by every worktree.
TEXT = "merge.union.driver=%s merge-file --marker-size=%%L %%A %%O %%B"


def _held(lock):
    return lock if lock is not None else contextlib.nullcontext()


# -- the overlap report --------------------------------------------------------------------------

def _raw_names(out):
    """The paths of `diff --raw -z`, as bytes, in its order: a field of metadata, then one
    path."""
    parts = out.split(b"\0")
    names, i = [], 0
    while i < len(parts):
        if parts[i].startswith(b":") and i + 1 < len(parts):
            names.append(parts[i + 1])
            i += 2
        else:
            i += 1
    return names


ESCAPES = {b"n": b"\n", b"t": b"\t", b'"': b'"', b"\\": b"\\", b"a": b"\a", b"b": b"\b",
           b"f": b"\f", b"r": b"\r", b"v": b"\v"}


def _unquote(text):
    """(path, rest) of a C-quoted path at the start of `text`, as git writes one, else None."""
    out, i = bytearray(), 1
    while i < len(text):
        c = text[i:i + 1]
        if c == b'"':
            return bytes(out), text[i + 1:]
        if c == b"\\":
            nxt = text[i + 1:i + 2]
            if nxt in ESCAPES:
                out += ESCAPES[nxt]
                i += 2
                continue
            digits = text[i + 1:i + 4]
            if len(digits) == 3 and all(48 <= d <= 55 for d in digits):
                out.append(int(digits, 8))
                i += 4
                continue
            return None
        out += c
        i += 1
    return None


def _header_path(line):
    """The one path of a `diff --git a/<p> b/<p>` line (renames are off, so both sides name it),
    as bytes, or None where the line cannot be read so (B1)."""
    rest = line[len(b"diff --git "):]
    if rest.startswith(b'"'):
        a = _unquote(rest)
        if a is None or not a[1].startswith(b' "'):
            return None
        b = _unquote(a[1][1:])
        if b is None or b[1] or not a[0].startswith(b"a/") or b[0] != b"b/" + a[0][2:]:
            return None
        return a[0][2:]
    n = len(rest) - 5
    if n < 2 or n % 2:
        return None
    p = rest[2:2 + n // 2]
    return p if rest == b"a/" + p + b" b/" + p else None


def _hunks(out):
    """{path bytes: hunks} of `diff -U0`, each hunk's (start, count, heading), every section of
    a path joined (a typechange prints two), and the count of sections whose header could not be
    read. A file line starts `diff --git `; a hunk line `@@ `; no line of content starts with
    either."""
    files, cur, bad = {}, None, 0
    for line in out.split(b"\n"):
        if line.startswith(b"diff --git "):
            path = _header_path(line)
            cur = files.setdefault(path, []) if path is not None else None
            bad += path is None
        elif line.startswith(b"@@ ") and cur is not None:
            m = HUNK.match(line)
            if m:
                count = 1 if m.group(2) is None else int(m.group(2))
                cur.append((int(m.group(1)), count,
                            m.group(3).decode("utf-8", "replace").strip()))
    return files, bad


def _span(start, count):
    """A base range as a closed span of doubled line numbers: lines `start` to `start+count-1`,
    or for an insertion (count 0) the point after line `start`, so an insertion meets a change
    of the lines on either side of it and another insertion at the same line."""
    if count == 0:
        return (2 * start + 1, 2 * start + 1)
    return (2 * start - 1, 2 * (start + count) - 1)


def files_of(repo, from_sha, head, paths=None):
    """({path: (spans, headings, paired)}, unread) of one helper's change from the base, `unread`
    the count of patch sections whose header could not be read (n173); `spans` None where
    the file has no hunk (a binary, a mode change), which reads as changed whole. Each patch
    section is paired to its raw entry by its own header (B1); a raw entry no section names
    reads changed whole with `paired` False. Where git cannot say, each of the record's `paths`,
    read back to its raw name (n342), reads as changed whole."""
    from apilane import write as _write
    rc1, raw, _e = _write.git(repo, *(RAW + (from_sha, head, "--")))
    rc2, patch, _e = _write.git(repo, *(DIFF + (from_sha, head, "--")))
    if rc1 != 0 or rc2 != 0:
        return {_raw(p): (None, set(), False) for p in paths or ()}, 0
    hunks, bad = _hunks(patch)
    out = {}
    for raw_name in _raw_names(raw):
        name = os.fsdecode(raw_name)
        if raw_name not in hunks:
            out[name] = (None, set(), False)
            continue
        got = hunks[raw_name]
        if not got:
            out[name] = (None, set(), True)
        else:
            out[name] = ([_span(s, c) for s, c, _h in got], {h for _s, _c, h in got if h}, True)
    return out, bad


SHOWN_RE = re.compile(r"\\(?:x([0-9a-f]{2})|u([0-9a-f]{4}))")


def _raw(name):
    """n342: a record's shown name read back as its raw name, each escape `write.shown` writes
    (a lone surrogate's among them, n373) the character it stands for, and no other text, so
    `write.shown` gives the record's name back."""
    from apilane import write as _write

    def back(m):
        c = chr(int(m.group(1) or m.group(2), 16))
        return c if _write.shown(c) == m.group() else m.group()   # review 1 F3: only its own form
    return SHOWN_RE.sub(back, name)


def _meet(a, b):
    if a is None or b is None:
        return True
    return any(x[0] <= y[1] and y[0] <= x[1] for x in a for y in b)


def overlap(repo, from_sha, helpers):
    """The record's `overlap` (ruling 2): `helpers`, each `{branch, head, paths}`, in shard
    order. A file is `flagged` where two helpers' base ranges meet or they share a heading;
    `unread`, only where there are some, counts by helper the sections it could not read."""
    from apilane import write as _write
    read = [(h["branch"], files_of(repo, from_sha, h["head"], h.get("paths"))) for h in helpers]
    by_path, unread = {}, {b: n for b, (_f, n) in read if n}
    for branch, (files, _n) in read:
        for path, got in files.items():
            # n373: keyed by the shown name, as the record names it, since a name read back
            # from a record cannot tell an escape from the same text in the raw name
            by_path.setdefault(_write.shown(path), []).append((branch, got[0], got[1], got[2]))
    out = []
    for path in sorted(by_path):
        got = by_path[path]
        # review 1 F1: two files of one helper may share a shown key; only two helpers overlap
        branches = list(dict.fromkeys(g[0] for g in got))
        if len(branches) < 2:
            continue
        meet = any(_meet(a[1], b[1]) for i, a in enumerate(got) for b in got[i + 1:]
                   if a[0] != b[0])
        heads_of = {}
        for b, _s, heads, _p in got:
            heads_of.setdefault(b, set()).update(heads)
        seen, shared = set(), set()
        for heads in heads_of.values():
            shared |= seen & heads
            seen |= heads
        headings = sorted(_write.shown(h) for h in shared)
        out.append({"path": _write.shown(path), "helpers": branches,
                    "meet": meet, "whole": list(dict.fromkeys(g[0] for g in got if g[1] is None)),
                    "unpaired": list(dict.fromkeys(g[0] for g in got if not g[3])),
                    "headings": headings, "flagged": meet or bool(headings)})
    rec = {"helpers": [h["branch"] for h in helpers], "files": out}
    return dict(rec, unread=unread) if unread else rec


# -- the trial merge -----------------------------------------------------------------------------

def routed(path):
    """The keys of any scope of the configuration git reads at `path` (system, global, local,
    worktree, includes) that name a merge driver or a filter's command (N4); `["unreadable"]`
    where git cannot list it."""
    from apilane import write as _write
    return _write.config_routes(path)


def _taken(repo, tree, branch):
    """The trial's path or branch where either is there already, as `write.plan` reads one."""
    from apilane import write as _write
    trees = os.path.dirname(tree)
    entries = _write.folded_entries(trees)
    if os.path.lexists(tree) or _write.fold_name(branch) in entries:
        return os.path.join(trees, entries.get(_write.fold_name(branch), branch))
    branches = _write.folded_branches(repo)
    if _write.branch_sha(repo, branch) is not None or _write.fold_name(branch) in branches:
        return "branch " + branches.get(_write.fold_name(branch), branch)
    return None


def _unmerged(tree):
    """The conflicted paths of a merge in flight, each once, in git's order."""
    from apilane import write as _write
    rc, out, _e = _write.git(tree, "ls-files", "-u", "-z")
    paths = []
    for entry in out.split(b"\0") if rc == 0 else ():
        if b"\t" in entry:
            p = _write.shown(os.fsdecode(entry.split(b"\t", 1)[1]))
            if p not in paths:
                paths.append(p)
    return paths


def screen(tree, repo, home, key, changed, ignored, swap=None):
    """(refusal, paths) as al21b's ruling 5 screens a check's tree (`write.settle` with `split`):
    `kind`, `nested`, `gated` or `leak`; (None, []) where the tree passes. `swap`, a commit:
    a changed file whose bytes the screen read are not its entry there is `kind` (n274, tw14's
    B4 as `commit_paths` reads it), and on a volume that folds case two of its names that fold
    alike, one of them changed, are `fold` (n307)."""
    from apilane import write as _write
    bad = sorted(r for r in changed + ignored if _write.has_control(r))
    if bad:
        return "kind", bad
    strange, gits = _write.odd(tree, skip={r.rstrip("/") for r in ignored})
    bad = sorted(set(_write.nested(tree, changed, [], strict=True) + gits
                     + _write.ignored_gits(tree, ignored)))
    if bad:
        return "nested", bad
    mine, bad = _write.own_gates(tree)
    if bad:
        return "kind", bad
    bad = _write.gated(tree, repo, home, changed, mine=mine)
    if bad:
        return "gated", bad
    blobs = {}
    kind, leak = _write.kinds(tree, changed, key, strict=True, blobs=blobs)
    kind = sorted(set(kind + strange))
    if kind:
        return "kind", kind
    if leak:
        return "leak", sorted(leak)
    bad = _folded(tree, swap, changed) if swap and _write.folds_case(tree) else []
    if bad:
        return "fold", bad
    bad = _write.swapped_path(tree, swap, sorted(changed), blobs) if swap else None
    return ("kind", [bad]) if bad else (None, [])


def _folded(tree, commit, changed):
    """n307: the names of `commit` that fold alike with another of its names and with one of
    `changed`, which a volume that folds case holds as one file."""
    from apilane import write as _write
    rc, out, _e = _write.git(tree, "ls-tree", "-r", "-z", "--name-only", commit)
    def fold(name):     # review 1 B1: as APFS opens a name, each part (write.path_key)
        return "/".join(_write.path_key(x) for x in name.split("/"))
    names = {}
    for n in out.split(b"\0") if rc == 0 else ():
        if n:
            names.setdefault(fold(os.fsdecode(n)), []).append(os.fsdecode(n))
    hit = {fold(p) for p in changed}
    return sorted(n for f, ns in names.items() if len(ns) > 1 and f in hit for n in ns)


def _verify(why, rounds=0, commands=()):
    v = {"proof": "unverified" if why else "verified", "rounds": rounds,
         "commands": list(commands)}
    if why:
        v["why"] = why
    return v


def _registered(repo, tree):
    """True where git holds a worktree registered at `tree`, its folder there or not (B3). Read
    with `-z` (n172: a repo path may hold a newline); a git before 2.36 reads it by lines."""
    from apilane import write as _write
    rc, out, _e = _write.git(repo, "worktree", "list", "--porcelain", "-z")
    sep = "\0"
    if rc != 0:
        rc, out, _e = _write.git(repo, "worktree", "list", "--porcelain")
        sep = "\n"
    want = {_write.fold_name(tree), _write.fold_name(os.path.realpath(tree))}
    for line in out.decode("utf-8", "surrogateescape").split(sep) if rc == 0 else ():
        if line.startswith("worktree ") and _write.fold_name(line[len("worktree "):]) in want:
            return True
    return False


def _left(repo, tree, branch):
    """What the trial leaves that the lane may have made, once `worktree add` was tried: each of
    `worktree` and `branch` that is there now (B2, B3)."""
    from apilane import write as _write
    out = []
    if os.path.lexists(tree) or _registered(repo, tree):
        out.append("worktree")
    if _write.branch_sha(repo, branch) is not None:
        out.append("branch")
    return out


def run(*, job, repo, from_sha, helpers, lock=None, home=None, key=None, ctx=None,
        check=None, stopped=lambda: False, bounded=lambda: False, run_dir=None, kept=None):
    """The record's `trial` (rulings 3 to 6): `helpers`, each `{branch}`, in shard order; `check`
    the job-level commands where the job has them and the probe proved the check, else None;
    `ctx` the job's `verify.Context`; `run_dir` the folder of the check's logs. A raise keeps the
    record made so far, `why` `error:<type>` (B2); once `worktree add` was tried, `left` names
    the worktree and the branch that are there. A raise that is no `Exception` (n174) is recorded
    so too and goes on, the record appended to `kept` first for the caller to tell."""
    name = job.id + SUFFIX
    tree = os.path.join(repo, ".claude", "worktrees", name)
    rec = {"worktree": tree, "branch": name, "from_sha": from_sha, "head": None,
           "merged": [], "conflicts": [], "untried": [h["branch"] for h in helpers]}
    tried, up = [], None
    if kept is not None:
        kept.append(rec)
    try:
        _run(rec, tried, job=job, repo=repo, from_sha=from_sha, helpers=helpers, lock=lock,
             home=home, key=key, ctx=ctx, check=check, stopped=stopped, bounded=bounded,
             run_dir=run_dir)
    except BaseException as e:  # noqa: BLE001 -- the record says it; an Exception: the job goes on
        rec["error"] = "error:%s" % type(e).__name__
        rec["verify"] = _verify(rec["error"])
        up = None if isinstance(e, Exception) else e
    if tried:
        try:
            rec["left"] = _left(repo, tree, name)
        except Exception:   # noqa: BLE001 -- both named: a removal line of nothing is harmless
            rec["left"] = ["worktree", "branch"]
    if up is not None:
        raise up
    return rec


def _run(rec, tried, *, job, repo, from_sha, helpers, lock, home, key, ctx, check, stopped,
         bounded, run_dir):
    from apilane import write as _write
    tree, name = rec["worktree"], rec["branch"]

    def skip(reason, **fields):
        rec.update(skipped=reason, **fields)
        rec["verify"] = _verify("skipped:" + reason)

    def halt():
        return "bound" if bounded() else "stopped" if stopped() else None

    if halt():
        return skip(halt())
    keys = routed(repo)
    if keys:
        return skip("config", keys=keys)
    taken = _taken(repo, tree, name)
    if not taken and _registered(repo, tree):   # B3: a registration, its folder gone or not
        taken = tree + " (a registered worktree)"
    if taken:
        return skip("taken", taken=taken)
    tried.append(True)
    with _held(lock):   # checked out only once the trial's own configuration is read
        rc, _o, err = _write.git(repo, "worktree", "add", "--no-checkout", "-b", name, tree,
                                 from_sha)
    if rc != 0:
        why = _write.git_error(err) or "git exit %d" % rc
        if "already exists" in why:     # review 1 note 4: git's own `taken` keeps its label
            return skip("taken", taken=why)
        return skip("worktree", error=why)   # n175: a refusal of another kind
    rec["head"] = from_sha
    try:
        mode = os.lstat(os.path.join(tree, ".git")).st_mode
    except OSError:
        mode = 0
    if not stat.S_ISREG(mode):
        return skip("worktree", error=".git is not a regular file")
    w = {"repo": repo, "worktree": tree, "branch": name, "from_sha": from_sha}
    why = _write.record(w)      # its identity, before any of the merged code runs; never `rec`'s
    if why:
        return skip("worktree", error=why)
    keys = routed(tree)     # a conditional include reads the trial's own path and branch
    if keys:
        return skip("config", keys=keys)
    _write.exclude_worktree(repo, os.path.relpath(tree, repo))
    with _held(lock):
        rc, _o, err = _write.git(tree, *(NOREC + ("reset", "--hard", "-q", from_sha)))
    if rc != 0:
        return skip("worktree", error=_write.git_error(err) or "git exit %d" % rc)
    seen = 0                # n299: the merges the last `routed` read saw
    for h in helpers:
        if halt():
            break
        keys, seen = routed(tree), len(rec["merged"])   # tw15 F1: a merged helper's file can
        if keys:                                        # define what an include names
            rec["head"] = _write.head(tree) or from_sha
            return skip("config", keys=keys)
        try:
            if not _merge_one(rec, tree, h["branch"], lock):
                seen = -1   # n308: a failed abort may leave the merge's files; read again
        except Exception as e:      # review 2 B1: the branch is recorded before the raise goes on
            _merge_raised(rec, tree, h["branch"], e)
            raise
        finally:
            rec["untried"].remove(h["branch"])
    rec["head"] = _write.head(tree) or from_sha
    keys = [] if halt() or len(rec["merged"]) == seen else routed(tree)   # n279: the last
    # merged helper's file can define a route; where no merge landed since the last read, none
    if keys:
        return skip("config", keys=keys)
    if halt():      # B4: a halt that cut the merges skipped the trial; one after them did not
        reason = halt()
        if rec["untried"]:
            rec["skipped"] = reason     # review 2 note 1: as every other skip
        rec["verify"] = _verify(("skipped:" if rec["untried"] else "") + reason)
    elif not rec["merged"]:
        rec["verify"] = _verify("conflict")
    elif not check:
        rec["verify"] = _verify("no-check")
    else:
        rec["verify"] = _checked(rec, w, home, key, ctx, check, run_dir, halt)


def _merge_one(rec, tree, branch, lock):
    """One branch merged and recorded in `merged`, or taken back and recorded in `conflicts`;
    False where `merge --abort` failed."""
    from apilane import write as _write
    with _held(lock):
        rc, _o, err = _write.git(tree, "-c", TEXT % shlex.quote(_write.git_binary()),
                                 "-c", "branch.%s.mergeOptions=" % rec["branch"],
                                 *(MERGE + (branch,)))
    if rc == 0:
        rec["merged"].append(branch)
        rec["head"] = _write.head(tree) or rec["head"]
        return True
    paths = _unmerged(tree)
    with _held(lock):
        aborted = _write.git(tree, *(NOREC + ("merge", "--abort")))[0] == 0
    c = {"branch": branch, "paths": paths}
    if not paths:
        c["error"] = _write.git_error(err) or "git exit %d" % rc
    rec["conflicts"].append(c)
    return aborted


def _merge_raised(rec, tree, branch, e):
    """Review 2 B1: a raise during a branch's merge, its read or its abort. A branch recorded
    already stays as it is; one the trial's head now holds is `merged`, the head moved; any other
    is a conflict that names the error. Never in both lists."""
    from apilane import write as _write
    if branch in rec["merged"] or any(c.get("branch") == branch for c in rec["conflicts"]):
        return
    why = "error:%s" % type(e).__name__
    try:
        rc = _write.git(tree, "merge-base", "--is-ancestor", branch, "HEAD")[0]
        if rc == 0:
            rec["merged"].append(branch)
            rec["head"] = _write.head(tree) or rec["head"]
            return
    except Exception:   # noqa: BLE001 -- read as a conflict below
        pass
    rec["conflicts"].append({"branch": branch, "paths": [], "error": why})


def _checked(rec, w, home, key, ctx, commands, run_dir, halt):
    """Ruling 5: the merged tree screened, the job's commands run on it once, no mend turn, and
    what the check left screened as a check's is. `w`, the worktree with its identity: where the
    check left another one at its path, no git starts there and `rec["error"]` says so."""
    from apilane import verify as _v, write as _write
    tree, repo = w["worktree"], w["repo"]
    try:
        _changed, ignored, _d = _write.listing(tree)
        paths = _write.branch_paths(tree, rec["from_sha"]) or []
    except _write.WriteError:
        return _verify("git")
    present = [p for p in paths if os.path.lexists(os.path.join(tree, p))]
    code, bad = screen(tree, repo, home, key, present, ignored, swap="HEAD")
    if code:
        rec["refused"] = sorted(_write.shown(p) for p in bad)
        return _verify("state:leak" if code == "leak" else "refused")
    try:
        before = set(_write.listing(tree)[0])
    except _write.WriteError:
        return _verify("git")
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    if not _v.acquire_check(ctx):
        return _verify(halt() or "stopped")
    try:
        # al24, phase 2: its events marked `trial`, the job-level view naming the command
        started, told, raised = _v.teller(ctx, run_dir, 1, lambda a: ctx.progress(
            None, phase="trial", check=argv_text(a)[:200]), trial=True, round=1)
        results, code = _v.check_once(ctx, None, [list(a) for a in commands], tree, run_dir, 1,
                                        started=started, raised=raised)
        told(results)
    finally:
        _v.release_check(ctx)
    if any(r.get("cut") == "leak" for r in results):
        return _verify("state:leak", 1, results)
    if halt() or any(r.get("cut") == "stopped" for r in results):
        return _verify(halt() or "stopped", 1, results)
    if code is not None:
        return _verify("check-refused:%s" % code, 1, results)
    moved = _write.same(w)      # brief 6: the commands ran the merged code
    if moved:
        # `trial_lines` cuts an error's first word, its type
        rec["error"] = "worktree:" + _write.refusal(w, moved, rec["head"], then="")["error"]
        return _verify("refused:worktree", 1, results)
    try:
        changed, ignored, _d = _write.listing(tree)
    except _write.WriteError:
        return _verify("git", 1, results)
    made = [p for p in changed if p not in before and os.path.lexists(os.path.join(tree, p))]
    wrote, bad = screen(tree, repo, home, key, made, ignored)
    if wrote:
        rec["refused"] = sorted(_write.shown(p) for p in bad)
        return _verify("check-wrote:%s" % wrote, 1, results)
    passed = len(results) == len(commands) and all(
        r.get("exit") == 0 and not r.get("cut") and not r.get("refused") for r in results)
    if passed:
        return _verify(None, 1, results)
    if results and _v.no_start(results[-1]):    # al27 R4: its one run; no command started
        return _verify("check-no-start:%s" % results[-1].get("exit"), 1, results)
    cut = (results[-1] if results else {}).get("cut")
    return _verify("cut:%s" % cut if cut in ("wall", "memory") else "failed", 1, results)
