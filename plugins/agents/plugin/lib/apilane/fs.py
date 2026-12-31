"""Publish complete private records for the API lane."""
import os
import secrets
from typing import Optional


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
