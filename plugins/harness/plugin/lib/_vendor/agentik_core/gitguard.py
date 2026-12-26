"""Git selection for the state store's one repository identity read.

This lookup has no independently registered common directory. Keep Git's checkout
discovery, including separate metadata and linked worktrees. Its answer identifies
a store row only and cannot authorize another Git operation.
"""
import os
import stat
import subprocess
import time


GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                     "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
                     "GIT_NAMESPACE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                     "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE", "GIT_ATTR_SOURCE")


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
    cmd = ["git", "--no-optional-locks", "-C", cwd, "--no-lazy-fetch",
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
