"""Run a tool in a separate process group with a deadline and bounded capture."""

from __future__ import annotations

import os
import selectors
import signal
import subprocess
import time
from contextlib import suppress
from dataclasses import dataclass
from typing import Mapping, Sequence

REAP = 1


@dataclass(frozen=True)
class Result:
    code: int
    stdout: bytes
    stderr: bytes
    out_cut: bool
    err_cut: bool

    def text(self) -> tuple[int, str, str]:
        return (self.code, self.stdout.decode("utf-8", "replace"),
                self.stderr.decode("utf-8", "replace"))


def run(argv: Sequence[str], env: Mapping[str, str], wall: float, cap: int, *,
        cwd: str | None = None, capture_stderr: bool = True, end_group: bool = False) -> Result:
    """Drain both pipes, keeping one extra byte to detect overflow. A detached
    writer may outlive the group, so never wait for EOF after the deadline."""
    out, err = bytearray(), bytearray()
    child = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE if capture_stderr else subprocess.DEVNULL,
                             start_new_session=True)
    finished = False
    try:
        deadline = time.monotonic() + wall
        with selectors.DefaultSelector() as reader:
            for pipe, data in ((child.stdout, out), (child.stderr, err)):
                if pipe is not None:
                    reader.register(pipe, selectors.EVENT_READ, data)
            while reader.get_map():
                left = deadline - time.monotonic()
                if left <= 0:
                    raise subprocess.TimeoutExpired(argv, wall)
                for key, _ in reader.select(left):
                    block = os.read(key.fd, 65536)
                    if not block:
                        reader.unregister(key.fd)
                    else:
                        key.data.extend(block[:cap + 1 - len(key.data)])
        code = child.wait(timeout=max(0, deadline - time.monotonic()))
        finished = True
    finally:
        # Review must end even silent descendants before its after-hash.
        if end_group or not finished:
            with suppress(OSError):
                os.killpg(child.pid, signal.SIGKILL)
        for pipe in (child.stdout, child.stderr):
            if pipe is not None:
                with suppress(OSError):
                    pipe.close()
        if not finished:
            with suppress(subprocess.TimeoutExpired):
                child.wait(timeout=REAP)
    return Result(code, bytes(out[:cap]), bytes(err[:cap]), len(out) > cap, len(err) > cap)
