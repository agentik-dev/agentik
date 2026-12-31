"""Optional local Headroom warnings for human-readable Session output."""

import json
import os
import stat
import sys
import time
from contextlib import ExitStack
from pathlib import Path

_MAC = sys.platform == "darwin"
_FEED = Path("Library/Application Support/Headroom/alerts.json")
_LABELS = {
    "disk_low": "Low disk space",
    "ramdisk_high": "RAM disk crowded",
    "memory_pressure": "Memory pressure",
    "process_high": "Large process",
    "java_high": "Large JVM footprint",
    "go_high": "Large Go cache volume",
    "thermal": "Thermal pressure",
}


def _read(path):
    # Pin each directory as we go. O_NOFOLLOW alone protects only the last component.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with ExitStack() as stack:
        parent = None
        for part in path.parts[:-1]:
            parent = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent)
            stack.callback(os.close, parent)
        fd = os.open(path.name, flags, dir_fd=parent)
        stack.callback(os.close, fd)
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
                or st.st_mode & 0o077 or not 0 < st.st_size <= 1024):
            return None
        raw = os.read(fd, 1024)
        if len(raw) != st.st_size:
            return None
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def with_warning(line, env):
    """Append fixed text only for a recent, complete alert from this user."""
    if not _MAC or not env.get("HOME"):
        return line
    try:
        home = Path(env["HOME"])
        if not home.is_absolute() or ".." in home.parts:
            return line
        doc = _read(home / _FEED)
        if (not isinstance(doc, dict) or doc.keys() != {"schema", "at", "alerts"}
                or type(doc["schema"]) is not int or doc["schema"] != 1
                or type(doc["at"]) is not int or not 0 <= time.time() - doc["at"] <= 90):
            return line
        alerts = doc["alerts"]
        if (not isinstance(alerts, list) or not 0 < len(alerts) <= len(_LABELS)
                or any(not isinstance(code, str) or code not in _LABELS for code in alerts)
                or len(set(alerts)) != len(alerts)):
            return line
        suffix = f" +{len(alerts) - 1}" if len(alerts) > 1 else ""
        return f"{line} · Headroom · {_LABELS[alerts[0]]}{suffix}"
    except (OSError, ValueError, RecursionError, OverflowError):
        return line
