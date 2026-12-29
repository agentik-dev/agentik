"""`sync`: compile declarative Agentik preferences into Antigravity, Claude Code, and Auggie targets."""

import contextlib
import fcntl
import hashlib
import json
import math
import os
import shlex
import stat

from agentik_term import term

from .agy_assets import render_agy_plugin_files
from .band import state_dir
from .decisions_bridge import sync_agents_md
from .drivers import _check_doc_depth, compile_auggie_settings
from .term_io import refuse, term_from_args
from .yaml_lite import find_ledger_top, load_merged_preferences

__all__ = [
    "SyncSettingsError",
    "cmd_sync",
    "default_agy_plugin_dir",
    "default_auggie_settings_path",
    "default_claude_settings_path",
    "merge_auggie_settings",
    "sync_targets",
]


class SyncSettingsError(ValueError):
    """Raised when a user-level settings JSON file is malformed or structurally invalid."""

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
def _settings_lock(path, dry_run=False, env=None):
    """Hold an exclusive advisory `flock` on an out-of-tree lock file under `state_dir(env)/locks`
    and, when the target's parent directory already exists, on that directory fd as well.

    Serializes concurrent user-home settings merges even before `~/.augment` or `~/.claude` exists,
    honors folder-level advisory locks (row hb1 L2), and writes zero lock files inside host folders.
    """
    out_fd = None
    dir_fd = None
    if not dry_run:
        try:
            locks_dir = os.path.join(state_dir(env), "locks")
            os.makedirs(locks_dir, mode=0o700, exist_ok=True)
            key = hashlib.sha256(os.path.realpath(path).encode("utf-8")).hexdigest()[:16]
            lpath = os.path.join(locks_dir, "sync-%s.lock" % key)
            out_fd = os.open(lpath, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            out_fd = None
        try:
            dir_fd = os.open(os.path.dirname(os.path.realpath(path)) or ".", os.O_RDONLY)
        except OSError:
            dir_fd = None
    try:
        if out_fd is not None:
            fcntl.flock(out_fd, fcntl.LOCK_EX)
        if dir_fd is not None:
            fcntl.flock(dir_fd, fcntl.LOCK_EX)
        yield
    finally:
        for fd in (dir_fd, out_fd):
            if fd is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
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


_WORD_PUNCTUATION = frozenset("_./-+:@,~ ")  # with letters and digits, all a word may hold (R21)
# The script's word: the variable, in braces or bare, then _STATUSLINE_SCRIPT, and no path of the
# user's beside them (R24); {the word as shlex gives it: its spellings, unquoted or in double
# quotes, the variable alone or the whole}, since a shell expands no variable in single quotes or
# after a backslash (R25)
_SCRIPT_WORDS = {var + _STATUSLINE_SCRIPT: tuple(form % (var, _STATUSLINE_SCRIPT)
                                                 for form in ('%s%s', '"%s%s"', '"%s"%s'))
                 for var in ("${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT")}


def _is_plain_word(word):
    """Whether `word`, as shlex gives it, holds only letters, digits and _WORD_PUNCTUATION (row
    qa2-harness-sanitization R21). shlex leaves a redirection, an assignment or a substitution
    joined to its word, and a quoted character reads as the bare one, so the line is kept."""
    return all(ch.isalnum() or ch in _WORD_PUNCTUATION for ch in word)


def _is_agentik_statusline(cmd_str):
    """Whether a `statusLine` command is one of agentik's own forms, read by shlex (row
    qa2-harness-sanitization R7, SPEC 5.4): `agentik-harness` or one of the session component's
    two earlier launcher names (_STATUSLINE_LAUNCHERS) then `statusline`;
    `agentik harness statusline`; a python then
    `-m claude_session.statusline`; each of these with at most `--host <h>` after it (R14);
    `bash` or `sh` then one word, the variable CLAUDE_PLUGIN_ROOT followed by
    `/hooks/band-statusline.sh`, as the shell expands it (_SCRIPT_WORDS, R24, R25). Any other
    command is the user's own, and so is one of two lines (R14) or with another word that is not
    plain (_is_plain_word, R21)."""
    # shlex splits at a newline, a list to the shell, and at a return, a character of its word
    if not isinstance(cmd_str, str) or "\n" in cmd_str or "\r" in cmd_str:
        return False
    try:
        words = shlex.split(cmd_str)
    except ValueError:
        return False
    if not words:
        return False
    base, rest = os.path.basename(words[0]), words[1:]
    if base in ("bash", "sh"):
        return (len(rest) == 1 and _is_plain_word(words[0])
                and cmd_str.split()[-1] in _SCRIPT_WORDS.get(rest[0], ()))
    if not all(map(_is_plain_word, words)):
        return False
    form = rest[:-2] if len(rest) > 2 and rest[-2] == "--host" else rest
    if base in _STATUSLINE_LAUNCHERS:
        return form == ["statusline"]
    if base == "agentik":
        return form == ["harness", "statusline"]
    if base.startswith("python"):
        return form == ["-m", "claude_session.statusline"]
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
    with _settings_lock(settings_path, dry_run=dry_run, env=env):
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
    command = "%s statusline --host claude" % resolved_cmd
    # Row qa2-harness-sanitization R7 (SPEC 5.4, ADR 5): a statusLine that is no object, one of
    # another type, or a command that is not one of agentik's forms is the user's own and stays
    # unless --force; an object with no command and no other type is filled. A statusLine of
    # null is no object (R13): only a missing key is filled. The command `sync` would write now
    # is its own whatever the home's path holds (R22).
    if not force and "statusLine" in doc:
        if not isinstance(cur, dict) or cur.get("type", "command") != "command":
            return "preserved_custom"
        given = cur.get("command")
        if given not in (None, "", command) and not _is_agentik_statusline(given):
            return "preserved_custom"
    # Row hb1 F4: every key of the user's statusLine besides type and command stays (padding,
    # for one); only type, command and the interval are set.
    desired = dict(cur) if isinstance(cur, dict) else {}
    desired["type"] = "command"
    desired["command"] = command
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


def _reject_json_constant(val):
    raise ValueError("invalid JSON constant %s" % val)


def merge_auggie_settings(doc, launcher):
    """Compile and merge user-level Auggie settings via `drivers.compile_auggie_settings`."""
    return compile_auggie_settings(doc, launcher)


def _sync_auggie_settings(settings_path, launcher_cmd=DEFAULT_LAUNCHER, dry_run=False, env=None):
    """Configure Auggie `settings.json` under an out-of-tree lock via `drivers.compile_auggie_settings`."""
    with _settings_lock(settings_path, dry_run=dry_run, env=env):
        return _sync_auggie_settings_locked(settings_path, launcher_cmd, dry_run, env)


def _sync_auggie_settings_locked(settings_path, launcher_cmd, dry_run, env):
    resolved_cmd = _resolve_launcher_cmd(launcher_cmd, env=env)
    doc = None
    if os.path.lexists(settings_path):
        if os.path.isdir(settings_path):
            raise SyncSettingsError("%s: settings path is a directory" % settings_path)
        try:
            with open(settings_path, encoding="utf-8") as fh:
                raw = fh.read()
            doc = json.loads(raw, parse_constant=_reject_json_constant)
            _check_doc_depth(doc)
        except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise SyncSettingsError("%s: malformed Auggie settings JSON (%s)" % (settings_path, exc)) from None

    try:
        updated = merge_auggie_settings(doc, resolved_cmd)
        text = json.dumps(updated, indent=2, allow_nan=False) + "\n"
    except (ValueError, TypeError, RecursionError) as exc:
        raise SyncSettingsError("%s: invalid Auggie settings document (%s)" % (settings_path, exc)) from None

    if doc is not None and updated == doc:
        return "fresh"
    return _write_if_changed(settings_path, text, dry_run=dry_run)


def _present_paths(layers):
    return [layer["path"] for layer in layers if layer["present"] and layer["path"]]


def sync_targets(host="all", repos=None, plugin_dir=None, dry_run=False, env=None, force=False, driver=None,
                 instructions=False):
    env = os.environ if env is None else env
    eff_host = driver if driver is not None else host
    repos = [os.path.abspath(r) for r in (repos or [os.getcwd()])]
    if eff_host == "codex":
        from . import codex
        try:
            return codex.sync(env, repos, dry_run, instructions)
        except (OSError, ValueError, RecursionError) as exc:
            raise SyncSettingsError(str(exc)) from exc
    if instructions:
        raise SyncSettingsError("--instructions requires --host codex")
    # The native plugin is shared by every repository, including the current
    # working directory. Never choose its settings from a repository layer.
    try:
        prefs, layers = load_merged_preferences(env=env, user_only=True)
        repo_layers = {}
        for repo in repos:
            _, local = load_merged_preferences(cwd=repo, env=env)
            repo_layers[repo] = _present_paths(local)
    except (OSError, ValueError, RecursionError) as exc:
        raise SyncSettingsError(str(exc)) from exc
    hosts = ("agy", "claude", "auggie") if eff_host == "all" else (eff_host,)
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
        for r in repos:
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
        if eff_host == "claude" or os.path.isdir(os.path.dirname(csettings)):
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
        "host": eff_host,
        "dry_run": bool(dry_run),
        "layers": _present_paths(layers),
        "repo_layers": repo_layers,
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
    as_json = bool(getattr(args, "json", False))
    if getattr(args, "plain", False) and as_json:
        return refuse(t, "sync", "--json and --plain name two surfaces: give one")
    check = bool(getattr(args, "check", False))
    target_host = getattr(args, "driver", None) or getattr(args, "host", "all") or "all"
    try:
        res = sync_targets(
            host=target_host,
            repos=args.repos,
            instructions=getattr(args, "instructions", False),
            plugin_dir=args.plugin_dir,
            dry_run=args.dry_run or check,
            env=env,
            force=getattr(args, "force", False),
        )
    except SyncSettingsError as exc:
        if as_json:
            t.json({"ok": False, "host": target_host, "error": str(exc)})
            return 2
        return refuse(t, "sync", str(exc))
    actions = res["actions"]
    states = [_sync_state(a["status"], check) for a in actions]
    if as_json:
        t.json(res)
        return term.grade_exit(states)  # review 1 F2: --json never changes the exit code
    if not actions:
        t.empty_section("sync")
        return 0
    rows = []
    for act, st in zip(actions, states):
        rows.append((st, [term.name(act["host"]), term.path(act["target"]), act["status"]], None))
    t.table(rows)
    if target_host == "codex":
        for action in actions:
            if action.get("diff"):
                out.write(action["diff"])
        out.write(res["sandbox"] + "\n")
    return term.grade_exit(states)


def _sync_state(status, check=False):
    """`--check` grades a target that would be written as a fail: the host's files have drifted."""
    if check and status == "would_write":
        return "fail"
    return _SYNC_STATE.get(status, "note")
