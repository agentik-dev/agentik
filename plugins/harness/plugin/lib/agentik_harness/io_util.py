"""Atomic replacement of local state, with a private file beside the destination."""

import json
import os
import tempfile
from contextlib import suppress
from typing import Optional


def atomic_write_text(path: str, text: str, *, mode: Optional[int] = None, durable: bool = True) -> None:
    folder = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".agentik-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            fd = -1
            stream.write(text)
            stream.flush()
            if mode is not None:
                os.fchmod(stream.fileno(), mode)
            if durable:
                os.fsync(stream.fileno())
        os.replace(tmp, path)
    except BaseException:
        if fd >= 0:
            with suppress(OSError):
                os.close(fd)
        with suppress(OSError):
            os.unlink(tmp)
        raise


def new_file_mode() -> int:
    """The mode open() gives a new file: 0666 less the process umask."""
    mask = os.umask(0o022)
    os.umask(mask)
    return 0o666 & ~mask


def atomic_write_json(path: str, data, *, durable: bool = True, **options) -> None:
    atomic_write_text(path, json.dumps(data, **options), durable=durable)
