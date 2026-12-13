"""A process's start time, so a recycled pid is never read as alive.

One implementation on every platform: `ps -o lstart= -p <pid>`, which macOS and Linux
both answer, in the C locale and under TZ=UTC so the text compares whatever zone the caller or
the machine is in (packet al7, R6). The time is to the second.
"""
import os
import subprocess
import time

_PS = next((p for p in ("/bin/ps", "/usr/bin/ps") if os.access(p, os.X_OK)), "ps")


def _ps(pid):
    """(exit code, text) of `ps -o lstart= -p <pid>`, its text's spaces made single, or None where
    `ps` did not run or timed out."""
    try:
        out = subprocess.run([_PS, "-o", "lstart=", "-p", str(pid)],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             env={"PATH": "/bin:/usr/bin", "LC_ALL": "C", "TZ": "UTC"},
                             universal_newlines=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.returncode, " ".join(out.stdout.split())


def started(pid):
    """The process's start time as `ps` prints it, or None when there is no such process."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    got = _ps(pid)
    if got is None or got[0] != 0 or not got[1]:
        return None
    return got[1]


def presence(pid):
    """n418: "absent" where `ps` ran and named no process at `pid` (exit 1, nothing printed; or a
    pid no process can have), "present" where it printed a start time that parses, else "failed"
    (`ps` did not run, timed out, or answered in any other way)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return "absent"
    if pid <= 0:
        return "absent"
    got = _ps(pid)
    if got == (1, ""):
        return "absent"
    try:
        if got[0] == 0:
            time.strptime(got[1], "%a %b %d %H:%M:%S %Y")
            return "present"
    except (TypeError, ValueError):
        pass
    return "failed"


def alive(pid, started_at):
    """True only when `pid` lives and started at `started_at`."""
    if not started_at:
        return False
    now = started(pid)
    return now is not None and now == " ".join(str(started_at).split())
