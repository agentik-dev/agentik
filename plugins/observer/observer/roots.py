"""The state roots the observer reads, and its own (observer-r1 section 4).

Each root resolves the same way: its environment override when set and not
empty; else, under `${XDG_STATE_HOME:-~/.local/state}`, the tool's agentik name
when that folder exists; else the name before agentik-r1 when only it exists;
else the agentik name, absent. The old names are aliases until 2026-12-31
(agentik-r1 section 4.3); r2 drops them. The observer's own root has no old name.

Nothing here creates a folder: `guard.state_root()` does, for the observer's
root alone.
"""
import os

SESSION_ENV = "AGENTIK_SESSION_STATE"
SESSION_NAME = "agentik-session"
SESSION_OLD = "claude-code-session"

RELAY_ENV = "AGENTIK_RELAY_STATE"
RELAY_NAME = "agentik-relay"
RELAY_OLD = "agent-relay"

OBSERVER_ENV = "AGENTIK_OBSERVER_STATE"
OBSERVER_NAME = "agentik-observer"

HARNESS_ENV = "AGENTIK_HARNESS_STATE"
HARNESS_NAME = "agentik-harness"

AGENTS_ENV = "AGENTIK_AGENTS_STATE"
AGENTS_NAME = "agentik-agents"

AGY_DATA_ENV = "AGY_DATA_DIR"

# How a root was found, as `resolve` reports it.
BY_ARG = "arg"
BY_ENV = "env"
BY_NAME = "name"
BY_OLD_NAME = "old name"
BY_DEFAULT = "name, absent"


def state_home():
    """`$XDG_STATE_HOME` when set and not empty, else `~/.local/state`."""
    home = os.environ.get("XDG_STATE_HOME")
    if home:
        return os.path.expanduser(home)
    return os.path.join(os.path.expanduser("~"), ".local", "state")


def resolve(env, name, old=None):
    """The root as (path, how): the override, the name, the old name, or the name absent."""
    override = os.environ.get(env)
    if override:
        return os.path.expanduser(override), BY_ENV
    base = state_home()
    path = os.path.join(base, name)
    if os.path.isdir(path):
        return path, BY_NAME
    if old:
        old_path = os.path.join(base, old)
        if os.path.isdir(old_path):
            return old_path, BY_OLD_NAME
    return path, BY_DEFAULT


def resolve_session():
    return resolve(SESSION_ENV, SESSION_NAME, SESSION_OLD)


def resolve_relay():
    return resolve(RELAY_ENV, RELAY_NAME, RELAY_OLD)


def resolve_observer():
    return resolve(OBSERVER_ENV, OBSERVER_NAME)


def resolve_harness():
    return resolve(HARNESS_ENV, HARNESS_NAME)


def resolve_agents(arg=None, env=None):
    """Resolve agentik-agents state root (`--agents-root` > `$AGENTIK_AGENTS_STATE` > `~/.local/state/agentik-agents`)."""
    if arg:
        return os.path.expanduser(arg), BY_ARG
    environ = os.environ if env is None else env
    override = environ.get(AGENTS_ENV)
    if override:
        return os.path.expanduser(override), BY_ENV
    home = environ.get("XDG_STATE_HOME")
    base = os.path.expanduser(home) if home else os.path.join(os.path.expanduser("~"), ".local", "state")
    path = os.path.join(base, AGENTS_NAME)
    if os.path.isdir(path):
        return path, BY_NAME
    return path, BY_DEFAULT


def session_root():
    """The session plugin's state root, read only."""
    return resolve_session()[0]


def session_roots():
    """Readable session state roots for standalone Claude Code quota reads (`agentik-session` and legacy alias).

    When `$AGENTIK_SESSION_STATE` is set (such as in hermetic tests), only that path (plus a sibling
    legacy folder when `override` is named `agentik-session`) is returned, never the host's `~/.local/state`.
    """
    override = os.environ.get(SESSION_ENV)
    if override:
        primary = os.path.expanduser(override)
        out = [primary] if os.path.isdir(primary) else []
        if os.path.basename(os.path.normpath(primary)) == SESSION_NAME:
            alt = os.path.join(os.path.dirname(os.path.normpath(primary)), SESSION_OLD)
            if os.path.isdir(alt) and alt not in out:
                out.append(alt)
        return out
    base = state_home()
    out = []
    for name in (SESSION_NAME, SESSION_OLD):
        cand = os.path.join(base, name)
        if os.path.isdir(cand) and cand not in out:
            out.append(cand)
    return out


def relay_root():
    """The relay's state root, read only."""
    return resolve_relay()[0]


def harness_root():
    """The harness's state root (Antigravity session meters and usage), read only."""
    return resolve_harness()[0]


def agents_root(arg=None, env=None):
    """The agentik-agents state root (API lane and local router), read only."""
    return resolve_agents(arg=arg, env=env)[0]


def observer_root():
    """The observer's own state root, the one place it writes."""
    return resolve_observer()[0]


def agy_data_dir():
    """`$AGY_DATA_DIR` when set and not empty, else `~/.gemini/antigravity-cli`."""
    override = os.environ.get(AGY_DATA_ENV)
    if override:
        return os.path.expanduser(override)
    return os.path.join(os.path.expanduser("~"), ".gemini", "antigravity-cli")
