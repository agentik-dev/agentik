"""Advisory exclusion between local supervisors sharing a physical checkout.

Lock the directory itself, without creating files in it. Other processes, older
launchers and hosts that outlive a dead supervisor can still write.
"""
import errno
import fcntl
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

_HEAD = re.compile(rb"ref:\s*refs/|[0-9a-fA-F]{40}")


class Unavailable(Exception):
    """No supervisor should start a child after this refusal."""


def _named(folder):
    """The folder as a refusal names it, absolute where that can be known."""
    try:
        return repr(os.path.abspath(folder))
    except OSError:
        return repr(str(folder))


def _read(path, limit):
    """A regular file's first bytes, links followed, never waiting on a pipe."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not a regular file")
        return os.read(fd, limit)
    finally:
        os.close(fd)


def _is_repository(metadata):
    """Whether git takes the folder for a repository: its HEAD is a link into refs/, a
    reference or an object name, and its common folder has objects and refs."""
    try:
        head = metadata / "HEAD"
        if head.is_symlink():
            if not os.readlink(head).startswith("refs/"):
                return False
        elif not _HEAD.match(_read(head, 256)):
            return False
        common = metadata
        try:
            common /= os.fsdecode(_read(metadata / "commondir", 8192).rstrip(b"\r\n"))
        except FileNotFoundError:
            pass
        return all(os.access(common / name, os.X_OK) for name in ("objects", "refs"))
    except (OSError, ValueError):
        return False


def _root(cwd):
    """The top of the checkout that git finds from `cwd`, or `cwd` itself where it finds none."""
    physical = Path(cwd).resolve(strict=True)
    for folder in (physical, *physical.parents):
        # The lock protects the directory containing the marker. Never lock
        # common metadata, which would serialize independent linked worktrees.
        marker = folder / ".git"
        try:
            mode = marker.stat().st_mode
            if stat.S_ISDIR(mode):
                # As git does, pass over a folder of that name that is no repository.
                if _is_repository(marker):
                    return folder
                continue
            if not stat.S_ISREG(mode):
                raise Unavailable(f"cannot verify the checkout metadata in {_named(folder)}")
            line = _read(marker, 8193)
        except (FileNotFoundError, NotADirectoryError):     # a dangling link among them
            continue
        except OSError as exc:
            raise Unavailable(f"cannot read the checkout metadata in {_named(folder)}") from exc
        if not line.startswith(b"gitdir: ") or len(line) > 8192 or b"\0" in line:
            raise Unavailable(f"invalid checkout marker in {_named(folder)}")
        if not _is_repository(folder / os.fsdecode(line[8:].rstrip(b"\r\n"))):
            raise Unavailable(f"the checkout marker in {_named(folder)} names no repository")
        return folder
    return physical


@contextmanager
def hold(cwd):
    """Hold one non-inheritable descriptor across starts, rotations and cleanup."""
    fd, root = None, cwd
    try:
        try:
            root = _root(cwd)
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not os.path.samestat(os.fstat(fd), _root(cwd).stat()):
                raise Unavailable(f"the checkout {_named(root)} changed while acquiring its lock")
        except BlockingIOError as exc:
            raise Unavailable(f"checkout {_named(root)} already locked. "
                              "Use a separate worktree or stop its writer") from exc
        except (OSError, RuntimeError) as exc:
            why = getattr(exc, "strerror", None) or type(exc).__name__
            raise Unavailable(f"cannot verify or lock the checkout {_named(root)} ({why}). "
                              "Check its path and Git metadata") from exc
        yield
    finally:
        if fd is not None:
            os.close(fd)
