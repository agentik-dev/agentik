"""Adapt Codex hook inputs and return only fields accepted by that event."""
from __future__ import annotations

import contextlib
import fcntl
import json
import math
import os
import re
import sys
import time
from pathlib import Path

from . import codex_chain, hooks, shown, store

HEADER = re.compile(r"\*\*\* (Add File|Update File|Delete File|Move to): (.*)")
STOPPED = "Unattended Codex launch stopped or unavailable"
EVENTS = ("SessionStart", "PreToolUse", "PostToolUse", "UserPromptSubmit",
          "SubagentStart", "SubagentStop", "Stop", "PreCompact")


def paths(patch):
    if not isinstance(patch, str) or "\x00" in patch:
        raise ValueError("missing patch text")
    lines = patch.splitlines()
    if len(lines) < 3 or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        raise ValueError("missing patch boundary or path")
    found, section, move = [], None, False
    for line in lines[1:-1]:
        m = HEADER.fullmatch(line)
        if m:
            kind, path = m.groups()
            if not path.strip() or path != path.strip() or (kind == "Move to" and not move):
                raise ValueError(f"invalid path or misplaced move: {line[:120]}")
            found.append(path)
            section = "Update File" if kind == "Move to" else kind
            move = kind == "Update File"
            continue
        move = False
        if section == "Add File" and line.startswith("+"):
            continue
        if section == "Update File":
            if line == "*** End of File":
                section = None
                continue
            if not line or line.startswith((" ", "+", "-", "@@ ")) or line == "@@":
                continue
        raise ValueError(f"unplaced patch line: {line[:120]}")
    return found


def calls(payload):
    name = payload.get("tool_name")
    data = payload.get("tool_input")
    cwd = Path(payload.get("cwd") or os.getcwd())
    if not cwd.is_absolute() or not isinstance(name, str) or not name:
        raise ValueError("invalid cwd or tool name")
    if name in ("apply_patch", "functions.apply_patch"):
        patch = data.get("command") if isinstance(data, dict) else data
        for path in paths(patch):
            # The session guard checks both the lexical path and its realpath.
            target = cwd / path
            target.resolve()
            yield dict(payload, tool_name="Write", tool_input={"file_path": str(target)})
    elif name in ("Bash", "exec_command", "functions.exec_command"):
        cmd = data.get("command", data.get("cmd"))
        folder = Path(data.get("workdir") or cwd)
        if not isinstance(cmd, str) or not cmd or not folder.is_absolute():
            raise ValueError("malformed shell command")
        yield dict(payload, cwd=str(folder), tool_name="Bash", tool_input={"command": cmd})
    elif name == "spawn_agent":
        msg = data.get("message") or ""
        yield dict(payload, tool_name="Agent", tool_input={
            "subagent_type": data.get("agent_type"), "model": data.get("model"),
            "prompt": msg, "description": msg.partition("\n")[0]})
    elif name in ("Write", "Edit", "MultiEdit", "NotebookEdit") or re.search(
            r"(?:patch|write_file|edit_file|delete_file|move_file)", name, re.I):
        raise ValueError(f"unrecognized edit: {name}")
    else:
        yield payload


def output(event, raw, context=""):
    out = {}
    if event == "PreCompact":
        if raw.get("decision") == "block":
            return {"continue": False, "stopReason": raw["reason"]}
        return {}
    if event in ("Stop", "SubagentStop"):
        return {k: raw[k] for k in ("decision", "reason") if k in raw}
    spec = raw.get("hookSpecificOutput") or {}
    kept = {}
    if event == "PreToolUse":
        if spec.get("permissionDecision") == "deny":
            kept.update(permissionDecision="deny",
                        permissionDecisionReason=spec.get("permissionDecisionReason") or "Denied")
        if raw.get("systemMessage"):
            out["systemMessage"] = raw["systemMessage"]
        if spec.get("permissionDecision") == "ask":
            context = "\n".join(filter(None, (context, spec.get("permissionDecisionReason"))))
    content = "\n".join(filter(None, (context, spec.get("additionalContext"))))
    if content and event != "PostToolUse":
        kept["additionalContext"] = content
    if kept:
        out["hookSpecificOutput"] = dict(kept, hookEventName=event)
    return out


def stamp_path(env):
    sid = env.get("CODEX_THREAD_ID") or ""
    if not hooks._SID.fullmatch(sid):
        raise ValueError("no valid Codex thread id")
    return Path(env["HOME"]) / ".local/state/agentik/guards" / f"codex-{sid}.json"


def observed(env):
    try:
        stamp = hooks._regular_json(stamp_path(env), unique=True)
        if (stamp.get("thread_id") == env["CODEX_THREAD_ID"]
                and type(stamp.get("at")) in (int, float) and math.isfinite(stamp["at"])
                and 0 < stamp["at"] <= time.time()):
            return stamp
    except (OSError, ValueError, KeyError, OverflowError):
        pass
    return {}


def _can_release_work(env, cwd):
    """R5: the unattended work goes out only for this chain's current unattended launch, in
    this checkout, with no handoff of its generation begun and no stop since the chain's
    first start. Any doubt, a stop state that cannot be read among them, withholds it."""
    from . import resolver
    name = env.get(codex_chain.CHAIN_VAR)
    if not name or name != env.get("AGENTIK_CHAIN"):
        return False
    try:
        state = resolver.state_dir(env)
        folder = codex_chain.home(state, name)
        if not folder:
            return False
        launch = hooks._i3_read_bounded_json(folder / "launch.json", unique=True)
        gen, start, launched = (launch.get(k) for k in ("gen", "started", "launched"))
        if ("interrupting" in launch or launch.get("unattended") is not True
                or launch.get("cwd") != os.path.realpath(cwd)
                or type(gen) is not int or gen < 1 or str(gen) != env.get("AGENTIK_CHAIN_GEN")
                or not all(type(t) in (int, float) for t in (launched, start))
                or not 0 < launched <= start <= time.time()):
            return False
        try:
            # A dangling link or any entry at all is a handoff begun.
            codex_chain.handoff_path(folder, gen).lstat()
        except FileNotFoundError:
            pass
        else:
            return False
        return not codex_chain.stop_file(state, name, launched, strict=True)
    except (OSError, ValueError, RuntimeError):
        return False


@contextlib.contextmanager
def _claim_observation(path):
    """R6: one first-observation writer per thread at a time; a second raises
    BlockingIOError and never waits."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(str(path) + ".lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _opted_in(env, payload) -> bool:
    """Whether this hook's launch opted in to wakes, whatever the key says now; False where
    that cannot be read."""
    from . import codex_wake
    try:
        _, folder, gen = codex_wake.where(env)
        return codex_chain._launch(folder, gen, payload.get("cwd") or os.getcwd()).get("wake") is True
    except Exception:   # noqa: BLE001 - an unknown launch keeps the start as it was
        return False


def handle(event, payload, env):
    if event not in EVENTS:
        raise ValueError("unsupported Codex hook event")
    sid = env.get("CODEX_THREAD_ID") or payload.get("session_id")
    if not sid or not hooks._SID.fullmatch(sid) or payload.get("session_id", sid) != sid:
        raise ValueError("missing or inconsistent Codex thread")
    env = dict(env, CODEX_THREAD_ID=sid)
    # `_agentik_wake` is an accepted wake's tag and `_agentik_line` the line it was offered for,
    # each set by `submitted` alone; `_agentik_replay_only` is set here alone.
    payload = dict(payload, session_id=sid, _agentik_host="codex", _agentik_line=None,
                   _agentik_wake=None, _agentik_replay_only=False)
    payload.pop("transcript_path", None)
    if event == "SessionStart" and _opted_in(env, payload):
        # Live run 4, finding 1: Codex runs SessionStart before the prompt hook of the first turn
        # after a compaction, so a line it took would go to a wake not yet judged. It shows a
        # second showing alone; the prompt hook takes a line that waits (design/71 section 8).
        payload["_agentik_replay_only"] = True
    if event == "UserPromptSubmit":
        from . import codex_wake
        # design/71 section 8: before any handler that takes inbox lines, since another hook's
        # output is still added to a refused turn.
        if refused := codex_wake.submitted(env, payload):
            return {"decision": "block", "reason": refused}
    context = ""
    if event in ("PreToolUse", "UserPromptSubmit"):
        from .cli import _codex_session
        cwd = payload.get("cwd") or os.getcwd()
        cp = float(_codex_session(cwd, env).get("checkpoint_at") or 0.8)
        doc, lines, code = codex_chain.status(env, cwd, cp)
        if not code:
            folder = hooks._session_dir(sid, env, fallback=False)
            store.write_private(folder / "meter.json", json.dumps(dict(doc, pct_turns=0)))
        context = "\n".join(line for line in lines if line.startswith(("CHECKPOINT", "EXIT")))
        if payload["_agentik_wake"]:
            # First and outside every bound on what follows: without it the wake's turn does nothing.
            context = "\n".join(filter(None, (
                f"{codex_wake.SAID} {payload['_agentik_wake']}", context)))
    from . import codex_ready
    work = env.get("AGENTIK_CODEX_WORK")
    probe = work and event == "PreToolUse" and not codex_ready.observed(env, 0)
    if event == "PreToolUse" and work:
        if probe and (payload.get("tool_name") != "Bash" or
                      payload.get("tool_input", {}).get("command") != codex_ready.PROBE):
            return hooks._deny("Run the guarded Codex readiness check first", None)
        if code:
            # Codex can publish the first count after the first tool result.
            # Deny without stamping or releasing work. Only the exact probe
            # on a readable thread with a known window gets the retry hint.
            if probe and doc.get("window") and doc.get("context") is None:
                return hooks._deny(codex_ready.PENDING, None)
            return hooks._deny("Unattended Codex needs a readable thread meter", None)
    raw = {}
    if event == "Stop":
        hooks._backs(payload, env)
        if raw.get("decision") != "block":
            from . import codex_wake
            # A marker that cannot be written leaves the turn unwakeable, never unended.
            with contextlib.suppress(OSError, ValueError, RecursionError):
                codex_wake.ended(env, payload)
    elif event == "PreToolUse":
        try:
            for call in calls(payload):
                raw = hooks.HANDLERS[event](call) or {}
                if raw.get("hookSpecificOutput", {}).get("permissionDecision") == "deny":
                    break
        except Exception as e:
            return hooks._deny(f"Codex guard failed: {type(e).__name__}: {str(e)[:160]}", None)
    else:
        if event == "PreCompact":
            payload.setdefault("trigger", "auto")
        raw = hooks.HANDLERS[event](payload) or {}
    before_work = context
    if probe:
        if raw.get("hookSpecificOutput", {}).get("permissionDecision") == "deny":
            return output(event, raw, context)
        if not _can_release_work(env, cwd):
            return hooks._deny(STOPPED, None)
        context = "\n".join(filter(None, (context, work)))
    result = output(event, raw, context)
    old = observed(env)
    if probe or not old or (event == "PreToolUse" and not old.get("pre_tool")):
        stamp = json.dumps({
            "thread_id": sid, "at": time.time(), "pre_tool": event == "PreToolUse",
            "generation": env.get("AGENTIK_CHAIN_GEN"), "chain": env.get("AGENTIK_CHAIN")})
        try:
            path = stamp_path(env)
            with _claim_observation(path) if work else contextlib.nullcontext():
                if work and codex_ready.observed(env, 0):
                    # R6: another callback released the work first. Keep this one's own
                    # output, never a second copy of the work, and never its older stamp.
                    return output(event, raw, before_work) if probe else result
                if probe:
                    # R5: a stop or a change of launch while the stamp is prepared.
                    if not store.write_private_if(path, stamp, lambda: _can_release_work(env, cwd)):
                        return hooks._deny(STOPPED, None)
                else:
                    store.write_private(path, stamp)
        except BlockingIOError:
            if probe:
                return hooks._deny("Codex readiness is being recorded; retry the check", None)
            if event not in ("SessionStart", "UserPromptSubmit"):
                raise
        except OSError:
            # These handlers may already have consumed lines or gate results. Return
            # their context and let the next hook retry the missing observation.
            if event not in ("SessionStart", "UserPromptSubmit"):
                raise
    # A failed guard stamp denies the tool. Only remember a reminder
    # once all mandatory writes for this call have succeeded.
    if (event == "PreToolUse" and not probe and not context and not code
            and not raw.get("hookSpecificOutput", {}).get("permissionDecision")):
        from . import line_inbox
        try:
            hint = line_inbox.active_hint(payload, env, folder)
            if hint:
                return output(event, raw, hint)
        except Exception:
            # An unavailable inbox must not change the guard or consume the request.
            pass
    return result


@shown.hook(lambda event: shown.CODEX_WALL)
def dispatch(event):
    try:
        result = handle(event, json.loads(hooks.read_payload(sys.stdin)), os.environ)
    except Exception as e:
        if event == "PreToolUse":
            result = hooks._deny(f"Codex guard unavailable ({type(e).__name__})", None)
        elif event == "PreCompact":
            result = {"continue": False, "stopReason": "Codex guard unavailable"}
        else:
            return 1
    if result or event in ("Stop", "SubagentStop"):
        text = json.dumps(result)
        print(text)
        shown.done(text, sys.stdout)    # last: the line in this output is shown
    return 0
