"""Run each child in its own process group with one deadline for output and exit."""

import os
import selectors
import signal
import subprocess
import time


def start(argv, *, binary=False, stderr=subprocess.PIPE, **kwargs):
    options = {} if binary else dict(text=True, encoding="utf-8", errors="replace")
    return subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=stderr,
                            start_new_session=True, **options, **kwargs)


def stop(child: subprocess.Popen) -> None:
    """Never wait for EOF from a writer that left the child's group."""
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except OSError:
        pass
    for pipe in (child.stdin, child.stdout, child.stderr):
        if pipe is not None:
            pipe.close()
    child.wait()


def collect(child, timeout):
    try:
        out, err = child.communicate(timeout=timeout)
    except BaseException:
        stop(child)
        raise
    return child.returncode, out, err


def read_output(argv, timeout: float, *, limit: int, prefix: bool = False,
                **kwargs) -> tuple[int, bytes]:
    """Discard stderr. Close at the prefix limit or reject a longer complete reply."""
    if limit < 0:
        raise ValueError("negative output limit")
    data = bytearray()
    child = start(argv, binary=True, stdin=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL, **kwargs)
    try:
        deadline = time.monotonic() + timeout
        with child.stdout, selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            while not prefix or len(data) < limit:
                left = deadline - time.monotonic()
                if left <= 0 or not selector.select(left):
                    raise subprocess.TimeoutExpired(argv, timeout)
                size = min(65536, limit - len(data) + (0 if prefix else 1))
                chunk = os.read(child.stdout.fileno(), size)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > limit:
                    raise ValueError("child output exceeds byte limit")
        code = child.wait(timeout=max(0, deadline - time.monotonic()))
    except BaseException:
        stop(child)
        raise
    return code, bytes(data)
