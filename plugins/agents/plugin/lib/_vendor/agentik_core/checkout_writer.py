"""Advisory exclusion between local supervisors sharing a physical checkout.

Lock the directory itself, without creating files in it. Other processes, older
launchers and hosts that outlive a dead supervisor can still write.
"""
import fcntl
import os
import stat
from contextlib import contextmanager
from pathlib import Path


class Unavailable(Exception):
    """No supervisor should start a child after this refusal."""


def _root(cwd):
    physical = Path(cwd).resolve(strict=True)
    for folder in (physical, *physical.parents):
        try:
            mode = (folder / ".git").lstat().st_mode
        except FileNotFoundError:
            continue
        # The lock protects the directory containing the marker. Never lock
        # common metadata, which would serialize independent linked worktrees.
        marker = folder / ".git"
        if stat.S_ISDIR(mode):
            metadata = marker
        elif stat.S_ISREG(mode):
            fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise Unavailable("checkout marker changed")
                line = os.read(fd, 8193)
            finally:
                os.close(fd)
            if not line.startswith(b"gitdir: ") or len(line) > 8192 or b"\0" in line:
                raise Unavailable("invalid checkout marker")
            metadata = folder / os.fsdecode(line[8:].rstrip(b"\r\n"))
        else:
            raise Unavailable("cannot verify the checkout metadata")
        if not stat.S_ISREG((metadata / "HEAD").lstat().st_mode):
            raise Unavailable("cannot verify the checkout HEAD")
        return folder
    return physical


@contextmanager
def hold(cwd):
    """Hold one non-inheritable descriptor across starts, rotations and cleanup."""
    fd = None
    try:
        try:
            root = _root(cwd)
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not os.path.samestat(os.fstat(fd), _root(cwd).stat()):
                raise Unavailable("the checkout changed while acquiring its lock")
        except BlockingIOError as exc:
            raise Unavailable("checkout already locked. Use a separate worktree or stop its writer") from exc
        except (OSError, RuntimeError) as exc:
            raise Unavailable("cannot verify or lock the checkout. Check its path and Git metadata") from exc
        yield
    finally:
        if fd is not None:
            os.close(fd)
