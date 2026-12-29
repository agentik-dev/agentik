"""Stdlib-only YAML subset parser and layered preferences loader (Python 3.9+).

Supports nested mappings, inline `[a, b]` lists, indented `- scalar` lists,
indented `- key: value` list-of-mapping items (with nested keys and sublists),
multiline `|` / `>` / `>-` / `|-` scalar blocks, booleans, ints, floats, and
double/single-quoted strings.
"""

import copy
import json
import os
import stat
import subprocess

__all__ = [
    "DEFAULT_PREFERENCES",
    "HOST_CONFIG_CHOICES",
    "configured_default_host",
    "deep_merge",
    "dump_yaml",
    "find_git_top",
    "find_ledger_top",
    "is_ignored_workspace_path",
    "load_merged_preferences",
    "load_yaml_file",
    "parse_yaml",
    "resolve_clean_workspace",
]

HOST_CONFIG_CHOICES = ("auto", "agy", "claude", "auggie")

DEFAULT_PREFERENCES = {
    "version": 1,
    "defaults": {
        "host": "auto",
    },
    "narrative": {
        "default_mode": "technical",
        "tech_level": 4,
        "formality": 0.45,
        "directness": 0.85,
        "confidence": 0.80,
        "questions_style": "contextual_plain",
        "ban_em_dash": True,
    },
    "alignment": {
        "max_parallel_workers": 1,
        "max_parallel_disjoint_repos": 2,
        "autonomous_reversible_confidence": 0.80,
        "cutoff_severity": "S3",
        "backlog_file": "NICE_TO_HAVE.md",
        "handoff_file": "HANDOFF.md",
        "ledger_file": "DECISIONS.md",
        "questions_file": "OPEN-QUESTIONS.md",
        "dual_render": ["CLAUDE.md", "AGENTS.md"],
    },
    "context": {
        "avoid_compaction": True,
        "ceiling_tokens": 350000,
        "checkpoint_pct": 0.80,
        "respawn_pct": 0.90,
        "swarm_wave_cutoff_pct": 0.70,
        "swarm_drain_ceiling_tokens": 450000,
        "auto_handover_unattended": True,
        "auto_handover_interactive": True,
        "auto_rotate_tui": False,
        "auto_rotate_quiet_seconds": 30,
        "bounded_output_max_bytes": 4096,
        "thin_orchestrator_guards": False,
        "min_rotation_floor_seconds": 600,
        "max_rotations_24h": 12,
    },
    "pacing": {
        "cache_ttl_seconds": 180,
        "steady_max_5h": 0.65,
        "steady_max_pace_delta": 0.08,
        "paced_max_5h": 0.82,
        "paced_max_pace_delta": 0.15,
        "paced_cooldown_seconds": 90,
        "conserve_max_5h": 0.92,
        "conserve_max_7d": 0.85,
        "reserve_5h": 0.92,
        "reserve_7d": 0.95,
        "reset_buffer_seconds": 60,
        "routine_pivot_in_conserve": True,
    },
    "models": {
        "agy": {
            "frontier": "pro",
            "workhorse": "flash",
            "workhorse_fast": "flash_lite",
        },
        "claude": {
            "frontier": "opus",
            "workhorse": "sonnet",
            "workhorse_fast": "haiku",
        },
        "auggie": {
            "monthly_budget_usd": 200,
            "profile": "auggie_work",
            "allow_subagents": False,
        },
    },
    "command_guards": [],
}


def _parse_scalar(raw):
    s = raw.strip()
    if not s:
        return None
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        inner = s[1:-1]
        if s[0] == "'":
            return inner.replace("''", "'")
        return (
            inner.replace("\\n", "\n")
            .replace("\\t", "\t")
            .replace('\\"', '"')
            .replace("\\\\", "\\")
        )
    if " #" in s:
        s = s.split(" #", 1)[0].rstrip()
    if s in ("true", "True"):
        return True
    if s in ("false", "False"):
        return False
    if s in ("null", "Null", "~"):
        return None
    if s.startswith("[") and s.endswith("]"):
        return _parse_inline_list(s)
    if s == "{}":
        return {}
    try:
        if s.isdigit() or (s.startswith("-") and s[1:].isdigit()):
            return int(s)
        if "." in s:
            return float(s)
    except ValueError:
        pass
    return s


def _parse_inline_list(raw):
    body = raw.strip()[1:-1].strip()
    if not body:
        return []
    out, cur, quote = [], [], None
    for ch in body:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            cur.append(ch)
        elif ch == ",":
            item = "".join(cur).strip()
            if item:
                out.append(_parse_scalar(item))
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        out.append(_parse_scalar(tail))
    return out


def _strip_lines(text):
    out = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        out.append((indent, stripped, i))
        i += 1
    return out, lines


def _collect_block_scalar(raw_lines, start_line_idx, parent_indent, style):
    collected = []
    idx = start_line_idx + 1
    base_indent = None
    while idx < len(raw_lines):
        line = raw_lines[idx]
        if not line.strip():
            collected.append("")
            idx += 1
            continue
        ind = len(line) - len(line.lstrip(" "))
        if ind <= parent_indent:
            break
        if base_indent is None:
            base_indent = ind
        collected.append(line[base_indent:] if ind >= base_indent else line.lstrip(" "))
        idx += 1
    while collected and collected[-1] == "":
        collected.pop()
    if style.startswith(">"):
        text = " ".join(part.strip() for part in collected if part.strip())
    else:
        text = "\n".join(collected)
    if not style.endswith("-"):
        text += "\n"
    return text, idx


def _parse_block(tokens, pos, min_indent, raw_lines):
    if pos >= len(tokens):
        return {}, pos
    first_indent, first_str, _ = tokens[pos]
    if first_indent < min_indent:
        return {}, pos
    if first_str.startswith("- ") or first_str == "-":
        return _parse_seq(tokens, pos, first_indent, raw_lines)
    return _parse_map(tokens, pos, first_indent, raw_lines)


def _parse_map(tokens, pos, map_indent, raw_lines):
    result = {}
    while pos < len(tokens):
        indent, stripped, line_idx = tokens[pos]
        if indent < map_indent or stripped.startswith("- ") or stripped == "-":
            break
        if indent > map_indent:
            pos += 1
            continue
        key, sep, rest = stripped.partition(":")
        if not sep:
            pos += 1
            continue
        key = str(_parse_scalar(key))
        rest = rest.strip()
        if rest and rest.startswith("#"):
            rest = ""
        if rest in ("|", "|-", ">", ">-"):
            val, next_raw = _collect_block_scalar(raw_lines, line_idx, indent, rest)
            result[key] = val
            pos += 1
            while pos < len(tokens) and tokens[pos][2] < next_raw:
                pos += 1
            continue
        if rest == "":
            pos += 1
            if pos < len(tokens) and tokens[pos][0] > indent:
                val, pos = _parse_block(tokens, pos, tokens[pos][0], raw_lines)
                result[key] = val
            else:
                result[key] = None
        else:
            result[key] = _parse_scalar(rest)
            pos += 1
    return result, pos


def _parse_seq(tokens, pos, seq_indent, raw_lines):
    result = []
    while pos < len(tokens):
        indent, stripped, line_idx = tokens[pos]
        if indent < seq_indent:
            break
        if indent != seq_indent or not (stripped.startswith("- ") or stripped == "-"):
            break
        after = stripped[2:].strip() if stripped.startswith("- ") else ""
        if not after or after.startswith("#"):
            pos += 1
            if pos < len(tokens) and tokens[pos][0] > seq_indent:
                item, pos = _parse_block(tokens, pos, tokens[pos][0], raw_lines)
                result.append(item)
            else:
                result.append(None)
            continue
        # Check whether `- key: val` opens an inline mapping item.
        if ":" in after and not (after.startswith("'") or after.startswith('"')):
            k_raw, sep, v_raw = after.partition(":")
            if sep and " " not in k_raw.strip():
                k = str(_parse_scalar(k_raw))
                v_str = v_raw.strip()
                if v_str and v_str.startswith("#"):
                    v_str = ""
                item = {}
                if v_str in ("|", "|-", ">", ">-"):
                    val, next_raw = _collect_block_scalar(raw_lines, line_idx, seq_indent, v_str)
                    item[k] = val
                    pos += 1
                    while pos < len(tokens) and tokens[pos][2] < next_raw:
                        pos += 1
                elif v_str == "":
                    pos += 1
                    if pos < len(tokens) and tokens[pos][0] > seq_indent + 2:
                        sub, pos = _parse_block(tokens, pos, tokens[pos][0], raw_lines)
                        item[k] = sub
                    elif (
                        pos < len(tokens)
                        and tokens[pos][0] > seq_indent
                        and (tokens[pos][1].startswith("- ") or tokens[pos][1] == "-")
                    ):
                        sub, pos = _parse_seq(tokens, pos, tokens[pos][0], raw_lines)
                        item[k] = sub
                    else:
                        item[k] = None
                else:
                    item[k] = _parse_scalar(v_str)
                    pos += 1
                if pos < len(tokens) and tokens[pos][0] > seq_indent:
                    extra, pos = _parse_map(tokens, pos, tokens[pos][0], raw_lines)
                    if isinstance(extra, dict):
                        item.update(extra)
                result.append(item)
                continue
        result.append(_parse_scalar(after))
        pos += 1
    return result, pos


def parse_yaml(text):
    tokens, raw_lines = _strip_lines(text or "")
    if not tokens:
        return {}
    parsed, _ = _parse_block(tokens, 0, tokens[0][0], raw_lines)
    return parsed if isinstance(parsed, dict) else {"items": parsed}


def load_yaml_file(path):
    with open(path, encoding="utf-8") as fh:
        return parse_yaml(fh.read())


def deep_merge(base, override):
    out = copy.deepcopy(base)
    if not isinstance(override, dict):
        return out
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def find_git_top(start):
    cur = os.path.abspath(start)
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    while True:
        if os.path.exists(os.path.join(cur, ".git")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


LEDGER_MARKS = (b"DECISIONS.md", b"decisions")
MARKETPLACE_LIMIT = 1048576


def _git_work_top(start):
    """Git's own top of `start`'s work tree (`git rev-parse --show-toplevel`, hq ruling R2a
    rule 1), a linked work tree's own top; None outside a work tree. An exported `GIT_DIR` or
    `GIT_WORK_TREE` is dropped for this call, so that the start folder alone decides."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE")}
    try:
        out = subprocess.run(["git", "-C", start, "rev-parse", "--show-toplevel"], env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    top = out.stdout.decode("utf-8", "surrogateescape").strip()
    if out.returncode != 0 or not top or not os.path.isdir(top):
        return None
    return top


def _read_marketplace(top):
    """The top's marketplace file, parsed, or None (hq ruling R2a rule 2a): only a regular
    file of at most MARKETPLACE_LIMIT bytes is opened; any failure to read or parse it is None."""
    path = os.path.join(top, ".claude-plugin", "marketplace.json")
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MARKETPLACE_LIMIT:
            return None
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > MARKETPLACE_LIMIT:
                return None
            raw = os.read(fd, MARKETPLACE_LIMIT + 1)
        finally:
            os.close(fd)
        if len(raw) > MARKETPLACE_LIMIT:
            return None
        return json.loads(raw.decode("utf-8"))
    except Exception:  # rule 2a: a hostile or broken file registers nothing, raises nothing
        return None


def _registered_paths(top):
    """Relative paths the top's marketplace file registers: each string source inside the
    repo and its ancestors below the top. No file, or one that does not parse: none."""
    data = _read_marketplace(top)
    plugins = data.get("plugins") if isinstance(data, dict) else None
    if not isinstance(plugins, list):
        return []
    out, seen = [], set()
    for entry in plugins:
        if not isinstance(entry, dict):
            continue
        source = entry.get("source")
        if not isinstance(source, str) or not source or "\x00" in source or source.startswith("/"):
            continue
        parts = [p for p in source.split("/") if p not in ("", ".")]
        if not parts or ".." in parts:
            continue
        for depth in range(len(parts), 0, -1):
            rel = "/".join(parts[:depth])
            if rel not in seen:
                seen.add(rel)
                out.append(rel)
    return out


def _holds_marks(folder, marks):
    try:
        names = set(os.listdir(os.fsencode(folder)))
    except (OSError, ValueError):
        return False
    return all(m in names for m in marks)


def _identity(path):
    """(device, inode) of `path`, or None where it cannot be read (rule 5a)."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return (st.st_dev, st.st_ino)


def find_ledger_top(start, marks=LEDGER_MARKS, top=None):
    """The folder of the ledger `start` belongs to, by the bounded lookup (hq ruling R2a).

    The top is git's own (`git rev-parse --show-toplevel` in the start folder). The candidates
    are the top and the paths its `.claude-plugin/marketplace.json` registers; a candidate
    holds a ledger where its listing has every name of `marks`, compared exactly. The answer
    is the deepest such candidate that is the start folder or an ancestor of it, by the
    folder's identity (rule 5a), else the top; None outside a git work tree, as before.
    `top`, where given, is taken as the top with no subprocess: the status bar's path only.
    """
    here = os.path.realpath(start)
    # A file, or a path not made yet, starts at its nearest existing folder, as the walk did.
    while not os.path.isdir(here):
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent
    if top is None:
        top = _git_work_top(here)
    if top is None:
        return None
    # The identities of the start folder and its own parents, up to the top and no further,
    # held in a set for rule 5a's identity test, as decisions holds them (row mr3e-converge R6):
    # one stat per parent and one per candidate.
    last, within, cur = _identity(top), set(), here
    while True:
        own = _identity(cur)
        if own is not None:
            within.add(own)
        if own is not None and own == last:
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    best, best_depth = top, -1
    for rel in [""] + _registered_paths(top):
        parts = rel.split("/") if rel else []
        cand = os.path.join(top, *parts) if parts else top
        if _identity(cand) not in within:
            continue
        if len(parts) > best_depth and _holds_marks(cand, marks):
            best, best_depth = cand, len(parts)
    return best


def is_ignored_workspace_path(path, env=None):
    """True when `path` lies under host plugin, config, cache, or state dotdirs."""
    if not path or not isinstance(path, str):
        return True
    env = os.environ if env is None else env
    expanded = os.path.expanduser(path)
    norm = os.path.abspath(expanded)
    real = os.path.realpath(norm)
    bad_roots = []
    home = env.get("HOME") or os.path.expanduser("~")
    if home:
        for h in (os.path.abspath(home), os.path.realpath(home)):
            for sub in (".gemini", ".claude", ".local", ".config", ".augment", ".cache"):
                bad_roots.append(os.path.join(h, sub))
    for key in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "AGENTIK_AGY_PLUGIN_DIR"):
        val = env.get(key)
        if val:
            v_exp = os.path.expanduser(val)
            bad_roots.append(os.path.abspath(v_exp))
            bad_roots.append(os.path.realpath(v_exp))
    for root in bad_roots:
        if not root:
            continue
        for cand in (norm, real):
            if cand == root or cand.startswith(root + os.sep):
                return True
    for marker in (
        os.sep + ".gemini" + os.sep,
        os.sep + ".claude" + os.sep + "plugins" + os.sep,
    ):
        if marker in (norm + os.sep) or marker in (real + os.sep):
            return True
    return False


def _safe_getcwd():
    try:
        return os.getcwd()
    except OSError:
        return None


def resolve_clean_workspace(candidates, env=None, fallback_workspaces=()):
    """Resolve a repository/workspace path, skipping host/plugin/state dotdirs (`~/.gemini`, etc.)."""
    env = os.environ if env is None else env
    cands = [c for c in (candidates or ()) if c and isinstance(c, str)]
    for c in cands:
        if is_ignored_workspace_path(c, env):
            continue
        top = find_git_top(c)
        if top and not is_ignored_workspace_path(top, env):
            return top
    for c in cands:
        if not is_ignored_workspace_path(c, env):
            return os.path.abspath(os.path.expanduser(c))
    for fw in (fallback_workspaces or ()):
        if fw and isinstance(fw, str) and not is_ignored_workspace_path(fw, env):
            top = find_git_top(fw)
            if top and not is_ignored_workspace_path(top, env):
                return top
            return os.path.abspath(os.path.expanduser(fw))
    for pwd_cand in (env.get("PWD"), _safe_getcwd()):
        if pwd_cand and os.path.isdir(pwd_cand) and not is_ignored_workspace_path(pwd_cand, env):
            top = find_git_top(pwd_cand)
            if top and not is_ignored_workspace_path(top, env):
                return top
            return os.path.abspath(pwd_cand)
    return ""


def _config_home(env):
    xdg = env.get("XDG_CONFIG_HOME")
    if xdg:
        return os.path.abspath(os.path.expanduser(xdg))
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(os.path.abspath(home), ".config")


def configured_default_host(prefs):
    """Extract configured session host from `defaults.host` or `host.default` (default `'auto'`)."""
    prefs = prefs if isinstance(prefs, dict) else {}
    defaults_blk = prefs.get("defaults")
    d_host = ""
    if isinstance(defaults_blk, dict) and defaults_blk.get("host") is not None:
        d_host = str(defaults_blk["host"]).strip().lower()
    host_blk = prefs.get("host")
    h_default = ""
    if isinstance(host_blk, dict) and host_blk.get("default") is not None:
        h_default = str(host_blk["default"]).strip().lower()
    elif isinstance(host_blk, str) and host_blk.strip():
        h_default = host_blk.strip().lower()
    if d_host and d_host != "auto":
        return d_host
    if h_default:
        return h_default
    return d_host or "auto"


def _extract_host_defaults_only(doc):
    if not isinstance(doc, dict):
        return {}
    sub = {}
    if isinstance(doc.get("defaults"), dict):
        sub["defaults"] = copy.deepcopy(doc["defaults"])
    if "host" in doc:
        sub["host"] = copy.deepcopy(doc["host"])
    return sub


def load_merged_preferences(cwd=None, env=None, sources=None, *, user_only=False):
    """Return `(merged_preferences, layers)` from default, user, tree, repo, and local files."""
    env = os.environ if env is None else env
    merged = copy.deepcopy(DEFAULT_PREFERENCES)
    layers = [{"name": "default", "path": None, "present": True, "travels": False}]

    cfg_home = _config_home(env)
    for sub_cfg in (
        os.path.join(cfg_home, "agentik", "suite", "config.yaml"),
        os.path.join(cfg_home, "agentik", "harness", "config.yaml"),
    ):
        if os.path.isfile(sub_cfg):
            merged = deep_merge(merged, _extract_host_defaults_only(load_yaml_file(sub_cfg)))

    def merge_file(path, layer):
        # The two user files share a layer. Keep the exact supplying file even
        # when the later file or a higher layer changes another context key.
        doc = load_yaml_file(path)
        context = doc.get("context")
        key = "auggie_ceiling_tokens"
        if isinstance(context, dict) and key in context:
            value = context[key]
            if type(value) is not int or value <= 0:
                del context[key]
            elif sources is not None:
                sources["context." + key] = (layer, path)
        return deep_merge(merged, doc)

    prefs_path = os.path.join(cfg_home, "agentik", "preferences.yaml")
    cfg_path = os.path.join(cfg_home, "agentik", "config.yaml")
    prefs_present = os.path.isfile(prefs_path)
    cfg_present = os.path.isfile(cfg_path)
    user_present = prefs_present or cfg_present
    user_path = cfg_path if cfg_present else prefs_path
    layers.append({"name": "user", "path": user_path, "present": user_present, "travels": False})
    if prefs_present:
        merged = merge_file(prefs_path, "user")
    if cfg_present:
        merged = merge_file(cfg_path, "user")

    if user_only:
        return merged, layers

    top = find_git_top(os.getcwd() if cwd is None else cwd)
    if top:
        tree_dir = os.path.dirname(top)
        tree_cfg = os.path.join(tree_dir, ".agentik", "config.yaml")
        tree_present = os.path.isfile(tree_cfg)
        if tree_present:
            layers.append({"name": "tree", "path": tree_cfg, "present": True, "travels": False})
            merged = merge_file(tree_cfg, "tree")

        claude_repo_cfg = os.path.join(top, ".claude", "agentik", "config.yaml")
        if os.path.isfile(claude_repo_cfg):
            merged = deep_merge(merged, _extract_host_defaults_only(load_yaml_file(claude_repo_cfg)))

        repo_cfg = os.path.join(top, ".agentik", "config.yaml")
        repo_present = os.path.isfile(repo_cfg)
        layers.append({"name": "repo", "path": repo_cfg, "present": repo_present, "travels": True})
        if repo_present:
            merged = merge_file(repo_cfg, "repo")

        local_cfg = os.path.join(top, ".agentik", "config.local.yaml")
        local_present = os.path.isfile(local_cfg)
        layers.append({"name": "local", "path": local_cfg, "present": local_present, "travels": False})
        if local_present:
            merged = merge_file(local_cfg, "local")

    return merged, layers


def _fmt_scalar(v):
    if v is True:
        return "true"
    if v is False:
        return "false"
    if v is None:
        return "null"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if not s or any(c in s for c in (":", "#", "[", "]", "{", "}", "\n", '"')):
        escaped = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return '"%s"' % escaped
    return s


def dump_yaml(data, indent=0):
    pad = " " * indent
    lines = []
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, dict):
                lines.append("%s%s:" % (pad, k))
                lines.append(dump_yaml(v, indent + 2).rstrip("\n"))
            elif isinstance(v, list):
                if not v:
                    lines.append("%s%s: []" % (pad, k))
                elif all(not isinstance(x, (dict, list)) for x in v) and len(v) <= 4:
                    lines.append("%s%s: [%s]" % (pad, k, ", ".join(_fmt_scalar(x) for x in v)))
                else:
                    lines.append("%s%s:" % (pad, k))
                    lines.append(dump_yaml(v, indent + 2).rstrip("\n"))
            else:
                lines.append("%s%s: %s" % (pad, k, _fmt_scalar(v)))
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                items = list(item.items())
                if not items:
                    lines.append("%s- {}" % pad)
                    continue
                first_k, first_v = items[0]
                if isinstance(first_v, (dict, list)):
                    lines.append("%s- %s:" % (pad, first_k))
                    lines.append(dump_yaml(first_v, indent + 4).rstrip("\n"))
                else:
                    lines.append("%s- %s: %s" % (pad, first_k, _fmt_scalar(first_v)))
                for rest_k, rest_v in items[1:]:
                    if isinstance(rest_v, (dict, list)):
                        lines.append("%s  %s:" % (pad, rest_k))
                        lines.append(dump_yaml(rest_v, indent + 4).rstrip("\n"))
                    else:
                        lines.append("%s  %s: %s" % (pad, rest_k, _fmt_scalar(rest_v)))
            else:
                lines.append("%s- %s" % (pad, _fmt_scalar(item)))
    return "\n".join(lines) + "\n"
