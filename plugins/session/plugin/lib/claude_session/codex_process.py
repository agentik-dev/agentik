"""Keep the Mac awake only while a session or queue wait is active."""
import os
import subprocess
import sys
from contextlib import contextmanager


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
            os.write(1, b"\x1b[?1049l\x1b[?25h\x1b[0m")
        except OSError:
            pass
