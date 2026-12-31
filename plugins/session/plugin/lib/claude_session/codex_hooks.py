"""Adapt Codex hook inputs and return only fields accepted by that event."""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from pathlib import Path

from . import codex_chain, hooks, store

HEADER = re.compile(r"\*\*\* (Add File|Update File|Delete File|Move to): (.*)")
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


def handle(event, payload, env):
    if event not in EVENTS:
        raise ValueError("unsupported Codex hook event")
    sid = env.get("CODEX_THREAD_ID") or payload.get("session_id")
    if not sid or not hooks._SID.fullmatch(sid) or payload.get("session_id", sid) != sid:
        raise ValueError("missing or inconsistent Codex thread")
    env = dict(env, CODEX_THREAD_ID=sid)
    payload = dict(payload, session_id=sid, _agentik_host="codex")
    payload.pop("transcript_path", None)
    context = ""
    if event in ("PreToolUse", "UserPromptSubmit"):
        from .cli import _codex_session
        cwd = payload.get("cwd") or os.getcwd()
        cp = float(_codex_session(cwd, env).get("checkpoint_at") or 0.8)
        doc, lines, code = codex_chain.status(env, cwd, cp)
        if not code:
            folder = hooks._session_dir(sid, env, fallback=False)
            store._write_private(folder / "meter.json", json.dumps(dict(doc, pct_turns=0)))
        context = "\n".join(line for line in lines if line.startswith(("CHECKPOINT", "EXIT")))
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
    if probe:
        if raw.get("hookSpecificOutput", {}).get("permissionDecision") == "deny":
            return output(event, raw, context)
        context = "\n".join(filter(None, (context, work)))
    result = output(event, raw, context)
    old = observed(env)
    if probe or not old or (event == "PreToolUse" and not old.get("pre_tool")):
        stamp = json.dumps({
            "thread_id": sid, "at": time.time(), "pre_tool": event == "PreToolUse",
            "generation": env.get("AGENTIK_CHAIN_GEN"), "chain": env.get("AGENTIK_CHAIN")})
        try:
            store._write_private(stamp_path(env), stamp)
        except OSError:
            # These handlers may already have consumed lines or gate results. Return
            # their context and let the next hook retry the missing observation.
            if event not in ("SessionStart", "UserPromptSubmit"):
                raise
    return result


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
        print(json.dumps(result))
    return 0
