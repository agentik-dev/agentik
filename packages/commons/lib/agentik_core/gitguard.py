"""The one git start's arguments and environment (design D1), and git selection from
independent registration or for a store identity read.

The store's identity lookup has no independently registered common directory.
It keeps Git's checkout discovery, including separate metadata and linked worktrees.
Its answer identifies a store row only and cannot authorize another Git operation.
"""
import os
import stat
import subprocess
import time


GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                     "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
                     "GIT_NAMESPACE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                     "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE", "GIT_ATTR_SOURCE")

# Design D1 (b). `safe.bareRepository=explicit` has git refuse a folder of a repository's shape
# found by discovery below a tree's top (way W1): no config of it is read. It does not refuse a
# `.git` file that names a planted folder (way W2), which needs the registered top (slice 3).
# The oldest git each needs: `-C` 1.8.5, `-c` 1.7.2, `safe.bareRepository` 2.38,
# `core.fsmonitor=false` as a boolean 2.36, `core.hooksPath` 2.9, `commit.gpgSign` 2.0,
# `log.showSignature` 2.10. An older git ignores a setting it does not know; it refuses a global
# option it does not know (129), so no start passes one newer than 2.38: `--no-lazy-fetch` (2.44)
# is the environment's `GIT_NO_LAZY_FETCH=1` instead (`git_env`), which an older git ignores.
GIT_READ_SETTINGS = ("safe.bareRepository=explicit", "core.fsmonitor=false",
                     "core.hooksPath=/dev/null", "commit.gpgSign=false", "log.showSignature=false")
# A commit written for the owner keeps the owner's signing and hooks.
GIT_OWNER_SETTINGS = ("safe.bareRepository=explicit", "core.fsmonitor=false",
                      "log.showSignature=false")


def git_argv(folder, args, owner=False):
    """The argument list of one git start: `-C folder` unless it is None, then D1 (b)'s
    settings, then `args`. `owner` is for a call that writes a commit for the owner.
    Starts nothing, so each caller keeps its own timeout, output and failure policy."""
    cmd = ["git"]
    if folder is not None:
        cmd += ["-C", os.fspath(folder)]
    for setting in GIT_OWNER_SETTINGS if owner else GIT_READ_SETTINGS:
        cmd += ["-c", setting]
    cmd.extend(args)
    return cmd


def git_env(env=None, keep=(), owner=False):
    """A copy of `env` (the process's where None) without `GIT_LOCATION_VARS`, but for the
    names in `keep`, which the caller sets on purpose. A name outside the list is refused.
    `GIT_NO_LAZY_FETCH=1` (git 2.44; an older git ignores it): a read asks no remote for a
    missing object in a partial clone. `owner`, for a call that writes for the owner (the
    commit, `worktree add`): it may fetch, as before, so the variable is the caller's own."""
    stray = set(keep) - set(GIT_LOCATION_VARS)
    if stray:
        raise ValueError("not a git location variable: " + ", ".join(sorted(stray)))
    base = os.environ if env is None else env
    out = {k: v for k, v in base.items() if k not in GIT_LOCATION_VARS or k in keep}
    if not owner:
        out["GIT_NO_LAZY_FETCH"] = "1"
    return out


def _has(folder, name):
    """Count broken links too. Propagate errors reading the ancestor chain."""
    try:
        os.lstat(os.path.join(folder, name))
    except FileNotFoundError:
        return False
    return True


def _shape(folder):
    return _has(folder, "HEAD") and (
        _has(folder, "commondir") or _has(folder, "objects") and _has(folder, "refs"))


def standalone_bare(folder):
    """Whether a caller that names `folder` with `--git-dir` (design D4) names the bare
    repository git itself would enter by the folder: its own shape, as `_shape` has it, with no
    `.git` entry there (a folder, a file or a broken link), no `commondir`, owned by this user
    (`--git-dir` passes over git's ownership check), and no checkout or repository above it, as
    `identity_read` judges. False where any of it cannot be read: the folder is then not named,
    and git refuses a planted one under `safe.bareRepository=explicit`."""
    try:
        real = os.path.realpath(folder)
        if not _shape(real) or _has(real, ".git") or _has(real, "commondir"):
            return False
        source = os.lstat(real)
        if source.st_uid != os.getuid():
            return False
        literal, enclosed = _context(folder, real, source)
    except (OSError, ValueError):
        return False
    return not (literal or enclosed)


class RegistrationRefused(Exception):
    """The registered paths do not identify one working checkout."""


def _registration_path(directory, name):
    """Git writes a path and a final newline. Relative paths start here."""
    path = os.path.join(directory, name)
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise RegistrationRefused("expected a regular " + name + " record")
    with open(path, "rb") as record:
        raw = record.read(65537)
    if len(raw) > 65536 or b"\0" in raw:
        raise RegistrationRefused("invalid " + name + " record")
    raw = raw.removesuffix(b"\n").removesuffix(b"\r")
    if not raw:
        raise RegistrationRefused("empty " + name + " record")
    return os.path.join(directory, os.fsdecode(raw))


def _directory_stat(path, entry):
    """Resolve a directory without letting the kernel follow a working symlink."""
    if entry is None or not stat.S_ISLNK(entry.st_mode):
        return os.stat(path)

    # Even lstat follows intermediate links, including one before a trailing
    # slash or dot. Inspect one component at a time, expanding other links
    # relative to their containing directory before processing any '..'.
    directory = os.sep
    pending = path.split(os.sep)[::-1]
    links = 0
    while pending:
        name = pending.pop()
        if not name:
            continue
        child = os.path.join(directory, name)
        info = os.lstat(child)
        if stat.S_ISDIR(info.st_mode):
            directory = child
            continue
        if not stat.S_ISLNK(info.st_mode):
            raise NotADirectoryError(child)
        if os.path.samestat(info, entry):
            raise RegistrationRefused("metadata path uses the checkout pointer")
        links += 1
        if links > 40:
            raise RegistrationRefused("too many links in registration path")
        target = os.readlink(child)
        if os.path.isabs(target):
            directory = os.sep
        pending.extend(reversed(target.split(os.sep)))
    return os.stat(directory)


def _backlink_matches(directory, top, working, entry):
    parent, leaf = os.path.split(_registration_path(directory, "gitdir"))
    try:
        if not os.path.samestat(_directory_stat(parent, entry), working):
            return False
    except (FileNotFoundError, NotADirectoryError):
        # A stale path elsewhere cannot identify this existing top.
        return False
    if leaf == ".git":
        return True
    # Accept a spelling alias only if this volume maps it to the same
    # entry. A hard link with a different name is ambiguous.
    if (entry is None or entry.st_nlink != 1 or leaf.lower() != ".git"
            or not os.path.samestat(os.lstat(os.path.join(top, leaf)), entry)):
        raise RegistrationRefused("invalid worktree backlink")
    return True


def _registered_directory(common, top):
    # Inspect the entry itself only. In a linked checkout even its target
    # can change independently of the registration.
    dot = os.path.join(top, ".git")
    try:
        entry = os.lstat(dot)
    except FileNotFoundError:
        entry = None

    source = _directory_stat(common, entry)
    working = os.stat(top)
    if (not stat.S_ISDIR(source.st_mode) or not stat.S_ISDIR(working.st_mode)
            or os.path.samestat(source, working)
            or _has(common, "commondir")
            or not stat.S_ISREG(os.lstat(os.path.join(common, "HEAD")).st_mode)
            or not all(stat.S_ISDIR(os.lstat(os.path.join(common, name)).st_mode)
                       for name in ("objects", "refs"))):
        raise RegistrationRefused("expected a working top and a common Git directory")

    selected = None
    if entry is not None and stat.S_ISDIR(entry.st_mode):
        if not os.path.samestat(entry, source):
            raise RegistrationRefused("the primary metadata directory differs")
        selected = dot

    if _has(common, "worktrees"):
        registrations = os.path.join(common, "worktrees")
        if not stat.S_ISDIR(os.lstat(registrations).st_mode):
            raise RegistrationRefused("expected a worktrees directory")
        for name in os.listdir(registrations):
            directory = os.path.join(registrations, name)
            if not stat.S_ISDIR(os.lstat(directory).st_mode):
                raise RegistrationRefused("expected a worktree registration directory")
            if not _backlink_matches(directory, top, working, entry):
                continue
            if selected is not None:
                raise RegistrationRefused("ambiguous checkout registration")
            shared = _registration_path(directory, "commondir")
            if (not os.path.samestat(_directory_stat(shared, entry), source)
                    or not stat.S_ISREG(os.lstat(os.path.join(directory, "HEAD")).st_mode)):
                raise RegistrationRefused("inconsistent worktree metadata")
            selected = directory
    if selected is None:
        raise RegistrationRefused("no registration for this working top")
    return selected


def registered_checkout(common, top):
    """Return (git_dir, work_tree) as filesystem strings or raise RegistrationRefused.

    The caller must independently know the registered absolute paths, including
    that top is a working checkout, and establish authorization separately.
    This checks their association only. A path from discovery or identity_read
    is insufficient. Separate primary metadata needs evidence outside this
    interface. A linked checkout needs only the common directory's records.
    """
    try:
        if common is None or top is None:
            raise RegistrationRefused("both registration paths are required")
        common, top = os.fsdecode(common), os.fsdecode(top)
        if not os.path.isabs(common) or not os.path.isabs(top):
            raise RegistrationRefused("registration paths must be absolute")
        return _registered_directory(common, top), top
    except (OSError, ValueError) as exc:
        raise RegistrationRefused("cannot read checkout registration") from exc


class IdentityRefused(Exception):
    """The supplied directory cannot be used as a repository identity."""


def _context(root, real, source):
    """Is this directory itself a .git entry? Is another repository above it?
    Compare entries on disk so case aliases follow the volume's rules."""
    literal = enclosed = False
    for path in {os.path.abspath(root), real}:
        while path != os.path.dirname(path):
            path = os.path.dirname(path)
            if _shape(path):
                enclosed = True
            try:
                dot = os.lstat(os.path.join(path, ".git"))
            except FileNotFoundError:
                continue
            if os.path.samestat(dot, source):
                literal = True
            else:
                enclosed = True
    return literal, enclosed


def _working_metadata(path):
    """Find the nearest .git on the physical path Git will walk. A gitfile or
    a private worktree directory can have a different common directory."""
    while True:
        dot = os.path.join(path, ".git")
        try:
            entry = os.lstat(dot)
        except FileNotFoundError:
            parent = os.path.dirname(path)
            if path == parent:
                return None
            path = parent
            continue
        if stat.S_ISDIR(entry.st_mode) and not _has(dot, "commondir"):
            return entry
        return None


def identity_read(root, env, timeout):
    """Return the one Git result, its working directory and, where known,
    the metadata entry the result must match. Name a standalone bare
    source only after checking ownership, since --git-dir bypasses Git's check."""
    deadline = time.monotonic() + timeout
    base = os.environ if env is None else env
    run_env = {k: v for k, v in base.items() if k not in GIT_LOCATION_VARS}
    run_env["LC_ALL"] = "C"
    # A git before 2.44 refuses `--no-lazy-fetch` (129) and ignores the variable.
    run_env["GIT_NO_LAZY_FETCH"] = "1"
    cwd = root
    expected = None
    selection = []
    real = os.path.realpath(root)
    check_bare = False
    if _shape(real) and not _has(real, ".git") and not _has(real, "commondir"):
        source = os.lstat(real)
        if source.st_uid != os.getuid():
            raise IdentityRefused("the repository is owned by another user")
        literal, enclosed = _context(root, real, source)
        if literal:
            # Git recognizes a case alias of .git from the parent but can refuse
            # discovery from inside the same directory when stored as .GIT.
            cwd = os.path.dirname(real)
            expected = source
            check_bare = enclosed
        elif enclosed:
            raise IdentityRefused("an enclosing repository prevents verifying this directory "
                                  "as a bare source or separate Git metadata. For separate "
                                  "metadata, use the working checkout")
        else:
            selection.append("--git-dir=" + real)
    else:
        expected = _working_metadata(real)
        if expected is not None:
            # The checkout's own .git does not count as an enclosing repository.
            _, check_bare = _context(root, real, expected)
    cmd = ["git", "--no-optional-locks", "-C", cwd,
           "-c", "safe.bareRepository=explicit", "-c", "core.fsmonitor=false",
           "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false",
           "-c", "log.showSignature=false", *selection, "rev-parse"]
    if check_bare:
        cmd.append("--is-bare-repository")
    cmd.append("--git-common-dir")
    left = deadline - time.monotonic()
    if left <= 0:
        raise subprocess.TimeoutExpired(cmd, timeout)
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=run_env, timeout=left)
    if check_bare and proc.returncode == 0:
        status, sep, path = proc.stdout.partition(b"\n")
        if status == b"true":
            raise IdentityRefused("an enclosing repository prevents using this bare source")
        if status != b"false" or not sep:
            raise IdentityRefused("git did not report whether the repository is bare")
        proc.stdout = path
    return proc, cwd, expected
