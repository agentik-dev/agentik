"""Optional local reports from the successor. These never authorize a restart or a write."""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import stat
import time
from pathlib import Path

from . import store

EVENTS = ("acknowledged", "first_action", "stopped")


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _validate(events):
    if (not isinstance(events, dict) or not events or not events.keys() <= set(EVENTS)
            or ("first_action" in events and "acknowledged" not in events)
            or any(type(t) not in (int, float) or not 0 < t < 1e12 or not math.isfinite(t)
                   for t in events.values())):
        raise ValueError("invalid recovery events")
    times = [events[key] for key in EVENTS if key in events]
    if times != sorted(times):
        raise ValueError("invalid recovery events. Check the clock and successor reports")


def advice(stage):
    """Explain how to reconcile an interrupted launch without changing the charter action."""
    if stage.get("record"):
        return "Check the handoff and reconcile the successor's report with the selected action."
    if stage["stopped"]:
        return "The successor reported it stopped. Check its work and outstanding jobs before restarting."
    if stage["first_action"]:
        return "Inspect the successor's output and jobs. It reported starting work, so do not repeat the action."
    if stage["acknowledged"]:
        return "Check whether the successor already started work before acting on the acknowledged task."
    return "Verify which successor has the handoff before starting work. Acknowledgement is unknown."


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate recovery field")
    return obj


def _read(path, identity):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return {}
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("invalid recovery record")
        # A short read can end at a valid JSON prefix. Require EOF before
        # accepting a report, including one we are about to extend.
        raw = bytearray()
        while len(raw) <= 4096:
            chunk = os.read(fd, 4097 - len(raw))
            if not chunk:
                break
            raw.extend(chunk)
    finally:
        os.close(fd)
    if len(raw) > 4096:
        raise ValueError("oversized recovery record")
    data = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(data, dict) or data.get("handoff") != identity:
        raise ValueError("recovery record belongs to a different handoff")
    action = data.get("action")
    if not isinstance(action, str) or not re.fullmatch(r"[a-f0-9]{64}", action):
        raise ValueError("invalid recovery action")
    _validate(data.get("events"))
    return data


def observe(folder, data, action, event, env, cwd, *, recheck):
    """Only a successor of this exact checkpoint may report. A replay retains its first time."""
    generation = data["gen"] + 1
    path = folder / f"recovery-gen-{generation}.json"
    identity = _digest(data)
    if not event:
        try:
            record = _read(path, identity)
        except (OSError, ValueError, RecursionError):
            return {"record": "unverified"}
        finally:
            recheck()
        if record and record.get("action") != _digest(action):
            return {"record": "changed action"}
        return record.get("events", {})

    from . import codex_chain
    if (event not in EVENTS or env.get("AGENTIK_HOST") != "codex"
            or env.get("AGENTIK_CHAIN_GEN") != str(generation)):
        raise ValueError("record from the current Codex successor only")
    # Serialize reports separately from the launcher's long-lived chain lock.
    fd = os.open(folder / "recovery.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("invalid recovery lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = _read(path, identity)
        recheck()
        launch = codex_chain._launch(folder, generation, cwd)
        if (launch.get("incoming") is not True or launch.get("base") != data["commit_sha"]
                or launch.get("charter_dir") != str(Path(data["charter_path"]).parent)):
            raise ValueError("verify the current launch and incoming handoff")
        if not record:
            record = {"handoff": identity, "action": _digest(action), "events": {}}
        if record["action"] != _digest(action):
            raise ValueError("selected action changed. Inspect the handoff again")
        events = record["events"]
        if event not in events:
            if "stopped" in events:
                raise ValueError("the successor already reported a stop")
            if event == "first_action" and ("acknowledged" not in events or not action):
                raise ValueError("acknowledge the selected action before reporting work")
            events[event] = time.time()
            _validate(events)
            store._write_private(path, json.dumps(record) + "\n")
        return events
    finally:
        os.close(fd)
