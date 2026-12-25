"""Keep the Mac awake only while a session or queue wait is active."""
import os
import subprocess
import sys
from contextlib import contextmanager

from agentik_term import term

_EXIT_ALT_SCREEN = "\x1b[?1049l"


@contextmanager
def awake(enabled=True):
    proc = None
    if enabled and sys.platform == "darwin":
        # -w also releases the assertion if this process is killed.
        proc = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        yield
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def restore_screen():
    if os.isatty(1):
        try:
            seq = (_EXIT_ALT_SCREEN + term.SHOW_CURSOR + term.RESET).encode("ascii")
            os.write(1, seq)
        except OSError:
            pass
