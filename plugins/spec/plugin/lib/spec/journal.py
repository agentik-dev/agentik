"""Serialize requirements updates and roll back failed single-write appends."""

import contextlib
import fcntl
import json
import os
import stat
from typing import Iterator

import reqlint


class Refusal(Exception):
    """A usage error or a place the intake cannot use: one line, exit 2."""

    def __init__(self, message, code="usage"):
        Exception.__init__(self, message)
        self.message, self.code = message, code


def lines(data: bytes):
    """Apply strict log framing before checking each record's fields."""
    try:
        yield from reqlint.log_objects(data, terminated=True)
    except reqlint.Usage as exc:
        raise Refusal(exc.message, exc.code) from exc


def shown(value) -> str:
    return reqlint.shown(value) if isinstance(value, str) else json.dumps(value)[:40]


@contextlib.contextmanager
def transaction(folder: str, *, dry: bool) -> Iterator[None]:
    """Lock requirements/ before reading a revision or comparing allocations.

    The directory already exists before the first intake. A refused or dry run
    must not create a key folder or log. Always take this lock before log locks.
    """
    if dry:
        yield
        return
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if not os.path.samestat(os.fstat(fd), os.stat(folder)):
            raise OSError("the requirements folder moved during the write")
        yield
    finally:
        os.close(fd)


def _open(path: str) -> tuple[int, bool]:
    """A failed creator can unlink its empty file while another writer waits."""
    flags = os.O_RDWR | os.O_APPEND | os.O_NONBLOCK
    while True:
        try:
            fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o666)
            made = True
        except FileExistsError:
            try:
                fd = os.open(path, flags)
            except FileNotFoundError:
                if os.path.islink(path):
                    raise
                continue
            made = False
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("the log is not a regular file")
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                current = os.stat(path)
            except FileNotFoundError:
                current = None
            if current is not None and os.path.samestat(os.fstat(fd), current):
                return fd, made
        except BaseException:
            os.close(fd)
            raise
        os.close(fd)


@contextlib.contextmanager
def held(path: str) -> Iterator[int]:
    """Hold the named inode through numbering, append, sync and any rollback."""
    fd, made = _open(path)
    try:
        yield fd
    finally:
        try:
            if made:
                with contextlib.suppress(OSError):
                    current = os.fstat(fd)
                    if current.st_size == 0 and os.path.samestat(current, os.lstat(path)):
                        os.unlink(path)
        finally:
            os.close(fd)


def append_to(fd: int, data: bytes) -> None:
    """Append whole lines to a descriptor locked by held()."""
    size = os.fstat(fd).st_size
    if size and os.pread(fd, 1, size - 1) != b"\n":
        raise OSError("the log's last line has no newline at its end")
    try:
        if os.write(fd, data) != len(data):
            raise OSError("the lines were written short")
        os.fsync(fd)
    except BaseException:
        os.ftruncate(fd, size)
        os.fsync(fd)
        raise


def append(path: str, data: bytes) -> None:
    with held(path) as fd:
        append_to(fd, data)
