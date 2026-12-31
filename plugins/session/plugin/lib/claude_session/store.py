"""Private file writes for the tool's state, and a read that never waits."""

from __future__ import annotations

import errno
import os
import stat
import tempfile
from pathlib import Path


def read_up_to(fd: int, limit: int) -> bytearray:
    """Read up to limit bytes or EOF. A short read can precede more data."""
    data = bytearray()
    while len(data) < limit:
        chunk = os.read(fd, limit - len(data))
        if not chunk:
            break
        data.extend(chunk)
    return data


def read_regular(path: Path) -> str:
    """`path.read_text()` of a regular file alone, opened without a wait; else OSError (lp3)."""
    with open(path, opener=lambda p, n: os.open(p, n | os.O_NONBLOCK)) as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(path))
        return f.read()


def _write_private(path: Path, text: str) -> None:
    """Atomic, 0600, same-directory temp. Never a truncate-then-stream."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
