"""Shared state location and timestamp conversion for host usage and meters."""

import datetime
import os


def state_dir(env=None):
    env = os.environ if env is None else env
    xdg = env.get("XDG_STATE_HOME")
    if xdg:
        base = os.path.abspath(os.path.expanduser(xdg))
    else:
        home = env.get("HOME") or os.path.expanduser("~")
        base = os.path.join(os.path.abspath(home), ".local", "state")
    return os.path.join(base, "agentik-harness")


def parse_iso_epoch(ts):
    if not ts or not isinstance(ts, str):
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.timestamp()
    except (ValueError, OverflowError, OSError):
        return None
