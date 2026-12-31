"""Host settings and installed launcher locations shared by sync, hooks and removal."""

import os

DEFAULT_LAUNCHER = "~/.local/bin/agentik-harness"


def _expand(path, env):
    home = env.get("HOME")
    if home and path.startswith("~/"):
        return os.path.abspath(os.path.join(home, path[2:]))
    return os.path.abspath(os.path.expanduser(path))


def default_agy_plugin_dir(env=None):
    env = os.environ if env is None else env
    override = env.get("AGENTIK_AGY_PLUGIN_DIR")
    if override:
        return _expand(override, env)
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(os.path.abspath(home), ".gemini", "config", "plugins", "agentik-agy")


def default_claude_settings_path(env=None):
    env = os.environ if env is None else env
    override = env.get("AGENTIK_CLAUDE_SETTINGS")
    if override:
        return _expand(override, env)
    cdir = env.get("CLAUDE_CONFIG_DIR")
    if cdir:
        return os.path.join(_expand(cdir, env), "settings.json")
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(os.path.abspath(home), ".claude", "settings.json")


def default_auggie_settings_path(env=None):
    env = os.environ if env is None else env
    override = env.get("AGENTIK_AUGGIE_SETTINGS")
    if override:
        return _expand(override, env)
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(os.path.abspath(home), ".augment", "settings.json")


def resolve_launcher_cmd(launcher_cmd=DEFAULT_LAUNCHER, env=None):
    """Expand `~` in `launcher_cmd` so `/bin/sh` (`dash`) or non-shell `exec` never fails."""
    env = os.environ if env is None else env
    cmd = str(launcher_cmd or DEFAULT_LAUNCHER)
    home = env.get("HOME") or os.path.expanduser("~")
    if home and home != "~":
        abs_home = os.path.abspath(home)
        if cmd == DEFAULT_LAUNCHER:
            return os.path.join(abs_home, ".local", "bin", "agentik-harness")
        if cmd.startswith("~/"):
            return os.path.join(abs_home, cmd[2:])
    expanded = os.path.expanduser(cmd)
    return os.path.abspath(expanded) if not expanded.startswith("~") else expanded
