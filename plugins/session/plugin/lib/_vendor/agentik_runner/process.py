"""agentik_runner.process: the launcher's process layer.

Whether stdin and stdout are a terminal, a process's start time as `ps` says it, a
child's exit status as a shell reports it, and `ProcessEffects`: the clock, the child,
the signals sent to it, the terminal's modes and the launcher's lines, behind one seam
a test replaces.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid

try:
    import termios
except ImportError:                                     # pragma: no cover  (not POSIX)
    termios = None


def on_tty() -> bool:
    """stdin and stdout are a terminal (§3.1's first refusal)."""
    return os.isatty(0) and os.isatty(1)


def _lstart(pid: int) -> float | None:
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True,
                           text=True, timeout=5, env={**os.environ, "LC_ALL": "C"})
        text = " ".join(r.stdout.split())
        if r.returncode != 0 or not text:
            return None
        return time.mktime(time.strptime(text, "%a %b %d %H:%M:%S %Y"))
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
        return None


def exit_status(rc: int | None) -> int | None:
    """A child's status as a shell reports it: a signal N is 128+N (ruling 8); None, a child
    not yet reaped, stays None. The one copy (F9): land calls it by this name, chain as
    `_status`, the name session's tests may patch on chain and the core never calls."""
    return None if rc is None else 128 - rc if rc < 0 else rc


_status = exit_status


class ProcessEffects:
    """Everything the launcher does to the world, behind one seam (packet S20 ruling 1):
    the clock, the child, the signals it sends, the terminal and its lines."""

    def now(self) -> float:
        return time.time()

    def monotonic(self) -> float:
        """A clock that does not go back: a call file's first sight (u1's fold)."""
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def uuid(self) -> str:
        return str(uuid.uuid4())

    def environ(self) -> dict:
        return dict(os.environ)

    def spawn(self, argv, env):
        # §3.7: the launcher's own process group and fds 0 to 2; no setsid, no pty.
        return subprocess.Popen(list(argv), env=env)

    def wait(self, proc, timeout: float) -> int | None:
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None

    def send(self, proc, sig: int) -> None:
        try:
            os.kill(proc.pid, sig)
        except ProcessLookupError:
            pass

    def say(self, line: str) -> None:
        print(line, file=sys.stderr, flush=True)

    def tty_save(self):
        try:
            return termios.tcgetattr(0) if termios else None
        except (OSError, termios.error):
            return None

    def tty_restore(self, attrs) -> None:
        if attrs is None or termios is None:   # nothing saved, or no terminal modes here (M3-N3)
            return
        try:
            termios.tcsetattr(0, termios.TCSADRAIN, attrs)
        except (OSError, termios.error):
            pass
