"""Bound the life of a child even when a descendant keeps its pipes open."""

import contextlib
import os
import signal
import subprocess

REAP_TIMEOUT = 1


def communicate(child: subprocess.Popen, timeout: float):
    """The caller must start the child in a new session with stdin closed."""
    try:
        return child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(child.pid, signal.SIGKILL)
        # No output is returned on timeout. Close both pipes without waiting
        # for EOF from writers that may have left the process group.
        for pipe in (child.stdout, child.stderr):
            if pipe is not None:
                pipe.close()
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(timeout=REAP_TIMEOUT)
        raise
