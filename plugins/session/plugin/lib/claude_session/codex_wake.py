"""One conditional wake for each idle Codex turn, decided by the session's own prompt hook.

design/71 section 4. The Stop hook of a launch that opted in writes one marker, `idle-turn.json`
in the chain's folder, naming the thread and the turn that ended. Any submitted prompt takes the
marker. A wake names the marker it was offered for by a digest of the launch identity, the thread
and the turn, so it is accepted once, while the marker, the launch, its generation, the STOP files
and the handoff are all unchanged, and is refused before any model call otherwise. Acceptance is
one rename, `idle-turn.json` to `wake-accepted.json`; a refusal writes `wake-refused.json`. A
failure to read any input refuses a wake. Owner input always goes through.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from contextlib import suppress

from . import codex_chain, resolver, store
from .resume import home

PREFIX = "agentik wake: "
TAG = re.compile(r"\[agentik wake ([0-9a-f]{64})\]\Z")
LAUNCH_VAR = "AGENTIK_CODEX_LAUNCH"     # the launch identity the supervisor issued its child
LOCK_WAIT = 1.0                         # s: a Stop or owner input waits this long for the lock
IDLE = codex_chain.IDLE
ACCEPTED = "wake-accepted.json"
REFUSED = "wake-refused.json"
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_MAX = 4096
# Asks for nothing risky, since a hook that fails lets it through (section 4).
TEXT = ("Messages may be waiting for this session. Before anything else, check for a STOP, a "
        "handover or an owner hold, and keep it. Then read the inbox with `agentik session line "
        "inbox`. If there is nothing to do, end the turn.")


def launch_id(name, doc) -> str:
    """The identity of one launch of chain `name`, from its `launch.json`."""
    raw = json.dumps([name, doc.get("gen"), doc.get("started"), doc.get("cwd")])
    return hashlib.sha256(raw.encode()).hexdigest()


def where(env):
    """(chain name, its folder, generation) of the hook's own launch; ValueError if unknown."""
    name = env.get("AGENTIK_CHAIN") or env.get(codex_chain.CHAIN_VAR)
    folder = home(resolver.state_dir(env), name)
    gen = env.get("AGENTIK_CHAIN_GEN") or ""
    if not folder or env.get(codex_chain.CHAIN_VAR, name) != name or not gen.isdigit():
        raise ValueError("cannot identify this Codex chain")
    return name, folder, int(gen)


def current(folder, name, gen, cwd, state, issued):
    """The launch, only while it is the one `issued`, opted in, and nothing ends it."""
    doc = codex_chain._launch(folder, gen, cwd)
    if (doc.get("wake") is not True or type(doc.get("launched")) not in (int, float)
            or type(doc.get("started")) not in (int, float)):
        raise ValueError("this launch did not opt in to wakes")
    if issued != launch_id(name, doc):
        raise ValueError("this is not the launch that was issued")
    if "interrupting" in doc:
        raise ValueError("this launch has started its handoff")
    try:
        # A dangling link or any entry at all is a handoff written.
        codex_chain.handoff_path(folder, gen).lstat()
    except FileNotFoundError:
        pass
    else:
        raise ValueError("this launch has written its handoff")
    if codex_chain.stop_file(state, name, doc["launched"], strict=True):
        raise ValueError("a STOP file is present")
    return doc


def digest(name, launch, idle) -> str:
    raw = json.dumps([launch_id(name, launch), idle["thread"], idle["turn"]])
    return hashlib.sha256(raw.encode()).hexdigest()


def read_json(path):
    """A small regular file's JSON object; None where there is none; raises where it cannot be
    read, is a link, is too large or is not an object."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{path.name} is not a regular file")
        raw = store.read_up_to(fd, _MAX + 1)
    finally:
        os.close(fd)
    doc = json.loads(raw) if len(raw) <= _MAX else None
    if not isinstance(doc, dict):
        raise ValueError(f"cannot read {path.name}")
    return doc


def idle_turn(folder):
    """The marker, or None where no turn stands idle."""
    idle = read_json(folder / IDLE)
    if idle is not None and not all(isinstance(idle.get(k), str) and _ID.match(idle[k])
                                    for k in ("thread", "turn")):
        raise ValueError("cannot read the idle turn")
    return idle


def _helper(env, payload) -> bool:
    return bool(payload.get("agent_id")) or env.get("CLAUDE_SESSION_HELPER") == "1"


def ended(env, payload):
    """Stop: the turn is over and nothing asked it to continue. Writes the marker."""
    if _helper(env, payload):
        return
    idle = {"thread": payload.get("session_id"), "turn": payload.get("turn_id")}
    if not all(isinstance(v, str) and _ID.match(v) for v in idle.values()):
        return
    name, folder, gen = where(env)
    with codex_chain.transition(folder, LOCK_WAIT):
        current(folder, name, gen, payload.get("cwd") or os.getcwd(), resolver.state_dir(env),
                env.get(LAUNCH_VAR))
        store._write_private(folder / IDLE, json.dumps(idle))


def offer(state, name, gen, cwd, issued):
    """The supervisor's side: {thread, turn, digest, text} of the one wake the idle turn can
    accept, or None where no turn stands idle. Raises where the launch ends wakes."""
    folder = home(state, name)
    if not folder:
        raise ValueError("cannot identify this Codex chain")
    with codex_chain.transition(folder):
        launch = current(folder, name, gen, cwd, state, issued)
        idle = idle_turn(folder)
    if idle is None:
        return None
    tag = digest(name, launch, idle)
    return dict(idle, digest=tag, text=f"{PREFIX}{TEXT} [agentik wake {tag}]")


def _refuse(folder, tag, reason, turn):
    doc = {"digest": tag, "reason": reason, "at": time.time(),
           "turn": turn if isinstance(turn, str) and _ID.match(turn) else None}
    with suppress(OSError, ValueError):
        store._write_private(folder / REFUSED, json.dumps(doc))


def submitted(env, payload):
    """UserPromptSubmit, before any handler takes inbox lines: the reason a wake is refused, or
    None for a prompt that goes through. Any other prompt takes the marker."""
    text = payload.get("prompt") if isinstance(payload.get("prompt"), str) else ""
    tag = TAG.search(text) if text.startswith(PREFIX) else None
    if tag is None and _helper(env, payload):
        return None                     # a helper's own prompt is not this session's turn
    folder = None
    try:
        name, folder, gen = where(env)
        if tag is None:
            # Owner input: wait up to LOCK_WAIT for the lock, then go through regardless.
            if folder.is_dir():
                with suppress(OSError, ValueError), codex_chain.transition(folder, LOCK_WAIT):
                    (folder / IDLE).unlink(missing_ok=True)
            return None
        if _helper(env, payload):
            raise ValueError("a helper cannot take a wake")
        with codex_chain.transition(folder):
            launch = current(folder, name, gen, payload.get("cwd") or os.getcwd(),
                             resolver.state_dir(env), env.get(LAUNCH_VAR))
            idle = idle_turn(folder)
            if (idle is None or idle["thread"] != payload.get("session_id")
                    or digest(name, launch, idle) != tag[1]):
                raise ValueError("the idle turn it was offered for has passed")
            # One step spends the marker and records the acceptance: a second copy finds none.
            os.rename(folder / IDLE, folder / ACCEPTED)
            return None
    except (OSError, ValueError, RecursionError) as exc:
        if tag is None:
            return None
        reason = str(exc) or type(exc).__name__
        if folder is not None:
            _refuse(folder, tag[1], reason, payload.get("turn_id"))
        return f"Stale wake skipped: {reason}"
