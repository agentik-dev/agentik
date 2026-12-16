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
agent host starts.
"""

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

DRIVERS = ("claude", "auggie", "agy")
ROLES = ("driver", "worker", "service")
VARS = ("AGENTIK_DRIVER", "AGENTIK_SESSION_ID", "AGENTIK_ROLE")
AUGGIE_EVENTS = ("SessionStart", "UserPromptSubmit", "Stop", "PreToolUse")

Contract = namedtuple("Contract", ("driver", "session_id", "role"))


class ContractError(ValueError):
    """A contract value outside its set; the message names the variable or field, never the value."""


# The verdict of band.valid_conversation_id: the id names a file of the heartbeat spool.
_SESSION_ID_RE = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}\Z")

# The host variables the suite reads today, by driver, and the ones that carry its session id.
_HOST_VARS = {
    "claude": ("CLAUDE_CODE_SESSION_ID", "CLAUDECODE"),
    "auggie": ("AUGMENT_SESSION_ID", "AUGGIE_SESSION_ID"),
    "agy": ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_LS_ADDRESS"),
}
_HOST_SESSION_VARS = {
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
            return _check_session_id(value, name)
    return None


def _role(env):
    value = _value(env, "AGENTIK_ROLE")
    return None if value is None else _check_role(value, "AGENTIK_ROLE")


def read_contract(env=None):
    """The contract of the process whose environment is `env`.

    Each of the three variables, where set, gives its field. An unset `AGENTIK_DRIVER` is inferred
    from the host variables of exactly one driver; none, or those of two or more, give None. An
    unset `AGENTIK_SESSION_ID` is the known driver's own session variable. The role is never
    inferred."""
    env = _environ(env)
    value = _value(env, "AGENTIK_DRIVER")
    driver = _inferred_driver(env) if value is None else _check_driver(value, "AGENTIK_DRIVER")
    return Contract(driver, _session_id(env, driver), _role(env))


def contract_for_hook(host, payload, env=None):
    """The contract of a process started by `<launcher> hook --host <host> <Event>`.

    The driver is `host`. The session id is the payload's first present, non-empty field of
    `session_id`, `conversation_id`, `conversationId`. The environment's session id (where the
    payload gives none) and role are taken only where `AGENTIK_DRIVER` equals `host`, so a host
    started inside another host's session never takes that session's id or role."""
    if not (isinstance(host, str) and host in DRIVERS):
        raise ContractError("host: not a known driver")
    env = _environ(env)
    fields = payload if isinstance(payload, Mapping) else {}
    session_id = None
    for name in _PAYLOAD_ID_FIELDS:
        value = fields.get(name)
        if value is None or value == "":
            continue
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
    that is not None set. Only the three variables are removed."""
    if not (isinstance(contract, tuple) and len(contract) == 3):
        raise ContractError("contract: not a (driver, session_id, role) triple")
    driver, session_id, role = contract
    values = (
        None if driver is None else _check_driver(driver, "AGENTIK_DRIVER"),
        None if session_id is None else _check_session_id(session_id, "AGENTIK_SESSION_ID"),
        None if role is None else _check_role(role, "AGENTIK_ROLE"),
    )
    out = dict(_environ(env))
    for name in VARS:
        out.pop(name, None)
    for name, value in zip(VARS, values):
        if value is not None:
            out[name] = value
    return out


def compile_auggie_settings(doc, launcher):
    """The user-level Auggie `settings.json` document with the harness's hooks (built in R7)."""
    raise NotImplementedError
