"""land: the landing's steps are `agentik_runner.land`; session keeps its check proof here.

One check proves a landing (packet nw5-check-proof, design/31 items 21 to 24; row ss1). The
check step runs `run_check`, the one function `gate run <worktree> --check` runs too: `make
check` without the eight names `main` drops, the fresh mark, git's inherited config variables
(`GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_<n>`, `GIT_CONFIG_VALUE_<n>`, `GIT_CONFIG_PARAMETERS`) but
the unattended child's push barrier's pairs, renumbered from 0 (ss1-...-2 R1), or a name a
pattern of `gate.check_drop` matches (the job's mark kept), `PWD` the folder's real
path, writing `check.json` in the job's folder at its start (`exit` null, `uid` the process user
id, `tools` the 16-hex digests of the resolved real paths and first version lines of `make`,
`git`, `python3` and `go`, `env` each name's value digest) and at its end; a skip-worktree or
assume-unchanged index entry is dirt. Where the user layer leaves `gate.check_links` unset, its
names are `.venv`, `.venv-floor`, and `<prefix>/.venv` and `<prefix>/.venv-floor` for each valid
row of `components.tsv` at the folder's top. Before the check, after `require_no_overlap` has
read main, `kept_check` reads the newest record of this repo's key for the head's tree under a
job of the check's own form or a landing of the branch, and takes it when it is exit 0, clean
and not cut, of the head (or of one the job's own trailed commits follow), in this worktree,
with that main, the same links, the same `uid`, the same `tools`, and the same environment less
`PATH` (a record from before `uid` and `tools` compares `PATH` too; the barrier's pairs compare
as any name, so a record that digests another git config variable is refused), within
`gate.check_age`, and no newer record or result of this worktree whose exit is not 0, whatever
its job, newer red `make check` of that tree, red check
job of this worktree or red result naming the branch (this plugin's own landing or train aside)
follows it. The dirt is read with no fsmonitor. A kept record skips the run, says `check: kept
<id>` and ends the land line, ok or red, with `, check <id>`, after every other ending. `gate
land --fresh` (`CLAUDE_SESSION_LAND_FRESH=1` in the job's env) always runs; `--dry-run` prints
`check: would take <id>[ if the stamp writes nothing]` or `check: would run its own (<why>)`.

Where `refs/heads/main`'s commit holds `gate.checkout: commit` in `.claude/agentik/config.yaml`
(`commit_form`; row s2aa-gate-checkout), `gate run --check` names the head and the common directory
in its job (`queued_form`), and the job runs `make check` in a checkout of that commit which the
gate makes and removes (`check_commit`, `agentik_runner.checkout`), in that checkout's environment,
with main pinned. Its record holds `checkout`, the form and the digest of each virtualenv copied, in
the place of `links`, and no `PWD`; `clean` is `Checkout.changed`, the rule a landing reads after
each of its steps there. `kept_check` takes only such a record where the key is on, and none where
it is off. A landing and a batch-merge read the key at the commit of main they read first
(`SessionChecks.place`): on, the check (`check_in`) and the scans (`scan_env`) run in one such
checkout, the record's `worktree` the branch's own, or the main checkout for a batch-merge; a key
that is refused there is one line, and the checkout, so that a landing can repair main's file.

Where the commit's `make check` selects components (`components_of`), the record also holds
`COVERAGE` (item 1.4b): the tree of the commit they were selected over, null for every one; the
head's tree; why; and the components whose checks ended green, read from the job's log. A check of
main's own commit, or of one behind it, selects over `published`, the remote's own main, and runs
what `make check` itself left out (`Selection.rest`); any other covers what `make check` selects.
`uncovered` says whether a record completes what a landing, a hand's `gate run --check` or
`publish` needs.
"""

import functools
import os
import re
import signal

from agentik_runner import land as _runner
# The names session's modules and tests read through `land.<name>` and the check proof's
# bodies use; none that a landing rebinds (r1-m5-land-train).
from agentik_runner.land import (
    CUT as CUT, DROPPED as DROPPED, FRESH as FRESH, MAIN as MAIN, MAKE_VARS as MAKE_VARS,
    NO_FSMONITOR as NO_FSMONITOR, STOPS as STOPS, USAGE as USAGE, has_target as has_target,
    job_steps as job_steps, log_size as log_size, note as note, on_cut as on_cut,
    precedence as precedence, range_scan as range_scan, read as read, read_z as read_z,
    Red as Red, require_main as require_main, resolve_repo as resolve_repo, run as run,
    run_scan as run_scan, tail_lines as tail_lines, tree_scan as tree_scan,
    unscanned as unscanned, version_in as version_in, worktree_dirt as worktree_dirt,
    worktrees as worktrees, git_config_env as git_config_env,
    sanitized_git_env as sanitized_git_env,
)

# ---- one check proves a landing (packet nw5-check-proof, design/31 items 21 to 24) ---------

CHECK_FILE = "check.json"               # the check's record, beside its job's result (R2)
CHECK_TOOLS = ("make", "git", "python3", "go")
TOOL_TIMEOUT = 10
TOOL_UNREADABLE = "unreadable"
_HEX16 = re.compile(r"^[0-9a-f]{16}\Z")
# The landing's own git settings, which `sanitized_git_env` gives every child of a gate job,
# the check among them: never compared (`env_differs`); `substituted` reads a record's.
PINNED = (_runner.NO_REPLACE, _runner.GRAFTS)
# The rule's other setting, which changes no object git reads (s2-gate-graft-advice R7): never
# compared either, so a check record written before the rule set it still proves its tree.
QUIET = (_runner.ADVICE,)


def check_config(tree=None):
    """(check_drop, check_links, check_age): the gate section's user layer (R9), with
    `tree`'s component venvs in `check_links`'s default when `tree` is given (ss1 R1)."""
    from . import resolver
    cfg = resolver.gate_config(os.environ, note, tree=tree)
    return cfg["check_drop"], cfg["check_links"], cfg["check_age"]


def dropped(name, drop):
    """Whether `name` is one of `drop`, a name or a shell pattern, case kept (brief 2, R2)."""
    import fnmatch
    return any(fnmatch.fnmatchcase(name, p) for p in drop)


# A counted pair's name with any number of digits: `gate.GIT_PAIR` stops at ten, and
# `unattended.push_deny` writes past it after a caller count of 9999999998 or more (R8).
_PAIR_NAME = re.compile(r"GIT_CONFIG_(?:KEY|VALUE)_(0|[1-9][0-9]*)")


def _number_order(digits):
    """A pair number's sort key, by length, then text: numeric order for digits with no
    leading zero, and no integer conversion, whose digit limit (Python 3.11 on) a name of
    4301 digits passes (ss1-...-2 R10)."""
    return len(digits), digits


def barrier_pairs(env):
    """ss1-...-2 R1, R8, R9, R10: of `env`'s git config pairs, those `gate._push_barrier`
    recognises, each with its key and its value, renumbered from 0 in the numeric order of
    their numbers, values untouched, with `GIT_CONFIG_COUNT` their number. Where the count is
    one git reads (`gate.GIT_NUMBER`), only pairs numbered below it count; where it is present
    and no such count (`4x`, `-1`, eleven digits, a token's shape), every such pair counts
    whatever its number, so the barrier fails closed; where it is absent, none does. A lone
    half is never kept; {} where no pair is kept. `env` is the caller's own environment, read
    before `gate.split_env` withholds a name by its value's shape (a remote named like a
    token, a count of a secret's shape); only a pair `_push_barrier` recognises leaves it.
    Numbers are compared as digit strings, never converted, so no name raises. ss1-...-3 R3:
    of the pairs so selected, an empty one after the last refused pair of the same remote is
    dropped, so a stale empty pair never ends git's list for that remote; the remote is
    compared as git compares a key, `remote` and `pushurl` in any case, the name between them
    exactly. ss1-...-3 R1: `gate.entry_env` calls this on what a caller queues, before
    `gate.split_env`, and carries its output in the entry, so the job's `bare_env` reads what
    the caller's reads; its output, read again, is itself."""
    from . import gate
    if gate.GIT_COUNT not in env:
        return {}
    count = env[gate.GIT_COUNT]
    n = (_number_order(str(int(count)))
         if isinstance(count, str) and gate.GIT_NUMBER.fullmatch(count) else None)
    nums = sorted({m.group(1) for m in (_PAIR_NAME.fullmatch(str(k)) for k in env) if m},
                  key=_number_order)
    kept = [i for i in nums if (n is None or _number_order(i) < n)
            and f"GIT_CONFIG_KEY_{i}" in env and f"GIT_CONFIG_VALUE_{i}" in env
            and gate._push_barrier(env, i)]
    kept = _trim_stale(env, kept)
    out = {}
    for j, i in enumerate(kept):
        out[f"GIT_CONFIG_KEY_{j}"] = env[f"GIT_CONFIG_KEY_{i}"]
        out[f"GIT_CONFIG_VALUE_{j}"] = env[f"GIT_CONFIG_VALUE_{i}"]
    if kept:
        out[gate.GIT_COUNT] = str(len(kept))
    return out


def _remote(key):
    """The remote's name in a key `gate.PUSHURL` matches: the text between `remote.` and
    `.pushurl`, whose ends git reads in any case."""
    return key[len("remote."):-len(".pushurl")]


def _trim_stale(env, kept):
    """ss1-...-3 R3: `kept`, pair numbers in order, less each empty pair after the last
    refused pair (`unattended.DENIED_PUSH_URL`) of the same remote; an empty pair of a remote
    with no refused pair, or one before a refused pair of its remote, stays."""
    from . import unattended
    last = {}
    for at, i in enumerate(kept):
        if env[f"GIT_CONFIG_VALUE_{i}"] == unattended.DENIED_PUSH_URL:
            last[_remote(env[f"GIT_CONFIG_KEY_{i}"])] = at
    return [i for at, i in enumerate(kept)
            if env[f"GIT_CONFIG_VALUE_{i}"] != ""
            or at < last.get(_remote(env[f"GIT_CONFIG_KEY_{i}"]), len(kept))]


def bare_env(drop=()):
    """This process's environment less the eight names, the fresh mark, git's inherited config
    variables but the push barrier's pairs, which `barrier_pairs` keeps renumbered whatever
    `drop` holds (ss1 R5, ss1-...-2 R1), each name `drop` matches and what an entry withholds
    (`gate.withheld`, gs1-gate-env), so a caller with a token set reads what its job read; the
    gate's job mark is kept, since a check's own `gate run` reads it. The barrier's pairs and
    count are read from this process's own environment, not from what `gate.split_env` left
    of it, which withholds a name by its value's shape (ss1-...-2 R9). A job's environment is
    its entry's, which `gate.entry_env` wrote with the barrier `barrier_pairs` read from its
    caller's (ss1-...-3 R1), so a caller and its job read one barrier and the caller takes
    its job's record (R2)."""
    from . import gate
    kept = gate.split_env(os.environ)[0]
    return sanitized_git_env({k: v for k, v in kept.items()
                              if k not in DROPPED and k != FRESH
                              and (k == gate.JOB_MARK or not dropped(k, drop))},
                             barrier_pairs(dict(os.environ)))


def check_env(tree, drop):
    """The environment the one function runs `make check` with in `tree`: `bare_env(drop)`,
    `PWD` the real path of the folder it runs in (brief 2, R2)."""
    return {**bare_env(drop), "PWD": os.path.realpath(tree)}


def env_digest(env):
    """Each name of `env` but the job's mark, its grant (`gate.GRANT_ENV`, hw6 B5) and a test
    time factor (`gate.TIME_FACTOR`, row 236) at most `gate.FACTOR_LOADED` or one that reads as
    the default, mapped to its value's SHA-256, 16 hex digits: the record holds no value (brief
    2, R2). The factor lengthens a test's own time bounds, and some tests assert such a bound,
    so a higher one is kept and compared (review 1, F4): a check at 50 proves nothing for a
    landing at 3, nor the other way round."""
    import hashlib
    from . import gate
    return {k: hashlib.sha256(v.encode("utf-8", "surrogateescape")).hexdigest()[:16]
            for k, v in sorted(env.items())
            if k != gate.JOB_MARK and k not in gate.GRANT_ENV
            and (k != gate.TIME_FACTOR or gate.factor_compared(v))}


def _factor_free(digests):
    """`digests` less a `gate.TIME_FACTOR` whose digest is that of 3 or 4, the gate's own
    factors, which an older record digested (review 1, F4)."""
    from . import gate
    low = {_value_digest(str(v)) for v in (gate.FACTOR_CALM, gate.FACTOR_LOADED)}
    if not isinstance(digests, dict) or digests.get(gate.TIME_FACTOR) not in low:
        return digests
    return {k: v for k, v in digests.items() if k != gate.TIME_FACTOR}


def held_digest():
    """`env_digest` of what `bare_env` withholds from this process's environment, git's config
    variables aside (`bare_env` renumbers the pairs it keeps, so a withheld pair's name is not
    the check's, and a record that digests one is refused: ss1 R5, ss1-...-2 R2), for
    `env_differs` alone; no file is given it."""
    from . import gate
    out = [k for k in gate.split_env(os.environ)[1] if not git_config_env(k)]
    return env_digest({k: os.environ[k] for k in out})


def git_group(name):
    """Whether `name` is of git's counted config group, whose pairs `gate.split_env` renumbers."""
    from . import gate
    return name == gate.GIT_COUNT or gate.GIT_PAIR.fullmatch(name) is not None


def env_differs(was, now, held=None, ignore=()):
    """The first name, in sorted order, whose digest differs between two `env_digest`s, a
    name set in one alone counted; None where they are equal. `ignore` names keys left out of
    the comparison (`PATH` for a record holding `uid` and `tools`: ss1 R3). The grant's names
    are not compared (hw6 B5), so a record written before them still proves its tree. Nor is
    what a record from before gs1-gate-env (G3) holds of the withheld: a name withheld by its
    name, or one that `held`, `held_digest()`, holds with the record's own digest; an old
    record's git config names compare as any name: the push barrier's pairs match where both
    sides hold them, and any other is refused (ss1 R5, ss1-...-2 R2). Nor are `PINNED`'s two
    names: every script a landing or a check starts runs with the landing's own values of them,
    whatever its caller held (`_runner.git_env`), so they never set two checks apart, and the
    landing's own environment holds them where its builder's check record does not
    (s2-live-wiring-settle-landing, the check of c6f4765aa). Nor are `QUIET`'s, for the same
    reason (s2-gate-graft-advice R7). `gate.TIME_FACTOR` is compared where `env_digest` kept
    it, a factor over `gate.FACTOR_LOADED`, since the factor lengthens a test's own time bounds
    and some tests assert such a bound (row 236, review 1's F4). A record written before
    `env_digest` left a low factor out holds a digest of whatever was typed: one of 3 or 4
    proves as if it were not there (`_factor_free`), and any other is compared."""
    from . import gate
    held = held or {}
    was, now = _factor_free(was), _factor_free(now)
    skipped = set(ignore) | set(PINNED) | set(QUIET)
    return next((k for k in sorted(set(was) | set(now))
                 if k not in skipped and k not in gate.GRANT_ENV and not gate.withheld(k)
                 and was.get(k) != now.get(k, held.get(k))), None)


def tool_digest(name, env):
    """ss1 R2, R3: None when `name` is not on `env`'s `PATH`, `TOOL_UNREADABLE` when its
    version call fails or times out, else the 16-hex SHA-256 digest of its resolved real path
    joined with the first line its version call prints."""
    import hashlib
    import shutil
    import subprocess
    found = shutil.which(name, path=env.get("PATH", ""))
    if found is None:
        return None
    real = os.path.realpath(found)
    argv = [found, "version"] if name == "go" else [found, "--version"]
    try:
        proc = subprocess.Popen(
            argv, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return TOOL_UNREADABLE
    try:
        out, _ = proc.communicate(timeout=TOOL_TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.communicate()
        return TOOL_UNREADABLE
    if proc.returncode != 0:
        return TOOL_UNREADABLE
    first = out.decode("utf-8", "surrogateescape").split("\n", 1)[0].rstrip("\r")
    if not first.strip():
        return TOOL_UNREADABLE
    return hashlib.sha256(f"{real}\n{first}".encode("utf-8", "surrogateescape")).hexdigest()[:16]


def tools_of(env):
    """ss1 R2: `{tool: digest | None | 'unreadable'}` for `make`, `git`, `python3` and `go`."""
    return {name: tool_digest(name, env) for name in CHECK_TOOLS}


def index_marks(tree, env=None):
    """The entries `git ls-files -v` marks skip-worktree (`S`) or assume-unchanged (a lower-
    case tag), which status never shows (brief 2, R3); None where git cannot read them. Read
    with no fsmonitor, as `worktree_dirt` reads (brief 3, R2)."""
    code, out = read(tree, *NO_FSMONITOR, "ls-files", "-v", env=bare_env() if env is None else env)
    if code != 0:
        return None
    return [ln for ln in out.splitlines() if ln[:1] == "S" or ln[:1].islower()]


def links_of(tree, names):
    """Whether each name is there in the tree, a link counted (R2)."""
    return {name: os.path.lexists(os.path.join(tree, name)) for name in names}


def _dirt(tree):
    """The status lines and the marked index entries; None where either cannot be read."""
    try:
        dirt = worktree_dirt(tree, env=bare_env())
    except Red:
        return None
    marks = index_marks(tree)
    return None if marks is None else dirt + marks


def _rev(tree, rev):
    code, out = read(tree, "rev-parse", "-q", "--verify", rev, env=bare_env())
    return out if code == 0 and out else None


def check_path(root, gid):
    """The record's path, where `gid` is a gate id whose folder the runner made; else None,
    and the check keeps no record."""
    from . import gate
    if root is None or not isinstance(gid, str) or not gate.ID.match(gid):
        return None
    d = gate.entry_dir(root, gid)
    return d / CHECK_FILE if d.is_dir() else None


def write_check(path, rec):
    import json
    from . import gate
    try:
        gate._write_private(path, json.dumps(rec, indent=1) + "\n")
    except OSError as err:
        note("check: the record %s was not written: %s" % (path, err))


def _below_top(tree):
    # A failed prefix lookup must not grant a whole-tree proof.
    return read(tree, "rev-parse", "--show-prefix", env=bare_env()) != (0, "")


def run_check(tree, root=None, gid=None, log=None):
    """R1, the one function: `make check` in `tree`, without the eight names `main` drops, the
    fresh mark, or a name of `gate.check_drop`; its output on stderr, as every step's. With a
    gate job's folder it writes `check.json` there at the start, `exit` null, and again at the
    end (R2); the start is written before the start's dirt is read, which a cut ends too
    (brief 3, R3). A cut writes 124 and the cut, then goes on as a cut. (code, the log's size
    at the start), the size for `refused`."""
    import time
    from . import gate
    drop, names, _ = check_config(tree)
    env = check_env(tree, drop)
    path, rec = check_path(root, gid), None
    if path is not None:
        rec = {"id": gid, "key": gate.repo_key(tree), "started": time.time(), "ended": None,
               "tree": _rev(tree, "HEAD^{tree}"), "head": _rev(tree, "HEAD"),
               "main": _rev(tree, MAIN + "^{commit}"), "worktree": os.path.realpath(tree),
               "links": links_of(tree, names), "exit": None, "cut": None, "clean": None,
               "uid": os.getuid(), "tools": tools_of(env), "env": env_digest(env)}
    # A Makefile below the root cannot select or prove the repository's components.
    local = _below_top(tree)
    if rec is not None:
        rec["subdirectory"] = local
    chosen = Selection(tree, None if local else _rev(tree, "HEAD^{commit}"),
                       _rev(tree, MAIN + "^{commit}"))
    return _recorded(tree, env, path, rec, root, gid, log, chosen)


def _recorded(tree, env, path, rec, root, gid, log, chosen, made=None):
    """`make check` in `tree` with `env`, then what `chosen`, a `Selection`, still needs; and
    `rec`, its record at the start, written to `path` there and at the end (R2) with what `chosen`
    covers. Where `made` is given, all proof reads use the checkout it registered."""
    import time
    from . import gate

    def final_head():
        if made is None:
            return _rev(tree, "HEAD")
        from agentik_runner.checkout import CheckoutError
        try:
            return made.revision("HEAD", bare_env())
        except (CheckoutError, OSError, ValueError) as err:
            note("check: cannot verify final HEAD: %s" % err)
            return None

    start_dirt = None
    if rec is not None:
        rec.update(chosen.fields())
        write_check(path, rec)
    note("check: make check in " + tree)
    begin = log_size(log)
    chosen.start(path)
    code, cut = None, None
    try:
        if rec is not None:
            start_dirt = _dirt(tree) if made is None else made.changed(starting=True)
        code = chosen.rest(tree, env, run(tree, "make", "check", env=env))
    except Red as red:
        if red.step == "cut":
            chosen.stopped()
            code = CUT
            cut = gate.CUT_CALLER if root is not None and gate.ID.match(str(gid)) \
                and gate.cancel_path(root, gid).exists() else gate.CUT_WALL
        raise
    finally:
        if rec is not None and code is not None:
            end_dirt = _dirt(tree) if made is None else made.changed()
            rec.update(chosen.fields())
            if cut is None:
                rec.update(chosen.times())
            rec.update(ended=time.time(), exit=code, cut=cut,
                       clean=start_dirt == [] and end_dirt == [] and rec["head"] is not None
                       and final_head() == rec["head"])
            write_check(path, rec)
    return code, begin


# ---- the check in a checkout of the commit (row s2aa-gate-checkout, packet 2) ---------------

CONFIG = ".claude/agentik/config.yaml"
FORM = 1                    # the record's `checkout.form`


def _safe_directories(wait=None):
    """The user's `safe.directory` values, in git's order, an empty one (it ends what is before it)
    among them, as the pairs of git's command scope. They are read outside every repository, from
    the two scopes git itself takes them from; [] where git gives none or cannot say, and then a
    repository of another owner is refused. Past `wait` seconds, `subprocess.TimeoutExpired`."""
    import subprocess
    p = subprocess.run(("git",) + _runner.GIT_SAFE + ("config", "-z", "--show-scope", "--get-all",
                                                      "safe.directory"),
                       cwd=os.sep, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, env=bare_env(), timeout=wait)
    words = os.fsdecode(p.stdout).split("\0")[:-1] if p.returncode == 0 else []
    values = [v for scope, v in zip(words[::2], words[1::2]) if scope in ("system", "global")]
    out = {}
    for n, value in enumerate(values):
        out["GIT_CONFIG_KEY_%d" % n], out["GIT_CONFIG_VALUE_%d" % n] = "safe.directory", value
    return out


def _config_read(repo, *args, safe=True):
    """A git read of the key's file, as bytes, in an environment that holds no other `GIT_*` name
    and nothing of the user's configuration but, with `safe`, the folders it allows
    (`_safe_directories`, P2-12): (exit, stdout, the first line of stderr). A `repo` that is
    itself a repository, as the common directory of a bare one, is named (`own_git_dir`)."""
    import subprocess
    from agentik_runner import checkout
    p = subprocess.run(("git",) + _runner.GIT_SAFE + _runner.own_git_dir(repo) + args, cwd=repo,
                       stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       env=checkout.environment(os.environ, _safe_directories() if safe else None,
                                                ()))
    return p.returncode, p.stdout, os.fsdecode(p.stderr).strip().partition("\n")[0]


_MAIN_LISTING = ("for-each-ref", "--format=%(objectname) %(refname)", MAIN)


def _main_held(out):
    """The id that `refs/heads/main` holds by what `_MAIN_LISTING` wrote, or None. A listing takes
    the full name alone, where git reads the name, given for a commit, as another ref that ends in
    it when there is no such branch. The pattern also takes the branches below it, `main/<x>`."""
    for ln in out.decode("utf-8", "surrogateescape").splitlines():
        if ln.endswith(" " + MAIN):
            return ln.split()[0]
    return None


def main_commit(repo):
    """The commit of `refs/heads/main`, or None where the repository has no such branch, which git
    must say: a listing that exits 0, warns of nothing and names no such ref (P2-12). Raises
    `CheckoutError`, code 2, for every other answer."""
    from agentik_runner.checkout import CheckoutError
    try:
        code, out, err = _config_read(repo, *_MAIN_LISTING)
        held = _main_held(out)
        if code == 0 and held:
            code, out, err = _config_read(repo, "rev-parse", "-q", "--verify", held + "^{commit}")
            if code == 0 and out.strip():
                return out.decode("ascii").strip()
        elif code == 0 and not err:
            return None
    except (OSError, ValueError) as gone:
        raise CheckoutError(2, "cannot read %s: %s" % (MAIN, gone))
    err = _runner.enclosed_bare_error(repo, err)
    raise CheckoutError(2, "%s in %s names no commit that can be read%s"
                        % (MAIN, repo, err and ": " + err))


def commit_form(repo, main):
    """P2-1: whether the commit `main` holds `gate.checkout: commit` in its `CONFIG`, read from
    the blob there and never from a branch, the index or the disk. No such blob, no `gate`
    section, no key, or no `main` (None): False. Any other value, an entry there that is no
    regular file, or a text UTF-8 or the reader refuses: `CheckoutError`, code 2. The file is
    read in the form in which `yamlsubset.load` reads it for session, flow values and lists of
    block mappings among it, so one that session reads is never refused for its form (P2-17). Its
    other keys are not judged: they are no concern of the gate."""
    if main is None:
        return False
    from agentik_runner.checkout import CheckoutError

    def bad(why):
        return CheckoutError(2, "gate.checkout in %s at main %s: %s" % (CONFIG, main[:12], why))

    try:
        code, row, _ = _config_read(repo, "ls-tree", "-z", "--full-tree", main, "--", CONFIG)
        if code != 0:
            raise bad("its tree cannot be read")
        if not row:
            return False
        mode, kind, sha = row.split(b"\t", 1)[0].decode("ascii").split()
        if kind != "blob" or not mode.startswith("100"):
            raise bad("the entry is no regular file")
        code, data, _ = _config_read(repo, "cat-file", "blob", sha)
        if code != 0:
            raise bad("the file cannot be read")
    except OSError as err:
        raise bad(str(err))
    return _key_in(data, bad)


def _key_in(data, bad):
    """`commit_form`'s reading of `data`, the bytes of `CONFIG`; `bad(why)` is the error of a value
    or a text that is refused."""
    from agentik_core import repo_config
    try:
        doc = repo_config.load(data.decode("utf-8"), CONFIG, allow_flow=True,
                               allow_block_list_mappings=True)[0]
    except UnicodeDecodeError:
        raise bad("the file is not UTF-8")
    except (OSError, repo_config.RepoConfigError) as err:
        raise bad(str(err))
    section = doc.get("gate")
    if section is None:
        return False
    if not isinstance(section, dict):
        raise bad("`gate` is no mapping")
    if "checkout" not in section:
        return False
    if section["checkout"] != "commit":
        raise bad("%r is not `commit`, the one value it takes" % (section["checkout"],))
    return True


def key_reader(wait):
    """A test of a repository for a caller that may not be held up, the runner's start: whether its
    main holds the key, as `main_commit` and `commit_form` read it, and False for whatever they
    refuse. All its reads together end within `wait` seconds, and each repository after that is
    False unread. One git process reads the user's safe directories, once, and two each
    repository, three a bare one: main's commit by its full name, then the key's file at that
    commit."""
    import subprocess
    import time
    from agentik_runner import checkout
    until, safe = time.monotonic() + wait, []
    folder, name = CONFIG.rsplit("/", 1)

    def left():
        rest = until - time.monotonic()
        if rest <= 0:
            raise ValueError("no time is left")
        return rest

    def git(repo, *args, given=""):
        # `-C` and no `cwd`: a folder that does not answer holds git, which has a limit, and not
        # the start of the process, which has none.
        return subprocess.run(("git", "-C", repo) + _runner.GIT_SAFE + args,
                              input=given.encode("ascii"), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=left(),
                              env=checkout.environment(os.environ, safe[0], ()))

    def key_on(repo):
        if not safe:
            safe.append(_safe_directories(left()))
        named, p = (), git(repo, *_MAIN_LISTING)
        if p.returncode == 128:     # git has answered, so the folder does: a bare one is named
            named = _runner.own_git_dir(repo)
            p = git(repo, *named, *_MAIN_LISTING) if named else p
        held = _main_held(p.stdout)
        if p.returncode != 0 or not held:
            return False
        at = held + "^{commit}:"
        p = git(repo, *named, "cat-file", "--batch", given="%s%s\n%s%s\n" % (at, folder, at, CONFIG))
        tree, rest = _batched(p.stdout, b"tree")
        blob, _ = _batched(rest, b"blob")
        # The folder's rows, `<mode> <name>\0<id>`, say whether the entry is a regular file.
        rows, sha = tree[1], blob[0]
        while rows:
            row, _, rows = rows.partition(b"\0")
            mode, _, entry = row.partition(b" ")
            if entry == os.fsencode(name):
                return mode.startswith(b"100") and rows[:len(sha)] == sha \
                    and _key_in(blob[1], ValueError)
            rows = rows[len(sha):]
        return False

    def test(repo):
        try:
            return key_on(repo)
        except (OSError, ValueError, subprocess.SubprocessError):
            return False

    return test


def _batched(out, kind):
    """The first object of what `git cat-file --batch` wrote, which is of `kind`: ((its id as raw
    bytes, its bytes), what follows it). `ValueError` for any other answer."""
    head, _, rest = out.partition(b"\n")
    sha, found, size = head.split(b" ")
    if found != kind or len(rest) <= int(size):
        raise ValueError("no such object")
    return (bytes.fromhex(sha.decode("ascii")), rest[:int(size)]), rest[int(size) + 1:]


def common_dir(tree):
    """The real path of the common directory of the repository `tree` is in, or None."""
    code, common = read(tree, "rev-parse", "--path-format=absolute", "--git-common-dir",
                        env=bare_env())
    return os.path.realpath(common) if code == 0 and common else None


def _nonbare_listing(repo, common):
    """Git lists the common folder first for separate metadata, even from a linked tree.
    The linked tree itself answers false to --is-bare-repository in both layouts."""
    code, out, _ = _config_read(repo, "worktree", "list", "--porcelain", "-z", safe=False)
    blocks = [b.split(b"\0") for b in out.split(b"\0\0") if b]
    if code or not blocks or b"bare" in blocks[0] \
            or blocks[0][0] != b"worktree " + os.fsencode(common):
        return []
    return [b[0] for b in blocks]


def _separate_common(tree, common):
    """Verify the checkout's gitfile and Git's own registration without safe.directory.
    The primary checkout points straight at its metadata. Linked trees must also be
    registered there, with a pointer back to the selected tree."""
    from . import gate
    dot = os.path.join(tree, ".git")
    selected = _runner.CheckoutCommon(common, gate._stat_key(common))
    try:
        if not selected.matches() or any(os.lstat(p).st_uid != os.getuid() for p in (tree, dot)):
            return None
        code, out, _ = _config_read(tree, "rev-parse", "--absolute-git-dir", safe=False)
        gitdir = os.path.realpath(os.fsdecode(out.removesuffix(b"\n")))
        pointed = gate._common_dir(tree)
        if code or not _runner._leads_to(dot, gitdir) \
                or not pointed or os.path.realpath(pointed) != common:
            return None
        code, out, _ = _config_read(tree, "rev-parse", "--path-format=absolute",
                                    "--git-common-dir", safe=False)
        if code or os.path.realpath(os.fsdecode(out.removesuffix(b"\n"))) != common:
            return None
        listed = _nonbare_listing(tree, common)
        if not listed:
            return None
        if gitdir != common:
            registrations = os.path.join(common, "worktrees")
            back = os.path.join(gitdir, "gitdir")
            paths = (registrations, gitdir, back, os.path.join(gitdir, "commondir"))
            if os.path.dirname(gitdir) != registrations \
                    or b"worktree " + os.fsencode(tree) not in listed[1:] \
                    or any(os.path.islink(p) or os.lstat(p).st_uid != os.getuid() for p in paths):
                return None
            target = (gate._short_read(back) or "").rstrip("\n")
            if not target or os.path.realpath(os.path.join(gitdir, target)) != dot:
                return None
        return selected if selected.matches() else None
    except (OSError, ValueError):
        return None


def queued_form(tree):
    """P2-2: what `gate run --check` puts after the worktree `tree` in its job: the head and the
    repository's common directory where the key is on at main, else nothing. `Red`, code 2, for a
    key that is refused, a tree with no head, a folder below a worktree's top, since the
    checkout's check is the whole commit's, and a repository of another owner, of which no checkout
    is made. Another name of the top, as in another letter case, is the top."""
    from agentik_runner.checkout import CheckoutError
    from . import gate
    try:
        if not commit_form(tree, main_commit(tree)):
            return []
    except CheckoutError as err:
        raise Red("checkout", err.code, err.note)
    top = gate.top_level(tree)
    if gate._stat_key(top) != gate._stat_key(tree):
        raise Red("checkout", 2, "%s is below %s: where main holds gate.checkout: commit a "
                                 "check is of the whole commit, so name the top" % (tree, top))
    common, head = common_dir(tree), _rev(tree, "HEAD^{commit}")
    if common is None or head is None:
        raise Red("checkout", 2, "cannot read the head of " + tree)
    code, _, err = _config_read(common, "rev-parse", "--git-dir", safe=False)
    if code != 0:
        why = _runner.enclosed_bare_error(common, err)
        if why != err:
            selected = _separate_common(tree, common)
            if selected is not None:
                return [head, selected]
            raise Red("checkout", 2, why)
        raise Red("checkout", 2, "main holds gate.checkout: commit, and no checkout can be made of "
                                 "%s, which git does not read without the user's configuration, as "
                                 "where it is another user's: %s" % (common, err))
    return [head, common]


def _registered_checkout(repo, tree):
    """Only the pair created by the gate, independent of the submitted worktree."""
    from agentik_core import gitguard
    from agentik_runner.checkout import CheckoutError
    try:
        return gitguard.registered_checkout(repo, tree)
    except gitguard.RegistrationRefused as err:
        raise CheckoutError(1, str(err)) from err


def _make_checkout(repo, sha, main, root, gid):
    """`checkout.make`, the virtualenvs' names read from the checkout's own files."""
    from agentik_runner import checkout
    return checkout.make(repo, sha, main, root, gid, links=lambda tree: check_config(tree)[1],
                         note=note, registration=_registered_checkout)


def commit_env(make, drop=()):
    """The environment of a check in a checkout: `make(env, barrier, drop)`,
    `Checkout.environment` or what answers as it would now, of this process's environment less
    what an entry withholds, with the push barrier's pairs, each read as `bare_env` reads it."""
    from . import gate
    return make(gate.split_env(os.environ)[0], barrier_pairs(dict(os.environ)), drop)


def commit_digest(env):
    """`env_digest` less `PWD`, whose value names the job (P2-4)."""
    return env_digest({k: v for k, v in env.items() if k != "PWD"})


def check_in(made, worktree, root, gid, log=None, since=None):
    """`make check` in the checkout `made`, which the caller made and removes, and its record of
    `FORM`. `worktree` is the folder it is for: the record names it and nothing reads it. `since`
    is `over`'s answer, where the caller pinned main by it. (code, the log's size at the start),
    as `run_check`."""
    from agentik_runner.checkout import CheckoutError
    try:
        return _check_registered(made, worktree, root, gid, log, since)
    except CheckoutError as err:
        raise Red("checkout", err.code, err.note) from err


def _check_registered(made, worktree, root, gid, log, since):
    import time
    from . import gate
    note("check: %s in a checkout of its own, main at %s" % (made.sha, made.main))
    made.proof_args()
    env = commit_env(made.environment, check_config(made.tree)[0])
    path, rec = check_path(root, gid), None
    if path is not None:
        rec = {"id": gid, "key": gate.repo_key(made.common), "started": time.time(), "ended": None,
               "tree": made.revision("HEAD^{tree}", bare_env()), "head": made.sha, "main": made.main,
               "worktree": worktree, "checkout": {"form": FORM, "venvs": made.venvs},
               "exit": None, "cut": None, "clean": None, "uid": os.getuid(),
               "tools": tools_of(env), "env": commit_digest(env)}
    return _recorded(made.tree, env, path, rec, root, gid, log,
                     Selection(made.common, made.sha, made.main, since), made=made)


def _behind(repo, a, b):
    """Whether the commit `a` is `b` or an ancestor of it; a read that fails is no."""
    return a == b or read(repo, "merge-base", "--is-ancestor", a, b, env=bare_env())[0] == 0


def published(repo, sha):
    """(the commit that what is unpublished of `sha` is counted from, why it is that one): the main
    of the remote `publish.remote_of` names, by its own ref as it stands, no fetch made, where it is
    a proper ancestor of `sha`; `sha`'s first parent where it is `sha`, since nothing is unpublished
    then. (None, why) where there is no such commit: then every component is checked (G2)."""
    from . import publish
    try:
        ref = "refs/remotes/%s/main" % publish.remote_of(repo)
    except Red:
        return None, "every component: main has no remote that can be read"
    at = _rev(repo, ref + "^{commit}")
    if at is None:
        return None, "every component: %s is absent or cannot be read" % ref
    if at == sha:
        first = _rev(repo, sha + "^1^{commit}")
        return first, ("changed over its first parent %s: it is %s already" % (first[:12], ref)
                       if first else "every component: it is %s and has no parent" % ref)
    if not _behind(repo, at, sha):
        return None, "every component: %s at %s is no ancestor of %s" % (ref, at[:12], sha[:12])
    return at, "changed over %s at %s" % (ref, at[:12])


def over(repo, sha, main):
    """(the commit a check of `sha` selects its components over, or None for every one; why;
    whether `sha` is the commit `main` or behind it). There, and only there, it is `published`;
    elsewhere it is where `sha` leaves `main`, as `make check` itself reads it."""
    if sha is None or main is None:
        return None, "every component: no main or no head that can be read", False
    if _behind(repo, sha, main):
        return published(repo, sha) + (True,)
    base = _leaves(repo, sha, main)
    if base is None:
        return None, "every component: %s and main have no common commit" % sha[:12], False
    return base, "changed over " + base[:12], False


def _leaves(repo, sha, main):
    """The commit where `sha` leaves `main`, or None."""
    code, base = read(repo, "merge-base", main, sha, env=bare_env())
    return base if code == 0 and base else None


def check_base(common, sha, main, since=None):
    """P4-2: the commit main is pinned at for a check of `sha` in a checkout, where `main` would
    be pinned otherwise. Where `sha` is `main` or behind it, the check would compare the commit
    with itself and select nothing: there, and only there, `over`'s commit (`since`, where the
    caller has read it), else `sha`'s first parent (hq ADR 147's same base tree).
    `CheckoutError`, code 2, for a sha with neither."""
    from agentik_runner.checkout import CheckoutError
    base, _, own = over(common, sha, main) if since is None else since
    if not own:
        return main
    base = base or _rev(common, sha + "^1^{commit}")
    if base:
        return base
    raise CheckoutError(2, "%s is main's commit or behind it, and has no parent and no "
                           "remote-tracking main behind it: a check there compares it with itself"
                        % sha)


def empty_base(repo, rec):
    """P4-3: why a record of `FORM` compares its head with nothing, "" where it does not: its
    `main` is its `head`, a descendant of it, or no commit that can be read. Such a record proves
    nothing and clears no red."""
    head, main = rec.get("head"), rec.get("main")
    gid = rec.get("id")
    said = "%s compares %s with nothing: " % (gid, str(head)[:12])
    if not (isinstance(main, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", main)
            and isinstance(head, str) and head):
        return said + "its main is %r" % (main,)
    if read(repo, "rev-parse", "-q", "--verify", main + "^{commit}", env=bare_env()) \
            != (0, main):
        return said + "its main %s cannot be read" % main[:12]
    code = read(repo, "merge-base", "--is-ancestor", head, main, env=bare_env())[0]
    if code == 0:
        return said + ("its main is its head" if head == main else
                       "its main %s is a descendant of it" % main[:12])
    if code != 1:
        return said + "whether its main %s is behind it cannot be read" % main[:12]
    return ""


def check_commit(worktree, sha, common, root, gid, log=None, main=None):
    """`check_in` of the commit `sha` in a checkout the gate makes, main pinned at the commit
    `main`, or at its own now, whatever the key says (P2-2), and removes again, green, red or
    cut. `worktree` is the folder it was queued for. Where `sha` is that main or behind it, main
    is pinned by `check_base` (P4-2). `CheckoutError` where no checkout was made, and no `make`
    ran."""
    from agentik_runner.checkout import CheckoutError
    main = main_commit(common) if main is None else main
    if main is None:
        raise CheckoutError(2, "no %s in %s" % (MAIN, common))
    since = over(common, sha, main)
    main = check_base(common, sha, main, since)
    made = _make_checkout(common, sha, main, root, gid)
    try:
        return check_in(made, worktree, root, gid, log, since)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)   # a wall that falls now cuts no removal
        made.remove()                                   # one that fails is a line in the log


def _job_common(root, gid, argv):
    """Only the matching private queue entry can attest to a separate common directory.
    Never look up the original worktree again: it may have moved or gone."""
    from agentik_runner.checkout import CheckoutError
    from . import gate
    entry = gate._load(gate._queue(root) / (gid + ".json"))
    if not entry or entry.get("separate_git_dir") is not True:
        return argv[2]
    selected = _runner.CheckoutCommon(argv[2], entry.get("key"))
    try:
        if entry.get("id") == gid and entry.get("repo") == argv[0] \
                and gate.commit_check(entry.get("command")) == tuple(argv) \
                and selected.matches() and _nonbare_listing(selected, selected):
            return selected
    except OSError:
        pass
    raise CheckoutError(2, "cannot verify the queued checkout's common directory: " + selected)


def check_main(argv, root, gid):
    """`gate run --check --in-job <worktree>`, the job (R3): the one function there, the
    gate's SIGTERM as a landing's (124, the record's end written); exit make's code. With a sha
    and the common directory after the worktree, `check_commit` in its place, and `red checkout`
    where no checkout was made."""
    from agentik_runner.checkout import CheckoutError
    signal.signal(signal.SIGTERM, on_cut)
    for name in DROPPED:
        os.environ.pop(name, None)
    try:
        if len(argv) == 3:
            code, _ = check_commit(argv[0], argv[1], _job_common(root, gid, argv), root, gid)
        else:
            code, _ = run_check(os.path.realpath(argv[0]), root, gid)
    except CheckoutError as err:
        note("check: red checkout exit %d: %s" % (err.code, err.note))
        return err.code
    except Red as red:
        note("check: red %s exit %d" % (red.step, red.code))
        return red.code
    return code


# ---- what a check covers (row s2aa-gate-checkout, item 1.4b) --------------------------------

COVERAGE = ("base_tree", "head_tree", "selection_reason", "completed_components")
SELECTOR = "scripts/check-affected"     # what `make check` selects its components by
TABLES = ("components.tsv", "depends.tsv")
INERT = ("README.md", "LICENSE", ".gitignore")      # its root paths that select nothing
_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def _rows(repo, sha, name):
    code, text = read(repo, "cat-file", "blob", "%s:%s" % (sha, name), env=bare_env())
    if code != 0:
        raise ValueError("%s of %s cannot be read" % (name, sha[:12]))
    return [ln.split("\t") for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def components_of(repo, sha):
    """The components that the commit `sha` selects its checks from, [(name, folder, the names it
    depends on)] in `components.tsv`'s order, read from its own blobs; None where its `make check`
    selects none (no `SELECTOR`, or no table), so that its green is a whole check. `ValueError`
    for a table that cannot be read as `SELECTOR` reads it."""
    code, out = read(repo, "ls-tree", "-z", "--full-tree", "--name-only", sha, "--", SELECTOR,
                     TABLES[0], env=bare_env())
    if code != 0:
        raise ValueError("the tree of %s cannot be read" % sha[:12])
    if {SELECTOR, TABLES[0]} - set(out.split("\0")):
        return None
    folders, needs = {}, {}
    for row in _rows(repo, sha, TABLES[0]):
        if len(row) != 3 or row[0] in folders:
            raise ValueError("%s of %s: a row it does not take: %r" % (TABLES[0], sha[:12], row))
        folders[row[0]] = row[1].rstrip("/")
    for row in _rows(repo, sha, TABLES[1]):
        name = row[0].strip()
        deps = [d.strip() for d in "".join(row[1:]).split(",") if d.strip()]
        if len(row) > 2 or name in needs or {name, *deps} - set(folders):
            raise ValueError("%s of %s: a row it does not take: %r" % (TABLES[1], sha[:12], row))
        needs[name] = deps
    if not folders or set(needs) != set(folders):
        raise ValueError("%s and %s of %s name no component, or not the same ones"
                         % (*TABLES, sha[:12]))
    return [(name, folder, needs[name]) for name, folder in folders.items()]


def selected(repo, base, sha):
    """The names of the components that `SELECTOR` at `sha` selects for what differs between the
    commits `base` and `sha`, in the table's order: each one changed, each that depends on one, to
    any depth, and every one for a root path outside `INERT`. Every one with `base` None; None
    where `sha` selects none (`components_of`). From git's objects alone, so nothing of a working
    tree counts. `ValueError` where one of them cannot be read."""
    table = components_of(repo, sha)
    if table is None:
        return None
    names = [name for name, _, _ in table]
    if base is None:
        return names
    code, out = read(repo, "diff-tree", "-r", "-z", "--name-only", "--no-renames",
                     "--ignore-submodules=none", base, sha, "--", env=bare_env())
    if code != 0:
        raise ValueError("what differs between %s and %s cannot be read" % (base[:12], sha[:12]))
    hit = set()
    for path in filter(None, out.split("\0")):
        held = max((row for row in table if path.startswith(row[1] + "/")),
                   key=lambda row: len(row[1]), default=None)
        if held is not None:
            hit.add(held[0])
        elif path not in INERT:
            return names
    while True:
        more = {name for name, _, deps in table if name not in hit and hit.intersection(deps)}
        if not more:
            return [name for name in names if name in hit]
        hit |= more


def completed(log, begin, names, code):
    """Those of `names`, what `make check` selects in its order, whose checks ended green, read
    from the job's `log` from `begin` on: `SELECTOR`'s line before each, a whole line with its
    number and name as they must be. A green that lacks one of the lines completed none that is
    known; in a red the last one started is not completed."""
    from . import gate
    want = [("%s%d/%d %s" % (gate.REACHED, i, len(names), name)).encode("utf-8", "surrogateescape")
            for i, name in enumerate(names, 1)]
    at = 0
    if log is not None and begin is not None:
        try:
            with open(log, "rb") as fh:
                fh.seek(begin)
                for line in fh:
                    if at < len(want) and line.rstrip(b"\r\n") == want[at]:
                        at += 1
        except OSError:
            return []
    if code == 0:
        return list(names) if at == len(want) else []
    return names[:max(0, at - 1)]


_RAN = re.compile(r"check-affected: ran (\d+)/(\d+) (\S+) in (\d+(?:\.\d+)?) s, exit (-?\d+)\Z")


def component_seconds(log, begin, names):
    """Row 236: [{name, seconds, exit}] of those of `names`, what `make check` selects in its
    order, that `SELECTOR` ran, read from the job's `log` from `begin` on: for each index, the
    last line it writes after that component, whole, its number, count and name as they must
    be, that comes after that component's own `run` line (`gate.REACHED`, whole) and before the
    next one's (review 1, F2), the red one that ended the run included. What a component prints
    before the next one's `run` line can so change no earlier component's line, nor one with no
    `run` line of its own. None where the log cannot be read."""
    from . import gate
    if log is None or begin is None:
        return None
    runs = [("%s%d/%d %s" % (gate.REACHED, i, len(names), name)).encode("utf-8", "surrogateescape")
            for i, name in enumerate(names, 1)]
    got, at = {}, 0                     # at: the index whose run line was read last, from 1
    try:
        with open(log, "rb") as fh:
            fh.seek(begin)
            for line in fh:
                whole = line.rstrip(b"\r\n")
                if at < len(runs) and whole == runs[at]:
                    at += 1
                    continue
                if at == 0 or not line.startswith(b"check-affected: ran "):
                    continue
                m = _RAN.match(whole.decode("utf-8", "replace"))
                if m and (int(m[1]), int(m[2]), m[3]) == (at, len(names), names[at - 1]):
                    got[at] = {"name": m[3], "seconds": float(m[4]), "exit": int(m[5])}
    except OSError:
        return None
    return [got[i] for i in sorted(got)]


class Selection:
    """What one check of the commit `sha` covers, with main at `main`, by `since` or `over`'s
    answer now: `need`, the components that asks for; `first`, those `make check` selects itself;
    `done`, those whose checks ended green. `need` is None, and the record holds none of
    `COVERAGE`, where the commit selects no components."""

    def __init__(self, repo, sha, main, since=None):
        self.repo, self.sha = repo, sha
        self.base, self.why, self.own = over(repo, sha, main) if since is None else since
        self.fault, self.need, self.first, self.done, self.folders = "", None, [], [], {}
        self.log = self.begin = self.timed = None
        if sha is None:
            return
        try:
            table = components_of(repo, sha)
            if table is None:
                return
            self.folders = {name: folder for name, folder, _ in table}
            self.need = selected(repo, self.base, sha)
            leaves = main and _leaves(repo, sha, main)
            self.first = selected(repo, leaves, sha) if leaves else []
        except ValueError as err:
            self.fault, self.need = str(err), []

    def fields(self):
        """`COVERAGE`, as far as the check has come."""
        if self.need is None:
            return {}
        return dict(zip(COVERAGE, (self.base and _rev(self.repo, self.base + "^{tree}"),
                                   _rev(self.repo, self.sha + "^{tree}"), self.fault or self.why,
                                   list(self.done))))

    def start(self, path):
        """Before `make check`: where the job's log ends, where that log is what the steps write.
        `path` is the record's, beside it, or None."""
        if self.need is not None and path is not None:
            self.log = str(path.parent / "log")
            self.begin = log_size(self.log)

    def times(self):
        """Row 236: `component_seconds` and `not_reached`, those of `first` with no seconds, where
        `make check` selected components itself and its log was read after it ended; {} else,
        so that a cut run, a log not read and a check with no components add nothing."""
        if self.need is None or not self.first or self.timed is None:
            return {}
        reached = {t["name"] for t in self.timed}
        return {"component_seconds": list(self.timed),
                "not_reached": [n for n in self.first if n not in reached]}

    def stopped(self):
        """The check was cut: what `make check` had completed, where that is not read yet."""
        self.done = self.done or completed(self.log, self.begin, self.first, CUT)

    def rest(self, tree, env, code):
        """After `make check` ended with `code`: the code of the whole. In a check of main's own
        commit each needed component that it did not complete is checked too, by the command that
        `SELECTOR` runs; the first red ends it."""
        if self.need is None:
            return code
        self.done = completed(self.log, self.begin, self.first, code)
        self.timed = component_seconds(self.log, self.begin, self.first)
        if code != 0 or not self.own:
            return code
        if self.fault:
            note("check: " + self.fault)
            return 2
        for name in [n for n in self.need if n not in self.done]:
            note("check: %s's check: %s" % (name, self.why))
            code = run(tree, "make", "-C", os.path.join(tree, self.folders[name]), "check", env=env)
            if code != 0:
                note("check: %s's check exited %d" % (name, code))
                return code
            self.done.append(name)
        return 0


def coverage(rec):
    """`COVERAGE` of the record or the result `rec`; {} where it holds none of them, and None where
    it lacks one or one is of no form."""
    held = {k: rec[k] for k in COVERAGE if k in rec}
    if not held:
        return {}
    base, head, why, done = (held.get(k) for k in COVERAGE)

    def oid(x):
        return isinstance(x, str) and _OID.fullmatch(x) is not None

    if len(held) == len(COVERAGE) and (base is None or oid(base)) and oid(head) \
            and isinstance(why, str) and isinstance(done, list) \
            and all(isinstance(n, str) for n in done):
        return held
    return None


def uncovered(repo, s, rec, base):
    """Why the green record `rec` is not one of every component that `s` needs over the commit
    `base` (None: every one there is), or "" where it is. One with none of `COVERAGE`, from before
    they were kept, is taken where it was a whole check alone: what its own `main` and `head`
    select is every component (G5)."""
    try:
        need = selected(repo, base, s)
        if need is None:
            return ""
        held, want = coverage(rec), _rev(repo, s + "^{tree}")
        if held is None:
            return "what it covers cannot be read"
        if held:
            if want is None or held["head_tree"] != want:
                return "it checked another tree"
            left = [n for n in need if n not in held["completed_components"]]
            return "it completed no check of " + ", ".join(left) if left else ""
        main, head = rec.get("main"), rec.get("head")
        if all(isinstance(x, str) and _OID.fullmatch(x) for x in (main, head)) \
                and want is not None and _rev(repo, head + "^{tree}") == want:
            leaves = _leaves(repo, head, main)
            if leaves and selected(repo, leaves, head) == selected(repo, None, s):
                return ""
        return "it does not say what it covers, and was no whole check"
    except ValueError as err:
        return str(err)


def check_records(root):
    """(id, record) of each `check.json` under the gate, newest id first, the order
    `publish.results` reads."""
    from . import gate
    try:
        names = [n for n in os.listdir(gate.gate_dir(root)) if gate.ID.match(n)]
    except OSError:
        return
    for n in sorted(names, key=lambda n: (n[:15], int(n[16:])), reverse=True):
        rec = _regular_record(gate.entry_dir(root, n) / CHECK_FILE)
        if rec is not None:
            yield n, rec


def _regular_record(path):
    """A record read only where it is a regular file, opened so that a FIFO cannot block
    (brief 2, R6), a symlink never followed (brief 3, R5): its mapping, or None, as for a
    file that does not parse."""
    import json
    import stat
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            chunks.append(b)
        d = json.loads(b"".join(chunks).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    finally:
        os.close(fd)
    return d if isinstance(d, dict) else None


def job_command(root, gid):
    """The command of job `gid`, read from its result, else from its entry; None."""
    from . import gate
    doc = _regular_record(gate.result_path(root, gid))
    if doc is not None and "command" in doc:
        return doc.get("command")
    return next((e.get("command") for e in gate.entries(root) if e.get("id") == gid), None)


def own_job(root, gid, tree, branch):
    """Whether job `gid` is the check job's own form for `tree` or this plugin's landing of
    `branch` (brief 2, R5): a record under any other command is skipped."""
    from . import gate
    command = job_command(root, gid)
    where = gate.check_worktree(command)
    return (where is not None and gate.repo_path(where) == os.path.realpath(tree)) \
        or gate.land_branch(command) == branch


def _newer(a, b):
    return (a[:15], int(a[16:])) > (b[:15], int(b[16:]))


def _words(command):
    return [w for c in command if isinstance(c, str) for w in c.split()] \
        if isinstance(command, list) else []


def _green(x):
    return x == 0 and not isinstance(x, bool)


def newer_red(root, gid, key, tree, want, branch):
    """A red newer than the record that voids it (R4), its id, or None. Any record or result
    of this key for this worktree whose exit is not 0, null counted, whatever its job's
    command, read or not (brief 3, R1); a `make check` of today's form in that worktree on a
    head of that tree; a check job's own form for that worktree, of this key, whatever its
    record (brief 2, R4); or a result of this key whose command names the branch as a word,
    this plugin's own landing or train aside. A train's red is of the joined tree in the
    scratch worktree, which is no car's tree and no car's worktree, so it says nothing of a
    car's own green record (sq2a R10)."""
    from . import gate, publish
    real = os.path.realpath(tree)
    for n, rec in check_records(root):
        if not _newer(n, gid):
            break
        if rec.get("key") == key and gate.repo_path(rec.get("worktree")) == real \
                and not _green(rec.get("exit")):
            return n
    for n, doc in publish.results(root):
        if not _newer(n, gid):
            break
        if _green(doc.get("exit")):
            continue
        if doc.get("key") == key and gate.repo_path(doc.get("repo")) == real:
            return n
        command, head = doc.get("command"), doc.get("head")
        if gate.repo_path(doc.get("repo")) == real and publish.is_check_command(command) \
                and isinstance(head, str) and _rev(tree, head + "^{tree}") == want:
            return n
        where = gate.check_worktree(command)
        if doc.get("key") == key and where is not None and gate.repo_path(where) == real:
            return n
        if doc.get("key") == key and gate.land_branch(command) is None \
                and gate.train_branches(command) is None and branch in _words(command):
            return n
    return None


def kept_check(root, repo, tree, branch, given, head, ours, main=True):
    """R4 (ss1 R3): (the kept record's id, "") or (None, the first test that failed). The newest
    record of this key for the head's tree under its own job's form is the one taken; it compares
    `uid`, the four `tools` digests (real path and first version line; an unreadable tool or
    differing digest refuses) and the environment less `PATH` (older records without `uid` or
    `tools` compare `PATH` too; the push barrier's pairs compare as any name, and a record
    digesting any other git config variable is refused, ss1-...-2 R2); any
    newer red of this worktree voids it, whatever its job (brief 3, R1). `main` False skips the
    one test that is a landing's alone, main where it was (hw1 W3, for `gate run --check`).
    A record must have completed each component needed (`uncovered`): always for main's own commit
    or one behind it, and for a landing where the record says what it covers, since one from
    before ran with main at `ours`.
    Where the key is on at main (`commit_form`, at `ours` for a landing) only the record of a check
    in a checkout is taken, its virtualenvs' digests compared in the place of `links` and its
    environment with what a checkout would give now; where it is off, no such record is."""
    import time
    from agentik_runner import checkout
    from . import gate
    drop, names, age = check_config(tree)
    want = _rev(tree, head + "^{tree}")
    key = gate.repo_key(tree)
    found = next(((n, r) for n, r in check_records(root)
                  if r.get("key") == key and want and r.get("tree") == want
                  and own_job(root, n, tree, branch)), None)
    if found is None:
        return None, "no record of this tree"
    gid, rec = found
    try:
        form = commit_form(tree, ours if main else main_commit(tree))
    except checkout.CheckoutError as err:
        return None, err.note
    venvs = _form_venvs(rec)
    if form and venvs is None:
        return None, "%s ran in place, not in a checkout of its commit" % gid
    if not form and "checkout" in rec:
        return None, "%s ran in a checkout, and gate.checkout is not at main" % gid
    x = rec.get("exit")
    if x is None:
        return None, "%s has no exit" % gid
    if not (x == 0 and not isinstance(x, bool)):
        return None, "%s exit %s" % (gid, x)
    if rec.get("cut") is not None:
        return None, "%s was cut" % gid
    if rec.get("clean") is not True:
        return None, "%s is not clean" % gid
    seen = rec.get("head")
    if seen != head and not (isinstance(seen, str) and seen
                             and job_steps(repo, seen, head, given, say=False) is not None):
        return None, "%s checked %s, not the landing's head" % (gid, str(seen)[:12])
    if rec.get("worktree") != os.path.realpath(tree):
        return None, "%s ran in another worktree" % gid
    if main and rec.get("main") != ours:
        return None, "%s ran with main at %s" % (gid, str(rec.get("main"))[:12])
    if form:
        why = empty_base(tree, dict(rec, id=gid))
        if why:
            return None, why
        try:
            same = checkout.digests(tree, names, venvs) == venvs
            now_env = commit_env(functools.partial(checkout.environment_now, tree), drop)
        except (checkout.CheckoutError, OSError) as err:
            return None, "what a checkout would hold now is not read: %s" % err
        if not same:
            return None, "%s's virtualenvs differ now" % gid
    elif rec.get("links") != links_of(tree, names):
        return None, "%s's links differ now" % gid
    local = not form and _below_top(tree)
    if (local and main) or rec.get("subdirectory", False) is not local:
        return None, "%s checked only a subdirectory" % gid
    since, _, own = over(tree, head, ours if main else _rev(tree, MAIN + "^{commit}"))
    if not local and (own or main and coverage(rec) != {}):
        why = uncovered(tree, head, rec, since)
        if why:
            return None, "%s: %s" % (gid, why)
    was = rec.get("env")
    if not isinstance(was, dict):
        return None, "%s holds no environment" % gid
    why = substituted(gid, was, repo)
    if why:
        return None, why
    if not form:
        now_env = check_env(tree, drop)
    has_identity = "uid" in rec or "tools" in rec
    if has_identity:
        uid = rec.get("uid")
        if type(uid) is not int or uid != os.getuid():
            return None, "%s ran as another user" % gid
        was_tools = rec.get("tools")
        if not isinstance(was_tools, dict):
            return None, "tool: %s unreadable" % CHECK_TOOLS[0]
        for tname in CHECK_TOOLS:
            if tname not in was_tools:
                return None, "tool: %s unreadable" % tname
            was_t = was_tools[tname]
            if was_t is not None and not (isinstance(was_t, str) and _HEX16.match(was_t)):
                return None, "tool: %s unreadable" % tname
            now_t = tool_digest(tname, now_env)
            if now_t == TOOL_UNREADABLE:
                return None, "tool: %s unreadable" % tname
            if was_t != now_t:
                return None, "tool: %s differs" % tname
    name = env_differs(was, commit_digest(now_env) if form else env_digest(now_env),
                       held_digest(), ignore=("PATH",) if has_identity else ())
    if name is not None:
        return None, "environment: %s differs" % name
    ended = rec.get("ended")
    if not isinstance(ended, (int, float)) or isinstance(ended, bool) \
            or time.time() - ended > age:
        return None, "%s ended over gate.check_age ago" % gid
    red = newer_red(root, gid, key, tree, want, branch)
    if red:
        return None, "%s is red after %s" % (red, gid)
    return gid, ""


def _form_venvs(rec):
    """The digests of the virtualenvs of a record of `FORM`, `checkout: {"form": 1, "venvs":
    {...}}`; None for any other record."""
    held = rec.get("checkout")
    if not isinstance(held, dict) or type(held.get("form")) is not int or held["form"] != FORM \
            or not isinstance(held.get("venvs"), dict) or "subdirectory" in rec:
        return None
    return held["venvs"]


def _value_digest(value):
    """`env_digest`'s digest of one value."""
    import hashlib
    return hashlib.sha256(value.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def substituted(gid, was, repo):
    """The owner's ruling on update 19, Part 1.2 (b): why the record `gid`, whose `env` digests
    are `was`, may have read substituted objects, or "". A record holding GIT_REPLACE_REF_BASE,
    a GIT_GRAFT_FILE other than /dev/null, or a GIT_NO_REPLACE_OBJECTS other than 1 is refused.
    A record holding no GIT_NO_REPLACE_OBJECTS predates the rule: it is taken only where
    `live_substitutes` finds nothing in `repo`. Wherever a record does not pin the null graft
    file, it ran with `info/grafts` read: a live one refuses it (the hardening round, F1)."""
    if _runner.REPLACE_BASE in was:
        return "%s ran with %s" % (gid, _runner.REPLACE_BASE)
    if _runner.GRAFTS in was and was[_runner.GRAFTS] != _value_digest(os.devnull):
        return "%s ran with a %s" % (gid, _runner.GRAFTS)
    if _runner.NO_REPLACE in was and was[_runner.NO_REPLACE] != _value_digest("1"):
        return "%s ran with %s not 1" % (gid, _runner.NO_REPLACE)
    legacy = _runner.NO_REPLACE not in was
    live = live_substitutes(repo, replace=legacy, grafts=_runner.GRAFTS not in was)
    if not live:
        return ""
    if legacy:
        return "%s predates %s and %s" % (gid, _runner.NO_REPLACE, live)
    return "%s pins no %s and %s" % (gid, _runner.GRAFTS, live)


def live_substitutes(repo, replace=True, grafts=True):
    """What could stand in for an object in `repo` now, or "": with `replace`, a ref under
    `refs/replace/`, loose or packed (`git for-each-ref`); with `grafts`,
    `<git-common-dir>/info/grafts`; a read that fails names itself, so the check runs."""
    if replace:
        code, out = read(repo, "for-each-ref", "--format=%(refname)", "refs/replace/")
        if code != 0:
            return "its replace refs are unreadable"
        if out:
            return "a replace ref is live (%s)" % out.split()[0]
    if grafts:
        code, common = read(repo, "rev-parse", "--git-common-dir")
        if code != 0 or not common:
            return "its git folder is unreadable"
        if os.path.lexists(os.path.join(repo, common, "info", "grafts")):
            return "info/grafts exists"
    return ""


def kept_for_run(root, tree):
    """hw1 W3: `gate run <worktree> --check`'s look, (the kept record's id, "") or (None, why):
    `kept_check`'s tests on the worktree's head, its branch and its own checkout, all but main
    where it was. Never raises: a read that fails is no kept check."""
    from . import gate
    try:
        real = os.path.realpath(tree)
        head = _rev(real, "HEAD")
        if head is None:
            return None, "no head"
        return kept_check(root, real, real, gate._branch(real) or "", head, head, None,
                          main=False)
    except Exception as err:                            # noqa: BLE001 - then the check runs
        return None, "the look failed: %s" % err


SCREEN_FAILED = "the settle screen failed, and the landing screens again"
SCREEN_LIMIT = 120          # review 1, F1: the screen's settle, in seconds, scaled by nothing

# The screen's child: the landing's own `require_settle`, of the runner this process imports,
# on the settle.py the parent named; one JSON line on stdout, what it answered.
_SCREEN_CHILD = """
import json, sys
sys.path.insert(0, sys.argv[1])
from agentik_runner import land
script, repo, tip, base = sys.argv[2:6]
land.settle_script = lambda: script
try:
    land.require_settle(repo, tip, base)
    said = {"accept": True}
except land.Red as red:
    said = {"step": red.step, "code": red.code, "note": red.note or ""}
sys.stdout.write(json.dumps(said) + "\\n")
"""


class ScreenError(Exception):
    """The screen's own error, which refuses nothing: its words."""


def screen_require(repo, tip, base, limit=None):
    """n914 and review 1's F1: `agentik_runner.land.require_settle(repo, tip, base)`, the
    landing's own function on settle.py beside the runner, run in a child of its own process
    group, so that one past `limit` seconds (`SCREEN_LIMIT`) is ended with its children. None
    where settle accepts; the landing's `Red` as `require_settle` raises it; `ScreenError` where
    the child ran past the limit or gave no answer. The landing's own settle is unbounded as
    before; this bound is the screen's alone."""
    import json
    import subprocess
    import sys
    limit = SCREEN_LIMIT if limit is None else limit
    script = _runner.settle_script()
    if not script:
        raise ScreenError("no settle.py beside the runner")
    lib = os.path.dirname(os.path.dirname(os.path.abspath(_runner.__file__)))
    err = sys.stderr
    try:
        err.fileno()
    except (AttributeError, OSError, ValueError):
        err = sys.__stderr__      # settle's stderr needs a descriptor; a caller's capture has none
    if err is not None:
        err.flush()
    p = subprocess.Popen((sys.executable or "/usr/bin/python3", "-I", "-c", _SCREEN_CHILD, lib,
                          script, repo, tip, base), cwd=repo, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=err or subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)
    try:
        out, _ = p.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        _end_group(p)
        raise ScreenError("settle ran past %s s, so it and its children were ended" % limit)
    except BaseException:
        _end_group(p)
        raise
    try:
        said = json.loads(out.decode("utf-8", "replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        said = None
    if not isinstance(said, dict):
        raise ScreenError("the screen's child exit %s gave no answer" % p.returncode)
    if said.get("accept") is True:
        return None
    raise Red(str(said.get("step")), int(said.get("code") or 0), str(said.get("note") or ""))


def _end_group(p):
    """The screen's child and every process of its group, ended and reaped."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    if p.stdout is not None:
        p.stdout.close()
    p.wait()


def settle_screen(repo, head, main):
    """n914: the landing's settle on `<main>..<head>` in `repo`, by the landing's own function
    (`screen_require`, bounded), which starts settle.py beside the runner and git; nothing of
    the branch's own code. None where it accepts; the landing's `Red` where settle refuses
    (exit 1); else the words of the screen's own error, which refuses nothing, a settle past
    `SCREEN_LIMIT` among them."""
    try:
        screen_require(repo, head, main)
    except Red as red:
        if red.step == "settle" and red.code == 1:
            raise
        said = " | ".join(ln for ln in (red.note or "").splitlines() if ln.strip())
        return "%s exit %d: %s" % (red.step, red.code, said[:400] or "no words")
    except ScreenError as err:
        return str(err)
    except Exception as err:                            # noqa: BLE001 - the landing screens
        return "%s: %s" % (type(err).__name__, err)
    return None


def check_screen(tree):
    """n914, `gate run <worktree> --check`: None where the landing's screen does not apply, a
    detached head, the branch `main`, a head that is main's commit, no main or head that can be
    read, or no settle.py beside the runner; else `settle_screen` on main's commit and the head,
    its `Red` raised where settle refuses."""
    from . import gate
    real = os.path.realpath(tree)
    branch = gate._branch(real)
    if not branch or branch == "main" or _runner.settle_script() is None:
        return None
    head, main = _rev(real, "HEAD^{commit}"), _rev(real, MAIN + "^{commit}")
    if head is None or main is None or head == main:
        return None
    return settle_screen(real, head, main)


def dry_check(root, repo, tree, branch, given, head, fresh, stamp):
    """R6: the line that says which check the landing would take; it claims no more than it
    read. First, as the landing does, the settle screen of `<main>..<head>` (n914): a refusal is
    the landing's red; an error of the screen is a note, and the line follows."""
    code, ours = read(repo, "rev-parse", "--verify", "-q", MAIN + "^{commit}")
    if code == 0 and _runner.settle_script() is not None:
        why = settle_screen(repo, head, ours)
        if why:
            note("settle: %s: %s" % (SCREEN_FAILED, why))
    if fresh:
        return "check: would run its own (--fresh)"
    if code != 0:
        return "check: would run its own (cannot read %s)" % MAIN
    if stamp and read(repo, "merge-base", "--is-ancestor", ours, head)[0] != 0:
        return "check: would run its own (main merged)"
    if root is None:
        return "check: would run its own (no gate folder)"
    gid, why = kept_check(root, repo, tree, branch, given, head, ours)
    if gid:
        return "check: would take %s%s" % (gid, " if the stamp writes nothing" if stamp else "")
    return "check: would run its own (%s)" % why


class SessionChecks:
    """The landing's check seam (r1-m4-check-seam): `land` and `train` reach the check only
    through an object with these six methods, each one call of session's check proof above
    with the caller's arguments. `check_main` and `kept_for_run` call the functions directly."""

    def links(self, tree=None):
        if tree is None:
            return check_config()[1]
        return check_config(tree)[1]

    def kept(self, root, repo, tree, branch, given, head, ours, main=True):
        if main:    # kept_check's own default: the call stays the one M4's seam test pins
            return kept_check(root, repo, tree, branch, given, head, ours)
        return kept_check(root, repo, tree, branch, given, head, ours, main=False)

    def run(self, tree, root=None, gid=None, log=None, placed=None):
        if placed is not None:
            return check_in(placed, os.path.realpath(tree), root, gid, log)
        return run_check(tree, root, gid, log)

    def dry(self, root, repo, tree, branch, given, head, fresh, stamp):
        return dry_check(root, repo, tree, branch, given, head, fresh, stamp)

    def place(self, repo, sha, main, root=None, gid=None, log=None):
        """None, "in place", where the commit `main` holds no `gate.checkout`; else a checkout of
        `sha` with main pinned there, which the caller removes. A key that cannot be read is one
        line and the checkout, the stricter form (P2-8): a landing can repair main's file, and
        never falls back to the form in place. What raises is the making alone."""
        from agentik_runner.checkout import CheckoutError
        try:
            if not commit_form(repo, main):
                return None
        except CheckoutError as err:
            note("checkout: %s: made all the same, so a landing can repair it" % err.note)
        return _make_checkout(repo, sha, main, root, gid)

    def scan_env(self, placed):
        """The environment of the scans in the checkout `placed`: `gate.check_drop` is the
        check's alone, as in place."""
        return commit_env(functools.partial(placed.environment, scan=True))


def land(repo, branch, sha, message, log=None, dry=False, root=None, gid=None, fresh=False,
         checks=None):
    """`agentik_runner.land.land`, its seam object session's check proof by default."""
    return _runner.land(repo, branch, sha, message, log, dry, root, gid, fresh,
                        checks=SessionChecks() if checks is None else checks)


def main(argv: list[str], log=None, dry: bool = False, root=None, gid=None, fresh=None,
         checks=None) -> int:
    """`agentik_runner.land.main`, its seam object session's check proof by default."""
    return _runner.main(argv, log, dry, root, gid, fresh,
                        checks=SessionChecks() if checks is None else checks)
