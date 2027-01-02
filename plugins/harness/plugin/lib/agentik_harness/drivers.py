"""The host-agnostic driver contract, and the user-level Auggie hook document.

Three environment variables say which agent host drives a process and in what role:
`AGENTIK_DRIVER` (`claude`, `auggie` or `agy`), `AGENTIK_SESSION_ID` (the host's session id, a
name safe as one path segment) and `AGENTIK_ROLE` (`driver`, `worker` or `service`). This module
reads them, infers them from a host's own variables, derives them for a hook process and sets them
for a child process; it also compiles the harness's hooks into the user-level Auggie
`settings.json` document. Every function is pure: it reads the mapping it is given (`None` means
`os.environ`, read at call time), never changes a mapping or document it is given, reads and
writes no file and starts no process.

Limits. The three variables are labels set by whoever starts a process, and any process can set,
change or clear them. This module is no authentication and no security boundary: hq ADR 136 names
the boundaries. A role of `driver` never shows that a person is present. Setting `AGENTIK_DRIVER`
or `AGENTIK_ROLE` marks a process as an agent's for the session plugin's owner confirmation
(`claude_session/gatesconfirm.py`, its `SESSION_MARKERS`), so `apply_contract` is for processes an
agent host starts. An Auggie session id outside the id rule is mapped to a fixed SHA-256 hashed id;
a hashed id names a file and is not Auggie's own id.
"""

import hashlib
import json
import os
import re
from collections import namedtuple
from collections.abc import Mapping

__all__ = [
    "DRIVERS",
    "ROLES",
    "VARS",
    "AUGGIE_EVENTS",
    "Contract",
    "ContractError",
    "read_contract",
    "contract_for_hook",
    "apply_contract",
    "compile_auggie_settings",
]

DRIVERS = ("claude", "auggie", "agy", "codex")
ROLES = ("driver", "worker", "service")
VARS = ("AGENTIK_DRIVER", "AGENTIK_SESSION_ID", "AGENTIK_ROLE")
AUGGIE_EVENTS = ("SessionStart", "PromptSubmit", "Stop", "PreToolUse", "PostToolUse")
# The prompt's event as Auggie runs it, and the name `sync` registered before, which Auggie never
# runs: a settings file keeps that entry until its next `sync`, so the hook takes both as one event.
AUGGIE_PROMPT_EVENTS = ("PromptSubmit", "UserPromptSubmit")

Contract = namedtuple("Contract", ("driver", "session_id", "role"))


class ContractError(ValueError):
    """A contract value outside its set; the message names the variable or field, never the value."""


# The verdict of band.valid_conversation_id: the id names a file of the heartbeat spool.
_SESSION_ID_RE = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}\Z")

# The host variables the suite reads today, by driver, and the ones that carry its session id.
_HOST_VARS = {
    "codex": ("CODEX_THREAD_ID",),
    "claude": ("CLAUDE_CODE_SESSION_ID", "CLAUDECODE"),
    "auggie": ("AUGMENT_SESSION_ID", "AUGGIE_SESSION_ID"),
    "agy": ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_LS_ADDRESS"),
}
_HOST_SESSION_VARS = {
    "codex": ("CODEX_THREAD_ID",),
    "claude": ("CLAUDE_CODE_SESSION_ID",),
    "auggie": ("AUGMENT_SESSION_ID", "AUGGIE_SESSION_ID"),
    "agy": ("ANTIGRAVITY_CONVERSATION_ID",),
}

# The payload fields an Auggie hook takes its session id from, in the order hooks.py reads them.
_PAYLOAD_ID_FIELDS = ("session_id", "conversation_id", "conversationId")


def _environ(env):
    return os.environ if env is None else env


def _value(env, name):
    """The variable's value, or None where it is unset or empty."""
    value = env.get(name)
    if value is None or value == "":
        return None
    return value


def _check_driver(value, name):
    if isinstance(value, str) and value in DRIVERS:
        return value
    raise ContractError("%s: not a known driver" % name)


def _check_role(value, name):
    if isinstance(value, str) and value in ROLES:
        return value
    raise ContractError("%s: not a known role" % name)


def _check_session_id(value, name):
    if isinstance(value, str) and _SESSION_ID_RE.match(value) and ".." not in value:
        return value
    raise ContractError("%s: not a valid session id" % name)


def _auggie_session_id(value, name):
    if not isinstance(value, str):
        raise ContractError("%s: not a valid session id" % name)
    if _SESSION_ID_RE.match(value) and ".." not in value:
        return value
    return "auggie-" + hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


def _inferred_driver(env):
    """The one driver whose host variables are set, or None for none or for two or more."""
    found = [d for d in DRIVERS if any(_value(env, v) is not None for v in _HOST_VARS[d])]
    return found[0] if len(found) == 1 else None


def _session_id(env, driver):
    """`AGENTIK_SESSION_ID`, else the driver's own variable where the driver is known."""
    value = _value(env, "AGENTIK_SESSION_ID")
    if value is not None:
        return _check_session_id(value, "AGENTIK_SESSION_ID")
    if driver is None:
        return None
    for name in _HOST_SESSION_VARS[driver]:
        value = _value(env, name)
        if value is not None:
            if driver == "auggie":
                return _auggie_session_id(value, name)
            return _check_session_id(value, name)
    return None


def _role(env):
    value = _value(env, "AGENTIK_ROLE")
    return None if value is None else _check_role(value, "AGENTIK_ROLE")


def read_contract(env=None):
    """The contract of the process whose environment is `env`.

    Each of the three variables, where set, gives its field. An unset `AGENTIK_DRIVER` is inferred
    from the host variables of exactly one driver; none, or those of two or more, give None. An
    unset `AGENTIK_SESSION_ID` is the known driver's own session variable; an Auggie host variable
    outside the id rule is hashed rather than refused. The role is never inferred and requires an
    explicit `AGENTIK_DRIVER`."""
    env = _environ(env)
    value = _value(env, "AGENTIK_DRIVER")
    driver = _inferred_driver(env) if value is None else _check_driver(value, "AGENTIK_DRIVER")
    role = _role(env)
    if role is not None and value is None:
        raise ContractError("AGENTIK_ROLE: requires an explicit AGENTIK_DRIVER")
    return Contract(driver, _session_id(env, driver), role)


def auggie_native_id(payload, env):
    """The literal session id for a log lookup, before any cache-safe hashing."""
    for key in _PAYLOAD_ID_FIELDS:
        if payload.get(key) not in (None, ""):
            return payload[key]
    if env.get("AGENTIK_DRIVER") == "auggie" and env.get("AGENTIK_SESSION_ID"):
        return env["AGENTIK_SESSION_ID"]
    if env.get("AGENTIK_DRIVER") in (None, "", "auggie"):
        return env.get("AUGMENT_SESSION_ID") or env.get("AUGGIE_SESSION_ID")
    return None


def contract_for_hook(host, payload, env=None):
    """The contract of a process started by `<launcher> hook --host <host> <Event>`.

    The driver is `host`. The session id is the payload's first present, non-empty field of
    `session_id`, `conversation_id`, `conversationId`; an Auggie payload string outside the id
    rule is hashed rather than refused. The environment's session id (where the payload gives none)
    and role are taken only where `AGENTIK_DRIVER` equals `host`, so a host started inside another
    host's session never takes that session's id or role."""
    if not (isinstance(host, str) and host in DRIVERS):
        raise ContractError("host: not a known driver")
    env = _environ(env)
    fields = payload if isinstance(payload, Mapping) else {}
    session_id = None
    for name in _PAYLOAD_ID_FIELDS:
        value = fields.get(name)
        if value is None or value == "":
            continue
        if host == "auggie":
            session_id = _auggie_session_id(value, "payload field %s" % name)
        else:
            session_id = _check_session_id(value, "payload field %s" % name)
        break
    role = None
    if env.get("AGENTIK_DRIVER") == host:
        if session_id is None:
            session_id = _session_id(env, host)
        role = _role(env)
    return Contract(host, session_id, role)


def apply_contract(contract, env=None):
    """A new dict: a copy of `env` with the three variables removed and each field of `contract`
    that is not None set. Only the three variables are removed. A role with no driver raises
    ContractError naming `AGENTIK_ROLE` before copying `env`."""
    if not (isinstance(contract, tuple) and len(contract) == 3):
        raise ContractError("contract: not a (driver, session_id, role) triple")
    driver, session_id, role = contract
    values = (
        None if driver is None else _check_driver(driver, "AGENTIK_DRIVER"),
        None if session_id is None else _check_session_id(session_id, "AGENTIK_SESSION_ID"),
        None if role is None else _check_role(role, "AGENTIK_ROLE"),
    )
    if values[0] is None and values[2] is not None:
        raise ContractError("AGENTIK_ROLE: requires an explicit AGENTIK_DRIVER")
    out = dict(_environ(env))
    for name in VARS:
        out.pop(name, None)
    for name, value in zip(VARS, values):
        if value is not None:
            out[name] = value
    return out


_LAUNCHER_RE = re.compile(r"\A/[A-Za-z0-9._+/-]*\Z")
_LAUNCHER_NAME = "agentik-harness"


def _check_launcher(launcher):
    """An absolute path of `A-Za-z0-9._+/-`, no `..` segment, last segment `agentik-harness`.
    It is written unquoted, so nothing a shell would read differently is allowed."""
    if not (isinstance(launcher, str) and _LAUNCHER_RE.match(launcher)):
        raise ValueError("launcher: not an absolute path of the characters A-Za-z0-9._+/-")
    segments = launcher.split("/")
    if ".." in segments or segments[-1] != _LAUNCHER_NAME:
        raise ValueError("launcher: not a path to agentik-harness without a .. segment")
    return launcher


def _is_harness_path(token):
    return token.split("/")[-1] == _LAUNCHER_NAME


def _is_owned_command(command):
    """The harness's own Auggie hook: `<path>/agentik-harness hook --host auggie <Event>`."""
    if not isinstance(command, str):
        return False
    tokens = command.split()
    return (
        len(tokens) == 5
        and _is_harness_path(tokens[0])
        and tokens[1:4] == ["hook", "--host", "auggie"]
        and tokens[4] in AUGGIE_EVENTS + AUGGIE_PROMPT_EVENTS
    )


def _is_owned_status_line(value):
    if isinstance(value, dict):
        value = value.get("command")
    if not isinstance(value, str):
        return False
    tokens = value.split()
    return bool(tokens) and _is_harness_path(tokens[0])


def _without_owned(groups):
    """The event's list less every owned entry; a group its removal empties is dropped."""
    kept = []
    for group in groups:
        if not isinstance(group, dict):
            kept.append(group)
            continue
        inner = group.get("hooks")
        if isinstance(inner, list):
            rest = [h for h in inner if not (isinstance(h, dict) and _is_owned_command(h.get("command")))]
            if len(rest) == len(inner):
                kept.append(group)
            elif rest:
                trimmed = dict(group)
                trimmed["hooks"] = rest
                kept.append(trimmed)
        elif not _is_owned_command(group.get("command")):
            kept.append(group)
    return kept


# Row s2-hook-timeout-fail-closed R3: the PreToolUse hook's timeout in seconds, the one figure:
# rendered for agy (`agy_assets`, in seconds) and for Auggie (below, in milliseconds), and read by
# `hooks.cmd_hook`, whose own deadline is half a second inside it.
PRE_TOOL_TIMEOUT_SEC = 8


def _harness_group(launcher, event):
    hooks = [
        {
            "type": "command",
            "command": "%s hook --host auggie %s" % (launcher, event),
            "timeout": PRE_TOOL_TIMEOUT_SEC * 1000 if event == "PreToolUse" else 8000,
        }
    ]
    if event in ("PreToolUse", "PostToolUse"):
        return {"matcher": ".*", "hooks": hooks}
    return {"hooks": hooks}


_MAX_DOC_DEPTH = 950


def _check_doc_depth(doc, limit=_MAX_DOC_DEPTH):
    """Raise `RecursionError` when `doc` nests containers past `limit` levels.

    Walks `doc` iteratively with an explicit stack so a deep or circular structure never hits the
    Python call stack, and so the bound holds across Python 3.x releases (Python 3.15's `_json`
    scanner and encoder do not raise `RecursionError` on deep documents)."""
    stack = [(doc, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > limit:
            raise RecursionError("JSON nesting exceeds %d" % limit)
        if isinstance(node, dict):
            nxt = depth + 1
            for value in node.values():
                if isinstance(value, (dict, list, tuple)):
                    stack.append((value, nxt))
        elif isinstance(node, (list, tuple)):
            nxt = depth + 1
            for item in node:
                if isinstance(item, (dict, list, tuple)):
                    stack.append((item, nxt))


def compile_auggie_settings(doc, launcher):
    """The user-level Auggie `settings.json` document `doc` (parsed; None for no file) with the
    harness's hooks: every entry the harness owns is removed, under any event key, and one group
    per event of `AUGGIE_EVENTS` is appended, in that order. Every foreign group, entry and key is
    kept, equal and in order; `statusLine` goes only where it runs `agentik-harness`, and the key
    `UserPromptSubmit`, which Auggie never runs, where it held the harness's entry alone. A shape
    this cannot read raises ValueError, and nothing is discarded."""
    launcher = _check_launcher(launcher)
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise ValueError("settings: not a JSON object")
    hooks = doc.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("settings: hooks is not a JSON object")
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            raise ValueError("settings: the hooks of an event are not a JSON array")

    # The copy `sync` makes (its row hb1 L5): a document deeper than the bound, or a value JSON
    # cannot hold, is a shape this cannot read.
    try:
        _check_doc_depth(doc)
        out = json.loads(json.dumps(doc))
    except (RecursionError, TypeError, ValueError):
        raise ValueError("settings: not a document JSON can hold") from None
    if "statusLine" in out and _is_owned_status_line(out["statusLine"]):
        del out["statusLine"]
    compiled = {event: _without_owned(groups) for event, groups in out.get("hooks", {}).items()}
    old = AUGGIE_PROMPT_EVENTS[1]
    if out.get("hooks", {}).get(old) and not compiled[old]:
        del compiled[old]
    for event in AUGGIE_EVENTS:
        compiled.setdefault(event, []).append(_harness_group(launcher, event))
    out["hooks"] = compiled
    return out
