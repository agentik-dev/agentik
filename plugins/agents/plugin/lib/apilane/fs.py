"""Private record reads and writes for the API lane."""
import json
import os
import stat
import secrets
import sys
from typing import Optional


FANOUT_FOLDER = "fanouts"
LAUNCH_PY = "/usr/bin/python3"


def launch_python() -> str:
    """The launcher's interpreter, by its real path: the system's, else this one."""
    if os.path.isfile(LAUNCH_PY) and os.access(LAUNCH_PY, os.X_OK):
        return os.path.realpath(LAUNCH_PY)
    return os.path.realpath(sys.executable)


def write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        count = os.write(fd, view)
        if count <= 0:
            raise OSError("record write made no progress")
        view = view[count:]


def staging_path(path: str) -> str:
    return os.path.join(os.path.dirname(path), ".tmp." + secrets.token_hex(16))


def atomic_write(path: str, data: bytes, *, sync: bool = True,
                 dir_fd: Optional[int] = None) -> None:
    """Publish a complete 0600 file in its own directory, optionally relative to an open folder."""
    tmp = staging_path(path)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=dir_fd)
    try:
        try:
            os.fchmod(fd, 0o600)
            write_all(fd, data)
            if sync:
                os.fsync(fd)
        finally:
            os.close(fd)
        if dir_fd is None:
            os.replace(tmp, path)
        else:
            os.replace(tmp, path, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dir_fd)
        except FileNotFoundError:
            pass
        raise


OWN_MAX = 64 * 1024 * 1024     # the most of a run folder's JSON file the reader takes


def own_bytes(path, limit=OWN_MAX, tail=False):
    """A run folder's file as bytes (al25 review 1 B3): opened with no link followed and no wait
    on a FIFO, read only where `fstat` says a regular file; one past `limit` bytes is None, or with
    `tail` its last `limit` bytes. On any fault, None."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (OSError, TypeError, ValueError):
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or (st.st_size > limit and not tail):
            return None     # n201: a hard link is no file of the run's own
        if tail and st.st_size > limit:
            os.lseek(fd, st.st_size - limit, os.SEEK_SET)
        chunks, left = [], limit + 1
        while left > 0:
            chunk = os.read(fd, min(left, 1 << 20))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        raw = b"".join(chunks)
        if len(raw) > limit:
            return raw[-limit:] if tail else None
        return raw
    except OSError:
        return None
    finally:
        os.close(fd)


def read_own(path, limit=OWN_MAX):
    """A JSON object in a run folder the helper writes (review 2 notes 2, 3): opened with no
    link followed and no wait on a FIFO, read only where `fstat` says a regular file of at most
    `limit` bytes; else, or on any fault, None."""
    raw = own_bytes(path, limit)
    if raw is None:
        return None
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None
