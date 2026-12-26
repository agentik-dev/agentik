"""Git selection for the state store's one repository identity read.

This lookup has no independently registered common directory. Keep Git's checkout
discovery, including separate metadata and linked worktrees. Its answer identifies
a store row only and cannot authorize another Git operation.
"""
import os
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


def _enclosed(root, real):
    for path in {os.path.abspath(root), real}:
        while path != os.path.dirname(path):
            path = os.path.dirname(path)
            if _has(path, ".git") or _shape(path):
                return True
    return False


def identity_read(root, env, timeout):
    """Run the sole common-directory read. Name a standalone bare source only
    after checking ownership ourselves, since --git-dir bypasses Git's check."""
    deadline = time.monotonic() + timeout
    base = os.environ if env is None else env
    run_env = {k: v for k, v in base.items() if k not in GIT_LOCATION_VARS}
    run_env["LC_ALL"] = "C"
    cmd = ["git", "--no-optional-locks", "-C", root, "--no-lazy-fetch",
           "-c", "safe.bareRepository=explicit", "-c", "core.fsmonitor=false",
           "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false",
           "-c", "log.showSignature=false"]
    real = os.path.realpath(root)
    # A checkout's own .git directory stays under Git's discovery and ownership
    # checks. Never take a linked worktree's commondir as a standalone source.
    if (os.path.basename(real).casefold() != ".git" and _shape(real)
            and not _has(real, ".git") and not _has(real, "commondir")):
        if os.lstat(real).st_uid != os.getuid():
            raise PermissionError("the repository is owned by another user")
        if _enclosed(root, real):
            raise PermissionError("an enclosing repository prevents using this bare source")
        cmd.append("--git-dir=" + real)
    cmd.extend(("rev-parse", "--git-common-dir"))
    left = deadline - time.monotonic()
    if left <= 0:
        raise subprocess.TimeoutExpired(cmd, timeout)
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=run_env, timeout=left)
