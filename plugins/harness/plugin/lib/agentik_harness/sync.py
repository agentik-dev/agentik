"""`sync`: compile declarative Agentik preferences into Antigravity, Claude Code, and Auggie targets."""

import contextlib
import fcntl
import json
import math
import os
import shlex
import stat

from agentik_term import term

from .agy_assets import auggie_command_files, auggie_rules_markdown, render_agy_plugin_files
from .decisions_bridge import sync_agents_md
from .term_io import refuse, term_from_args
from .yaml_lite import find_git_top, find_ledger_top, load_merged_preferences

__all__ = [
    "cmd_sync",
    "default_agy_plugin_dir",
    "default_auggie_settings_path",
    "default_claude_settings_path",
    "sync_targets",
]

DEFAULT_LAUNCHER = "~/.local/bin/agentik-harness"
DEFAULT_REFRESH_INTERVAL = 60      # statusLine.refreshInterval, seconds (row hb1 R2)


def default_agy_plugin_dir(env=None):
    env = os.environ if env is None else env
    override = env.get("AGENTIK_AGY_PLUGIN_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(os.path.abspath(home), ".gemini", "config", "plugins", "agentik-agy")


def default_claude_settings_path(env=None):
    env = os.environ if env is None else env
    override = env.get("AGENTIK_CLAUDE_SETTINGS")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    cdir = env.get("CLAUDE_CONFIG_DIR")
    if cdir:
        return os.path.join(os.path.abspath(os.path.expanduser(cdir)), "settings.json")
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(os.path.abspath(home), ".claude", "settings.json")


def default_auggie_settings_path(env=None):
    env = os.environ if env is None else env
    override = env.get("AGENTIK_AUGGIE_SETTINGS")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(os.path.abspath(home), ".augment", "settings.json")


def _write_if_changed(path, content, dry_run=False):
    """Write `content` to `path` when it differs (row hb1 L2: a link stays a link, since the file
    it names is the one replaced, and a file keeps its mode, 0600 included)."""
    real = os.path.realpath(path)
    old = None
    if os.path.isfile(real):
        with open(real, encoding="utf-8") as fh:
            old = fh.read()
    if old == content:
        return "fresh"
    if dry_run:
        return "would_write"
    os.makedirs(os.path.dirname(real), exist_ok=True)
    try:
        mode = stat.S_IMODE(os.stat(real).st_mode)
    except FileNotFoundError:
        mode = None
    tmp = real + ".tmp.%d" % os.getpid()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666 if mode is None else mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            if mode is not None:
                os.fchmod(fh.fileno(), mode)
            fh.write(content)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return "wrote"


@contextlib.contextmanager
def _settings_lock(path, dry_run=False):
    """Hold an exclusive advisory lock (`flock`) on the folder a settings file is replaced in, so
    two syncs never interleave their read and their write (row hb1 L2). The folder, not a lock
    file beside the settings, so that nothing new appears in the host's folder. A dry run reads
    only and takes none; a folder not there yet is not locked."""
    fd = None
    if not dry_run:
        try:
            fd = os.open(os.path.dirname(os.path.realpath(path)) or ".", os.O_RDONLY)
        except OSError:
            fd = None
    try:
        if fd is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if fd is not None:
            os.close(fd)


_LEGACY_AGENTIK_TOKENS = (
    "agentik",
    "claude-" + "code-session",
    "claude-" + "session",
    "claude_session",
    "statusline",
    "hooks/band",
    "CLAUDE_PLUGIN_ROOT",
)


def _resolve_launcher_cmd(launcher_cmd=DEFAULT_LAUNCHER, env=None):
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


def _is_agentik_command(cmd_str):
    return isinstance(cmd_str, str) and any(tok in cmd_str for tok in _LEGACY_AGENTIK_TOKENS)


_STATUSLINE_LAUNCHERS = ("agentik-harness", "claude-" + "session", "claude-" + "code-session")
_STATUSLINE_SCRIPT = "/hooks/band-statusline.sh"


_SHELL_PUNCTUATION = frozenset("();<>|&")


def _has_list_operator(cmd_str):
    """Whether shlex, splitting shell punctuation out, reads a list or pipe operator (`&&`, `||`,
    `|`, `;`, `&`) in `cmd_str` (row qa2-harness-sanitization R11). A redirection's `>&`, `<&`
    or `&>` is no list; an operator inside quotes is a word. Raises ValueError as shlex does."""
    lex = shlex.shlex(cmd_str, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    for tok in lex:
        if not tok or not set(tok) <= _SHELL_PUNCTUATION:
            continue
        bare = tok.replace(">&", "").replace("<&", "").replace("&>", "")
        if "|" in bare or ";" in bare or "&" in bare:
            return True
    return False


def _is_agentik_statusline(cmd_str):
    """Whether a `statusLine` command is one of agentik's own forms, read by shlex (row
    qa2-harness-sanitization R7, SPEC 5.4): `agentik-harness` or one of the session component's
    two earlier launcher names (_STATUSLINE_LAUNCHERS) then `statusline`;
    `agentik harness statusline`; a python then
    `-m claude_session.statusline`; `bash` or `sh` then one word naming CLAUDE_PLUGIN_ROOT and
    ending in `/hooks/band-statusline.sh`. Any other command is the user's own, and so is a
    shell list or pipeline whatever its first words (R11)."""
    if not isinstance(cmd_str, str):
        return False
    try:
        words = shlex.split(cmd_str)
        if _has_list_operator(cmd_str):
            return False
    except ValueError:
        return False
    if not words:
        return False
    base, rest = os.path.basename(words[0]), words[1:]
    if base in _STATUSLINE_LAUNCHERS:
        return rest[:1] == ["statusline"]
    if base == "agentik":
        return rest[:2] == ["harness", "statusline"]
    if base.startswith("python"):
        return rest[:2] == ["-m", "claude_session.statusline"]
    if base in ("bash", "sh"):
        return (len(rest) == 1 and "CLAUDE_PLUGIN_ROOT" in rest[0]
                and rest[0].endswith(_STATUSLINE_SCRIPT))
    return False


def _user_refresh_interval(val):
    """`val` when it is a finite number of at least 1 (not a bool), else None (row hb1 R2, F4)."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        num = float(val)
    except OverflowError:
        return None
    return val if math.isfinite(num) and num >= 1 else None


def _sync_claude_statusline(settings_path, launcher_cmd=DEFAULT_LAUNCHER, dry_run=False, force=False, env=None):
    """Ensure Claude Code `settings.json` configures the unified single-line `statusLine`."""
    with _settings_lock(settings_path, dry_run=dry_run):
        return _sync_claude_statusline_locked(settings_path, launcher_cmd, dry_run, force, env)


def _sync_claude_statusline_locked(settings_path, launcher_cmd, dry_run, force, env):
    resolved_cmd = _resolve_launcher_cmd(launcher_cmd, env=env)
    doc = {}
    if os.path.isfile(settings_path):
        try:
            with open(settings_path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if not isinstance(loaded, dict):
                return "unreadable"
            doc = loaded
        except (OSError, ValueError, RecursionError):  # deep nesting raises (row hb1 L5)
            return "unreadable"

    cur = doc.get("statusLine")
    # Row qa2-harness-sanitization R7 (SPEC 5.4, ADR 5): a statusLine that is no object, one of
    # another type, or a command that is not one of agentik's forms is the user's own and stays
    # unless --force; an object with no command and no other type is filled. A statusLine of
    # null is no object (R13): only a missing key is filled.
    if not force and "statusLine" in doc:
        if not isinstance(cur, dict) or cur.get("type", "command") != "command":
            return "preserved_custom"
        given = cur.get("command")
        if given not in (None, "") and not _is_agentik_statusline(given):
            return "preserved_custom"
    # Row hb1 F4: every key of the user's statusLine besides type and command stays (padding,
    # for one); only type, command and the interval are set.
    desired = dict(cur) if isinstance(cur, dict) else {}
    desired["type"] = "command"
    desired["command"] = "%s statusline --host claude" % resolved_cmd
    # Row hb1 R2: Claude Code re-runs the command on events alone unless `refreshInterval`
    # (seconds) is set; 60 keeps an idle session's usage current, and a value the user set
    # stays when it is a finite number of at least 1.
    kept = _user_refresh_interval(cur.get("refreshInterval") if isinstance(cur, dict) else None)
    if kept is not None:
        desired["refreshInterval"] = kept
    else:
        desired["refreshInterval"] = DEFAULT_REFRESH_INTERVAL
    if isinstance(cur, dict) and cur == desired:
        return "fresh"

    updated = dict(doc)
    updated["statusLine"] = desired
    try:
        text = json.dumps(updated, indent=2) + "\n"
    except RecursionError:  # a file deeper than the encoder goes (row hb1 L5)
        return "unreadable"
    return _write_if_changed(settings_path, text, dry_run=dry_run)


def _upsert_auggie_event_hook(event_list, cmd_str, matcher=None):
    cleaned = []
    for item in event_list if isinstance(event_list, list) else []:
        if not isinstance(item, dict):
            cleaned.append(item)
            continue
        inner = item.get("hooks")
        if isinstance(inner, list):
            kept = [
                h for h in inner
                if not (isinstance(h, dict) and _is_agentik_command(h.get("command")))
            ]
            if kept:
                copy_item = dict(item)
                copy_item["hooks"] = kept
                cleaned.append(copy_item)
        elif not _is_agentik_command(item.get("command")):
            cleaned.append(item)

    entry = {
        "hooks": [
            {
                "type": "command",
                "command": cmd_str,
                "timeout": 8000,
            }
        ]
    }
    if matcher is not None:
        entry = {"matcher": matcher, "hooks": entry["hooks"]}
    cleaned.append(entry)
    return cleaned


def _sync_auggie_settings(settings_path, launcher_cmd=DEFAULT_LAUNCHER, dry_run=False, env=None):
    """Configure Auggie `settings.json` with lifecycle guards (no unsupported `statusLine` key)."""
    with _settings_lock(settings_path, dry_run=dry_run):
        return _sync_auggie_settings_locked(settings_path, launcher_cmd, dry_run, env)


def _sync_auggie_settings_locked(settings_path, launcher_cmd, dry_run, env):
    resolved_cmd = _resolve_launcher_cmd(launcher_cmd, env=env)
    doc = {}
    if os.path.isfile(settings_path):
        try:
            with open(settings_path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if not isinstance(loaded, dict):
                return "unreadable"
            doc = loaded
        except (OSError, ValueError, RecursionError):  # deep nesting raises (row hb1 L5)
            return "unreadable"

    try:
        updated = json.loads(json.dumps(doc))
    except RecursionError:  # a file deeper than the encoder goes (row hb1 L5)
        return "unreadable"
    cur_sl = updated.get("statusLine")
    if (
        (isinstance(cur_sl, dict) and "agentik-harness" in str(cur_sl.get("command") or ""))
        or (isinstance(cur_sl, str) and "agentik-harness" in cur_sl)
    ):
        updated.pop("statusLine", None)

    hooks = updated.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    for ev in ("SessionStart", "UserPromptSubmit", "Stop"):
        hooks[ev] = _upsert_auggie_event_hook(
            hooks.get(ev), "%s hook --host auggie %s" % (resolved_cmd, ev)
        )
    hooks["PreToolUse"] = _upsert_auggie_event_hook(
        hooks.get("PreToolUse"),
        "%s hook --host auggie PreToolUse" % resolved_cmd,
        matcher=".*",
    )
    updated["hooks"] = hooks

    if updated == doc and os.path.isfile(settings_path):
        return "fresh"
    try:
        text = json.dumps(updated, indent=2) + "\n"
    except RecursionError:
        return "unreadable"
    return _write_if_changed(settings_path, text, dry_run=dry_run)


def sync_targets(host="all", repos=None, plugin_dir=None, dry_run=False, env=None, force=False):
    env = os.environ if env is None else env
    repos = [os.path.abspath(r) for r in (repos or [os.getcwd()])]
    primary_cwd = repos[0] if repos else os.getcwd()
    prefs, layers = load_merged_preferences(cwd=primary_cwd, env=env)
    hosts = ("agy", "claude", "auggie") if host == "all" else (host,)
    actions = []

    if "agy" in hosts:
        pdir = os.path.abspath(os.path.expanduser(plugin_dir)) if plugin_dir else default_agy_plugin_dir(env)
        rendered = render_agy_plugin_files(prefs)
        for rel, content in sorted(rendered.items()):
            dst = os.path.join(pdir, rel)
            st = _write_if_changed(dst, content, dry_run=dry_run)
            actions.append({"host": "agy", "target": dst, "status": st})
        for r in repos:
            ltop = find_ledger_top(r) or r
            if os.path.isfile(os.path.join(ltop, "DECISIONS.md")):
                res = sync_agents_md(ltop, dry_run=dry_run)
                actions.append({
                    "host": "agy",
                    "target": res.get("path", os.path.join(ltop, "AGENTS.md")),
                    "status": res.get("status", "skipped"),
                })

    if "auggie" in hosts:
        aug_settings = default_auggie_settings_path(env)
        aug_st = _sync_auggie_settings(aug_settings, dry_run=dry_run, env=env)
        actions.append({"host": "auggie", "target": aug_settings, "status": aug_st})
        rule_text = auggie_rules_markdown(prefs)
        commands = auggie_command_files(prefs)
        for r in repos:
            top = find_git_top(r) or r
            dst = os.path.join(top, ".augment", "rules", "agentik.md")
            st = _write_if_changed(dst, rule_text, dry_run=dry_run)
            actions.append({"host": "auggie", "target": dst, "status": st})
            for name, text in sorted(commands.items()):
                cdst = os.path.join(top, ".augment", "commands", name)
                cst = _write_if_changed(cdst, text, dry_run=dry_run)
                actions.append({"host": "auggie", "target": cdst, "status": cst})
            ltop = find_ledger_top(r) or r
            if os.path.isfile(os.path.join(ltop, "DECISIONS.md")):
                res = sync_agents_md(ltop, dry_run=dry_run)
                actions.append({
                    "host": "auggie",
                    "target": res.get("path", os.path.join(ltop, "AGENTS.md")),
                    "status": res.get("status", "skipped"),
                })

    if "claude" in hosts:
        home = env.get("HOME") or os.path.expanduser("~")
        csettings = default_claude_settings_path(env)
        if host == "claude" or os.path.isdir(os.path.dirname(csettings)):
            cst = _sync_claude_statusline(csettings, dry_run=dry_run, force=force, env=env)
            actions.append({"host": "claude", "target": csettings, "status": cst})
        inst_path = os.path.join(home, ".claude", "plugins", "installed_plugins.json")
        actions.append({
            "host": "claude",
            "target": inst_path,
            "status": "preserved" if os.path.isfile(inst_path) else "absent",
        })

    return {
        "ok": True,
        "host": host,
        "dry_run": bool(dry_run),
        "layers": [ly["path"] for ly in layers if ly["present"] and ly["path"]],
        "actions": actions,
    }


_SYNC_STATE = {
    "wrote": "ok",
    "fresh": "ok",
    "preserved": "ok",
    "would_write": "note",
    "absent": "note",
    "skipped": "note",
    "preserved_custom": "warn",
    "unreadable": "fail",
    "error": "fail",
}


def cmd_sync(args, out, err):
    env = getattr(args, "_env", None)
    t = term_from_args(args, out=out, err=err, env=env)
    if getattr(args, "plain", False) and getattr(args, "json", False):
        return refuse(t, "sync", "--json and --plain name two surfaces: give one")
    check = bool(getattr(args, "check", False))
    res = sync_targets(
        host=args.host,
        repos=args.repos,
        plugin_dir=args.plugin_dir,
        dry_run=args.dry_run or check,
        env=env,
        force=getattr(args, "force", False),
    )
    actions = res["actions"]
    states = [_sync_state(a["status"], check) for a in actions]
    if args.json:
        t.json(res)
        return term.grade_exit(states)  # review 1 F2: --json never changes the exit code
    if not actions:
        t.empty_section("sync")
        return 0
    rows = []
    for act, st in zip(actions, states):
        rows.append((st, [term.name(act["host"]), term.path(act["target"]), act["status"]], None))
    t.table(rows)
    return term.grade_exit(states)


def _sync_state(status, check=False):
    """`--check` grades a target that would be written as a fail: the host's files have drifted."""
    if check and status == "would_write":
        return "fail"
    return _SYNC_STATE.get(status, "note")
