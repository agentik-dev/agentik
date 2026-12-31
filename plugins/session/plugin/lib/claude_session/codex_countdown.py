"""Disposable supervisor observations for Codex's displayed thread. No restart decisions."""

from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

from . import hooks, resolver, store
from .resume import home

HOLDS = ("stop file", "restart cap", "another turn", "unreadable record")
FRESH = 6   # Three missed supervisor polls invalidate the display.


def _path(state, thread):
    if isinstance(thread, str) and re.fullmatch(r"[A-Za-z0-9-]{8,80}", thread):
        return Path(state) / "codex-countdown" / (thread + ".json")


class Notice:
    def __init__(self, state, name, cwd):
        self.state, self.name, self.cwd = state, name, cwd
        self.path = None

    def clear(self):
        if self.path is not None:
            try:
                self.path.unlink(missing_ok=True)
                self.path = None
            except OSError:
                pass  # Expiry and generation checks still apply.

    def show(self, thread, gen, start, now, deadline, hold=None):
        self.path = _path(self.state, thread)
        if self.path is None:
            return
        try:
            doc = dict(thread=thread, chain=self.name, gen=gen, cwd=os.path.realpath(self.cwd),
                       started=start, at=now, deadline=deadline, hold=hold)
            store._write_private(self.path, json.dumps(doc) + "\n")
        except (OSError, ValueError):
            self.clear()


def _notice(env, thread, cwd, now):
    """Ignore unknown, expired and foreign state, including a previous generation."""
    state = resolver.state_dir(env)
    path = _path(state, thread)
    if path is None or not cwd or not os.path.isabs(cwd):
        return None
    doc = hooks._i3_read_bounded_json(path, unique=True)
    folder = home(state, doc.get("chain"))
    if not folder or doc.get("thread") != thread or doc.get("cwd") != cwd:
        return None
    gen, hold = doc.get("gen"), doc.get("hold")
    start, at, deadline = (doc.get(k) for k in ("started", "at", "deadline"))
    if (type(gen) is not int or gen < 1
            or not all(type(t) in (int, float) for t in (start, at, deadline))
            or not (0 < start <= at <= now <= at + FRESH)
            or not start <= deadline <= at + resolver.RESPAWN_MAX):
        return None
    launch = hooks._i3_read_bounded_json(folder / "launch.json", unique=True)
    if (type(launch.get("gen")) is not int or launch["gen"] != gen
            or launch.get("cwd") != doc["cwd"] or type(launch.get("started")) not in (int, float)
            or launch["started"] != start):
        return None
    if hold is not None and hold not in HOLDS:
        return None
    return doc


def observation(env, thread, cwd, now):
    """Expose only a current supervisor sample and its matching pre-tool stamp."""
    from . import codex_hooks

    # The listing reads many records. Compare the recorded cwd literally and
    # never walk a path named by a transcript to resolve a possible alias.
    doc = _notice(env, thread, cwd, now)
    if doc is None or doc["gen"] >= 2**63:
        return None
    stamp = {}
    if env.get("HOME"):
        path = codex_hooks.stamp_path(dict(env, CODEX_THREAD_ID=thread))
        stamp = hooks._i3_read_bounded_json(path, unique=True)
    at = stamp.get("at")
    matches = (stamp.get("thread_id") == thread and stamp.get("chain") == doc["chain"]
               and stamp.get("generation") == str(doc["gen"]) and stamp.get("pre_tool") is True
               and type(at) in (int, float) and doc["started"] <= at <= doc["at"])
    return {"generation": doc["gen"], "guard_at": at if matches else None,
            "at": doc["at"], "hold": doc.get("hold")}


def current(env, thread, cwd, now):
    """Format the current supervisor sample for this thread's footer."""
    if not cwd or not os.path.isabs(cwd):
        return None
    doc = _notice(env, thread, os.path.realpath(cwd), now)
    if doc is None:
        return None
    hold, deadline = doc.get("hold"), doc["deadline"]
    if hold in HOLDS:
        return f"respawn held: {hold}", "yellow"
    if deadline < now:
        return "respawn pending", "yellow"
    n = math.ceil(deadline - now)
    hours, rest = divmod(n, 3600)
    minutes, seconds = divmod(rest, 60)
    clock = f"{hours}:{minutes:02}" if hours else str(minutes)
    return f"respawn in {clock}:{seconds:02}", "red" if n <= 10 else "yellow"
