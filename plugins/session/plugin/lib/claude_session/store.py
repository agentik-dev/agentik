"""Private file writes for the tool's state, and a read that never waits."""

from __future__ import annotations

import errno
import json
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


SMALL = 65536


def small_json(path: Path) -> dict | None:
    """A regular file of at most SMALL bytes holding a JSON object, else None; never blocks
    on a FIFO and never raises."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        raw = read_up_to(fd, SMALL + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(raw) > SMALL:
        return None
    try:
        d = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return d if isinstance(d, dict) else None


def write_private(path: Path, text: str) -> None:
    """Write atomically through the same operation older callers and tests use."""
    _write_private(path, text)


def _write_private(path: Path, text: str) -> None:
    write_private_if(path, text, lambda: True)


def write_private_if(path: Path, text: str, ready) -> bool:
    """Atomic, 0600, same-directory temp. Never a truncate-then-stream. `ready()` is asked
    once the temp file is in place, just before the rename: any result but True discards the
    temp file, leaves `path` as it was and returns False."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        if ready() is not True:
            os.unlink(tmp)
            return False
        os.replace(tmp, path)
        return True
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
