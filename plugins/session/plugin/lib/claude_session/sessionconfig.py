"""Named session configurations, and the ephemeral overlay on top of them.

Two layers, deliberately:

  Config   a stable, named starting posture you keep and reuse. Persisted.
  Overlay  what you changed in *this* session. Session-scoped, thrown away when
           the session ends, unless you explicitly promote it with --save.

That split is the whole point. "Start frontier, but drop to sonnet subagents for
this bit" should not quietly become your new default for that project.

Everything a config controls is applied at launch through Claude Code's own
per-session flags -- --model, --effort, --tools, --agents, --plugin-dir,
--settings, --setting-sources, --permission-mode -- so nothing here writes to
your settings.json. A session started this way leaves no trace behind it.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from . import config as cfgmod
from . import store

CONFIGS_FILE = "configs.json"
OVERLAY_DIR = "overlays"
ACTIVE_FILE = "active.json"

# Knobs that can only take effect when the process starts. Setting one of these
# mid-session records intent for the next launch; it does not lie about having
# changed the running session.
LAUNCH_ONLY = {
    "lane", "model", "effort", "subagent_model", "tools", "permission_mode",
    "plugins", "setting_sources", "add_dirs", "fallback_model", "settings", "env",
}
# Knobs this tool owns, so they are live the moment they are set.
LIVE = {"posture", "reserve_pct", "checkpoint", "notes"}
# Keys the user may set. `name` is the dict key and `description` is prose that
# lands in the system prompt; neither is a knob.
SETTABLE = frozenset(LAUNCH_ONLY | LIVE)

POSTURES = ("off", "signal", "ask", "deny")
PERMISSION_MODES = ("acceptEdits", "auto", "bypassPermissions", "manual", "dontAsk", "plan")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
SETTING_SOURCES = {"user", "project", "local"}
CHECKPOINT_ZONES = ("clear", "notice", "wind-down", "reserve", "exhausted")


# In-session equivalents, so `set` can tell you how to apply something now
# instead of only at next launch.
IN_SESSION_EQUIVALENT = {
    "model": "/model {value}",
    "effort": "/effort {value}",
    "permission_mode": "/permission-mode {value}",
}


@dataclass
class SessionConfig:
    name: str
    description: str = ""
    # seat        main thread and subagents on the claude.ai seat
    # local       seat main thread, subagents on the local model
    # local-only  everything on the local model, including the main thread
    lane: str = "seat"
    model: str | None = None
    effort: str | None = None
    subagent_model: str | None = None
    tools: str | None = None
    permission_mode: str | None = None
    plugins: list[str] = field(default_factory=list)
    setting_sources: str | None = None
    add_dirs: list[str] = field(default_factory=list)
    fallback_model: str | None = None
    settings: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)

    # Budget is a signal here, not a gate. "signal" surfaces state and tightens
    # checkpoint cadence as the window fills; only "ask"/"deny" interrupt.
    posture: str = "signal"
    reserve_pct: float = 8.0
    # Prompts between checkpoints, per budget zone. The point of a reserve is a
    # clean handoff; frequent checkpoints are how you stay ready for one.
    checkpoint: dict = field(default_factory=lambda: {
        "clear": 25, "notice": 12, "wind-down": 6, "reserve": 3, "exhausted": 1})
    notes: str = ""

    def merged(self, overlay: dict) -> "SessionConfig":
        known = {f for f in SessionConfig.__dataclass_fields__} - {"name"}
        patch = {k: v for k, v in (overlay or {}).items() if k in known}
        return replace(self, **patch) if patch else self

    def validate(self, typed: bool = False) -> None:
        """Raises ValueError on a bad field. `typed`: the checkpoint is what the caller typed
        on the command line, so an unknown zone is named (ss4 review 1, R1-F2)."""
        if self.posture not in POSTURES:
            raise ValueError(f"posture must be one of {', '.join(POSTURES)}")
        if not 0 < self.reserve_pct < 100:
            raise ValueError("reserve_pct must be between 0 and 100")
        if self.lane not in ("seat", "local", "local-only"):
            raise ValueError("lane must be seat, local or local-only")
        # A typo here bricks every future `start` of this config with a
        # commander error that names no cause. Validate against the CLI's own
        # choice lists.
        if self.permission_mode is not None and self.permission_mode not in PERMISSION_MODES:
            raise ValueError(
                f"permission_mode must be one of {', '.join(PERMISSION_MODES)}")
        if self.effort is not None and self.effort not in EFFORTS:
            raise ValueError(f"effort must be one of {', '.join(EFFORTS)}")
        if self.setting_sources is not None:
            srcs = {x.strip() for x in self.setting_sources.split(",") if x.strip()}
            bad = srcs - SETTING_SOURCES
            if bad:
                raise ValueError(f"setting_sources: unknown {sorted(bad)}; "
                                 f"allowed: {', '.join(sorted(SETTING_SOURCES))}")
            if "user" not in srcs:
                raise ValueError(
                    "setting_sources must include 'user': dropping it removes "
                    "~/.claude/settings.json and every PreToolUse guard in it")
        for zone, n in (self.checkpoint or {}).items():
            if zone not in CHECKPOINT_ZONES:      # ss4 R6: a zone from a file is withheld,
                said = f"unknown zone {zone!r}" if typed else "a key (withheld) is not a zone"
                raise ValueError(f"checkpoint: {said}; "     # one typed prints (R1-F2)
                                 f"zones are {', '.join(CHECKPOINT_ZONES)}")
            if not isinstance(n, int) or n < 0:
                raise ValueError(f"checkpoint.{zone} must be a non-negative integer")


# The configurations are the profiles (packet mt1 R2): `profiles.yaml` is the one table, read
# through the resolver, so the user's and the repo's layers reach `start` as they reach the
# hooks. The fields `start` needs map one to one; `subagent_model` is `tiers.build`'s model
# (none on the `local` lane, whose dispatcher picks the measured default), and the shipped
# `permission_mode: auto` passes no flag, as the former table's configs passed none.
PASS_NO_FLAG = {"permission_mode": "auto"}


def _path(name: str, env=None) -> Path:
    return cfgmod.state_dir(os.environ if env is None else env) / name


def from_profile(name: str, cwd=None, env=None) -> SessionConfig:
    """The launch configuration of profile `name` as resolved at `cwd`. Raises
    resolver.ResolveError (an unknown profile among them)."""
    from . import resolver
    env = os.environ if env is None else env
    r = resolver.resolve(cwd or os.getcwd(), "start", env, profile=name, overlay={})
    s = r.sections["session"]
    lane = s.get("lane") or "seat"
    tools = s.get("tools")
    tools = ",".join(str(t) for t in tools) if isinstance(tools, list) else tools
    pm = s.get("permission_mode")
    return SessionConfig(
        name=name, description=s.get("description") or "", lane=lane,
        model=s.get("model"), effort=s.get("effort"),
        subagent_model=None if lane == "local" else s["tiers"]["build"]["model"],
        tools=tools, permission_mode=None if pm == PASS_NO_FLAG["permission_mode"] else pm,
        plugins=list(s.get("plugins") or []), posture=s.get("posture") or "signal",
        notes=s.get("notes") or "")


def load_configs(cwd=None, env=None) -> dict[str, SessionConfig]:
    """Every profile `agentik session profile` lists, as `start` launches it here. A
    profile that does not resolve is left out."""
    from . import resolver
    env = os.environ if env is None else env
    try:
        _, profiles = resolver.load_profiles(env)
    except resolver.ResolveError:
        return {}
    out = {}
    for name in profiles:
        try:
            out[name] = from_profile(name, cwd, env)
        except resolver.ResolveError:
            continue
    return out


def stored(env=None) -> dict[str, SessionConfig]:
    """`configs.json`, which no verb writes since packet mt1 (R4): a file an earlier release
    wrote is read for the hooks' checkpoint cadence alone (`effective`), one release more."""
    out: dict[str, SessionConfig] = {}
    p = _path(CONFIGS_FILE, env)
    if p.exists():
        try:
            for name, d in (json.loads(store.read_regular(p)) or {}).items():
                known = {f for f in SessionConfig.__dataclass_fields__}
                d = {k: v for k, v in (d or {}).items() if k in known}
                d["name"] = name
                out[name] = SessionConfig(**d)
        except (OSError, json.JSONDecodeError, TypeError, ValueError, AttributeError):
            pass
    return out


def save_configs(configs: dict[str, SessionConfig]) -> None:
    """The legacy file's writer, for the tests' fixtures: no verb calls it (mt1 R4)."""
    cfgmod.ensure_dirs()
    store._write_private(
        _path(CONFIGS_FILE),
        json.dumps({n: asdict(c) for n, c in sorted(configs.items())}, indent=2),
    )


# --- the ephemeral overlay ---------------------------------------------------

def session_id(env=None) -> str | None:
    sid = (os.environ if env is None else env).get("CLAUDE_CODE_SESSION_ID")
    return sid if sid and len(sid) >= 8 else None


def overlay_path(sid: str | None = None, env=None) -> Path | None:
    sid = sid or session_id(env)
    if not sid:
        return None
    return _path(OVERLAY_DIR, env) / f"{sid}.json"


def load_overlay(sid: str | None = None, env=None) -> dict:
    p = overlay_path(sid, env)
    if not p or not p.exists():
        return {}
    try:
        d = json.loads(store.read_regular(p))
        return d if isinstance(d, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_overlay(patch: dict, sid: str | None = None, env=None) -> bool:
    p = overlay_path(sid, env)
    if not p:
        return False
    cur = load_overlay(sid, env)
    cur.update(patch)
    cur["_updated_at"] = time.time()
    store._write_private(p, json.dumps(cur, indent=2))
    return True


def clear_overlay(sid: str | None = None) -> bool:
    p = overlay_path(sid)
    if not p or not p.exists():
        return False
    p.unlink(missing_ok=True)
    return True


def prune_overlays(max_age_seconds: int = 7 * 86400) -> int:
    """Overlays are session-scoped, but a session that dies hard leaves one."""
    d = _path(OVERLAY_DIR)
    if not d.is_dir():
        return 0
    now, n = time.time(), 0
    for p in d.glob("*.json"):
        try:
            if now - p.stat().st_mtime > max_age_seconds:
                p.unlink(missing_ok=True)
                n += 1
        except OSError:
            continue
    return n


# --- which config is this session running? -----------------------------------

def set_active(name: str, sid: str | None = None) -> None:
    """Record the last configuration launched, for humans reading state.

    Deliberately NOT keyed to a session id. `start` execs a child that gets its
    own session id, so stamping the *parent's* id here made a headless launch
    from inside a session claim that session was running the launched config.
    The child learns its configuration from CLAUDE_SESSION_CONFIG, which the
    launcher exports into its environment; that is exact, and this file is only
    a breadcrumb.
    """
    cfgmod.ensure_dirs()
    store._write_private(_path(ACTIVE_FILE), json.dumps(
        {"name": name, "t": time.time()}, indent=2))


def last_started() -> str | None:
    """The last configuration `start` launched. Informational only."""
    p = _path(ACTIVE_FILE)
    if not p.exists():
        return None
    try:
        return (json.loads(store.read_regular(p)) or {}).get("name")
    except (OSError, json.JSONDecodeError):
        return None


def get_active(env=None) -> str | None:
    """The configuration THIS session is running, or None.

    Only the environment variable can answer this. A session not started
    through `agentik session start` has no active configuration, and saying so
    is more useful than guessing from a file that some other process wrote.
    """
    return (os.environ if env is None else env).get("CLAUDE_SESSION_CONFIG") or None


def effective(name: str | None = None, env=None) -> tuple[SessionConfig, dict]:
    """The hooks' policy for this session (posture, reserve, checkpoint cadence), plus the
    overlay applied to it; the resolved file outranks its posture (hooks._policy). No
    profile is resolved here, so a hook never pays for one."""
    name = name or get_active(env) or "balanced"
    base = stored(env).get(name) or SessionConfig(name=name)
    ov = load_overlay(env=env)
    return base.merged(ov), ov
