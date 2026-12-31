"""checkout: the checkout a gate's job makes from a commit's id, for the check and the scans that
decide a landing (row s2aa-gate-checkout). Session's check job makes one where main's config holds
`gate.checkout: commit`; so do a landing and a batch-merge, for their scans and their check.

    <cache>/agentik/gate-checkouts/<state>/<name>/repo.git    bare, refs/heads/main alone
    <cache>/agentik/gate-checkouts/<state>/<name>/tree        a detached worktree of the commit
    <cache>/agentik/gate-checkouts/<state>.refs/<name>        which source holds the job's ref

`<cache>` is `$XDG_CACHE_HOME`, else `~/.cache`; `<state>` the first 16 hex digits of the SHA-256
of the gate's state root's real path, so a runner sweeps its own checkouts alone; `<name>` the
gate id, or `pid-<n>` for a run with none. `repo.git` borrows the source's objects through
`objects/info/alternates` and shares nothing else with it: no `.git/info`, no `.git/config`, no
ref but `main`, pinned to the commit the caller read. What a check writes stays in it, and the
source holds no trace of it whenever the job ends.

`make` refuses with code 2, before anything is made: no repository, a shallow source, a partial
clone (`alternates` carries no promisor remote), a path `alternates` cannot hold, a commit or
main's commit that is absent, a name that is no gate id, a folder that is there already, a cache
inside one of the source's own checkouts. Any failure after that is code 1, its folder removed.
`environment` is what the check and the scans run in. `copy_venvs` copies the main checkout's
virtualenvs, so a check that installs a package changes its own copy; `digests` is what it would
copy now, for a record kept of an earlier check. `Checkout.changed` is the one rule of whether
what was judged is still what was made: a check's record is clean by it, and a landing and a
batch-merge read it after each step that runs the commit's own code. `remove` takes one folder
of the shape above and nothing else, relative to descriptors, so no folder that another process
swaps for a link leads it out, nor into a volume mounted there (one that Linux binds from the
same volume has no device of its own and is not told apart); `sweep` takes what a kill left, and
each ref in a source that a removal could not take.

The Python standard library alone; Python 3.9.
"""

import contextlib
import errno
import fnmatch
import functools
import hashlib
import os
import re
import stat
import subprocess
import sys

from . import land

GATE_ID = re.compile(r"[0-9]{8}-[0-9]{6}-[1-9][0-9]{0,11}")     # the gate's own id
PID_NAME = re.compile(r"pid-([1-9][0-9]*)")                     # a run with no gate id
SHAPE = ("agentik", "gate-checkouts")                           # below the cache folder
STATE_KEY = re.compile(r"[0-9a-f]{16}")
GIT_SAFE = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
            "-c", "safe.bareRepository=explicit")
NAMED = "--git-dir="            # git's word that names a repository, not one found by folder
HELD = "refs/agentik/gate/"     # P4-8: the source's refs that hold a job's sha: `_ref`
STEPS = ("folder", "repository", "objects", "main", "worktree", "confirmed", "virtualenvs")

# ---- the environment's names (design/62 section 4, with F6 to F8) ---------------------------

GRANT = ("AGENTIK_CPUS", "AGENTIK_MEM_MB", "GOMAXPROCS")    # the gate's grant
JOB_MARK = "CLAUDE_SESSION_GATE_JOB"                        # and its job's mark: always kept
DROPPED = (
    "GOFLAGS", "MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "MAKEFILES", "MAKELEVEL",    # what runs
    "MAKE", "MAKE_COMMAND",                                 # what a recipe's `$(MAKE)` is
    "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE", "VIRTUAL_ENV",
    "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "NODE_PATH", "NODE_OPTIONS",    # code no commit holds
    "PY", "PYTHON", "AGENTIK_CODE",                         # a Makefile takes them
    "PYTHONOPTIMIZE",                                       # an `assert` that fails passes
    "BASH_ENV", "ENV", "CDPATH", "SHELLOPTS", "BASHOPTS",   # a recipe's shell
    "CLAUDE_SESSION_LAND_FRESH", "PWD")
DROPPED_STARTS = ("GIT_", "BASH_FUNC_")     # the second: a function that a shell exported
# The machine's own names: kept whatever folder their value names.
MACHINE = ("HOME", "TMPDIR", "LANG", "TZ", "TERM", "PYENV_ROOT", "GOPATH", "GOCACHE",
           "GOMODCACHE", "AGENTIK_HYGIENE_PRIVATE")
MACHINE_STARTS = ("XDG_", "LC_")
NEVER_A_MAKEFILES = ("PATH", "HOME")    # with no such name nothing runs, `make` itself included
SET = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1",
       "GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": os.devnull, "GOWORK": "off",
       "GOENV": "off"}      # no settings file, the user's own neither: one may hold GOFLAGS
# `safe.bareRepository` is `GIT_SAFE`'s alone: a check's own git takes what it always took.
PAIRS = (("core.attributesFile", os.devnull), ("core.excludesFile", os.devnull),
         ("user.useConfigOnly", "true"), ("advice.graftFileDeprecated", "false"))
_KEY = re.compile(r"GIT_CONFIG_KEY_(0|[1-9][0-9]*)")
_MAKEFILE = re.compile(r"(?:gnu)?makefile(?:\..*)?|.*\.(?:mk|mak|make)", re.I | re.S)
_TAKEN = (re.compile(r"([^\s:#=?!+(){}]+)[ \t]*\?="), re.compile(r"\bifn?def[ \t]+([^\s#]+)"),
          re.compile(r"[({]origin[ \t]+([^\s(){}]+)"))


class CheckoutError(Exception):
    """No checkout: `code` 2 for a refusal before anything was made, else 1; `note` says why."""

    def __init__(self, code, note):
        super().__init__(note)
        self.code, self.note = code, note


def _say(text):
    print(text, file=sys.stderr, flush=True)


def _tell(note, text):
    """One log line; a log that cannot be written changes nothing, and a cut goes on."""
    try:
        (note or _say)(text)
    except land.Red:
        raise
    except Exception:
        pass


def at(step):
    """Called after each of `STEPS` is done. It does nothing: the tests' seam for a kill."""


def _git(cwd, *args, env=None):
    """A git call: (exit, stdout, the last line of stderr); no hook, no fsmonitor, and no bare
    repository that git finds by folder. Where `args`
    names no repository and `cwd` is one, a bare source, it is named (`land.own_git_dir`)."""
    named = () if args[0].startswith(NAMED) else land.own_git_dir(cwd)
    p = subprocess.run(("git",) + GIT_SAFE + named + args, cwd=cwd, env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    err = os.fsdecode(p.stderr).strip().splitlines()
    out = os.fsdecode(p.stdout)
    return p.returncode, out[:-1] if out.endswith("\n") else out, err[-1] if err else ""


def _must(cwd, *args, env):
    code, out, err = _git(cwd, *args, env=env)
    if code != 0:
        verb = next(a for a in args if not a.startswith(NAMED))
        raise CheckoutError(1, "git %s exit %d: %s" % (verb, code, err))
    return out


# ---- where a checkout lies ------------------------------------------------------------------

def root_for(state, env=None):
    """The folder of the checkouts of the gate whose state root is `state`."""
    if not state:
        raise CheckoutError(2, "no state root: a checkout has no folder")
    env = os.environ if env is None else env
    cache = env.get("XDG_CACHE_HOME") or ""
    if not os.path.isabs(cache):
        cache = os.path.join(env.get("HOME") or os.path.expanduser("~"), ".cache")
    key = hashlib.sha256(os.fsencode(os.path.realpath(state))).hexdigest()[:16]
    return os.path.join(os.path.realpath(cache), *SHAPE, key)


def folder_name(gid=None):
    """The gate id, or `pid-<n>` of this process where there is none."""
    if gid is None:
        return "pid-%d" % os.getpid()
    if not isinstance(gid, str) or not GATE_ID.fullmatch(gid):
        raise CheckoutError(2, "%r is no gate id: a checkout has no folder" % (gid,))
    return gid


def _not_own(st, path):
    """Why what `st` describes, named `path`, is no real folder of this user's; "" where it is."""
    if stat.S_ISLNK(st.st_mode):
        return path + " is a link"
    if not stat.S_ISDIR(st.st_mode):
        return path + " is no folder"
    return "" if st.st_uid == os.getuid() else path + " is another user's"


def _own_folder(path):
    """`_not_own` of what is at `path` now."""
    try:
        return _not_own(os.lstat(path), path)
    except OSError as err:
        return "%s: %s" % (path, err.strerror)


def _chain(root):
    """`root` and its three parents, the cache folder first."""
    out = [root]
    for _ in SHAPE + ("cache",):
        out.insert(0, os.path.dirname(out[0]))
    return out


# A folder is opened as what it is: a link in its place, or anything else, is an error.
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
# macOS's O_SEARCH, which Python does not name on 3.9: a folder that may be entered and not read.
_SEARCH = 0x40000000 | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC \
    if sys.platform == "darwin" else 0


def _open_own(name, path, up=None):
    """A descriptor of the folder `name` of the folder that `up` is open on, judged by what was
    opened; `path` names it in an error."""
    fd = os.open(name, _FOLDER, dir_fd=up)
    why = _not_own(os.fstat(fd), path)
    if why:
        os.close(fd)
        raise CheckoutError(1, why)
    return fd


def _open_way(path, parts):
    """A descriptor of the last of `parts`, each a folder of the one before, the first of the
    folder `path`: each is opened from its parent's descriptor, never through a link."""
    fd = _open_own(path, path)
    for part in parts:
        path, up = os.path.join(path, part), fd
        try:
            fd = _open_own(part, path, up)
        finally:
            os.close(up)
    return fd


def _open_below(root, *parts):
    """`_open_way` to the folder that `parts` lead to from `root`, from the cache folder down."""
    cache, *levels = _chain(root)
    return _open_way(cache, [os.path.basename(path) for path in levels] + list(parts))


def _bad_root(root):
    """Why `root` is no folder `root_for` names, each level from the cache folder down this user's
    own."""
    _, agentik, checkouts, _ = _chain(root)
    if not os.path.isabs(root) or os.path.normpath(root) != root \
            or (os.path.basename(agentik), os.path.basename(checkouts)) != SHAPE \
            or not STATE_KEY.fullmatch(os.path.basename(root)):
        return "%s is no folder of gate checkouts" % root
    return next(filter(None, map(_own_folder, _chain(root))), "")


def _make_root(root):
    """The root's levels, each judged whoever made it; the last two 0700."""
    cache, *levels = _chain(root)
    try:
        os.makedirs(cache, exist_ok=True)
        for path in [cache] + levels:
            if not os.path.lexists(path):
                try:
                    os.mkdir(path, 0o700)
                except FileExistsError:
                    pass        # another job's first use, a moment ago
            why = _own_folder(path)
            if why:
                raise CheckoutError(2, why)
        parts = [os.path.basename(path) for path in levels]
        for n in (2, 3):
            fd = _open_way(cache, parts[:n])
            try:
                if stat.S_IMODE(os.fstat(fd).st_mode) != 0o700:
                    os.fchmod(fd, 0o700)
            finally:
                os.close(fd)
    except OSError as err:
        raise CheckoutError(1, "%s: %s" % (root, err))


# ---- removal (A7, A8): the refusals stand before the removal ---------------------------------

def _named(name):
    return isinstance(name, str) and bool(GATE_ID.fullmatch(name) or PID_NAME.fullmatch(name))


def _refusal(root, name):
    """Why `<root>/<name>` is not `remove`'s to take; "" where it is."""
    if not _named(name):
        return "%r is no gate checkout's name" % (name,)
    return _bad_root(root) or _own_folder(os.path.join(root, name))


def _clear(here):
    """Take away each thing in the folder `here` is open on that is no folder, a link among them,
    and return the names of the folders. The folder is made this user's to write in first."""
    mode = stat.S_IMODE(os.fstat(here).st_mode)
    if mode & 0o700 != 0o700:
        os.fchmod(here, mode | 0o700)
    with os.scandir(here) as found:
        rows = [(entry.name, entry.is_dir(follow_symlinks=False)) for entry in found]
    for name, folder in rows:
        if not folder:
            os.unlink(name, dir_fd=here)
    return [name for name, folder in rows if folder]


def _on(device, fd, path):
    """`fd`, where it is on `device`; else it is closed, and an error."""
    try:
        if os.fstat(fd).st_dev != device:
            raise CheckoutError(1, path + " is on another volume")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _open_to_empty(name, path, up, device):
    """A descriptor of the folder `name` of the folder that `up` is open on, where it is on
    `device`: what is mounted there is not the checkout's. One that its owner may enter and not
    read is given its modes on a descriptor of its own, judged first: never by its name, which
    another process may give to something outside."""
    try:
        return _on(device, os.open(name, _FOLDER, dir_fd=up), path)
    except PermissionError:
        if not _SEARCH:
            raise
        fd = _on(device, os.open(name, _SEARCH, dir_fd=up), path)
    try:
        st = os.fstat(fd)
        why = _not_own(st, path)
        if why:
            raise CheckoutError(1, why)
        os.fchmod(fd, stat.S_IMODE(st.st_mode) | 0o700)
        return os.open(".", _FOLDER, dir_fd=fd)
    finally:
        os.close(fd)


def _identity(fd):
    st = os.fstat(fd)
    return st.st_dev, st.st_ino


def _empty(top, device):
    """Remove everything below the folder `top` is open on, all of it on `device`. It goes down
    by a name and up by `..`, each opened from the folder it is in, and up only to the folder it
    came from: four descriptors at most and no recursion, however deep the folder is."""
    here, way = top, []
    try:
        todo = _clear(here)
        while todo or way:
            down = bool(todo)
            if down:
                name = todo.pop()
                try:
                    there = _open_to_empty(name, name, here, device)
                except PermissionError as err:      # no descriptor of it: gone if it is empty
                    try:
                        os.rmdir(name, dir_fd=here)
                    except OSError:
                        raise err
                    continue
                way.append((_identity(here), name, todo))
            else:
                there = os.open("..", _FOLDER, dir_fd=here)
            if here != top:
                os.close(here)
            here = there
            if down:
                todo = _clear(here)
                continue
            came_from, name, todo = way.pop()
            if _identity(here) != came_from:
                raise OSError(errno.ESTALE, "moved while it was emptied", name)
            os.rmdir(name, dir_fd=here)
    finally:
        if here != top:
            os.close(here)


def _rmtree(root, parts):
    """Remove the folder that `parts` lead to from `root`, every level opened from its parent's
    descriptor; once more where something still wrote or moved there. Nothing on another volume
    than `root` is entered: a checkout is made on its root's."""
    cache, *levels = _chain(root)
    way = [os.path.basename(path) for path in levels] + list(parts[:-1])
    name, path = parts[-1], os.path.join(root, *parts)
    fd = _open_below(root)
    try:
        device = os.fstat(fd).st_dev
    finally:
        os.close(fd)
    up = _open_way(cache, way)
    try:
        for last in (False, True):
            try:
                fd = _open_to_empty(name, path, up, device)
                try:
                    why = _not_own(os.fstat(fd), path)
                    if why:
                        raise CheckoutError(1, why)
                    _empty(fd, device)
                finally:
                    os.close(fd)
                os.rmdir(name, dir_fd=up)
                return
            except OSError:
                if last:
                    raise
    finally:
        os.close(up)


# ---- the source's ref (P4-8) -----------------------------------------------------------------
#
# A ref is `HELD + <name>/<state>`, so its name says which state root's job wrote it, and no two
# state roots write one ref: a removal and a sweep take their own state root's alone, whatever a
# kill left. It does not say, once the folder is gone, in which source it is. So each state root
# keeps a record of each ref it writes, outside the checkout: the file `<root>.refs/<name>`, the
# sha in its first line and the source's common directory after it. It is written before the ref,
# so it may name one that a kill kept from being written, and goes after it. Nothing here removes
# a ref with no record.

def _ref(root, name):
    """The ref that holds the sha of `<root>/<name>` in its source."""
    return "%s%s/%s" % (HELD, name, os.path.basename(root))


def _records(root, make=False):
    """A descriptor of the folder of the records of `root`'s refs, made first with `make`."""
    cache, *levels = _chain(root)
    parts = [os.path.basename(path) for path in levels]
    parts[-1] += ".refs"
    if make:
        up = _open_way(cache, parts[:-1])
        try:
            os.mkdir(parts[-1], 0o700, dir_fd=up)
        except FileExistsError:
            pass
        finally:
            os.close(up)
    return _open_way(cache, parts)


def _hold(made, env):
    """Write the ref that holds `made.sha` in the source, and its record. A ref of the same name
    that is there already, whichever state root's, is another job's: it stays, no record of it is
    left, and that is an error. The folder `made.path` is new, so a record of its name is an
    earlier job's, which is over."""
    ref = _ref(made.root, made.name)
    if not _unhold(made.root, made.name, made._note):
        raise CheckoutError(1, "%s of an earlier job is still in %s" % (ref, made.common))
    at_ = NAMED + made.common
    there = _must(made.common, at_, "for-each-ref", "--count=1", "--format=%(refname)",
                  HELD + made.name, env=env)
    if there:
        raise CheckoutError(1, "%s is in %s already: another job's" % (there, made.common))
    here = _records(made.root, make=True)
    try:
        fd = os.open(made.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600,
                     dir_fd=here)
        with open(fd, "wb") as fh:
            fh.write(os.fsencode("%s\n%s" % (made.sha, made.common)))
        code, _, err = _git(made.common, at_, "update-ref", ref, made.sha, "", env=env)
        if code > 0:        # git's own refusal: it wrote none. One that was killed may have
            os.unlink(made.name, dir_fd=here)
        if code != 0:
            raise CheckoutError(1, "git update-ref exit %d: %s" % (code, err))
    finally:
        os.close(here)


def _unhold(root, name, note=None):
    """Remove the ref that `_hold` wrote for `<root>/<name>`, then its record: whether no record
    is left. The source itself says whether the ref is there and holds the sha that was written.
    A failure is one log line; the record stays, and the next sweep tries again."""
    ref, common, here = _ref(root, name), "", None
    try:
        try:
            here = _records(root)
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=here)
        except FileNotFoundError:
            return True         # no record
        with open(fd, "rb") as fh:
            sha, _, common = os.fsdecode(fh.read()).partition("\n")
        why = _unref(ref, sha, common, note)
        if not why:
            with contextlib.suppress(FileNotFoundError):    # another process took it meanwhile
                os.unlink(name, dir_fd=here)
    except land.Red:
        raise
    except Exception as err:
        why = str(err) or type(err).__name__
    finally:
        if here is not None:
            os.close(here)
    if why:
        _tell(note, "checkout: %s not removed from %s: %s" % (ref, common or "its source", why))
    return not why


def _unref(ref, sha, common, note):
    """Why `ref` still holds `sha` in the repository at `common`, or may; "" where it does not.
    `--git-dir` keeps git from a repository above a folder that is one no more."""
    if not os.path.isabs(common):
        return ""       # a kill cut the record short, before the ref was written
    try:
        os.stat(common)
    except (FileNotFoundError, NotADirectoryError):
        _tell(note, "checkout: %s: its source %s is gone" % (ref, common))
        return ""
    env, at_ = environment(os.environ, None, ()), NAMED + common
    code, held, err = _git(common, at_, "for-each-ref", "--format=%(objectname)", ref, env=env)
    if code == 0 and held == sha:
        code, _, err = _git(common, at_, "update-ref", "-d", ref, sha, env=env)
    return "" if code == 0 else "git exit %d: %s" % (code, err)


def remove(root, name, note=None):
    """Remove `<root>/<name>`: whether nothing is there now, whoever took it. A refusal or a
    failure of any kind is one log line and no error, so it never changes a job's result (F12);
    a cut goes on to the caller. The ref that held its sha in the source goes first (P4-8); one
    that stays is the next sweep's. Under a root that is refused neither goes, and the one line
    is the folder's."""
    if _named(name) and not (os.path.lexists(root) and _bad_root(root)):
        _unhold(root, name, note)
    return _remove_folder(root, name, note)


def _remove_folder(root, name, note):
    if _named(name) and not os.path.lexists(os.path.join(root, name)):
        return True
    why = _refusal(root, name)
    if not why:
        try:
            _rmtree(root, (name,))
            return True
        except land.Red:
            raise
        except Exception as err:
            why = "%s: %s" % (os.path.join(root, name), str(err) or type(err).__name__)
    if _named(name) and not os.path.lexists(os.path.join(root, name)):
        return True
    _tell(note, "checkout: not removed: " + why)
    return False


def _runs(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, OverflowError):
        return False
    except OSError:
        pass        # another user's process
    return True


def _seen(path):
    """Whether anything is at `path`, a link that leads nowhere too; None where a folder on the
    way refuses the look, so that it is not known."""
    try:
        os.lstat(path)
    except PermissionError:
        return None
    except (OSError, ValueError):
        return False
    return True


def sweep(root, live, note=None, made=None):
    """The names removed from `root`: each gate id `live()` does not hold, and each `pid-<n>`
    whose process is gone. `live` gives the ids queued or running, and is called once the
    folders are listed, so a job that starts meanwhile keeps its own. Before them goes, by the
    same rule, each ref that this state root has a record of, whether or not its folder is there
    (P4-8). Where neither the root nor its records are there no checkout was made, so nothing
    is opened, asked or said, whatever is in the place of the cache's folders. Where a folder
    refuses the look at either, that look says nothing, and `made()` says whether checkouts are
    made here: only then is the place opened, and what is met there now is the answer, one line
    for a refusal and none where nothing is."""
    def names(opened):
        try:
            fd = opened(root)
        except FileNotFoundError:
            return []
        try:
            return sorted(os.listdir(fd))
        finally:
            os.close(fd)

    there, kept = _seen(root), _seen(root + ".refs")
    if not there and None in (there, kept) and (made is None or not made()):
        there, kept = False, bool(kept)
    if there is False and kept is False:
        return []
    why = _bad_root(root) if there is not False else ""
    if why and _seen(root) is False:
        there, why = False, ""  # the folder that refused was opened since, and nothing is there
    if not why:
        try:
            folders = names(_open_below) if there is not False else []
            refs = names(_records) if kept is not False else []
            if there is False and not refs:
                return []
            ids = set(live())
        except land.Red:
            raise
        except Exception as err:
            why = "%s: %s" % (root, str(err) or type(err).__name__)
    if why:
        _tell(note, "checkout: not swept: " + why)
        return []

    def over(name):
        pid = PID_NAME.fullmatch(name)
        return not _runs(pid.group(1)) if pid else GATE_ID.fullmatch(name) and name not in ids

    for name in filter(over, refs):
        _unhold(root, name, note)
    return [name for name in folders if over(name) and _remove_folder(root, name, note)]


# ---- the environment (section 4) -------------------------------------------------------------

def makefile_names(tree):
    """The names a tracked Makefile of `tree` takes from its caller, by `?=`, `ifdef`, `ifndef`
    or `origin` (F6); a name a Makefile computes is not read."""
    env = environment(os.environ, None, ())
    real, names = os.path.realpath(tree), set()
    for path in _must(tree, "ls-files", "-z", env=env).split("\0"):
        if not _MAKEFILE.fullmatch(os.path.basename(path)):
            continue
        full = os.path.realpath(os.path.join(real, path))
        if not _inside(full, real) or not os.path.isfile(full):
            continue
        with open(full, encoding="utf-8", errors="surrogateescape") as fh:
            text = fh.read().replace("\\\n", " ")
        for form in _TAKEN:
            names.update(n for n in form.findall(text) if "$" not in n)
    return names


def _inside(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _within(checkouts):
    """A test of a path: whether it lies in one of `checkouts`, by its text, its real path or
    the identity of a folder above it (so another spelling of its case is the same folder)."""
    tops, ids = set(), set()
    for top in checkouts:
        tops.update((os.path.normpath(top), os.path.realpath(top)))
        try:
            st = os.stat(top)
        except OSError:
            continue
        ids.add((st.st_dev, st.st_ino))

    def test(path):
        real = os.path.realpath(path)
        if any(_inside(p, top) for p in (os.path.normpath(path), real) for top in tops):
            return True
        while ids:
            try:
                st = os.stat(real)
                if (st.st_dev, st.st_ino) in ids:
                    return True
            except OSError:
                pass
            if os.path.dirname(real) == real:
                break
            real = os.path.dirname(real)
        return False

    return test


def _barrier_pairs(barrier):
    """The complete pairs of `barrier`, in the numeric order of their numbers."""
    found = (_KEY.fullmatch(name) for name in barrier or ())
    nums = sorted((m.group(1) for m in found if m), key=lambda n: (len(n), n))
    return [(barrier["GIT_CONFIG_KEY_" + n], barrier["GIT_CONFIG_VALUE_" + n])
            for n in nums if "GIT_CONFIG_VALUE_" + n in barrier]


def environment(env, barrier, checkouts, tree=None, drop=(), attr_source=None, note=None):
    """The environment of a check or a scan, a new mapping; `env` is never written.

    `barrier` holds the push barrier's pairs as their reader gives them (session's
    `land.barrier_pairs`): kept in order, from 0, `PAIRS` after them. `checkouts` are the folders
    of the repository's own checkouts: a variable whose value is a path in one, or a list that
    holds one, goes, its name in the log; `PATH` loses such an entry, an empty one and a relative
    one. `tree` is where the commands run: `PWD`, and the Makefiles whose names go. `drop` is
    `gate.check_drop`. `attr_source`, the empty tree's id, is given for a scan alone."""
    within = _within(checkouts)
    taken = set(DROPPED)
    if tree is not None:
        taken |= makefile_names(tree) - set(NEVER_A_MAKEFILES)
    out, lost = {}, []
    for name, value in env.items():
        if name == JOB_MARK or name in GRANT:
            out[name] = value
        elif name.startswith(DROPPED_STARTS) or name in taken \
                or any(fnmatch.fnmatchcase(name, p) for p in drop):
            continue
        elif name == "PATH":
            kept = [p for p in value.split(os.pathsep) if os.path.isabs(p) and not within(p)]
            if kept:
                out[name] = os.pathsep.join(kept)
        elif name in MACHINE or name.startswith(MACHINE_STARTS):
            out[name] = value
        elif any(os.path.isabs(p) and within(p) for p in [value] + value.split(os.pathsep)):
            lost.append(name if name.isprintable() else ascii(name))
        else:
            out[name] = value
    if lost:
        (note or _say)("checkout: dropped from the environment, a path in a checkout of this "
                       "repository: " + ", ".join(sorted(lost)))
    out.update(SET)
    pairs = _barrier_pairs(barrier) + list(PAIRS)
    for n, (key, value) in enumerate(pairs):
        out["GIT_CONFIG_KEY_%d" % n], out["GIT_CONFIG_VALUE_%d" % n] = key, value
    out["GIT_CONFIG_COUNT"] = str(len(pairs))
    if attr_source is not None:
        out["GIT_ATTR_SOURCE"] = attr_source
    if tree is not None:
        out["PWD"] = os.path.realpath(tree)
    return out


# ---- the virtualenvs (section 5) -------------------------------------------------------------

def digest(folder):
    """16 hex digits over the path, the size and the modification time of each file below
    `folder`, a link counted as a file and never followed (F14)."""
    rows = []

    def gone(err):      # a name that went between two reads differs from the next digest
        if not isinstance(err, FileNotFoundError):
            raise err
        rows.append(b"gone\0" + os.fsencode(err.filename or ""))

    for top, dirs, names in os.walk(folder, onerror=gone):
        for name in names + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            path = os.path.join(top, name)
            try:
                st = os.lstat(path)
            except FileNotFoundError as err:
                gone(err)
                continue
            rows.append(b"%s\0%d\0%d" % (os.fsencode(os.path.relpath(path, folder)),
                                         st.st_size, st.st_mtime_ns))
    h = hashlib.sha256()
    for row in sorted(rows):
        h.update(b"%d\0%s" % (len(row), row))
    return h.hexdigest()[:16]


def _cp(source, target):
    """The copy, copy-on-write where the volume can, links and times kept: (exit, its last
    line). macOS's own `cp`, since another one on `PATH` has no `-c`."""
    argv = ("/bin/cp", "-cRp") if sys.platform == "darwin" else ("cp", "-Rp", "--reflink=auto")
    p = subprocess.run(argv + (source, target), stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    err = os.fsdecode(p.stderr).strip().splitlines()
    return p.returncode, err[-1] if err else ""


def _reaches(source):
    """A test of a link: whether a write through it may change a file of the folder `source`. It
    does where it leads into `source`, to a folder above it, or to a file that has another name
    in it; each told by device and inode, however it is spelled."""
    into, above, files = _within([source]), set(), []
    for top in (source, "/System/Volumes/Data" + source):   # the second: macOS's other name of it
        try:
            if not os.path.samefile(top, source):
                continue
        except OSError:
            continue
        while True:
            st = os.stat(top)
            above.add((st.st_dev, st.st_ino))
            if os.path.dirname(top) == top:
                break
            top = os.path.dirname(top)

    def in_source(st):
        if not files:       # read once, and only for a target with more than one name
            files.append(set())
            for top, _, names in os.walk(source):
                for name in names:
                    try:
                        one = os.lstat(os.path.join(top, name))
                    except OSError:
                        continue
                    files[0].add((one.st_dev, one.st_ino))
        return (st.st_dev, st.st_ino) in files[0]

    def test(path):
        if into(path):
            return True
        try:
            st = os.stat(path)
        except OSError:
            return False
        if stat.S_ISDIR(st.st_mode):
            return (st.st_dev, st.st_ino) in above
        return st.st_nlink > 1 and in_source(st)

    return test


_QUOTED = re.compile(r"""(['"])(/[^'"\n]*)\1""")


def _named_paths(path, name):
    """The paths a virtualenv's text file `name` at `path` leads to (P4-6): a `.pth` file's path
    lines and each absolute path quoted in its `import` lines, which `site` runs; an
    `.egg-link`'s first line; an editable `direct_url.json`'s `file:` URL; and each absolute path
    quoted in an `__editable__*` finder. [] for any other file."""
    import json
    from urllib.parse import unquote, urlsplit
    if not (name.endswith((".pth", ".egg-link")) or name == "direct_url.json"
            or name.startswith("__editable__")):
        return []
    with open(path, "rb") as fh:
        body = fh.read().decode("utf-8", "surrogateescape")
    here = os.path.dirname(path)
    if name.endswith(".pth"):
        lines = [ln for ln in body.splitlines() if ln.strip() and not ln.startswith("#")]
        runs = [ln for ln in lines if ln.startswith(("import ", "import\t"))]
        return [os.path.join(here, ln.strip()) for ln in lines if ln not in runs] \
            + [m.group(2) for ln in runs for m in _QUOTED.finditer(ln)]
    if name.endswith(".egg-link"):
        first = body.splitlines()[:1]
        return [os.path.join(here, first[0].strip())] if first and first[0].strip() else []
    if name == "direct_url.json":
        try:
            doc = json.loads(body)
        except ValueError:
            return []
        info = doc.get("dir_info") if isinstance(doc, dict) else None
        url = doc.get("url") if isinstance(doc, dict) else None
        if isinstance(info, dict) and info.get("editable") is True and isinstance(url, str) \
                and urlsplit(url).scheme == "file":
            return [unquote(urlsplit(url).path)]
        return []
    return [m.group(2) for m in _QUOTED.finditer(body)]


def _leads_back(target, checkouts):
    """P4-6: `CheckoutError` naming the first text file of the copy `target` that leads into one
    of `checkouts`, the source repository's own."""
    within = _within(checkouts)
    for top, dirs, names in os.walk(target):
        dirs.sort()
        for name in sorted(names):
            path = os.path.join(top, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            try:
                led = [p for p in _named_paths(path, name) if within(p)]
            except OSError as err:
                raise CheckoutError(1, "%s cannot be read: %s" % (path, err))
            if led:
                raise CheckoutError(1, "%s leads into a checkout of the repository, %s: a copy "
                                       "would run the source's code" % (path, led[0]))


def _names_a_checkout(path, within):
    """Whether the file `path` is one whose first line, `#!...`, names a path in a checkout."""
    try:
        with open(path, "rb") as fh:
            first = fh.readline(4096)
    except OSError:
        return False
    if not first.startswith(b"#!"):
        return False
    words = os.fsdecode(first[2:]).split()
    return any(os.path.isabs(w) and within(w) for w in words)


def _cut_loose(source, target, opened, checkouts=()):
    """Make the copy its own: a link that leads into the source leads into the copy, and no
    `bin/pip*` is left, whose first line names the source's interpreter, nor any other file of
    `bin` whose first line names a path in one of `checkouts` (P4-6). A link to a folder
    outside the copy is an error, whatever the folder holds (P2-5), and so is one to a file
    through which a write still reaches the source. `opened(*parts)` gives a descriptor of a
    folder of the copy: what goes or is replaced is named relative to one."""
    def parts(folder, top):
        rel = os.path.relpath(folder, top)
        return [] if rel == "." else rel.split("/")

    links = []
    for top, dirs, names in os.walk(target):
        for name in dirs + names:
            path = os.path.join(top, name)
            if not os.path.islink(path):
                continue
            links.append(path)
            head, tail = os.path.split(os.path.join(top, os.readlink(path)).rstrip("/"))
            leads = os.path.normpath(os.path.join(os.path.realpath(head), tail))
            if _inside(leads, source):
                here = opened(*parts(top, target))
                try:
                    os.unlink(name, dir_fd=here)
                    own = os.path.join(target, os.path.relpath(leads, source))
                    os.symlink(os.path.normpath(own), name, dir_fd=here)
                finally:
                    os.close(here)
    bin_, whole = (os.path.realpath(p) for p in (os.path.join(target, "bin"), target))
    if not _inside(bin_, whole):
        raise CheckoutError(1, "%s: its bin is a link out of it" % source)
    if os.path.isdir(bin_):
        here, within = opened(*parts(bin_, whole)), _within(checkouts)
        try:
            for name in os.listdir(here):
                path = os.path.join(bin_, name)
                if name.startswith("pip") or not os.path.islink(path) \
                        and os.path.isfile(path) and _names_a_checkout(path, within):
                    os.unlink(name, dir_fd=here)
        finally:
            os.close(here)
    reaches, own = _reaches(source), _within([target])
    for path in links:
        if os.path.isdir(path) and not own(os.path.realpath(path)):
            raise CheckoutError(1, "%s: its link %s leads to a folder outside it"
                                % (source, os.path.relpath(path, target)))
        if os.path.lexists(path) and reaches(path):
            raise CheckoutError(1, "%s: its link %s still leads into it"
                                % (source, os.path.relpath(path, target)))


def copy_venv(source, target, clear, opened, checkouts=()):
    """Copy the folder `source` to `target`, which is not there: the source's digest, read
    before and after; `opened` is `_cut_loose`'s. Where the two differ, `clear()` removes the
    copy and one more is made; where they differ again, an error. `checkouts` are the source
    repository's: a text file of the copy that leads into one is an error (P4-6)."""
    source = os.path.realpath(source)
    before = digest(source)
    for _ in range(2):
        code, why = _cp(source, target)
        after = digest(source)
        if after == before:
            if code != 0:
                raise CheckoutError(1, "the copy of %s exit %d: %s" % (source, code, why))
            _cut_loose(source, target, opened, checkouts)
            _leads_back(target, checkouts)
            return before
        before = after
        if os.path.lexists(target):
            clear()
    raise CheckoutError(1, "%s changed while it was copied, twice" % source)


def _parent_there(base, name):
    """Whether `name` is a relative path whose parent folders are there in `base`, no link."""
    if not isinstance(name, str) or not name or "\0" in name or "\\" in name \
            or any(p in ("", ".", "..") for p in name.split("/")):
        return False
    cur = base
    for part in name.split("/")[:-1]:
        cur = os.path.join(cur, part)
        if os.path.islink(cur) or not os.path.isdir(cur):
            return False
    return True


def _ignored(tree, name, env):
    """Whether the commit ignores a virtualenv at `name`. A file in it is asked for: a rule that
    ends in `/` names a folder, and none is there."""
    return _git(tree, "check-ignore", "-q", "--", name + "/pyvenv.cfg", env=env)[0] == 0


def copy_venvs(main_checkout, tree, names, env, clear, opened, note=None, checkouts=()):
    """Copy each of `names`, `gate.check_links`, from the main checkout's folder into `tree`, out
    of which `clear(name)` removes one and `opened(name, *parts)` opens a folder of one:
    {name: digest}. One that is absent there, is already in the tree, or that the commit does
    not ignore is not copied, and the log says so; none is made."""
    say, out = note or _say, {}
    for name in names:
        why = ""
        if not _parent_there(tree, name):
            why = "parent folder absent in the checkout"
        elif os.path.lexists(os.path.join(tree, name)):
            why = "already in the checkout"
        elif main_checkout is None or not os.path.isdir(os.path.join(main_checkout, name)):
            why = "absent in the main checkout"
        elif not _ignored(tree, name, env):
            why = "not ignored by the commit"
        if why:
            say("checkout: %s not copied: %s" % (name, why))
            continue
        out[name] = copy_venv(os.path.join(main_checkout, name), os.path.join(tree, name),
                              functools.partial(clear, name), functools.partial(opened, name),
                              checkouts)
    return out


def digests(tree, names, held=(), env=None):
    """{name: digest} of what `make` would copy now of `names` into a checkout of the commit that
    the worktree `tree` has out: what a record's `venvs` are compared with. A name of `held`, the
    record's own, was copied at this very commit, so only the main checkout is asked for it. A
    builder's link at another name hides whether the commit ignores it: it counts as copied, so
    the record is refused, never taken."""
    genv, out = environment(os.environ if env is None else env, None, ()), {}
    top = _worktrees(tree, genv)[0]
    for name in names:
        if top is None or not _parent_there(tree, name) \
                or not os.path.isdir(os.path.join(top, name)):
            continue
        if name in held or os.path.islink(os.path.join(tree, name)) \
                or not _git(tree, "ls-files", "--", name, env=genv)[1] \
                and _ignored(tree, name, genv):
            out[name] = digest(os.path.realpath(os.path.join(top, name)))
    return out


# ---- the checkout (section 3) ------------------------------------------------------------------

def _worktrees(source, env):
    """(the main checkout, None for a bare repository; every checkout) of the repository."""
    blocks = [b.split("\0") for b in
              _git(source, "worktree", "list", "--porcelain", "-z", env=env)[1].split("\0\0")
              if b]
    lists = [(b[0][len("worktree "):], "bare" in b) for b in blocks]
    return (lists[0][0] if lists and not lists[0][1] else None,
            [path for path, bare in lists if not bare])


def environment_now(tree, env, barrier, drop=()):
    """`Checkout.environment` as a checkout of the commit that the worktree `tree` has out would
    give it now, `PWD` aside, with none made and no line said."""
    checkouts = _worktrees(tree, environment(env, None, ()))[1]
    return environment(env, barrier, checkouts, tree, drop, note=lambda text: None)


def _proof_identity(repo, tree, registration):
    """Observe the gate's own linked checkout, without opening its working pointer.
    The caller supplies the registration lookup. The private paths must be stable
    during each observation.
    """
    def directory(path):
        info = os.lstat(path)
        if not stat.S_ISDIR(info.st_mode):
            raise CheckoutError(1, "missing checkout directory: " + path)
        return info.st_dev, info.st_ino, info.st_uid

    try:
        common, working = directory(repo), directory(tree)
        pointer = os.lstat(os.path.join(tree, ".git"))
        if not stat.S_ISREG(pointer.st_mode):
            raise CheckoutError(1, "expected a regular checkout pointer")
        metadata, top = registration(repo, tree)
        if top != tree:
            raise CheckoutError(1, "unexpected registered working directory")
        return (metadata, top, common, working, directory(metadata),
                pointer.st_dev, pointer.st_ino, pointer.st_uid, pointer.st_size,
                pointer.st_mtime_ns, pointer.st_ctime_ns)
    except (OSError, ValueError) as err:
        raise CheckoutError(1, "cannot verify checkout registration: %s" % err) from err


class Checkout:
    """A checkout that was made: `root`, `name`, `path` (its folder), `repo`, `tree`, `sha`,
    `main` (the pinned commit), `common` (the source's common directory), `checkouts` (the
    source's own), `empty_tree` (its id in the repository's object format) and `venvs`
    ({name: digest})."""

    def __init__(self, root, name, source, sha, main, note=None):
        self.root, self.name, self.sha, self.main = root, name, sha, main
        self.path = os.path.join(root, name)
        self.repo, self.tree = os.path.join(self.path, "repo.git"), os.path.join(self.path, "tree")
        self.common, self.checkouts = source["common"], source["checkouts"]
        self.empty_tree, self.venvs, self._note = None, {}, note
        self.shallow = ("false", None)      # as `make` leaves it: `_fill` reads it again
        self._registration = self._identity = None

    def proof_args(self):
        """Check the original registration afresh before a proof observation."""
        if self._registration is None:
            return ()
        current = _proof_identity(self.repo, self.tree, self._registration)
        if current != self._identity:
            raise CheckoutError(1, "checkout registration or working pointer changed")
        return NAMED + current[0], "--work-tree=" + self.tree

    def revision(self, rev, env):
        """A revision for the check record. An unreadable revision proves nothing."""
        code, out, _ = _git(self.tree, *self.proof_args(), "rev-parse", "-q", "--verify", rev,
                            env=land.git_env(env))
        return out if not code and out else None

    def environment(self, env, barrier, drop=(), scan=False):
        """`environment` of a check here, or of a scan with `scan`."""
        return environment(env, barrier, self.checkouts, self.tree, drop,
                           self.empty_tree if scan else None, self._note)

    def changed(self, *, starting=False):
        """What is no longer as `make` left it, a line each, [] where nothing is: HEAD at `sha`,
        main at `main`, each tracked file and the index as HEAD has them, no untracked file but one
        that a `.gitignore` here names (never `.git/info/exclude`, nor a file of the user's), and no
        index entry marked so that git hides its change, and the repository shallow as `make` left
        it: a shallow file narrows what a range reads, and no `status` says it. No folder here is
        the user's, so an untracked `.venv` counts too. What cannot be read is a line as well,
        never nothing. A registration failure before the check starts (`starting`)
        stops the check instead of recording an unclean result."""
        try:
            selected = self.proof_args()
        except CheckoutError as err:
            if starting:
                raise
            return ["cannot be read: %s" % err]
        env, out = environment(os.environ, None, ()), []

        def ask(*args, ok=(0,)):
            code, said, err = _git(self.tree, *selected, *args, env=env)
            if code not in ok:
                raise CheckoutError(1, "git %s exit %d: %s" % (args[0], code, err))
            return code, said.splitlines()

        try:
            for name, want in (("HEAD", self.sha), ("refs/heads/main", self.main)):
                code, now, _ = _git(self.tree, *selected, "rev-parse", "-q", "--verify",
                                    name + "^{commit}", env=env)
                if code != 0 or now != want:
                    out.append("%s is %s, not %s" % (name, now if code == 0 else "unreadable",
                                                     want))
            if ask("diff", "--quiet", "--no-ext-diff", "--no-textconv",
                   "--ignore-submodules=none", "HEAD", ok=(0, 1))[0]:
                out.append("differs from HEAD:")
            out += ask("--no-optional-locks", "status", "--porcelain", "--untracked-files=no",
                       "--ignore-submodules=none")[1]
            out += ["?? " + ln for ln in
                    ask("ls-files", "--others", "--exclude-per-directory=.gitignore")[1]]
            out += ["marked in the index: " + ln for ln in ask("ls-files", "-v")[1]
                    if ln[:1] == "S" or ln[:1].islower()]
            now = self.shallow_now(env, selected)
            if now != self.shallow:
                out.append("shallow is %s, not %s as made" % (_shallow_said(now),
                                                             _shallow_said(self.shallow)))
        except (CheckoutError, OSError, ValueError) as err:
            out.append("cannot be read: %s" % err)
        return out

    def shallow_now(self, env, selected=None):
        """(git's answer, in the checkout, to whether the repository is shallow; the bytes of
        the repository's `shallow` file, None where there is none). Raises `CheckoutError` or
        `OSError` where either cannot be read."""
        if selected is None:
            selected = self.proof_args()
        code, said, err = _git(self.tree, *selected, "rev-parse", "--is-shallow-repository", env=env)
        if code != 0:
            raise CheckoutError(1, "git rev-parse exit %d: %s" % (code, err))
        try:
            with open(os.path.join(self.repo, "shallow"), "rb") as fh:
                return said, fh.read()
        except FileNotFoundError:
            return said, None

    def remove(self):
        return remove(self.root, self.name, self._note)


def _shallow_said(state):
    said, data = state
    return "%s (%s)" % (said, "no shallow file" if data is None else
                        "a shallow file of %d lines" % len(data.splitlines()))


def _read_source(source, sha, main, env):
    """Step 1: what the source is, or the refusal. Nothing is written."""
    def ask(*args):
        return _git(source, *args, env=env)

    try:
        code, common, err = ask("rev-parse", "--path-format=absolute", "--git-common-dir")
    except OSError as gone:
        code, err = 1, str(gone)
    if code != 0:
        raise CheckoutError(2, "no repository at %s: %s" %
                            (source, land.enclosed_bare_error(source, err)))
    common = os.path.realpath(common)
    if isinstance(source, land.CheckoutCommon):
        if common != source or not source.matches():
            raise CheckoutError(2, "the checkout's common directory changed: " + source)
        common = source
    shallow, _, fmt = ask("rev-parse", "--is-shallow-repository",
                          "--show-object-format")[1].partition("\n")
    if shallow != "false":
        raise CheckoutError(2, "%s is shallow: fetch its whole history (git fetch --unshallow)"
                            % source)
    objects = os.path.realpath(os.path.join(common, "objects"))
    code, promisors, _ = ask("config", "--type=bool", "--get-regexp", r"^remote\..*\.promisor$")
    pack = os.path.join(objects, "pack")
    if code not in (0, 1) or any(ln.endswith(" true") for ln in promisors.splitlines()) \
            or ask("config", "--get", "extensions.partialClone")[0] != 1 \
            or os.path.isdir(pack) and any(n.endswith(".promisor") for n in os.listdir(pack)):
        raise CheckoutError(2, "%s is a partial clone: its missing objects cannot be borrowed"
                            % source)
    if "\n" in objects:
        raise CheckoutError(2, "%r: a path with a line break is none git's alternates can hold"
                            % objects)
    for commit, what in ((sha, "commit"), (main, "main's commit")):
        # The whole id, never a ref's name, an abbreviation or a tag that peels to a commit.
        if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit) \
                or ask("rev-parse", "-q", "--verify", commit + "^{commit}")[1] != commit:
            raise CheckoutError(2, "%s %s is not in %s" % (what, commit, source))
    main_checkout, checkouts = _worktrees(source, env)
    return {"common": common, "objects": objects, "format": fmt,
            "tree": ask("rev-parse", "-q", "--verify", sha + "^{tree}")[1],
            "main_checkout": main_checkout, "checkouts": checkouts}


def make(source, sha, main, state, gid=None, links=None, note=None, env=None, *, registration=None):
    """The `Checkout` of `sha`, with main pinned at `main`, made from the repository that the
    folder `source` is in, under the gate whose state root is `state`. `links(tree)` gives the
    names of the virtualenvs to copy, read from the checkout's own files. The caller removes it.
    Optional registration(repo, tree) returns the registered Git directory and working
    top for proof reads or raises CheckoutError. A cut during creation removes the folder."""
    held = os.environ if env is None else env
    genv = environment(held, None, ())
    read = _read_source(source, sha, main, genv)
    made = Checkout(root_for(state, held), folder_name(gid), read, sha, main, note)
    if os.path.lexists(made.path):
        raise CheckoutError(2, made.path + " is there already")
    top = _git(source, "rev-parse", "--show-toplevel", env=genv)     # none in a bare repository
    if _within(read["checkouts"] + [top[1]] * (top[0] == 0))(made.root):
        raise CheckoutError(2, "%s is inside a checkout of %s: set XDG_CACHE_HOME outside it"
                            % (made.root, source))
    _make_root(made.root)
    try:
        here = _open_below(made.root)
        try:
            os.mkdir(made.name, 0o700, dir_fd=here)
        finally:
            os.close(here)
    except FileExistsError:
        raise CheckoutError(2, made.path + " is there already")
    except OSError as err:
        raise CheckoutError(1, str(err))
    try:
        at("folder")
        _fill(made, read, links, genv, note)
        if registration is not None:
            made._identity = _proof_identity(made.repo, made.tree, registration)
            made._registration = registration
    except BaseException as err:
        made.remove()
        if isinstance(err, OSError):
            raise CheckoutError(1, str(err))
        raise
    return made


def _fill(made, read, links, env, note):
    """Steps 2 to 5, in the folder `make` made."""
    _must(made.path, "init", "-q", "--bare", "--template=", "--initial-branch=main",
          "--object-format=" + read["format"], made.repo, env=env)
    at("repository")
    info = _open_below(made.root, made.name, "repo.git", "objects", "info")     # `init` made it
    try:
        fd = os.open("alternates", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o666,
                     dir_fd=info)
    finally:
        os.close(info)
    with open(fd, "wb") as fh:
        fh.write(os.fsencode(read["objects"]) + b"\n")
    _hold(made, env)        # P4-8: a `gc` in the source cannot take the sha now
    at("objects")
    # A bare repository is named: under `safe.bareRepository=explicit` git finds none by folder,
    # and `hash-object` then gives SHA-1's id whatever the format.
    at_ = NAMED + made.repo
    _must(made.repo, at_, "update-ref", "refs/heads/main", made.main, env=env)
    made.empty_tree = _must(made.repo, at_, "hash-object", "-t", "tree", "--stdin", env=env)
    at("main")
    _must(made.repo, at_, "worktree", "add", "-q", "--detach", made.tree, made.sha, env=env)
    at("worktree")
    if _must(made.tree, "rev-parse", "--verify", "HEAD", env=env) != made.sha:
        raise CheckoutError(1, "the checkout's HEAD is not " + made.sha)
    if _must(made.tree, "rev-parse", "--verify", "HEAD^{tree}", env=env) != read["tree"]:
        raise CheckoutError(1, "the checkout's tree is not that of " + made.sha)
    if _must(made.tree, "ls-files", "-z", "--others", env=env):
        raise CheckoutError(1, "an untracked file is in the checkout")
    at("confirmed")
    made.shallow = made.shallow_now(env)
    if links is not None:
        def clear(name):
            _rmtree(made.root, [made.name, "tree"] + name.split("/"))

        def opened(name, *parts):
            return _open_below(made.root, made.name, "tree", *name.split("/"), *parts)

        made.venvs = copy_venvs(read["main_checkout"], made.tree, links(made.tree), env, clear,
                                opened, note, read["checkouts"])
    at("virtualenvs")
