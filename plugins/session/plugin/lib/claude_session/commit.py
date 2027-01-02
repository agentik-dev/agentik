"""commit: add by explicit path, run the check, commit on green (packet FW4d; hq design/08 §5
row 5).

  agentik session commit <paths...> --check <cmd> --message-file <f>

The repo is the one holding the cwd; each path is taken literally (GIT_LITERAL_PATHSPECS), as
git takes it from the cwd. Refused, exit 2, before the index changes: no path, `-A`, `-u`, the
whole tree (its top by any name), a path outside the repo, a path that is an untracked nested
repo or holds one (git would add it as a gitlink), a path git would not add, a message file
missing, unreadable or blank, an empty check, a merge, cherry-pick, revert or rebase under way,
a detached HEAD, and named paths with nothing to commit. Then (fw5 R1): the index file is
copied to a witness in the git dir (`agentik-commit.witness`) and `git add -- <paths>` runs on
that copy (`GIT_INDEX_FILE`), so no path of this call is in the shared index while its check runs
and another writer's plain commit cannot take one; "nothing to commit" and `moved` are asked of
the witness; the check runs in the repo's top, its environment as the caller's; on green, in the
shared index, `git add -N` for each file the witness holds that the shared index lacks, then
`git commit --only -F <f> -- <paths>`, which holds index.lock through its hooks, so a path someone
else staged stays staged and out of the commit. The witness goes on every way out.

The check is one string split by shlex and run with no shell; it goes through the gate
(one job, its code `gate wait --strict`'s) when its first word is `make` or `gmake`, since the
gate queue holds every `make` on the machine; any other check runs here, directly, its output on
stderr. A gate check's call runs whole as that one job, `commit --in-job <cwd>` with the same
words, as `gate land` runs its landing (row s3-commit-job-survives-exit): the caller refuses
what it can before the queue, waits, and prints the job log's last line below (`red gate exit
<code>` where the log holds none); SIGTERM, SIGHUP or a kill of the caller leaves the job
running, its result read by `gate status` and `gate wait <id>`. A call whose git settings the
gate would withhold from the job is refused before the queue (R12). The job never waits for
the lock below, since it holds the repo's slot: held by another call, it ends `red busy`, and
its caller, where still there, waits for the lock outside the gate and queues again, up to the
gate's wall from the first such end (R13). Stdout is one line, last:

  commit <repo>: ok <sha>                       exit 0
  commit <repo>: red check exit <code>          the check's code (127, 126, 128+n a signal)
  commit <repo>: red moved exit 1               a named path changed during the check
  commit <repo>: red <add|commit> exit <code>   git's own red; 124 at its limit
  commit <repo>: red lock exit 124              another call held the lock past the wall
  commit <repo>: red busy exit 123, nothing committed: another call holds <lock>
                                                a gate job's own line, in its log alone
  commit <repo>: red <step> exit <code>, the commit stands: <sha>
                                                a red or a signal once HEAD moved to this
                                                call's commit: nothing is restored
  commit <repo>: red <step> exit <code>, the index moved under the check: nothing is restored
                                                another writer moved HEAD or the index between
                                                the `add -N` and the commit: their state stands
  commit <repo>: red restore exit 1, the index as found is kept at <snapshot>
                                                git's index.lock named too, where it is left

`git commit` runs the user's hooks, so its limit is the call's wall (`gate.wall`); any other git
call here has `gitinfo.WRITE_TIMEOUT`. At the limit git gets SIGTERM and removes its own lock
files. Where it ended by that within `gitinfo.END_GRACE` and no index.lock is left, the state is
known: a red as any other, the index put back. Where it had to be killed, or a lock is left, what
git did is not known: nothing is put back, and no index.lock of git's is ever removed here.

One call at a time per work tree: a lock in its git dir is held from before the add until the
line is printed, so the `ok` sha is the commit this call made; a second call waits up to the
gate's wall.

Before the check nothing is written to the shared index, so a red check, a refusal or a signal
there leaves it as found and reads `red check exit <code>` even when another writer committed
meanwhile (fw5 R2). The span from the `add -N` to the commit alone is guarded: before the
`add -N`, HEAD's sha is read and the index file copied whole to the git dir
(`agentik-commit.index`); right after it, the index's entries (`ls-files -s -z`, so a
stat-only refresh such as anyone's `git status` is no change). On every failure in that span (a
red, any exception, SIGINT, SIGTERM, SIGHUP) the copy goes back over the
index by git's protocol (`index.lock`, then a rename), under the lock, only when HEAD is that
sha and the entries are those, asked again under index.lock: then the index is as it was found,
a path someone staged earlier included, and no intent-to-add entry is left. Otherwise another
writer moved HEAD or the index in that span, and the old index over theirs would stage their work's reversal: nothing is written,
the copy is dropped, this call's own `add -N` entries still intent-to-add leave the index
(under index.lock, no other entry touched), the line says so, and stderr names this call's
paths still staged or intent-to-add with `git restore --staged -- <paths>`. A restore that cannot be made is `red restore`: the copy
stays, and a later call refuses until it is moved back or removed. SIGKILL is out of reach: the
copy is the way back.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import io
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time

from . import gitinfo

IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
MAKES = ("make", "gmake")
NAMED = 20
DEVNULL = subprocess.DEVNULL
LOCK = "agentik-commit.lock"         # in the git dir: one call at a time (round 1, F1)
LOCK_RED = 124                       # a lock not had within the wall: `red lock exit 124`
GIT_RED = 124                        # git past its limit, ended by itself: `red commit exit 124`
BUSY = 123                           # a gate job that met the lock held: `red busy exit 123`
BUSY_TRY = 0.2                       # seconds it tries: a waiting caller's look holds it an instant
SNAP = "agentik-commit.index"        # in the git dir: the index file as found (F3, F4)
WITNESS = "agentik-commit.witness"   # in the git dir: this call's add, never the shared index
RESTORE_WAIT = 2.0                   # seconds a restore waits on another writer's index.lock
MOVED = "the index moved under the check: nothing is restored"     # fold 2: another writer


class Refused(Exception):
    """A refusal before the index changes (or with it restored): exit 2."""


class Nothing(Refused):
    """Nothing to commit in the named paths: a refusal `checkpoint --commit` records (fw5 R3)."""


class Red(Exception):
    def __init__(self, step, code):
        super().__init__(step)
        self.step, self.code = step, code


class _Signal(SystemExit):
    """SIGTERM or SIGHUP, raised so the index goes back on the way out (F7); exit 128+n."""

    def __init__(self, signum):
        super().__init__(128 + signum)


@contextlib.contextmanager
def _signals():
    """SIGTERM and SIGHUP raise _Signal for the span (SIGINT is Python's KeyboardInterrupt)."""
    def raise_(signum, frame):
        raise _Signal(signum)
    saved = {}
    for sig in (signal.SIGTERM, signal.SIGHUP):
        try:
            if signal.getsignal(sig) != signal.SIG_IGN:     # nohup's SIGHUP stays ignored
                saved[sig] = signal.signal(sig, raise_)
        except (ValueError, OSError):   # not the main thread: no handler, as before
            pass
    try:
        yield
    finally:
        for sig, was in saved.items():
            signal.signal(sig, signal.SIG_DFL if was is None else was)


@contextlib.contextmanager
def _held():
    """SIGINT, SIGTERM and SIGHUP held while the index goes back, so a second signal cannot cut
    a restore halfway or leave index.lock behind; one sent meanwhile lands after."""
    try:
        was = signal.pthread_sigmask(signal.SIG_BLOCK,
                                     {signal.SIGINT, signal.SIGTERM, signal.SIGHUP})
    except (AttributeError, OSError, ValueError):
        was = None
    try:
        yield
    finally:
        if was is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, was)


_CALLER_GIT = None     # in a commit job: its caller's git config pairs, for git alone (R8)


def _env(index=None, owner=False) -> dict:
    from agentik_core import gitguard
    env = gitguard.git_env(owner=owner)
    if _CALLER_GIT is not None:         # the job's own git calls read its caller's config
        from . import land
        env = {k: v for k, v in env.items() if not land.git_config_env(k)}
        env.update(_CALLER_GIT)
    env["GIT_LITERAL_PATHSPECS"] = "1"
    if index is not None:
        env["GIT_INDEX_FILE"] = index   # the witness, for this git call alone (fw5 R1)
    return env


def _reason(err) -> str:
    """git's stderr less its advice, the lines that open `hint:`, the others in their order: a
    git older than 2.46 prints the graft advice under the gate's rule (s2-gate-graft-advice R2)."""
    return "".join(ln for ln in err.decode(errors="replace").splitlines(keepends=True)
                   if not ln.startswith("hint:"))


class _GitTimeout(Refused):
    """No reliable observation of the index or HEAD. `ended`: git ended by itself at SIGTERM."""

    def __init__(self, verb, limit, ended):
        super().__init__(f"git {verb} timed out after {limit} s")
        self.verb, self.ended = verb, ended


def _run_git(cwd, args, *, stdin=None, index=None, timeout=None):
    """D1's settings (row s1-git-embedded-bare-repository): git refuses a planted folder of a
    repository's shape (way W1). The commit written for the owner keeps the owner's signing and
    hooks, so it takes the settings that leave those alone."""
    from agentik_core import gitguard
    limit = gitinfo.WRITE_TIMEOUT if timeout is None else timeout
    owner = args[:1] == ("commit",)
    argv = gitguard.git_argv(None, args, owner=owner)
    try:
        return gitinfo.run_git(argv, cwd=cwd, env=_env(index, owner), input=stdin,
                               stdin=None if stdin is not None else DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=limit, grace=gitinfo.END_GRACE)
    except subprocess.TimeoutExpired as late:
        raise _GitTimeout(args[0], limit, getattr(late, "ended", False)) from None


def _git(cwd, *args, z=False, stdin=None, index=None, timeout=None):
    p = _run_git(cwd, args, stdin=stdin, index=index, timeout=timeout)
    if z:
        return p.returncode, [os.fsdecode(f) for f in p.stdout.split(b"\0") if f], p.stderr
    return p.returncode, p.stdout.decode(errors="replace").strip(), p.stderr


def uses_gate(argv: list) -> bool:
    """The check is a gate job when its first word is make or gmake (packet FW4d, R5)."""
    return bool(argv) and os.path.basename(argv[0]) in MAKES


def _top(cwd: str) -> str:
    code, top, _ = _git(cwd, "rev-parse", "--show-toplevel")
    if code != 0 or not top:
        raise Refused("not inside a git work tree: " + cwd)
    return os.path.realpath(top)


def _git_path(top: str, name: str) -> str:
    """`name` in the git dir of the work tree at `top` (a linked worktree's own, where its index
    and HEAD live)."""
    code, path, _ = _git(top, "rev-parse", "--git-path", name)
    if code != 0 or not path:
        raise Refused(f"no git dir for {top}")
    return os.path.join(top, path)


def _lock(path: str, wall) -> int | None:
    """The commit lock (an flock on `path`, released when its descriptor closes or the process
    dies; the check never inherits it), waited for up to `wall` seconds; None past it."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as err:
        raise Refused(f"the commit lock {path}: {err}") from None
    end, said = time.monotonic() + float(wall), False
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if not said:
                holder = os.pread(fd, 32, 0).decode(errors="replace").strip() or "?"
                print(f"commit-step: waiting for {path}, held by pid {holder}, up to {wall} s",
                      file=sys.stderr, flush=True)
                said = True
            if time.monotonic() >= end:
                os.close(fd)
                return None
            time.sleep(0.1)
    os.ftruncate(fd, 0)
    os.pwrite(fd, f"{os.getpid()}\n".encode(), 0)
    return fd


def _head(top: str) -> str:
    """HEAD's sha, or "" on an unborn branch."""
    return _git(top, "rev-parse", "-q", "--verify", "HEAD")[1]


def _entries(top: str) -> str:
    """A hash of the index's entries (`ls-files -s -z`: mode, blob, stage, path), so a stat-only
    refresh (anyone's `git status`) is no change and a staged path or a commit's is."""
    p = _run_git(top, ("ls-files", "-s", "-z"))
    return f"{p.returncode}:{hashlib.sha256(p.stdout).hexdigest()}"


def _code(rc: int) -> int:
    """A child's code as a shell reads it: 128+n for a signal."""
    return rc if rc >= 0 else 128 - rc


def _verdict(exc: BaseException) -> tuple:
    """The step and code a failure's line names."""
    if isinstance(exc, Red):
        return exc.step, exc.code
    if isinstance(exc, KeyboardInterrupt):
        return "signal", 128 + signal.SIGINT
    if isinstance(exc, _Signal):
        return "signal", exc.code
    if isinstance(exc, Refused):
        return "refused", 2
    if isinstance(exc, SystemExit) and isinstance(exc.code, int):
        return "exit", exc.code
    return "error", 1


def _require_state(top: str) -> None:
    for name in IN_PROGRESS:
        code, path, _ = _git(top, "rev-parse", "--git-path", name)
        if code != 0 or os.path.lexists(os.path.join(top, path)):
            raise Refused(f"{name} in {top}: a merge, cherry-pick, revert or rebase is under "
                          "way; finish or abort it first")
    if _git(top, "symbolic-ref", "-q", "HEAD")[0] != 0:
        raise Refused(f"HEAD is detached in {top}: a commit there is on no branch")


def _where(here: str, p: str) -> str:
    """The path as git reads it (`..` folded by text), its directory's symlinks resolved."""
    full = os.path.normpath(os.path.join(here, p))
    if os.path.isdir(full) and not os.path.islink(full):
        return os.path.realpath(full)
    head, tail = os.path.split(full)
    return os.path.join(os.path.realpath(head), tail)


def _require_paths(top: str, cwd: str, paths: list, dry_run: bool = True) -> None:
    """Each path's test; `dry_run` False leaves out `git add --dry-run`, which takes the
    index's lock (review 1 F1: a queued call's caller takes no lock its job takes)."""
    if not paths:
        raise Refused("name each path to commit")
    here = os.path.realpath(cwd)
    for p in paths:
        full = _where(here, p)
        if full == top:
            raise Refused(f"{p} is the whole tree: name each path to commit")
        if not full.startswith(top + os.sep):
            raise Refused(f"{p} is outside the repo at {top}")
    _, others, _ = _git(cwd, "ls-files", "-o", "--exclude-standard", "-z", "--", *paths, z=True)
    nested = [o for o in others if o.endswith("/")]
    if nested:
        more = f" and {len(nested) - NAMED} more" if len(nested) > NAMED else ""
        raise Refused("a nested git repo, which git would add as a gitlink: "
                      + ", ".join(nested[:NAMED]) + more)
    if not dry_run:
        return
    code, _, err = _git(cwd, "add", "--dry-run", "--", *paths)
    if code != 0:
        raise Refused("git add refuses: " + err.decode(errors="replace").strip()[:400])


def taken(cwd: str, paths: list):
    """Packet rr5c, review 1: the files, each relative to the top of the work tree holding
    `cwd`, that `commit_paths(cwd, paths)` would take, as git itself reads the named paths:
    each tracked one whose work-tree state is not HEAD's (a removal included) and each one
    `git add` would add; nothing written. None where git cannot say."""
    try:
        return _taken(cwd, paths)
    except _GitTimeout:
        return None


def _taken(cwd: str, paths: list):
    if _git(cwd, "rev-parse", "-q", "--verify", "HEAD")[0] == 0:
        code, changed, _ = _git(cwd, "diff", "--name-only", "--no-renames", "-z", "HEAD", "--",
                                *paths, z=True)
    else:                                               # no HEAD yet: every tracked one
        code, changed, _ = _git(cwd, "ls-files", "--full-name", "-z", "--", *paths, z=True)
    if code != 0:
        return None
    code, others, _ = _git(cwd, "ls-files", "--full-name", "-o", "--exclude-standard", "-z",
                           "--", *paths, z=True)
    if code != 0:
        return None
    return sorted(set(changed) | {o for o in others if not o.endswith("/")})


def _message(path: str) -> str:
    try:
        with open(path, "rb") as fh:
            text = fh.read().decode(errors="replace")
    except OSError as err:
        raise Refused(f"the message file: {err}") from None
    if not text.strip():
        raise Refused(f"the message file {path} is blank")
    return os.path.abspath(path)


def _snapshot(index: str, snap: str) -> None:
    """The index file copied whole to `snap`, its mtime kept (git's racy-entry test reads it);
    an empty `snap` stands for no index. Written aside, then renamed: never half a snapshot."""
    tmp = snap + ".tmp"
    try:
        try:
            shutil.copy2(index, tmp)
        except FileNotFoundError:
            with open(tmp, "wb"):
                pass
        os.replace(tmp, snap)
    except OSError as err:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise Refused(f"the index cannot be copied to {snap}: {err}") from None


def _witness(index: str, witness: str) -> None:
    """The shared index copied to the witness, which this call's add alone writes (fw5 R1); no
    index, no witness: git starts one."""
    _drop(witness)
    try:
        shutil.copy2(index, witness)
    except FileNotFoundError:
        pass
    except OSError as err:
        _drop(witness)
        raise Refused(f"the index cannot be copied to {witness}: {err}") from None


def _take(lock: str):
    """`index.lock` taken by git's protocol (O_EXCL, up to RESTORE_WAIT behind another writer):
    its fd, else why not."""
    end = time.monotonic() + RESTORE_WAIT
    while True:
        try:
            return os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError:
            if time.monotonic() >= end:
                return f"{lock} exists: another git holds the index"
            time.sleep(0.05)
        except OSError as err:
            return f"{lock}: {err}"


def _intent(cwd: str, new: list, index=None) -> list:
    """Of `new`, the entries still intent-to-add (top-relative): `diff-files` names a path as
    added to the work tree only for such an entry."""
    if not new:
        return []
    return _git(cwd, "diff-files", "--name-only", "-z", "--diff-filter=A", "--", *new, z=True,
                index=index)[1]


def _unadd(top: str, cwd: str, index: str, spare: str, new: list) -> None:
    """Review 1, F1: when the index moved in the span, this call's own `add -N` entries still
    intent-to-add leave it, and no other entry: under index.lock a copy (`spare`, the witness's
    path) loses them and is renamed over the index. The lock not had: they stay, and
    `_tell_moved` names them."""
    if not new:
        return
    lock = index + ".lock"
    fd = _take(lock)
    if isinstance(fd, str):
        return
    try:
        shutil.copy2(index, spare)
        ita = _intent(cwd, new, spare)
        if ita and _git(top, "update-index", "--force-remove", "--", *ita, index=spare)[0] == 0:
            os.replace(spare, index)
    except OSError:
        pass
    finally:
        os.close(fd)
        _drop(spare)
        _drop(lock)                     # ours: made O_EXCL above


def _put_back(index: str, snap: str, unmoved=None):
    """The snapshot back over the index by git's own protocol: `index.lock` taken (O_EXCL, up to
    RESTORE_WAIT behind another writer), the snapshot's bytes and mtime written into it, renamed
    over the index; then the snapshot goes. None when done or never taken, MOVED when
    `unmoved()`, asked under index.lock so no git writes between, says another writer moved HEAD
    or the index (the lock let go, nothing written), else why not, the snapshot left in place."""
    if not os.path.exists(snap):
        return None                     # not taken: the add never ran
    lock = index + ".lock"
    fd = _take(lock)
    if isinstance(fd, str):
        return fd
    try:
        if unmoved is not None and not unmoved():
            os.close(fd)
            fd = None
            os.unlink(lock)
            return MOVED
        st = os.stat(snap)
        if st.st_size:
            with open(snap, "rb") as src:
                data = src.read()
            with os.fdopen(fd, "wb") as dst:
                fd = None
                dst.write(data)
            os.utime(lock, ns=(st.st_atime_ns, st.st_mtime_ns))
            os.replace(lock, index)
        else:
            os.close(fd)
            fd = None
            with contextlib.suppress(FileNotFoundError):
                os.unlink(index)
            os.unlink(lock)
    except (OSError, _GitTimeout) as err:
        if fd is not None:
            os.close(fd)
        with contextlib.suppress(OSError):
            os.unlink(lock)             # ours: made O_EXCL above and not renamed
        if isinstance(err, _GitTimeout):
            raise
        return f"{index}: {err}"
    with contextlib.suppress(OSError):
        os.unlink(snap)
    return None


def _gate_check(top: str, argv: list, env, caller, wall, named: bool = False) -> int:
    """`argv` as one gate job in `top`, waited for (`_gate_job`); its code `wait --strict`'s."""
    from . import gate
    rc, result = _gate_job(top, argv, env, caller, wall, named)
    if rc != 0 or result is None:
        return 1
    print(gate.wait_line(result), file=sys.stderr, flush=True)
    gate.say_store_failed(result)
    return gate.strict_code(result)


def _gate_job(top: str, argv: list, env, caller, wall, named: bool = False) -> tuple:
    """Queue `argv` in `top` and wait; (rc, result) as `gate.wait` gives them. A wait left by
    SIGTERM or SIGHUP (the caller's exit) leaves the job running and says where its result is
    read (row s3-commit-job-survives-exit, R1); any other way out with no result cancels it
    (fw5 R4: SIGINT, or a wait that raises)."""
    from . import gate, resolver
    root = resolver.state_dir(env)
    try:
        e = gate.enqueue(root, top, argv, dict(env), [], wall, "commit check", caller,
                         time.time(), named=named)       # nw2 R1: `--session`, no chain
    except gate.GateError as err:
        print(f"commit-step: the gate refuses: {err}", file=sys.stderr, flush=True)
        return 1, None
    gate.spawn_serve(root)
    print(f"commit-step: check queued {e['id']} in {top}", file=sys.stderr, flush=True)
    rc, result, left = 1, None, False
    try:
        with _signals():
            rc, result = gate.wait(root, e["id"])
    except _Signal:
        left = True
        print(f"commit-step: check {e['id']} continues; its result: agentik session gate wait "
              f"{e['id']}", file=sys.stderr, flush=True)
        raise
    finally:
        if result is None and not left:     # fw5 R4: any other way out cancels the job
            with _held():
                try:
                    gate.cancel(root, e["id"])
                    said = f"commit-step: check {e['id']} cut"
                except OSError as err:
                    said = f"commit-step: check {e['id']} not cut: its mark: {err}"
                print(said, file=sys.stderr, flush=True)
    return rc, result


def _queued(cwd: str, paths: list, check: str, msg: str, env, caller, wall, named) -> int:
    """Row s3-commit-job-survives-exit R1: a `make` check's commit runs whole as one gate job,
    `commit --in-job <cwd>` with the same check, message file and paths, the way `gate land`
    runs its landing; this caller refuses what it can before the queue (`precheck`), waits,
    and prints the job log's last `commit <repo>: ` line, or `red gate exit <code>` where the
    log holds none (a signal or a death before the line). The job's own refusal is this
    call's, exit 2, its reason the job's `commit: <why>` lines (review 1 F2). The precheck
    here takes no lock the job takes (F1): `git add --dry-run` runs in the job alone.
    Review 2 R13: a job that met the commit lock held (`red busy`) committed nothing; this
    caller waits for the lock here, holding no slot, lets it go and queues again. `wall`
    seconds after the first such end no job is queued again, `red lock exit 124`, so two calls
    never trade places for ever. A caller gone by then leaves the job's `red busy` result."""
    from . import gate
    _require_kept(env)
    top = precheck(cwd, paths, dry_run=False)
    name = os.path.basename(top)
    command = [*gate.self_argv(), "commit", "--in-job", os.path.abspath(cwd), "--check", check,
               "--message-file", msg, "--", *paths]
    end = None
    while True:
        rc, result = _gate_job(top, command, env, caller, wall, named)
        if rc != 0 or result is None:
            print(f"commit {name}: red gate exit 1", flush=True)
            return 1
        print(gate.wait_line(result), file=sys.stderr, flush=True)
        gate.say_store_failed(result)
        code, gid = gate.strict_code(result), str(result.get("id"))
        line = gate.last_line(result.get("log"), gid, f"commit {name}: ") or ""
        if code != BUSY or not line.startswith(f"commit {name}: red busy "):
            break
        print(f"commit-step: check {gid} committed nothing, the commit lock held by another "
              "call; queued again once it is free", file=sys.stderr, flush=True)
        end = time.monotonic() + float(wall) if end is None else end
        left = end - time.monotonic()
        fd = _lock(_git_path(top, LOCK), round(left, 1)) if left > 0 else None
        if fd is None:
            print(f"commit {name}: red lock exit {LOCK_RED}", flush=True)
            return LOCK_RED
        os.close(fd)                    # the next job takes it; none holds it across the queue
    if code == 2 and not line:
        said = _refusal(result.get("log"), gid)
        if said:
            raise Refused(said)
    if line.startswith(f"commit {name}: ok ") and code == 0:
        pass
    elif line.startswith(f"commit {name}: red "):
        code = code or 1
    else:
        code = code or 1
        line = f"commit {name}: red gate exit {code}"
    print(line, flush=True)
    return code


def _refusal(path, gid: str) -> str | None:
    """A commit job's refusal: the text from its log's last `commit: ` line to the end, the
    gate's own lines (`gate <gid>: `) left out and the prefix taken off; None where there is
    none (review 1 F2: the job prints its refusal plainly, `cli.cmd_commit`)."""
    skip = f"gate {gid}: "
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - 65536))
            lines = fh.read().decode(errors="replace").splitlines()
    except (OSError, ValueError, TypeError):
        return None
    lines = [ln.rstrip() for ln in lines if not ln.startswith(skip)]
    at = [i for i, ln in enumerate(lines) if ln.startswith("commit: ")]
    if not at:
        return None
    return "\n".join(lines[at[-1]:])[len("commit: "):].strip("\n") or None


def _identity(name) -> bool:
    """One of the variables git reads a commit's identity from: every `GIT_CONFIG_*`,
    `GIT_AUTHOR_*` and `GIT_COMMITTER_*` (review 2 R12), `XDG_CONFIG_HOME` and `HOME`, which
    place its config files, and `EMAIL` (review 3 R16). Wider than `land.git_config_env`,
    whose names alone `_caller_git` copies."""
    return name.startswith(("GIT_CONFIG_", "GIT_AUTHOR_", "GIT_COMMITTER_")) \
        or name in ("XDG_CONFIG_HOME", "HOME", "EMAIL")


def _require_kept(env) -> None:
    """Review 2 R12: refused where the gate would withhold one of the caller's `_identity`
    variables from the job (`gate.entry_env`), which would then commit under another identity.
    The variable is named, its value never."""
    from . import gate
    lost = [k for k in gate.entry_env(env)[1] if _identity(k)]
    if lost:
        raise Refused(f"the gate withholds {', '.join(lost)} from a job, the text reading as a "
                      "secret's, and the commit would be made without it; nothing is queued: put "
                      "the setting in a git config file and unset the variable, or, where it is "
                      "a path, use one that does not read so, and call again")


def _caller_git(env) -> dict:
    """Review 1 F3: a commit job's caller's git config pairs (`land.git_config_env`'s names),
    read from the job's own entry, which holds its caller's environment (`gate.entry_env`);
    the job's environment has them taken out (`gate.grant_env`), the rule its check keeps.
    Refused where the entry is not read, lists an `_identity` variable as withheld or holds
    one that is no string (review 2 R12), since git would then commit as another identity."""
    from . import gate, land, resolver
    gid = env.get(gate.JOB_MARK) or ""
    e = gate._load(gate._queue(resolver.state_dir(env)) / f"{gid}.json") \
        if gate.ID.match(gid) else None
    held = e.get("env") if isinstance(e, dict) else None
    if not isinstance(held, dict):
        raise Refused(f"the gate job {gid or '?'}'s entry is not read: its caller's git "
                      "configuration is not known")
    for names, why in ((gate._withheld_names(e), "lists as withheld"),
                       ([k for k, v in held.items() if not isinstance(v, str)],
                        "holds with a value that is no string")):
        lost = sorted(k for k in names if _identity(k))
        if lost:
            raise Refused(f"the gate job {gid}'s entry {why}: {', '.join(lost)}; the commit "
                          "would be made without it")
    return {k: v for k, v in held.items() if land.git_config_env(k)}


def _direct_check(top: str, argv: list, wall: float) -> int:
    sys.stderr.flush()
    try:
        fd = sys.stderr.fileno()
    except (AttributeError, ValueError, io.UnsupportedOperation):
        fd = None                       # a stderr with no descriptor: capture, then write
    try:
        p = subprocess.run(argv, cwd=top, stdin=DEVNULL, timeout=wall,
                           stdout=subprocess.PIPE if fd is None else fd,
                           stderr=subprocess.STDOUT if fd is None else fd)
    except subprocess.TimeoutExpired:
        return 124
    except FileNotFoundError:
        return 127
    except (PermissionError, OSError):
        return 126
    if fd is None:
        sys.stderr.write(p.stdout.decode(errors="replace"))
    return p.returncode if p.returncode >= 0 else 128 - p.returncode


def _require_commit_allowed(env):
    from .config import PRIVATE_MARK
    if env.get(PRIVATE_MARK):
        raise Refused("Private assignment active. Save progress through its supervisor. Nothing was committed.")


def commit(cwd: str, paths: list, check: str, message: str, env, args=None,
           in_job: bool = False) -> int:
    """The verb; Refused for a refusal, else the line printed and its code. A `make` check
    queues the whole call as one gate job (`_queued`); `in_job` is that job, its check run
    here, directly, since the job holds the repo's key."""
    _require_commit_allowed(env)
    try:
        argv = shlex.split(check or "")
    except ValueError as err:
        raise Refused(f"--check does not split: {err}") from None
    if not argv:
        raise Refused("--check is empty")
    msg = _message(message)
    from . import gate
    global _CALLER_GIT
    _CALLER_GIT = _caller_git(env) if in_job else None
    gated, caller = uses_gate(argv), None
    if gated and not in_job:
        try:
            caller = gate.resolve_caller(args, env)
        except gate.GateError as err:
            raise Refused(str(err)) from None
    named = getattr(args, "session", None) is not None
    wall = gate._config(env)["wall"]
    if gated and in_job:
        gated = False
    elif gated:
        return _queued(cwd, paths, check, msg, env, caller, wall, named)
    return _core(cwd, paths, argv, ("-F", msg), env, gated, caller, wall, named=named,
                 in_job=in_job)


def commit_paths(cwd: str, paths: list, message: str, env, got=None) -> int:
    """`checkpoint --commit <paths...>` (fw5 R3): the named paths through the core with no
    check, `message` the commit's. Refused (Nothing for nothing to commit) as `commit`'s.
    Packet rr5b R4: on `ok`, the commit's sha, read under the lock, is appended to `got`."""
    _require_commit_allowed(env)
    from . import gate
    return _core(cwd, paths, (), ("-m", message), env, False, None, gate._config(env)["wall"],
                 got)


def _require_no_snapshot(snap):
    if os.path.lexists(snap):
        raise Refused(f"An earlier call saved the index at {snap}. "
                      "Inspect HEAD and the current index before retrying. "
                      "The commit may have completed. Move the saved copy aside "
                      "after reconciling any staged changes.")


def precheck(cwd: str, paths: list, dry_run: bool = True) -> str:
    """Packet rr5b R3: the refusals known before any commit (a snapshot not put back, the
    repository's state, each path's test), for the work tree holding `cwd`, with no lock and
    nothing written; its top. Refused as the core refuses. `dry_run` False leaves out the one
    test that takes the index's lock (`_require_paths`); the job, under the commit lock,
    runs it."""
    top = _top(cwd)
    _require_no_snapshot(_git_path(top, SNAP))
    _require_state(top)
    _require_paths(top, cwd, paths, dry_run)
    return top


def _core(cwd, paths, argv, msg, env, gated, caller, wall, got=None, named=False,
          in_job=False) -> int:
    top = _top(cwd)
    name = os.path.basename(top)
    with _signals():
        lock = _git_path(top, LOCK)
        fd = _lock(lock, BUSY_TRY if in_job else wall)
        if fd is None and in_job:       # review 2 R13: the repo's slot goes back at once
            print(f"commit {name}: red busy exit {BUSY}, nothing committed: another call holds "
                  f"{lock}", flush=True)
            return BUSY
        if fd is None:
            print(f"commit {name}: red lock exit {LOCK_RED}", flush=True)
            return LOCK_RED
        try:
            return _locked(top, cwd, name, paths, argv, msg, env, gated, caller, wall, got,
                           named)
        finally:
            os.close(fd)                # the lock goes after the line, its sha read under it


def _locked(top, cwd, name, paths, argv, msg, env, gated, caller, wall, got=None,
            named=False) -> int:
    index, snap = _git_path(top, "index"), _git_path(top, SNAP)
    witness = _git_path(top, WITNESS)
    _require_no_snapshot(snap)
    _require_state(top)
    _require_paths(top, cwd, paths)
    try:
        return _witnessed(top, cwd, name, paths, argv, msg, env, gated, caller, wall,
                          index, snap, witness, got, named)
    finally:
        _drop(witness)                  # on every way out (fw5 R2)


def _witnessed(top, cwd, name, paths, argv, msg, env, gated, caller, wall, index, snap,
               witness, got=None, named=False) -> int:
    """fw5 R1: the add, "nothing to commit" and `moved` on the witness, so no path of this call
    is in the shared index while its check runs; then `add -N` for what the shared index lacks
    and `commit --only`. FW4d's snapshot guards that span alone (R2)."""
    old, done = None, False             # HEAD before this call's `git commit`, once it runs
    base, after = None, None            # HEAD before the `add -N`; the entries right after it
    new = []                            # the files this call's `add -N` names
    try:
        _witness(index, witness)
        code, _, err = _git(cwd, "add", "--", *paths, index=witness)
        if code != 0:
            sys.stderr.write(err.decode(errors="replace"))
            raise Red("add", _code(code))
        if _git(cwd, "diff", "--cached", "--quiet", "HEAD", "--", *paths, index=witness)[0] == 0:
            raise Nothing("nothing to commit in the named paths")
        if argv:
            code = (_gate_check(top, argv, env, caller, wall, named) if gated
                    else _direct_check(top, argv, wall))
            if code != 0:
                raise Red("check", code)
            if _git(cwd, "diff", "--quiet", "--", *paths, index=witness)[0] != 0:
                print("commit-step: a named path changed during the check; nothing committed",
                      file=sys.stderr)
                raise Red("moved", 1)
        _, held, _ = _git(cwd, "ls-files", "-z", "--", *paths, z=True, index=witness)
        _, known, _ = _git(cwd, "ls-files", "-z", "--", *paths, z=True)
        known = set(known)
        new = [p for p in held if p not in known]
        base = _head(top)
        _snapshot(index, snap)
        if new:
            code, _, err = _git(cwd, "add", "-N", "--", *new)
            if code != 0:
                after = _entries(top)
                sys.stderr.write(err.decode(errors="replace"))
                raise Red("add", _code(code))
        after = _entries(top)
        old = _head(top)
        code, said, err = _git(cwd, "commit", "-q", "--only", *msg, "--", *paths,
                               timeout=wall)
        if code != 0:                   # git's reason on stdout ("nothing to commit") too
            # R8: a reason is never lost: stderr as it came where nothing else is left;
            # R11: a blank line beside the advice is nothing
            text = _reason(err)
            sys.stderr.write(text.strip() and text or said and said + "\n"
                             or err.decode(errors="replace"))
            raise Red("commit", _code(code))
        sha = _head(top)                # this call's commit: no other call holds the lock
        _drop(snap)
        print(f"commit {name}: ok {sha}", flush=True)
        if got is not None:
            got.append(sha)
        done = True
        return 0
    except BaseException as exc:
        if done:
            raise
        with _held():
            try:
                if isinstance(exc, _GitTimeout) and os.path.exists(snap):
                    if not exc.ended or os.path.lexists(index + ".lock"):
                        raise exc
                    if exc.verb in ("add", "commit"):
                        print(f"commit-step: {exc} and was ended; a hook it started may still "
                              "be running", file=sys.stderr, flush=True)
                        exc = Red(exc.verb, GIT_RED)
                line = _failed(exc, top, cwd, name, paths, (base, after, old), index, snap,
                               (new, bool(argv), witness))
            except _GitTimeout as timeout:
                if not os.path.exists(snap):
                    raise
                print(f"commit-step: {timeout}. Inspect HEAD and the index before retrying.",
                      file=sys.stderr)
                line = f"commit {name}: red restore exit 1, the index as found is kept at {snap}"
                if os.path.lexists(index + ".lock"):
                    line += (f"; git's {index}.lock is left: see that no git runs in {top}, then "
                             "remove it")
            if line:
                print(line, flush=True)
        if isinstance(exc, (Red, Refused)) and line.startswith(f"commit {name}: red restore "):
            return 1
        if isinstance(exc, Red):
            return exc.code
        raise


def _drop(snap: str) -> None:
    with contextlib.suppress(OSError):
        os.unlink(snap)


def _tell_moved(exc, step, code, top, cwd, paths, base, new, checked) -> None:
    """Stderr for the index that moved: what moved and when (after the check, in the span from
    the `add -N` to the commit), and this call's paths still staged against HEAD or intent-to-add
    (which `diff --cached` does not list) with the way to unstage them; the other writer's state
    is left as it stands."""
    now = _head(top)
    what = (f"HEAD moved from {base or 'no commit'} to {now or 'no commit'}" if now != base
            else "another writer changed the index")
    when = ("during the commit" if step == "commit"
            else "between this call's `git add -N` and its commit")
    when = f"after the check, {when}" if checked else when
    _, names, _ = _git(cwd, "diff", "--cached", "--name-only", "-z", "--", *paths, z=True)
    names = sorted(set(names) | set(_intent(cwd, new)))
    if names:
        quoted = " ".join(shlex.quote(n) for n in names)
        left = (f"this call's paths still staged or intent-to-add: {', '.join(names)}; "
                f"`git -C {shlex.quote(top)} restore --staged -- {quoted}` unstages them")
    else:
        left = "none of this call's paths is staged or intent-to-add"
    red = exc if isinstance(exc, Refused) else f"red {step} exit {code}"
    print(f"commit-step: {red}; {what} {when}, so the index as found is not put back "
          f"over it: {left}", file=sys.stderr, flush=True)


def _failed(exc, top, cwd, name, paths, heads, index, snap, span=((), False, None)):
    """On a failure: the commit stands when HEAD moved to it; else the snapshot goes back only
    when HEAD is still the one read before the add and the entries are those read after it
    (`after` None: the add itself was cut, HEAD alone is asked), since over another writer's
    newer HEAD or index the old index would stage their work's reversal; the line to print
    ("" for a refusal or a signal before the commit, as found)."""
    step, code = _verdict(exc)
    base, after, old = heads
    now = _head(top) if old is not None else None
    if now and now != old:              # HEAD moved to this call's commit: nothing restores
        _drop(snap)
        return f"commit {name}: red {step} exit {code}, the commit stands: {now}"

    def unmoved():
        return _head(top) == base and (after is None or _entries(top) == after)
    why = None
    if os.path.exists(snap):
        why = MOVED if not unmoved() else _put_back(index, snap, unmoved)
    if why is MOVED:
        _drop(snap)                     # stale: putting it back is the harm
        new, checked, spare = span
        if spare:
            _unadd(top, cwd, index, spare, new)     # review 1, F1: ours alone, never theirs
        _tell_moved(exc, step, code, top, cwd, paths, base, new, checked)
        return f"commit {name}: red {step} exit {code}, {MOVED}"
    if why:
        tell = (f"commit-step: {exc if isinstance(exc, Refused) else f'red {step} exit {code}'}"
                f"; the index was not put back ({why}): `mv {snap} {index}` puts it back")
        print(tell, file=sys.stderr, flush=True)
        return f"commit {name}: red restore exit 1, the index as found is kept at {snap}"
    return f"commit {name}: red {step} exit {code}" if isinstance(exc, Red) else ""
