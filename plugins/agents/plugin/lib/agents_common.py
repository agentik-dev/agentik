"""Shared status fields and entry-point helpers with no terminal or API lane dependency."""
import json
import os
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
FIELDS = ("id", "session_id", "agent_id", "parent", "lane", "model", "started", "elapsed_s",
          "turns", "context", "window", "cost_usd", "last_tool", "last_tool_at", "state", "what")


def plugin_version(here=None):
    """Read plugin version from plugin.json with zero network I/O."""
    base = here or _HERE
    candidates = (
        os.path.join(base, "plugin.json"),
        os.path.join(os.path.dirname(base), ".claude-plugin", "plugin.json"),
    )
    for path in candidates:
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
            ver = doc.get("version") if isinstance(doc, dict) else None
            if isinstance(ver, str) and ver:
                return ver
        except (OSError, ValueError):
            continue
    return "0.0.0-unknown"


def closed_pipe(run):
    """Run entry point, returning 141 on broken stdout pipe and handling closed fd 1."""
    try:
        try:
            return run()
        finally:
            if sys.stdout is not None:
                sys.stdout.flush()
    except BrokenPipeError:
        if sys.stdout is not None:
            target = sys.stdout.fileno()
            fd = os.open(os.devnull, os.O_WRONLY)
            if fd != target:
                try:
                    os.dup2(fd, target)
                finally:
                    os.close(fd)
        return 141
