"""The lane's git for its writing types, `implement` and `mend` (design/32 B6, B7, E15, F19 to F22).

A writing job names one repo the user file's `api.write_repos` lists and a local branch to
start from. The plan checks both and that the worktree's path and the job id's branch are
free; after the reservation the lane makes `<repo>/.claude/worktrees/<id>` on a branch `<id>`,
outside the wall; after the shard it lists what the shard changed, refuses the whole run on a
nested `.git`, a gated file, anything but a regular file or a file holding a key, else adds
exactly those paths, commits them under the repo's own git identity and compares the commit
with the list. `make` records the worktree's identity in the shard's own state, and `settle`
compares it (`same`, no git) before its first git: a worktree that is no longer the one the lane
made is `refused:worktree`, no git starts in it, and the record names what stands (`refusal`).
Every git here runs as `G`: hooks and the fsmonitor off, pathspecs literal.
The lane never pushes, merges, fetches or removes a worktree. Nothing here prints: a function
returns a record or raises a `WriteError` with a `code` and `fields` (seams section 2).
"""
import contextlib
import fnmatch
import functools
import hashlib
import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import threading
import unicodedata

G_FLAGS = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "--literal-pathspecs")
# n183: `--no-optional-locks`, so the screen's status takes no index.lock and rewrites no index
STATUS = ("--no-optional-locks", "status", "--porcelain", "-z", "--no-renames",
          "--untracked-files=all", "--ignored=matching", "--ignore-submodules=all")
# The environment's git variables that would point a git at another repo, index or tree.
GIT_ENV_DROPPED = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                   "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
                   "GIT_PREFIX", "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS",
                   "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS")
GATED_NAMES = ("claude.md", "decisions.md", "settings.json", "settings.local.json", "edit-gates")
KEY_PREFIX = b"AGE-SECRET-KEY-1"
# A changed path that runs outside a wall at a check: read before any check runs (E16). GNU make
# reads `GNUmakefile` and `makefile` before `Makefile`.
CHECK_TOPS = ("scripts", ".claude", ".github")
MAKE_NAMES = ("Makefile", "makefile", "GNUmakefile")
GLOB = frozenset("*?[")
TIMEOUT_SEC = 120
LOCK_RETRY_SEC = 30      # al21b R10: a writing git call waits this long on git's held lock
ADD_TRIES = 3            # ag3: a held branch's `worktree add` refused leaving no folder, at most
LOCK_WORDS = (b"index.lock", b".lock': File exists", b"Unable to create", b"cannot lock ref")
# `update-ref <ref> <new> <old>` refused since the ref is gone or moved, said with the lock's words
MOVED_WORDS = (b"but expected", b"unable to resolve reference", b"reference is missing")
GONE = "is gone or moved"   # al21b review 2 B2: the refusal's words, read by `gone_line`
SIZE_CAP = 50 * 1024 * 1024   # adv-commit B5: a changed file over it is refused, never read
CHUNK = 1024 * 1024           # the screen reads a file this much at a time
QUOTED_RE = re.compile(rb'"(?:[^"\\]|\\[abfnrtv\\"]|\\[0-3][0-7][0-7])*"')   # git's unquote_c_style
PATTERN_RE = re.compile(rb"[^ \t\r\n]*")
BLANK_RE = re.compile(rb"[ \t\r\n]+")      # n271: git's blanks in an attributes line, no other
STATE_RE = re.compile(rb"[-!]?[A-Za-z0-9_.][-A-Za-z0-9_.]*(?:=.*)?\Z", re.S)   # a name git takes
# n323: the bidirectional controls and invisible spaces `shown` escapes, as `run.HIDDEN`
HIDDEN = frozenset([0x061C, 0x200B, 0x200E, 0x200F, 0xFEFF, *range(0x202A, 0x202F),
                    *range(0x2066, 0x206A)])
LIST_CAP = 64 * 1024     # a list's bytes read, at most, as the session plugin reads one


class WriteError(Exception):
    def __init__(self, code, **fields):
        Exception.__init__(self, code)
        self.code = code
        self.fields = fields

    def __str__(self):
        return self.code


# N4: a configured command a merge or a checkout can reach through an attributes file
ROUTED = re.compile(r"^(merge\..+\.driver|filter\..+\.(clean|smudge|process))\Z", re.S | re.I)


def config_routes(path):
    """Names of configured merge and filter commands, or a marker for unreadable config."""
    rc, out, _e = git(path, "config", "--includes", "--list", "-z")
    if rc != 0:
        return ["unreadable"]
    keys = []
    for entry in out.split(b"\0"):
        key = entry.split(b"\n", 1)[0].decode("utf-8", "replace")
        if key and ROUTED.match(key) and shown(key) not in keys:
            keys.append(shown(key))
    return keys


def git_binary():
    for d in ("/usr/bin", "/usr/local/bin", "/opt/homebrew/bin", "/bin"):
        p = os.path.join(d, "git")
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return "git"


def G(path, *args):
    """The argv of one of the lane's gits at `path`."""
    flags = G_FLAGS[:4] if args[:1] == ("check-ignore",) else G_FLAGS   # no pathspec magic there
    return [git_binary()] + list(flags) + ["-C", path] + list(args)


def _env():
    env = dict(os.environ)
    for k in GIT_ENV_DROPPED:
        env.pop(k, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def git(path, *args, inp=None, index=None, cap=None):
    """(rc, stdout bytes, stderr text) of `G path args`; `inp`, bytes, its standard input;
    `index`, an index file git reads in place of the worktree's (n272); `cap`, the most stdout
    bytes read, a git with more to write stopped there, its standard error unread (n298); `inp`
    and `cap` together are refused (tw33 review 1 note 2)."""
    if inp is not None and cap:
        raise ValueError("git(): inp and cap together")
    std = {"stdin": subprocess.DEVNULL} if inp is None else {"input": inp}
    env = dict(_env(), GIT_INDEX_FILE=index) if index else _env()
    try:
        if cap:
            with subprocess.Popen(G(path, *args), stdin=subprocess.DEVNULL, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
                timer = threading.Timer(TIMEOUT_SEC, p.kill)
                timer.daemon = True     # tw33 review 1 note 1: an interrupt never waits on it
                timer.start()
                try:
                    out = p.stdout.read(cap)
                    if len(out) == cap:
                        p.kill()
                finally:
                    timer.cancel()
                return p.wait(TIMEOUT_SEC), out, ""
        p = subprocess.run(G(path, *args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, timeout=TIMEOUT_SEC, **std)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, b"", str(e)
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")


def first_line(text):
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[0] if lines else ""


def git_error(text):
    """git's own refusal among its lines (`fatal:`, `error:`), else its first line: a `worktree
    add` says `Preparing worktree` before its refusal (al20)."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return next((line for line in lines if line.startswith(("fatal:", "error:"))), first_line(text))


def writing(job):
    """True when the job's shards are of a writing type."""
    from apilane import job as _job
    return any(_job.writes(s.type) for s in job.shards)


def repo_state(path):
    """`ok`, `missing` or `not-top` for a listed repo, by real path. A repo whose `.git` is no
    folder (a linked worktree, a submodule) is `not-top`: the lane nests no worktree in one."""
    real = os.path.realpath(path)
    if not os.path.isdir(real):
        return "missing"
    dotgit = os.path.join(real, ".git")
    if os.path.islink(dotgit) or not os.path.isdir(dotgit):
        return "not-top"
    rc, out, _err = git(real, "rev-parse", "--show-toplevel")
    if rc != 0 or os.path.realpath(os.fsdecode(out.strip())) != real:
        return "not-top"
    return "ok"


def branch_sha(repo, name):
    rc, out, _err = git(repo, "rev-parse", "--verify", "--quiet", "refs/heads/%s^{commit}" % name)
    return out.decode().strip() if rc == 0 and out.strip() else None


def local_branch(repo, name):
    """The sha of the local branch `name`, or None where `name` is anything but a branch's own
    name: `git check-ref-format --branch` refuses it, or no exact `refs/heads/<name>` exists, so
    `main~1`, `main^`, `main@{1}` and `main^{commit}` are refused as a tag or a sha is."""
    if not isinstance(name, str) or not name or name.startswith("-"):
        return None
    rc, out, _err = git(repo, "check-ref-format", "--branch", name)
    if rc != 0 or out.decode("utf-8", "replace").strip() != name:
        return None
    rc, _out, _err = git(repo, "show-ref", "--verify", "--quiet", "refs/heads/" + name)
    return branch_sha(repo, name) if rc == 0 else None


SHA_RE = re.compile(r"^[0-9a-fA-F]{4,40}\Z")


def resolve(repo, ref):
    """al25 R5: the sha a shard's `from` names, a local branch's own name or a commit named by 4
    to 40 hex digits, else None."""
    sha = local_branch(repo, ref)
    if sha is not None or not isinstance(ref, str) or not SHA_RE.match(ref):
        return sha
    rc, out, _err = git(repo, "rev-parse", "--verify", "--quiet", "%s^{commit}" % ref)
    got = out.decode().strip() if rc == 0 else ""
    return got if got and got.startswith(ref.lower()) else None


def names(job):
    """Each shard's worktree and branch name (al20 R3): the job's id for one shard, else the
    shard's run id, `<id>-01`, `<id>-02`, as `fanout.run` numbers its runs."""
    n = len(job.shards)
    return [job.id] if n == 1 else ["%s-%02d" % (job.id, i) for i in range(1, n + 1)]


def held_ids(roots):
    """The job ids the lane holds: each reservation in its log and each run folder it keeps."""
    from apilane import ledger
    from apilane.fs import FANOUT_FOLDER
    held = set()
    try:
        held |= ledger.ids(roots)
    except Exception:   # noqa: BLE001 -- an unreadable log holds no id here; the reserve judges
        pass
    try:
        held |= {n for n in os.listdir(os.path.join(roots.state, FANOUT_FOLDER))
                 if not n.startswith(".")}
    except OSError:
        pass
    return held


# The suffix `names` gives a shard of several, `-01` to `-99`, then `-100` on (al20 review 2 N4)
HELPER_RE = re.compile(r"^(.+)-(0[1-9]|[1-9][0-9]+)\Z")
RESUMED_RE = re.compile(r"^(.+)-r([2-9]|[1-9][0-9]+)\Z")
TRIAL = "-trial"    # a job of several writers names its trial merge `<id>-trial` (al23 R3)


def fold_name(name):
    """A name as a volume that folds case (APFS's default) and git's loose refs on it see it: ids
    that differ only by case name one folder and one branch (al20 review 2 B3)."""
    return name.lower()


def helper_clash(job, roots):
    """N12 (al20 review 1 B4): a writing job's names may not be another job's helper's. An id
    `<p>-NN` where the lane holds a job `<p>` would name that job's run `<p>-NN` and, for several
    writers, its worktree and branch; a job of several writers whose `<id>-NN` the lane holds as a
    job's id would name that job's worktree and branch. Every comparison folds case, and an id
    that differs from a held one only by case is refused too (review 2 B3). Returns the
    refusal's sentence, or None."""
    held = {}
    for h in sorted(held_ids(roots) - {job.id}):
        held.setdefault(fold_name(h), h)
    if fold_name(job.id) in held:
        return (" differs from job %s's only by case, and a volume that folds case names one "
                "folder and one branch for both" % held[fold_name(job.id)])
    if fold_name(job.id).endswith(TRIAL) and fold_name(job.id[:-len(TRIAL)]) in held:
        owner = held[fold_name(job.id[:-len(TRIAL)])]      # al23 R8, the refuter's N12
        return (" would name the trial branch %s%s of job %s, so an id may not end in %s where "
                "another job's id is the rest" % (owner, TRIAL, owner, TRIAL))
    if len(job.shards) > 1 and fold_name(job.id + TRIAL) in held:
        return (" would name its trial branch %s%s as the worktree and branch of job %s, so a job "
                "of several writers may not be named so" % (job.id, TRIAL,
                                                             held[fold_name(job.id + TRIAL)]))
    r = RESUMED_RE.match(job.id)      # al25 R9: `<p>-rN` is job `<p>`'s resume, and its alone
    if r and fold_name(r.group(1)) in held and fold_name(
            (getattr(job, "resume", None) or {}).get("first") or "") != fold_name(r.group(1)):
        owner = held[fold_name(r.group(1))]
        return (" would name a resume of job %s, so an id may not end in -rN where another "
                "job's id is the rest" % owner)
    m = HELPER_RE.match(job.id)
    if m and fold_name(m.group(1)) in held:
        owner = held[fold_name(m.group(1))]     # review 3 N2: the helper as that job spells it
        return (" would name the helper %s-%s of job %s, so an id may not end in -NN where "
                "another job's id is the rest" % (owner, m.group(2), owner))
    if len(job.shards) > 1:
        for name in names(job):
            if fold_name(name) in held:
                return (" would name its helper %s as the worktree and branch of job %s, so a "
                        "job of several writers may not be named so" % (name, held[fold_name(name)]))
    return None


def folded_branches(repo):
    """{folded name: name} of every local branch, loose or packed (review 2 B3)."""
    rc, out, _err = git(repo, "for-each-ref", "--format=%(refname)", "refs/heads/")
    got = {}
    if rc == 0:
        for ref in out.decode("utf-8", "replace").splitlines():
            if ref.startswith("refs/heads/"):
                got.setdefault(fold_name(ref[len("refs/heads/"):]), ref[len("refs/heads/"):])
    return got


def folded_entries(path):
    """{folded name: name} of a folder's entries; none where it cannot be listed."""
    try:
        return {fold_name(n): n for n in sorted(os.listdir(path))}
    except OSError:
        return {}


def plan(job, lane, roots):
    """The plan's checks of a writing job (A4, B6, B7, al20 R2 to R4), in order: the places it
    would make, one record a shard. A refusal names its cause and nothing is made."""
    from apilane import job as _job
    listed = tuple(getattr(lane, "write_repos", ()) or ())
    if not listed:
        raise WriteError("write.off", config=roots.config)
    readers = [s.type for s in job.shards if not _job.writes(s.type)]
    if readers:
        raise WriteError("write.shape", shards=len(job.shards), type=readers[0])
    if len(job.shards) > 1 and len(_job.named(job.id, getattr(job, "resume", None))) > \
            _job.WRITERS_ID_MAX:
        raise WriteError("job.id", id=job.id, writers=_job.WRITERS_ID_WHY)
    clash = helper_clash(job, roots)
    if clash:
        raise WriteError("job.id", id=job.id, writers=clash)
    real = os.path.realpath(job.repo)
    if not os.path.isabs(job.repo) or real not in [os.path.realpath(r) for r in listed]:
        raise WriteError("write.repo", repo=job.repo, why="unlisted")
    state = repo_state(real)
    if state != "ok":
        raise WriteError("write.repo", repo=job.repo, why=state)
    from_sha = local_branch(real, job.from_branch)
    if from_sha is None:
        raise WriteError("write.from", repo=real, **{"from": job.from_branch})
    res = getattr(job, "resume", None)
    if res:     # al25 R6: a resumed job's base is the first job's `from_sha`
        from_sha = resolve(real, res["base"])
        if from_sha is None:
            raise WriteError("resume.from", repo=real, sha=res["base"], id=res.get("from"))
    starts, own = [], bool(res) or any(getattr(s, "from_ref", None) for s in job.shards)
    for s in job.shards:            # al25 R5: a shard's own `from`, each resolved to a commit
        ref = getattr(s, "from_ref", None)
        sha = from_sha if ref is None else resolve(real, ref)
        if sha is None:
            raise WriteError("write.from", repo=real, **{"from": ref})
        starts.append((job.from_branch if ref is None else ref, sha))
    out = []
    # review 2 B3: a worktree folder or a branch that differs from a name only by case is taken
    trees = os.path.join(real, ".claude", "worktrees")
    entries, branches = folded_entries(trees), folded_branches(real)
    for name, (ref, sha) in zip(names(job), starts):
        rc, got, _err = git(real, "check-ref-format", "--branch", name)
        if rc != 0 or got.decode("utf-8", "replace").strip() != name:
            raise WriteError("write.branch", branch=name, id=job.id)
        tree = os.path.join(trees, name)
        if os.path.lexists(tree) or fold_name(name) in entries:
            raise WriteError("write.taken", path=os.path.join(
                trees, entries.get(fold_name(name), name)), id=job.id)
        if branch_sha(real, name) is not None or fold_name(name) in branches:
            raise WriteError("write.taken", path="branch " + branches.get(fold_name(name), name),
                             id=job.id)
        out.append(dict({"repo": real, "worktree": tree, "branch": name, "from": ref,
                         "from_sha": sha}, **({"base_sha": from_sha} if own else {})))
    return out


def _held(lock):
    return lock if lock is not None else contextlib.nullcontext()


def hold(w, lock=None):
    """The reservation's step (al20 R4): the shard's branch made at the base, so its name is
    held from then. None when made, else the shard's reason."""
    with _held(lock):
        rc, _out, err = git(w["repo"], "branch", "--no-track", w["branch"], w["from_sha"])
    return None if rc == 0 else "worktree:" + (first_line(err) or "git exit %d" % rc)


def exclude_worktree(repo, rel):
    """None where git ignores the lane's worktree already, else `added` or `failed` (al9e)."""
    if git(repo, "check-ignore", "-q", rel)[0] == 0:
        return None
    rc, out, _err = git(repo, "rev-parse", "--git-common-dir")
    if rc != 0 or not out.strip():
        return "failed"
    path = os.path.join(repo, os.fsdecode(out.strip()), "info", "exclude")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a+b") as fh:
            fh.seek(0)
            fh.write(b"\n" * (fh.read()[-1:] not in (b"", b"\n")) + b".claude/worktrees/\n")
    except OSError:
        return "failed"
    return "added"


def make(w, check_dirs=None, home=None, lock=None, held=False):
    """The worktree step, at the shard's start (B6, al20 R5): None when made, else its reason.
    `held`: the branch `hold` made is checked out; else it is made here, from `from`."""
    where = [w["branch"]] if held else ["-b", w["branch"], w["from"]]
    for _try in range(ADD_TRIES if held else 1):
        with _held(lock):
            rc, _out, err = git(w["repo"], "worktree", "add", w["worktree"], *where)
        # ag3: a helper's `worktree remove`, which no lock of the lane holds, deletes an emptied
        # `.git/worktrees` under this add; a refusal that left no folder is tried again. Unheld,
        # `-b` may have made the branch, and a second try would only say so.
        if rc == 0 or os.path.lexists(w["worktree"]):
            break
    if rc != 0:
        return "worktree:" + (git_error(err) or "git exit %d" % rc)
    try:   # a worktree's .git is a file; a linked one the wall holds by its end (aw1's R2)
        mode = os.lstat(os.path.join(w["worktree"], ".git")).st_mode
    except OSError:
        mode = 0
    if not stat.S_ISREG(mode):
        return "worktree:.git is not a regular file"
    why = record(w)
    if why:
        return "worktree:" + why
    w["exclude"] = exclude_worktree(w["repo"], os.path.relpath(w["worktree"], w["repo"]))
    if check_dirs is not None:
        try:
            check_dirs([w["worktree"]], home=home)
        except Exception as e:   # noqa: BLE001 -- the wall's refusal is the shard's reason
            return "worktree:%s" % getattr(e, "code", type(e).__name__)
    return None


# -- the worktree's identity (row s2-sandbox-parent-rename, brief 4) ------------------------
# The check step runs a worker's code with the worktree as a folder it may write. The wall holds
# the worktree and its `.git` in place; this is the second guard, which does not lean on it:
# `make` records what the worktree is, in the shard's own state (`w`, never the worktree), and
# `same` compares it before the lane starts git in the worktree again. A process that outlives
# the check step and swaps the worktree between `same` and git's start is outside the lane's
# stated threat (n405), so that race is not closed here.
# `git worktree repair` that rewrites the worktree's two files to the other path style, relative or
# absolute, beside a live run reads as a change: the shard is refused, and its commits stand.
IDENT = "ident"         # the key in `w`; never a record's (`bare`)
IDENT_CAP = 4096        # a recorded file is read this much at most
NO_RECORD = ("the lane holds no record of this worktree's identity, and a check may have run "
             "code in it since it was made")


def _small(path):
    """The bytes of the regular file at `path`, opened with no link followed and no wait on a
    FIFO, at most `IDENT_CAP`; None where it is anything else, missing, unreadable or larger."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = b""
        while len(data) <= IDENT_CAP:
            got = os.read(fd, IDENT_CAP + 1 - len(data))
            if not got:
                break
            data += got
    except OSError:
        return None
    finally:
        os.close(fd)
    return data if len(data) <= IDENT_CAP else None


def _folder_id(path):
    """[device, inode] of the folder at `path` by `lstat`; None where it is not a folder."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return [st.st_dev, st.st_ino] if stat.S_ISDIR(st.st_mode) else None


IDENT_FOLDERS = (("top", "the worktree's top folder"),
                 ("registration", "the worktree's registration folder"),
                 ("common", "the repository's common git folder"))
IDENT_FILES = ((".git", "top", ".git", "the worktree's .git file"),
               ("gitdir", "registration", "gitdir", "the registration's gitdir file"),
               ("commondir", "registration", "commondir", "the registration's commondir file"))


def identity(w):
    """(what `make` records of the worktree, None) or (None, the reason): the common git folder
    of `w["repo"]`, the registration folder under its `worktrees/`, the device and inode of both
    and of the worktree's top folder, and the bytes, as hex, of the worktree's `.git` file and
    of the registration's `gitdir` and `commondir`. Read once the worktree stands and before
    any worker's code has run in it, so git may be asked here."""
    # `--git-path worktrees` names `<common>/worktrees` in a linked checkout and a bare one too
    rc, out, _e = git(w["repo"], "rev-parse", "--git-path", "worktrees")
    if rc != 0 or not out.strip():
        return None, "the repository's common git folder cannot be read"
    common = os.path.dirname(os.path.realpath(os.path.join(w["repo"],
                                                           os.fsdecode(out.strip()))))
    rc, out, _e = git(w["worktree"], "rev-parse", "--absolute-git-dir")
    if rc != 0 or not out.strip():
        return None, "the worktree's git folder cannot be read"
    reg = os.path.realpath(os.fsdecode(out.strip()))
    if os.path.dirname(reg) != os.path.join(common, "worktrees"):
        return None, "the worktree is not registered under its repository's worktrees folder"
    got = {"top": os.path.realpath(w["worktree"]), "registration": reg, "common": common}
    for key, what in IDENT_FOLDERS:
        got[key + "_id"] = _folder_id(got[key])
        if got[key + "_id"] is None:
            return None, "%s is not a folder" % what
    for key, where, name, what in IDENT_FILES:
        data = _small(os.path.join(got[where], name))
        if data is None:
            return None, "%s is not a small regular file" % what
        got[key] = data.hex()
    return got, None


def record(w):
    """Item 1: `w[IDENT]` recorded; None, else the reason nothing could be."""
    got, why = identity(w)
    if got is not None:
        w[IDENT] = got
    return why


def bare(w):
    """`w` without its identity: what every record of the shard, and so every output, is built
    from."""
    return {k: v for k, v in w.items() if k != IDENT}


def kept(w):
    """What outlives the run of `w`'s identity (brief 6), for a file of the lane's own folder
    (`runs.keep_tree`): the repository and the identity; None where nothing was recorded."""
    return {"repo": w["repo"], IDENT: w[IDENT]} if isinstance(w.get(IDENT), dict) else None


def known(rec, got):
    """An old run's record `rec` (its `worktree` and `repo`) with the identity `got`, `kept`'s
    object as read back, where that is this worktree's; else with none, so `same` refuses it. An
    identity `rec` itself names is never taken: a helper's turn writes its `run.json`. A volume's
    device number is the machine's own start's and not kept over a restart, so each folder is held
    by its inode alone: a folder of another device at the same path would need a mount. Each
    path is resolved now, on both sides, so a folder above the worktree that was moved and linked
    since is the same place (review 7, F1); the worktree's own last name is kept as written, so a
    link put in its place is still `same`'s to refuse."""
    rec = bare(rec)

    def here(path):
        return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    try:
        ident, tree = dict(got[IDENT]), rec["worktree"]
        if (os.path.realpath(got["repo"]) != os.path.realpath(rec["repo"])
                or here(ident["top"]) != here(tree)):
            return rec
        for key, _what in IDENT_FOLDERS:
            _dev, ino = ident[key + "_id"]
            now = _folder_id(ident[key])
            if now is not None:
                ident[key + "_id"] = [now[0], ino]
    except (KeyError, TypeError, ValueError):
        return rec
    rec[IDENT] = ident
    return rec


def same(w):
    """None where the worktree is still the one `record` saw, else the reason, for a person.
    It starts no git and follows no link: `lstat` and capped plain reads alone. A thing that is
    missing, unreadable, a link or different is a mismatch, and so is a `w` with no record.
    One exception: where nothing at all stands at the worktree's path, git cannot start there,
    and the removal keeps its own record (R10: the shard `failed`, the commit `refused:git`)."""
    got = w.get(IDENT)
    if not isinstance(got, dict):
        return NO_RECORD
    try:
        if not any(os.path.lexists(p) for p in (got["top"], w.get("worktree") or got["top"])):
            return None
        for key, what in IDENT_FOLDERS:
            if _folder_id(got[key]) != list(got[key + "_id"]):
                return "%s %s was moved, replaced or removed" % (what, shown(got[key]))
        for key, where, name, what in IDENT_FILES:
            data = _small(os.path.join(got[where], name))
            if data is None:
                return "%s is missing or not a regular file" % what
            if data.hex() != got[key]:
                return "%s was changed" % what
    except (KeyError, TypeError, ValueError):
        return NO_RECORD
    return None


def hands_off(w, ours=True):
    """The refusal's words for a person: no git in the folder, and how it is removed. `ours` False:
    the repository's own git folder is not the one recorded either."""
    repo, tree = (shown(shlex.quote(w[k])) for k in ("repo", "worktree"))
    return ("Run no git in that folder%s: git reads the configuration of whatever its .git names "
            "now. Read its files, then remove it with `git -C %s worktree remove --force %s`, or "
            "where git refuses, with `rm -rf %s` and `git -C %s worktree prune`" % (
                "" if ours else ", nor in the repository before you have read its git folder",
                repo, tree, tree, repo))


def _ours(got):
    """True where the repository's git folder is still the one the identity `got` names."""
    return isinstance(got, dict) and _folder_id(got.get("common") or "") == got.get("common_id")


AGAIN = ". Then start the shard again with `agentik agents fanout resume` and the job's id"


def refusal(w, why, last=None, then=AGAIN):
    """The record's keys for a worktree that is no longer the lane's (`why`, from `same`): `last`,
    the lane's last commit on the branch (None: it made none), as the head, and that commit's
    paths, read with git in the repository and never in the worktree; where the repository's own
    git folder is not the one recorded either, no git starts there and the words say so. `then`,
    the words' end: what a person does next (the trial's has none)."""
    base, got, paths = w.get("from_sha"), w.get(IDENT), None
    last = last or base
    ours = _ours(got)
    if last == base:
        stands, paths = "the lane committed nothing", []
    else:
        stands = "the lane committed nothing more: its last commit is %s" % (last or "")[:7]
        paths = branch_paths(w["repo"], base, last) if ours else None
        stands += ", its paths were not read" if paths is None else ", %d path%s" % (
            len(paths), "" if len(paths) == 1 else "s")
    paths = paths or []
    words = "%s; %s, and the folder is left as it is. %s%s" % (why, stands, hands_off(w, ours),
                                                               then)
    return {"commit": "refused:worktree", "error": words, "head": last, "refused": [],
            "paths": sorted(shown(p) for p in paths), "ignored": [],
            "check": check_paths(paths, [])}


def guard(w, split):
    """Item 4, before `_settle`'s first git: the reason the worktree is refused, else None. A
    `w` with no record (a run of an older lane) is recorded afresh where no worker's code has
    run since the worktree was made, which is where no check runs (`split` False); else it is
    refused."""
    if IDENT not in w:
        return NO_RECORD if split else record(w)
    return same(w)


# -- the list, and what refuses it (E15 a to d) ---------------------------------------------

def listing(tree, attrs=None):
    """(changed, ignored, deleted): the paths `G status` lists, worktree-relative; `attrs`, a
    commit whose attributes git reads in place of the worktree's (`--attr-source`, git 2.40)."""
    rc, out, err = git(tree, *(("--attr-source=" + attrs,) if attrs else ()) + STATUS)
    if rc != 0:
        raise WriteError("write.list", path=tree, why=first_line(err))
    changed, ignored, deleted = [], [], []
    for entry in out.split(b"\0"):
        if len(entry) < 4:
            continue
        xy, rel = entry[:2], os.fsdecode(entry[3:])
        if xy == b"!!":
            ignored.append(rel)
        else:
            changed.append(rel)
            if b"D" in xy:
                deleted.append(rel)
    return changed, ignored, deleted


def _parts(rel):
    return [p for p in rel.split("/") if p]


def folds_case(tree):
    """True where the volume folds case: `.GIT` names the worktree's `.git`."""
    return os.path.lexists(os.path.join(tree, ".GIT"))


def _walk(tree, rel):
    """Every entry under a listed folder, by `lstat`, never through a link."""
    top = os.path.join(tree, rel.rstrip("/"))
    found = []
    for root, dirs, files in os.walk(top, followlinks=False):
        for name in dirs + files:
            found.append(os.path.relpath(os.path.join(root, name), tree))
    return found


def path_key(part):
    """A name as a folding volume reads it (adv-commit B1): NFD, `casefold`, NFC, so `ſ`
    (U+017F) reads as `s` and the Kelvin sign as `k`, as APFS opens them."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", part).casefold())


def _gitpart(rel):
    return any(path_key(x) == ".git" for x in _parts(rel))


def _gitdir(p):
    """adv-commit B2: a folder, by `lstat`, that git takes for a git folder, as git's own test
    reads one (n269): a `HEAD` beside `objects` and `refs`, or beside `commondir`, each name by
    `path_key`."""
    try:
        if not stat.S_ISDIR(os.lstat(p).st_mode):
            return False
        names = {path_key(n) for n in os.listdir(p)}
    except OSError:
        return False
    from _vendor.agentik_core.settle import has_git_layout
    return has_git_layout(names)


def _gitdirs(tree, rel, seen):
    """Each folder on the way to `rel`, `rel` too, that is a git folder; never past a link."""
    bad, parts = [], _parts(rel)
    for i in range(1, len(parts) + 1):
        sub = "/".join(parts[:i])
        if sub not in seen:
            q = os.path.join(tree, sub)
            seen[sub] = None if os.path.islink(q) else _gitdir(q)
        if seen[sub] is None:
            break
        if seen[sub]:
            bad.append(sub)
    return bad


HEADLIKE_RE = re.compile(rb"ref:|[0-9a-fA-F]{40}")    # a 64-hex run holds a 40-hex one


def _headlike(tree, rel):
    """tw14 review 1 F1: a changed `commondir`, or a changed `HEAD` (each by `path_key`) that git
    could take for a head, whatever sits beside it, so no merge of two branches assembles a git
    folder. n275: since a clean merge of two line edits can move a `ref:` and a `refs/` onto
    one head, a `HEAD` whose new bytes or whose base's (`HEAD:<rel>`) hold `ref:` or a 40-hex
    run anywhere is refused, and a link to `refs/`; a deletion passes, other kinds go to
    `kinds`."""
    name = path_key(_parts(rel)[-1]) if _parts(rel) else ""
    if name == "commondir":
        return True
    if name != "head":
        return False
    p = os.path.join(tree, rel)
    try:
        if os.path.islink(p):
            return os.readlink(p).startswith("refs/")
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return False                    # a deletion, or a kind `kinds` refuses
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            return False
        data = fh.read(SIZE_CAP)
    if HEADLIKE_RE.search(data):
        return True
    rc, base, _e = git(tree, "cat-file", "blob", "HEAD:" + rel, cap=SIZE_CAP + 1)
    if len(base) > SIZE_CAP:            # n298: a base over the bound is refused, read no further
        return True
    return rc == 0 and bool(HEADLIKE_RE.search(base))


def nested(tree, changed, ignored, strict=False):
    """R10 b: each listed path with a `.git` part in any case, each listed folder, and each
    `.git` found under a listed folder by `lstat`, never through a link. `strict`, a shard with
    a check, also walks no folder under a part that is a link (al21b review 1 B4). A folder
    on the way that is a git folder's layout is refused too (adv-commit B2), and a changed
    file git would read as a git folder's `HEAD` or `commondir` (review 1 F1)."""
    bad, seen = [], {}
    bad += [r.rstrip("/") for r in changed if not r.endswith("/") and _headlike(tree, r)]
    for rel in changed + ignored:
        name = rel.rstrip("/")
        p = os.path.join(tree, name)
        bad += _gitdirs(tree, name, seen)
        if _gitpart(rel) or rel.endswith("/"):
            bad.append(name)
        if (not strict or _real_parts(tree, name)) and os.path.isdir(p) \
                and not os.path.islink(p):
            bad.append(name)
            bad += [r for r in _walk(tree, name) if _gitpart(r)]
    return sorted(set(bad))


def _gate_lines(path, follow=True):
    """A list's lines as the session plugin reads them: stripped, an empty line or one that
    starts with `#` dropped; a `#` anywhere else is part of the line. The open never blocks and
    a path that is no regular file reads as no list, so a FIFO hangs nothing; inside a worktree
    (`follow` False) a link is never followed either (al20 R10)."""
    flags = os.O_RDONLY | os.O_NONBLOCK | (0 if follow else os.O_NOFOLLOW)
    try:
        fd = os.open(path, flags)
    except OSError:
        return []
    try:
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                return []
            raw = fh.read(LIST_CAP)
    except OSError:
        return []
    return _lines(raw)


def _lines(raw):
    out = []
    for line in raw.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def _relative(line):
    """A repo's or a folder's line as it matches, or None for one that matches nothing: a
    leading `./` stripped, then one starting with `/` or `~`, or holding a `..` part."""
    while line.startswith("./"):
        line = line[2:]
    if not line or line.startswith("/") or line.startswith("~") or ".." in line.split("/"):
        return None
    return line


def _seg(pats, segs):
    """Match whole path segments. Only the last ** needs to be extended on a mismatch.
    An earlier ** cannot help once we reach a later one, which can absorb the same suffix."""
    p = i = 0
    star = None
    while i < len(segs):
        if p < len(pats) and pats[p] == "**":
            star, consumed = p, i
            p += 1
        elif p < len(pats) and fnmatch.fnmatchcase(segs[i], pats[p]):
            p += 1
            i += 1
        elif star is not None:
            consumed += 1
            p, i = star + 1, consumed
        else:
            return False
    return all(part == "**" for part in pats[p:])


def _match(name, pat, fold=False):
    """One grammar: a line with no glob is one file; `*`, `?` and a bracket stay in a segment,
    a segment that is `**` is any depth, none included."""
    if fold:
        name, pat = name.casefold(), pat.casefold()
    return name == pat or (bool(GLOB & set(pat)) and _seg(pat.split("/"), name.split("/")))


def gate_match(line, rel, fold=False):
    """One line of a repo's or a folder's edit-gates list against a path relative to it."""
    line = line.strip()
    if not line or line.startswith("#"):
        return False
    pat = _relative(line)
    return pat is not None and _match(rel, pat, fold)


def _inside(a, homes):
    return any(a.startswith(h.rstrip("/") + "/") and a != h for h in homes)


def _homes(home):
    return {os.path.abspath(home), os.path.realpath(home)} if home else set()


def gate_lists(repo, home):
    """Each `(folder, its list)` above the repo and strictly inside the home, nearest first, as
    the session plugin walks them: a folder with a checkout above it holds no folder list, and
    only a list that exists is read."""
    homes = _homes(home)
    dirs, d = [], os.path.dirname(repo)
    while _inside(d, homes):
        dirs.append(d)
        d = os.path.dirname(d)
    gits = [os.path.lexists(os.path.join(x, ".git")) for x in dirs]
    out = []
    for i, d in enumerate(dirs):
        lf = os.path.join(d, ".claude", "edit-gates")
        if any(gits[i + 1:]) or not os.path.lexists(lf):
            continue
        out.append((d, [r for r in map(_relative, _gate_lines(lf)) if r is not None]))
    return out


def _user_dirs(home):
    """`<home>/.claude`, always, and `$CLAUDE_CONFIG_DIR` where the lane's own environment sets
    it, a leading `~` read against the home; a value not absolute then is not read (al11 R1, R2).
    The only read of the environment for a gate list."""
    dirs, moved = [os.path.join(home, ".claude")], os.environ.get("CLAUDE_CONFIG_DIR") or ""
    if moved == "~" or moved.startswith("~/"):
        moved = home.rstrip("/") + moved[1:]
    if os.path.isabs(moved) and os.path.realpath(moved) != os.path.realpath(dirs[0]):
        dirs.append(moved)
    return dirs


def user_lines(home):
    """The user's own lists, `<home>/.claude/edit-gates` joined with `$CLAUDE_CONFIG_DIR`'s: their
    lines that start with `/` or `~/`, read against the home folder; a relative line matches
    nothing."""
    if not home:
        return []
    out = []
    for line in (x for d in _user_dirs(home) for x in _gate_lines(os.path.join(d, "edit-gates"))):
        if line.startswith("~/"):
            out.append(os.path.normpath(home.rstrip("/") + "/" + line[2:]))
        elif line.startswith("/"):
            out.append(os.path.normpath(line))
    return out


def _real_parts(tree, rel):
    """True where no part of `rel` but the last is, by `lstat`, anything but a real folder under
    `tree` (al21b review 1 B4): a path is never opened through a link. A part that is missing is
    a deletion and passes (review 2 B1); only a part that exists and is no real folder fails."""
    parts = [x for x in rel.rstrip("/").split("/") if x]
    at = tree
    for part in parts[:-1]:
        at = os.path.join(at, part)
        try:
            if not stat.S_ISDIR(os.lstat(at).st_mode):
                return False
        except FileNotFoundError:
            return True
        except OSError:
            return False
    return True


def own_gates(tree):
    """(lines, odd): the worktree's own `.claude/edit-gates`, read only where `lstat` says
    `.claude` is a real folder and `edit-gates` a regular file, opened with `O_NOFOLLOW` from
    the folder's own descriptor; `odd` names the path where either is a link or another kind,
    which the screen refuses as it refuses a link (al21b review 1 B4)."""
    folder = os.path.join(tree, ".claude")
    try:
        mode = os.lstat(folder).st_mode
    except FileNotFoundError:
        return [], []
    except OSError:
        return [], [".claude"]
    if not stat.S_ISDIR(mode):
        return [], [".claude"]
    try:
        mode = os.lstat(os.path.join(folder, "edit-gates")).st_mode
    except FileNotFoundError:
        return [], []
    except OSError:
        return [], [".claude/edit-gates"]
    if not stat.S_ISREG(mode):
        return [], [".claude/edit-gates"]
    try:
        dfd = os.open(folder, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return [], [".claude"]
    try:
        if os.open in os.supports_dir_fd:
            fd = os.open("edit-gates", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
        else:
            fd = os.open(os.path.join(folder, "edit-gates"),
                         os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return [], [".claude/edit-gates"]
    finally:
        os.close(dfd)
    try:
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                return [], [".claude/edit-gates"]
            raw = fh.read(LIST_CAP)
    except OSError:
        return [], [".claude/edit-gates"]
    return _lines(raw), []


def gated(tree, repo, home, changed, mine=None):
    """R10 c: each changed path the lane's fixed names hold, or that the session plugin's
    matcher would gate as the file `<repo>/<rel>`, the worktree's own list read as the repo's:
    the repo's list matches `rel`, a folder's list the path from that folder, and the user's
    list the absolute path. Written here; nothing is imported from another plugin."""
    fold = folds_case(tree)
    if mine is None:    # the pin's read (review 2 note 1); a shard with a check hands `mine`
        mine = _gate_lines(os.path.join(tree, ".claude", "edit-gates"), follow=False)
    above = gate_lists(repo, home)
    user = user_lines(home)
    bad = []
    for rel in changed:
        parts = _parts(rel)
        low = [path_key(p) for p in parts]      # adv-commit B1: as the volume folds a name
        p = os.path.join(repo, rel)
        if (low and low[-1] in GATED_NAMES) or "hooks" in low[:-1] \
                or any(gate_match(line, rel, fold) for line in mine) \
                or any(_match(p[len(d):].lstrip("/"), x, fold) for d, lines in above
                       for x in lines) \
                or any(_match(p, q, fold) for u in user
                       for q in ({u} if GLOB & set(u) else {u, os.path.realpath(u)})):
            bad.append(rel)
    return bad


def odd(tree, skip=None):
    """(strange, gits): every entry of the worktree but its own `.git` that is no folder, file
    or link, since git's list never names a FIFO, a socket or a device (R11 d); and every
    `.git` below its top, in any case (R10 b). `skip`, ignored paths, is walked by `ignored_gits`
    instead (al21b R5)."""
    strange, gits = [], []
    for root, dirs, files in os.walk(tree, followlinks=False):
        if root == tree:
            dirs[:] = [d for d in dirs if d != ".git"]
            files = [f for f in files if f != ".git"]
        if skip:
            dirs[:] = [d for d in dirs if os.path.relpath(os.path.join(root, d), tree) not in skip]
            files = [f for f in files
                     if os.path.relpath(os.path.join(root, f), tree) not in skip]
        for name in dirs + files:
            p = os.path.join(root, name)
            rel = os.path.relpath(p, tree)
            if path_key(name) == ".git":
                gits.append(rel)
            try:
                mode = os.lstat(p).st_mode
            except OSError:
                continue
            if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode)):
                strange.append(rel)
    return strange, gits


# What a refusal names in place of a changed path whose name holds a secret (design/66 2.6).
NAMED = "a changed file's name holds a secret"


def named(paths, key):
    """True where a path's name, by any of its parts, holds the key's value, one of the
    provider's secrets, or an age secret key's prefix."""
    from apilane import classify
    return any(classify.holds_secret(p, key) for p in paths)


def _scan(fh, size, needles):
    """(found, blob id): one file read in CHUNKs, each joined to the last one's tail (the
    longest needle less one byte); the id `hash-object` gives the bytes read, None where they
    are not `size` long."""
    over = max(len(n) for n in needles) - 1
    h, n, tail, found = hashlib.sha1(b"blob %d\0" % size), 0, b"", False
    while True:
        chunk = fh.read(CHUNK)
        if not chunk:
            break
        n += len(chunk)
        h.update(chunk)
        buf = tail + chunk
        found = found or any(x in buf for x in needles)
        tail = buf[-over:]
        if n > size:
            break
    return found, h.hexdigest() if n == size else None


def kinds(tree, changed, key, strict=False, blobs=None, big=None, plain=None):
    """R11 d: (kind, leak): each changed path not a regular file nor a deletion, or over
    SIZE_CAP by its `fstat` (adv-commit B5); each regular file holding the key's value or an age
    key's prefix, opened without following a link and read in CHUNKs. `strict`, a shard with a
    check, also refuses a path under a part that is a link or another kind (al21b review 1 B4).
    `blobs`, a dict, gains each read file's blob id, which `commit_paths` checks (B4). `big`, a
    list, takes each file over SIZE_CAP in place of `kind` (tw14 review 1 N3). `plain`, a set,
    gains each read file with no owner's execute bit, which `commit_paths` checks (n270)."""
    from apilane import classify
    kind, leak = [], []
    needles = [KEY_PREFIX] + [k.encode() for k in classify.values(key)]
    for rel in changed:
        p = os.path.join(tree, rel)
        if strict and not _real_parts(tree, rel):  # B4: a folder on the way became a link or another kind
            kind.append(rel)
            continue
        try:
            mode = os.lstat(p).st_mode
        except FileNotFoundError:
            continue                    # a deletion
        if not stat.S_ISREG(mode):
            kind.append(rel)
            continue
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            kind.append(rel)
            continue
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > SIZE_CAP:
                (big if big is not None and stat.S_ISREG(st.st_mode) else kind).append(rel)
                continue
            found, blob = _scan(fh, st.st_size, needles)
        if found:
            leak.append(rel)
        if blobs is not None:
            blobs[rel] = blob
        if plain is not None and not st.st_mode & stat.S_IXUSR:
            plain.add(rel)
    return kind, leak


def unions(tree, changed, base=None):
    """adv-commit B3: each changed attributes file (`.gitattributes` by `path_key`) with a line that
    sets `merge=union`, read without following a link; one over SIZE_CAP is left to `kinds`,
    as is one that is no regular file (n371). tw33 review 1 B3, tw38 (n337, n339): every other
    changed one, deleted or emptied among them, is refused where `check-attr`, reading the
    worktree's files and its index less the changed attributes files (n350), reads
    `merge=union` on a changed path that `base` does not, so a macro from any source counts.
    Where one is a FIFO, a socket or a device, `check-attr` would open it and stall: none is
    read, and the settle's screens refuse it by its kind first (n383), an untracked one in or
    above the folder of a tracked path before `tracked_routes` and the listing (n402, n404), and
    the one of each folder of a changed path before this read (n403). Not screened, a stall to
    the timeout as at main: a tracked one, which a configured filter or merge driver makes
    `tracked_routes`' `check-attr` open (`refused:gated`), or the listing's `git status` where
    it must hash a tracked file in or below its folder (`refused:git`); one swapped in after
    the screens is `_routing`'s limit (n405)."""
    bad, odd, under, stall = [], [], [], False
    for rel in changed:
        parts = _parts(rel)
        if not parts or path_key(parts[-1]) != ".gitattributes":
            continue
        lines = _attr_lines(os.path.join(tree, rel))
        stall = stall or lines is None and _strange(os.path.join(tree, rel))
        if any(b"merge=union" in w for _p, w in lines or ()):
            bad.append(rel)
        elif lines is not None:
            odd.append(rel)
            if not lines and base:  # review 1 F1: deleted or emptied, so the base's paths under it
                rc, out, _e = git(tree, "ls-tree", "-r", "-z", "--name-only", base, "--",
                                  os.path.dirname(rel) or ".")
                under += [os.fsdecode(p) for p in out.split(b"\0") if p] if rc == 0 else []
    if bad or not odd or stall:
        return bad
    seen = set(changed)
    asked = list(changed) + [p for p in under if p not in seen]
    with tempfile.TemporaryDirectory(prefix="apilane-attrs-") as d:
        now, was = _now_was(tree, asked, base, ("merge",), index=_less_index(tree, changed, d),
                            union=True)
    new = now is None or any(v == "union" and was.get(k) != "union" for k, v in now.items())
    return odd if new else []


def _less_index(tree, changed, d):
    """n350: an index file in the folder `d` holding the worktree's index less each of `changed`
    that is an attributes file, so `check-attr` reads one deleted as gone and one a sparse
    checkout leaves out as the base's; an empty one where git cannot make it, a failed
    `rev-parse` among it (n384), and None, the worktree's own, where none of `changed` is an
    attributes file. The limit: before git 2.43 `check-attr` reads no attributes file from the
    index outside a cone-mode checkout's cone, sparse index or not, so a path there reads as the
    empty index reads it (n339)."""
    rels = [r for r in changed if _parts(r) and path_key(_parts(r)[-1]) == ".gitattributes"]
    if not rels:
        return None
    index, none = os.path.join(d, "index"), os.path.join(d, "none")
    rc, out, _e = git(tree, "rev-parse", "--git-path", "index")
    if rc:
        return none
    try:
        shutil.copyfile(os.path.join(tree, os.fsdecode(out.rstrip(b"\n"))), index)
    except OSError:
        return none
    gone = b"".join(b"0 " + b"0" * 40 + b"\t" + os.fsencode(r) + b"\0" for r in rels)
    rc = git(tree, "-c", "core.splitIndex=false", "update-index", "-z", "--index-info",
                   inp=gone, index=index)[0]
    return none if rc else index


def _strange(path):
    """n383: True where `path` is no file, folder or link (a FIFO, a socket, a device), which
    git would open as an attributes file and may stall on."""
    try:
        mode = os.lstat(path).st_mode
    except OSError:
        return False
    return not (stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode))


def _attr_lines(path, big=None):
    """(pattern, state words) of each line git reads in the attributes file at `path`, read
    without following a link; [] where there is none, `big` where over SIZE_CAP, and None
    where it is no regular file (n371): git never follows the worktree's link, a FIFO would
    stall it, and `kinds` refuses each, so none is committed."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return []
    except OSError:
        return None if os.path.lexists(path) else []
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if st.st_size > SIZE_CAP:
            return big
        data = fh.read()
    lines = data[3 * data.startswith(b"\xef\xbb\xbf"):].split(b"\n")   # git skips a BOM
    return [got for got in map(_attr_line, lines) if got]


def _attr_line(line):
    """n271: (pattern, state words) of one attributes line as git's `parse_attr_line` reads it,
    None where it sets nothing: git drops a whole line with a name it refuses, so a trailing
    `# note` sets nothing. The line ends at a NUL byte, as git reads it as a C string (tw33
    review 1 B1); a quoted pattern ends at its closing quote, a setting may follow it directly,
    and one git cannot unquote is read up to a blank, as git reads it (B2)."""
    rest = line.split(b"\0", 1)[0].lstrip(b" \t\r\n")
    if not rest or rest.startswith(b"#"):
        return None
    m = rest.startswith(b'"') and QUOTED_RE.match(rest) or PATTERN_RE.match(rest)
    words = [w for w in BLANK_RE.split(rest[m.end():]) if w]
    return (m.group(), words) if all(STATE_RE.match(w) for w in words) else None


def has_control(rel):
    return any(ord(c) < 0x20 or ord(c) == 0x7f for c in rel)


def shown(rel):
    """A path or a key as a line or a record names it: each control character, C1 among them,
    as `\\xNN`, so none can start a line of its own, and a line or paragraph separator and each
    of HIDDEN and a lone surrogate (n373) as `\\uNNNN` (n323), as `run.shown` escapes them (n341)."""
    return "".join(("\\x%02x" if ord(c) < 0x100 else "\\u%04x") % ord(c)
                   if unicodedata.category(c) in ("Cc", "Zl", "Zp", "Cs") or ord(c) in HIDDEN else c
                   for c in rel)


def _shown_rec(rec):
    for k in ("paths", "ignored", "check", "refused", "committed"):
        if isinstance(rec.get(k), list):
            rec[k] = [shown(x) for x in rec[k]]
    return rec


def check_paths(changed, ignored):
    """The changed paths that run outside a wall at a check (E16)."""
    out, makes = [], {path_key(m) for m in MAKE_NAMES}
    for rel in changed:
        parts = [path_key(p) for p in _parts(rel)]     # adv-commit B1: as the volume folds a name
        if (parts and parts[-1] in makes) or (parts and parts[0] in CHECK_TOPS) \
                or (parts and parts[-1].startswith(".git")):
            out.append(rel)
    return out


# -- the commit (E15 d to g, F22) --------------------------------------------------------------

def _locked_git(tree, *args):
    """`git` that waits up to LOCK_RETRY_SEC while another holds git's lock (al21b R10)."""
    import time
    end = time.monotonic() + LOCK_RETRY_SEC
    while True:
        rc, out, err = git(tree, *args)
        said = err if isinstance(err, bytes) else (err or "").encode("utf-8", "replace")
        if rc == 0 or not any(w in said for w in LOCK_WORDS) or time.monotonic() >= end \
                or any(w in said for w in MOVED_WORDS):
            return rc, out, err
        time.sleep(0.5)


def _ref_at(tree, ref):
    rc, out, _e = git(tree, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    return out.decode("utf-8", "replace").strip() if rc == 0 and out.strip() else None


def gone_line(text):
    """True where a commit's refusal says the branch is gone or moved (al21b review 2 B2)."""
    return isinstance(text, str) and GONE in text


def expected_head(tree, branch, expect):
    """(ref, expect, None) where the worktree's `HEAD` names `refs/heads/<branch>` and that ref
    is at `expect`, else (ref, expect, the line that says the branch is gone or moved). With no
    `branch` (an injected step), the one `HEAD` names; with no `expect`, where its ref is now."""
    rc, out, _e = git(tree, "symbolic-ref", "-q", "HEAD")
    named = out.decode("utf-8", "replace").strip() if rc == 0 else ""
    if branch is None:
        if not named.startswith("refs/heads/"):
            return None, expect, "the worktree's branch %s: HEAD names no branch" % GONE
        branch = named[len("refs/heads/"):]
    ref = "refs/heads/" + branch
    at = _ref_at(tree, ref)
    expect = expect or at
    if at is None:
        return ref, expect, "branch %s %s: %s is missing; the lane's last head is %s" % (
            branch, GONE, ref, (expect or "none")[:12])
    if at != expect:
        return ref, expect, "branch %s %s: it is at %s; the lane's last head is %s" % (
            branch, GONE, at[:12], expect[:12])
    if named != ref:
        return ref, expect, "branch %s %s: the worktree's HEAD names %s" % (
            branch, GONE, named or "no branch")
    return ref, expect, None


def swapped_path(tree, new, paths, blobs, plain=(), base=None):
    """adv-commit B4: the first of `paths` whose entry in the tree `new` is not what the screen
    read: a regular file's blob of the id in `blobs`, or of the id `hash-object --path` gives
    the bytes read where a filter or an end-of-line rule the base sets converts them; a path
    the screen read as deleted holds no entry; a `100755` entry of a file the screen read in
    `plain` (no execute bit) where `base` holds no `100755` (n270). None where every one is."""
    rc, out, _e = git(tree, "ls-tree", "-r", "-z", new)
    if rc != 0:
        return paths[0] if paths else None
    entries = {}
    for e in out.split(b"\0"):
        if b"\t" in e:
            head_, rel = e.split(b"\t", 1)
            entries[os.fsdecode(rel)] = head_.decode().split(" ")
    for rel in paths:
        e, want = entries.get(rel), blobs.get(rel)
        if want is None or e is None:
            if e is not None or rel in blobs or os.path.lexists(os.path.join(tree, rel)):
                return rel
            continue
        if e[0] not in ("100644", "100755") or e[1] != "blob":
            return rel
        if e[2] != want and e[2] != _converted(tree, rel, want):
            return rel
        if e[0] == "100755" and rel in plain and _mode(tree, base, rel) != "100755":
            return rel
    return None


def _mode(tree, base, rel):
    """The mode `base` holds at `rel`, or None."""
    rc, out, _e = git(tree, "ls-tree", "-z", base or "HEAD", "--", rel)
    return out.split(b" ", 1)[0].decode() if rc == 0 and out else None


def _converted(tree, rel, want):
    """The id git gives the bytes the screen read (blob id `want`), as `add` converts them at
    `rel`; None where the file no longer holds those bytes."""
    try:
        fd = os.open(os.path.join(tree, rel), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > SIZE_CAP:
                return None
            data = fh.read(SIZE_CAP + 1)
    except OSError:
        return None
    if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != want:
        return None
    rc, out, _e = git(tree, "hash-object", "--stdin", "--path", rel, inp=data)
    return out.decode().strip() if rc == 0 else None


def commit_paths(tree, paths, message, branch=None, expect=None, blobs=None, plain=()):
    """`G add -- <paths>`, then the commit made onto the head the lane last saw and nowhere else
    (al21b review 2 B2): the index's tree written, a commit of it made with `expect` its one
    parent, and the branch's ref moved from `expect` to it by one compare-and-swap
    (`update-ref <ref> <new> <expect>`), so a branch gone or moved under a helper is refused and
    never made again as a root commit. (ok, git's first stderr line or the line that says the
    branch is gone or moved). The message is the two paragraphs `git commit -m -m` would write.
    `blobs`, the screen's ids (`kinds`), refuses a tree whose changed paths hold other than
    those files (adv-commit B4), or one made executable since (`plain`, n270)."""
    ref, expect, line = expected_head(tree, branch, expect)
    if line:
        return False, line
    rc, _o, err = _locked_git(tree, "add", "--", *paths)
    if rc != 0:
        return False, first_line(err) or "git add exit %d" % rc
    rc, out, err = _locked_git(tree, "write-tree")
    if rc != 0:
        return False, first_line(err) or "git write-tree exit %d" % rc
    bad = swapped_path(tree, out.decode().strip(), paths, blobs, plain, expect) \
        if blobs is not None else None
    if bad is not None:
        return False, "%s changed after the screen" % shown(bad)
    rc, new, err = git(tree, "commit-tree", out.decode().strip(), "-p", expect,
                       "-m", message[0].rstrip(), "-m", message[1].rstrip())
    if rc != 0:
        return False, first_line(err) or "git commit-tree exit %d" % rc
    rc, _o, err = _locked_git(tree, "update-ref", "-m", "commit: " + message[0].rstrip(), ref,
                              new.decode().strip(), expect)
    if rc != 0:
        return False, expected_head(tree, branch, expect)[2] or first_line(err) \
            or "git update-ref exit %d" % rc
    return True, None


def branch_paths(tree, base, to="HEAD"):
    """The branch's whole change from `base` to `to`, worktree-relative; None where git cannot
    say."""
    if not base:
        return None
    rc, out, _e = git(tree, "diff", "--name-only", "-z", "--no-renames", base, to)
    if rc != 0:
        return None
    return sorted(os.fsdecode(p) for p in out.split(b"\0") if p)


def head(tree):
    rc, out, _e = git(tree, "rev-parse", "HEAD")
    return out.decode().strip() if rc == 0 else None


def committed(tree):
    rc, out, _e = git(tree, "show", "--name-only", "-z", "--no-renames", "--format=", "HEAD")
    return sorted(os.fsdecode(p) for p in out.split(b"\0") if p) if rc == 0 else []


def ignored_gits(tree, ignored):
    """R B2: each `.git`, in any case, at or under an ignored path, the folders walked by
    `lstat` and never through a link."""
    bad = []
    for rel in ignored:
        name = rel.rstrip("/")
        if _gitpart(name):
            bad.append(name)
        p = os.path.join(tree, name)
        try:        # B4: walked only where no folder on the way is a link
            folder = _real_parts(tree, name) and stat.S_ISDIR(os.lstat(p).st_mode)
        except OSError:
            folder = False
        if folder:
            bad += [r for r in _walk(tree, name) if _gitpart(r)]
    return bad


def _routing(tree, changed, base, which=("filter", "merge"), less=True):
    """n176: the paths about to be added that an attributes file in the worktree (a helper's,
    ignored or not) routes to a filter or a merge driver the configuration at `tree` names (as
    the trial reads it, N4), where the attributes at `base` do not route them so; a git before
    2.40 (no `check-attr --source`) reads `base` from a temporary index (n272), and a route is
    new only where `base` cannot be read at all. `which`, the attributes read (`_now_was`);
    `less`, read with the index `unions()` reads (n370), so a deleted attributes file is gone.
    The limit (n405): a FIFO swapped in for an attributes file after the settle's screens
    stalls this read and `_less_index`'s to the timeout; only a process outliving the helper's
    turn could swap one, which is outside the lane's threat."""
    adds = sorted(r for r in changed if os.path.lexists(os.path.join(tree, r)))
    keys = config_routes(tree) if adds else []
    if not keys:
        return []
    drivers = {(k.split(".")[0].lower(), ".".join(k.split(".")[1:-1])) for k in keys}

    with tempfile.TemporaryDirectory(prefix="apilane-attrs-") as d:
        now, was = _now_was(tree, adds, base, which,
                            index=_less_index(tree, changed, d) if less else None)
    if now is None:
        return adds
    return sorted({p for (p, a), v in now.items() if v != was.get((p, a)) and (
        (a, shown(v)) in drivers or ("unreadable", "") in drivers and v not in ("unspecified", "unset"))})


def _check_attrs(tree, paths, which, *src, index=None):
    rc, out, _e = git(tree, "check-attr", *src, "-z", "--stdin", *which, index=index,
                      inp=b"".join(os.fsencode(a) + b"\0" for a in paths))
    f = out.split(b"\0")
    return {(os.fsdecode(f[n]), f[n + 1].decode()): f[n + 2].decode("utf-8", "replace")
            for n in range(0, len(f) - 2, 3)} if rc == 0 else None


def _now_was(tree, paths, base, which, index=None, union=False):
    """`check-attr`'s `which` on `paths` at `tree`, None where git cannot say, and at `base`,
    {} where git cannot say; the paths go on its standard input, so no list is too long.
    `index`, an index file the reading at `tree` takes in place of the worktree's (n339);
    `union`, `base` is read only where `tree` reads some `union` (n337's cost)."""
    now = _check_attrs(tree, paths, which, index=index)
    if now is None or union and "union" not in now.values():
        return now, {}
    attrs = functools.partial(_check_attrs, tree, paths, which)
    return now, (attrs("--source", base) or _base_attrs(tree, base, attrs) if base else None) or {}


def _base_attrs(tree, base, attrs):
    """n272: on a git before 2.40 (no `check-attr --source`), `attrs` read from a temporary
    index of `base` (`check-attr --cached`); None where `base` cannot be read so."""
    with tempfile.TemporaryDirectory(prefix="apilane-attrs-") as d:
        index = os.path.join(d, "index")
        if git(tree, "read-tree", base, index=index)[0] == 0:
            return attrs("--cached", index=index)
    return None


def _tracked(tree):
    """The tracked paths (`ls-files`, which refreshes nothing and runs no filter); [] where git
    cannot say."""
    rc, out, _e = git(tree, "ls-files", "-z")
    return [os.fsdecode(p) for p in out.split(b"\0") if p] if rc == 0 else []


def _attr_strange(tree, paths):
    """n402, n403, n404: the attributes files git reads for `paths`, the `.gitattributes` of
    the top and of each folder on the way to one, that are a FIFO, a socket or a device by
    `lstat` (`_strange`). n414: one reached through a folder link is named by its path in the
    tree, since git's `check-attr` reads it through the link too. n415: on a folding volume
    each is named once, as its folder lists it, so the name is the one `odd` and `ls-files`
    give."""
    dirs = {""}
    for rel in paths:
        parts = _parts(rel)
        dirs.update("/".join(parts[:i]) + "/" for i in range(1, len(parts)))
    fold, found = folds_case(tree), {}
    for d in sorted(dirs):
        if not _strange(os.path.join(tree, d, ".gitattributes")):
            continue
        name = ".gitattributes"
        if fold:
            try:
                name = next((n for n in os.listdir(os.path.join(tree, d))
                             if path_key(n) == name), name)
            except OSError:
                pass
        found.setdefault(path_key(d) if fold else d, d + name)
    return sorted(found.values())


def tracked_routes(tree, base, tracked=None):
    """n176's rest: the tracked paths (`tracked`, `_tracked`'s where None) that an attributes
    file in the worktree newly routes to a configured filter's command, read before the
    listing, whose `git status` would run that command on a stat-dirty one; read with the
    worktree's own index, as that `git status` reads it."""
    tracked = _tracked(tree) if tracked is None else tracked
    return _routing(tree, tracked, base, which=("filter",), less=False) if tracked else []


def settle(w, *, state, label, run, key=None, home=None, commit_step=None, kind="implement",
           lock=None, split=False, expect=None, skip=None, check=None, before_commit=None):
    """After the shard (R10, R11): the record R12 names. A refused run commits nothing and
    leaves the worktree as it is; the shard's `state` stands but for `empty` and `leak`. A
    changed or ignored path holding a control character is `refused:kind`, and every path the
    record names is `shown`. `kind`, the shard's type, is named in the commit's body (al19 M3).
    `lock`, the job's one, is held over the add and the commit (al20 R5). `split` is al21b's
    ruling 5: the changed paths are judged as ever, and what is ignored is walked for a `.git`
    alone; anything else ignored is listed, never committed and never a refusal. `expect`, the
    lane's last commit on the branch (the shard's `from_sha` where None), is the one head the
    commit is made onto (review 2 B2). `skip`, the paths a check tool's call made in the turn
    (al22 review 2 B3), are left out of the listing as if absent; None leaves it as it was.
    `check`, the last check's result where the shard has a check (al25 R2), ends the message's
    second line. `before_commit(paths)`, where given, is called once the screen has passed and
    before the commit is made (n189: a caller's `commit` phase). A changed path that an attributes
    file in the worktree newly routes to a configured filter's command or merge driver is
    `refused:gated` (n176: the lane's `add` would run that command on the helper's files)."""
    return _shown_rec(_settle(w, state=state, label=label, run=run, key=key, home=home,
                              commit_step=commit_step, shard_type=kind, lock=lock, split=split,
                              expect=expect, skip=skip, check=check,
                              before_commit=before_commit))


def _settle(w, *, state, label, run, key, home, commit_step, shard_type="implement", lock=None,
            split=False, expect=None, skip=None, check=None, before_commit=None):
    rec = dict(bare(w), head=w.get("from_sha"), paths=[],
               ignored=[], commit="none", refused=[], state=state)
    tree = w["worktree"]
    if state in ("wall", "leak"):
        return rec
    why = guard(w, split)
    if why:         # brief 4: not the worktree the lane made; no git starts in it
        rec.update(refusal(w, why, expect))
        return rec
    tracked = _tracked(tree)
    name = path_key if folds_case(tree) else str        # n415: compared case-folded there
    known = {name(r) for r in tracked + list((skip or ()) if split else ())}  # n416: main's `ok`
    bad = [r for r in _attr_strange(tree, tracked) if name(r) not in known]
    if bad:         # n402, n404: `tracked_routes` and the listing would open it and stall
        rec.update(commit="refused:kind", refused=bad)
        return rec
    bad = tracked_routes(tree, expect or w.get("from_sha"), tracked)
    if bad:         # n176's rest: refused before the listing's status runs the filter
        rec.update(commit="refused:gated", refused=bad)
        return rec
    try:
        changed, ignored, _deleted = listing(tree)
    except WriteError as e:
        rec.update(commit="refused:git", error=e.fields.get("why"))
        return rec
    if skip:        # al22 review 2 B3: what the check's calls made is the check's, not the turn's
        changed = [r for r in changed if r not in skip]
        ignored = [r for r in ignored if r not in skip]
    if named(changed + ignored, key):
        # design/66 2.6: a name that holds a secret is a leak, refused before any list of names is
        # kept, so no record, event, text or error holds it
        rec.update(state="leak", refused=[NAMED])
        return rec
    rec.update(paths=sorted(changed), ignored=sorted(ignored),
               check=check_paths(changed, ignored))
    bad = sorted(r for r in changed + ignored if has_control(r))
    if bad:
        rec.update(commit="refused:kind", refused=bad)
        return rec
    if split:
        strange, gits = odd(tree, skip={r.rstrip("/") for r in list(ignored) + list(skip or ())})
        bad = sorted(set(nested(tree, changed, [], strict=True) + gits
                         + ignored_gits(tree, ignored)))
    else:
        strange, gits = odd(tree)
        bad = sorted(set(nested(tree, changed, ignored) + gits))
    if bad:
        rec.update(commit="refused:nested", refused=bad)
        return rec
    if split:       # al21b review 1 B4: a linked list is refused as a link a helper made is
        mine, bad = own_gates(tree)
        if bad:
            rec.update(commit="refused:kind", refused=bad)
            return rec
    else:           # review 2 note 1: a job with no check reads the list as the pin did
        mine = _gate_lines(os.path.join(tree, ".claude", "edit-gates"), follow=False)
    bad = sorted({r for r in strange if _parts(r) and path_key(_parts(r)[-1]) == ".gitattributes"}
                 | set(_attr_strange(tree, changed)))
    if bad:         # n383, n403: a FIFO's `check-attr` would stall to the timeout
        rec.update(commit="refused:kind", refused=bad)
        return rec
    base = expect or w.get("from_sha")
    # n382: `kinds` follows; a link or folder attributes file opens no `check-attr` (n371)
    bad = gated(tree, w["repo"], home, changed, mine=mine) or unions(tree, changed, base) \
        or _routing(tree, changed, base)
    if bad:
        rec.update(commit="refused:gated", refused=bad)
        return rec
    blobs, big, plain = {}, [], set()
    kind, leak = kinds(tree, changed, key, strict=split, blobs=blobs, big=big, plain=plain)
    kind = sorted(set(kind + strange))
    if kind:
        rec.update(commit="refused:kind", refused=kind)
        return rec
    if big:         # tw14 review 1 N3: a file over SIZE_CAP is refused by its own code
        rec.update(commit="refused:size", refused=sorted(big))
        return rec
    if leak:
        rec.update(state="leak", refused=sorted(leak))
        return rec
    if not changed:
        if state == "ok":
            rec["state"] = "empty"
        return rec
    message = ("%s: %s" % (w["branch"], label),
               "api lane %s, run %s, state %s" % (shard_type, run, state)
               + ("" if check is None else ", check %s" % check))
    expect = expect or w.get("from_sha")
    step = commit_step or (lambda t, p, m: commit_paths(t, p, m, branch=w.get("branch"),
                                                        expect=expect, blobs=blobs,
                                                        plain=plain))
    if before_commit is not None:
        before_commit(sorted(changed))
    with _held(lock):
        ok, err = step(tree, sorted(changed), message)
    if not ok:
        rec.update(commit="refused:git", error=err)
        if expect:
            rec["head"] = expect
        return rec
    rec["head"] = head(tree)
    got = committed(tree)
    if set(got) != set(changed):
        rec.update(commit="refused:mismatch", committed=got)
        return rec
    rec["commit"] = "ok"
    return rec


def lost(rec, home=None, key=None):
    """A writing run that left its worktree uncommitted (F19): its changed paths, and the two
    lines a person runs, or the removal alone where a path would be refused as `settle`
    refuses it: nested, gated, a control character, anything but a regular file, or a file
    holding a key. `rec` holds the identity `make` recorded (an old run's by `runs.known`): where
    the worktree is another one now, or nothing was recorded, no git starts in it, and it is named
    with `unread`, why it was not read, no paths and the removal alone, or no line at all where
    the repository's own git folder is not the recorded one. The leak scan looks for the key's value where the caller holds one, and for
    an age key's prefix always; the doctor and `fanout status` hold no key, so there the prefix
    scan alone runs. A record `settle` refused as a leak stays refused."""
    tree, repo = rec.get("worktree"), rec.get("repo")
    if not tree or not repo or not os.path.isdir(tree):
        return None
    remove = "git -C %s worktree remove --force %s" % (shlex.quote(repo), shlex.quote(tree))
    why = same(rec)
    if why:         # brief 6: a worker's code may have run there, so it is compared first
        ours = rec.get(IDENT) is None or _ours(rec[IDENT])
        # review 7: where the repository's own git folder is not the recorded one either, no
        # line that starts git there stands under the words that say to read it first
        return {"worktree": tree, "repo": repo, "paths": [], "lines": [remove] if ours else [],
                "refused": True, "unread": "%s. %s" % (why, hands_off(rec, ours))}
    blind = False   # n306: no base read and a filter configured, so no plain status runs
    src = rec.get("head") or rec.get("from_sha") or "HEAD"
    if src == "HEAD" and git(tree, "rev-parse", "-q", "--verify", "HEAD")[0] != 0:
        rc, out, _e = git(tree, "hash-object", "-t", "tree", "/dev/null")   # n332: unborn
        src = out.decode().strip() if rc == 0 else src      # the empty tree's attributes
    try:            # n274: no filter a helper's attributes file routes runs in the status
        changed, ignored, _d = listing(tree, src)
    except WriteError:
        changed, ignored, blind = [], [], bool(config_routes(tree))
        try:        # a git before 2.40, or a base it cannot read, and no filter: as before
            changed, ignored, _d = ([], [], []) if blind else listing(tree)
        except WriteError:
            changed, ignored = [], []
    refused = blind or rec.get("state") == "leak" or any(has_control(r) for r in changed + ignored)
    if not refused:
        strange, gits = odd(tree)
        kind, leak = kinds(tree, changed, key)
        refused = bool(nested(tree, changed, ignored) or gits or gated(tree, repo, home, changed)
                       or kind or leak or strange)
    lines = [remove]
    if changed and not refused:
        g = " ".join(["git"] + [shlex.quote(a) for a in G(tree)[1:]])
        lines = ["%s add -- %s && %s commit" % (
            g, " ".join(shlex.quote(c) for c in sorted(changed)), g), remove]
    return {"worktree": tree, "repo": repo, "paths": sorted(shown(c) for c in changed),
            "lines": lines, "refused": bool(refused)}
