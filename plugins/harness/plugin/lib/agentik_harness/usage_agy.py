"""Antigravity usage override, cached reading and explicit refresh."""

import json
import os
import shutil
import subprocess
import time
from typing import Optional

from .io_util import atomic_write_json
from .state import state_dir


def read_agy_usage(refresh=False, ttl_seconds=180, env=None, now=None, *, cache_only=False) -> tuple[Optional[object], str]:
    """Return parsed `agy usage --json` snapshot, cached under state_dir for `ttl_seconds`."""
    env = os.environ if env is None else env
    now = time.time() if now is None else float(now)

    override = env.get("AGENTIK_AGY_USAGE_JSON")
    if override:
        # an override that does not parse is no figure, never a raise (qa2-harness-sanitization R5)
        try:
            if os.path.isfile(override):
                with open(override, encoding="utf-8") as fh:
                    return json.load(fh), "override"
            return json.loads(override), "override"
        except (OSError, ValueError, RecursionError):
            return None, "unreadable"

    sdir = state_dir(env)
    cache_path = os.path.join(sdir, "agy-usage.json")
    if not refresh and os.path.isfile(cache_path):
        try:
            age = now - os.path.getmtime(cache_path)
            if age <= ttl_seconds:
                with open(cache_path, encoding="utf-8") as fh:
                    return json.load(fh), "cache"
        except (OSError, ValueError, RecursionError):
            pass

    if cache_only:
        return None, "unavailable"

    search_path = env.get("PATH", "")
    home_bin = os.path.join(env.get("HOME") or os.path.expanduser("~"), ".local", "bin")
    full_path = "%s:%s" % (search_path, home_bin) if search_path else home_bin
    agy_bin = env.get("AGY_BIN") or shutil.which("agy", path=full_path)
    if not agy_bin:
        return None, "unavailable"

    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            env=dict(env),
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            try:
                os.makedirs(sdir, exist_ok=True)
                atomic_write_json(cache_path, data, durable=False)
            except OSError:
                pass
            return data, "live"
    except (OSError, subprocess.TimeoutExpired, ValueError, RecursionError):
        pass

    if os.path.isfile(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as fh:
                return json.load(fh), "stale-cache"
        except (OSError, ValueError, RecursionError):
            pass
    return None, "unavailable"
