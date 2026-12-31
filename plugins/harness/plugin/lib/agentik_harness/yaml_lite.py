"""Stdlib-only YAML subset parser and layered preferences loader (Python 3.9+).

Supports nested mappings, inline `[a, b]` lists, indented `- scalar` lists,
indented `- key: value` list-of-mapping items (with nested keys and sublists),
multiline `|` / `>` / `>-` / `|-` scalar blocks, booleans, ints, floats, and
double/single-quoted strings.
"""

import copy
import json
import os
import re
import stat
import subprocess

__all__ = [
    "DEFAULT_PREFERENCES",
    "YamlError",
    "HOST_CONFIG_CHOICES",
    "config_home",
    "safe_getcwd",
    "configured_default_host",
    "host_preference",
    "deep_merge",
    "dump_yaml",
    "find_git_top",
    "find_ledger_top",
    "is_ignored_workspace_path",
    "load_merged_preferences",
    "load_yaml_file",
    "parse_yaml",
    "preferences_or_defaults",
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


class YamlError(ValueError):
    """An invalid preference or vocabulary file."""


def _quote_end(text, start):
    """Offset of the quote that closes the one at `start`, or -1."""
    quote = text[start]
    i = start + 1
    while i < len(text):
        ch = text[i]
        if ch == "\\" and quote == '"':
            i += 2
            continue
        if ch == quote:
            if quote == "'" and text[i + 1:i + 2] == "'":
                i += 2
                continue
            return i
        i += 1
    return -1


def _list_marks(body, delimiter):
    """Offsets of `delimiter` in an inline list's text outside its quoted items.

    A quote opens only where an item begins, so an apostrophe inside a plain item is text.
    A comment mark is `#` after a space, as in a plain value. In the comment scan a quote opens
    a quoted item only where its closing quote is followed, after spaces, by `,`, `]` or the
    end of the text. At any other quote the scan yields -1 and stops: the list is not one its
    quotes can read, so a quote in the comment never hides the mark and the caller cuts at the
    first ` #`, as the base cut.
    """
    i, item_start = 0, True
    while i < len(body):
        ch = body[i]
        if item_start and ch in "'\"":
            end = _quote_end(body, i)
            if end < 0 and delimiter != "#":
                return  # an unclosed quote holds the rest of the list, as before
            if delimiter == "#" and (end < 0 or body[end + 1:].lstrip(" ")[:1] not in ("", ",", "]")):
                yield -1  # a quote that opens no item: the caller cuts as the base cut
                return
            i, item_start = end + 1, False
            continue
        if ch == delimiter and (delimiter != "#" or (i and body[i - 1] == " ")):
            yield i
        if ch in "[,":
            item_start = True
        elif not ch.isspace():
            item_start = False
        i += 1


# The base reader's escapes, decoded once, plus \r and \uXXXX. A \uXXXX of a printable ASCII
# character and every other escape (\b, \f, \s, \d) stay text, so a regex keeps its meaning.
_ESCAPES = re.compile(r'\\(?:u[0-9a-fA-F]{4}|["\\nrt])')


def _unescape(match):
    text = match[0]
    if text[1] == "u" and " " <= chr(int(text[2:], 16)) <= "~":
        return text
    return json.loads('"' + text + '"')


def _parse_scalar(raw):
    s = raw.strip()
    if not s:
        return None
    if s[0] in ("'", '"'):
        # A comment after a closing quote is not part of the value.
        end = _quote_end(s, 0)
        if 0 < end < len(s) - 1 and s[end + 1].isspace() and s[end + 1:].lstrip().startswith("#"):
            s = s[:end + 1]
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        inner = s[1:-1]
        if s[0] == "'":
            return inner.replace("''", "'")
        return _ESCAPES.sub(_unescape, inner)
    if s.startswith("["):
        cut = next(_list_marks(s, "#"), None)
        if cut is not None and cut >= 0:
            s = s[:cut].rstrip()
        if (cut == -1 or not s.endswith("]")) and " #" in s:
            s = s.split(" #", 1)[0].rstrip()  # no list the quotes can read: cut as the base cut
    elif " #" in s:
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
    out, start = [], 0
    for end in list(_list_marks(body, ",")) + [len(body)]:
        item = body[start:end].strip()
        if item:
            out.append(_parse_scalar(item))
        start = end + 1
    return out


# A key's block scalar header may carry a comment (`key: |- # note`).
_BLOCK_HEADER = re.compile(r"([|>]-?)\s+#")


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


def _is_key_line(stripped):
    """A line that `_parse_seq` would read as a mapping key: `name:` with no space in the name."""
    if stripped.startswith(("- ", "#", "'", '"')) or stripped == "-":
        return False
    key, sep, _ = stripped.partition(":")
    return bool(sep) and bool(key.strip()) and " " not in key.strip()


def _collect_block_scalar(raw_lines, start_line_idx, parent_indent, style, key_col=None):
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
        if key_col is not None and ind <= key_col and _is_key_line(line.strip()):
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
            # A stray indented line is ignored, never an error: one bad line in the user's
            # settings must not deny a tool call or stop the status line (hold 1 of pile B).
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
        header = _BLOCK_HEADER.match(rest)
        if header:
            rest = header[1]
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
                    # A sibling key in the key's column, past the dash and its spaces, or left
                    # of it ends the block; any other line reads as before.
                    key_col = seq_indent + len(stripped) - len(stripped[1:].lstrip(" "))
                    val, next_raw = _collect_block_scalar(raw_lines, line_idx, seq_indent, v_str,
                                                          key_col=key_col)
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
    try:
        with open(path, encoding="utf-8") as fh:
            return parse_yaml(fh.read())
    except (ValueError, RecursionError) as exc:
        raise YamlError(f"{path}: {exc}") from exc


def preferences_or_defaults(cwd=None, env=None, user_only=False):
    """`load_merged_preferences`, or the defaults where a settings file cannot be read.

    For hooks and the status line: a bad settings file never denies a tool call or stops a
    status line or Stop hook."""
    try:
        return load_merged_preferences(cwd=cwd, env=env, user_only=user_only)
    except (YamlError, OSError):
        return copy.deepcopy(DEFAULT_PREFERENCES), [
            {"name": "default", "path": None, "present": True, "travels": False}]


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


def safe_getcwd():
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
    for pwd_cand in (env.get("PWD"), safe_getcwd()):
        if pwd_cand and os.path.isdir(pwd_cand) and not is_ignored_workspace_path(pwd_cand, env):
            top = find_git_top(pwd_cand)
            if top and not is_ignored_workspace_path(top, env):
                return top
            return os.path.abspath(pwd_cand)
    return ""


def config_home(env):
    xdg = env.get("XDG_CONFIG_HOME")
    if xdg:
        return os.path.abspath(os.path.expanduser(xdg))
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(os.path.abspath(home), ".config")


def host_preference(prefs):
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
        return "defaults.host", d_host
    if h_default:
        return ("host.default" if isinstance(host_blk, dict) else "host"), h_default
    return "defaults.host", d_host or "auto"


def configured_default_host(prefs):
    return host_preference(prefs)[1]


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

    def merge_file(path, layer, *, host_only=False, optional=False):
        nonlocal merged
        present = os.path.isfile(path)
        if present or not optional:
            layers.append({"name": layer, "path": path, "present": present, "travels": layer == "repo" and not host_only})
        if not present:
            return
        doc = load_yaml_file(path)
        if host_only:
            doc = _extract_host_defaults_only(doc)
        # Null inherits the previous value and its source. Only a valid Auggie
        # override supersedes the automatic window or an earlier token limit.
        for section, block in list(doc.items()):
            if block is None or (isinstance(DEFAULT_PREFERENCES.get(section), dict)
                                 and not isinstance(block, dict)):
                del doc[section]
            elif isinstance(block, dict):
                for name, value in list(block.items()):
                    key = section + "." + name
                    if value is None or (key == "context.auggie_ceiling_tokens"
                                         and (type(value) is not int or value <= 0)):
                        del block[name]
                    elif sources is not None:
                        sources[key] = (layer, path)
            elif sources is not None:
                sources[section] = (layer, path)
        merged = deep_merge(merged, doc)

    cfg = os.path.join(config_home(env), "agentik")
    for tool in ("suite", "harness"):
        merge_file(os.path.join(cfg, tool, "config.yaml"), "user", host_only=True, optional=True)
    user = os.path.join(cfg, "config.yaml")
    merge_file(os.path.join(cfg, "preferences.yaml"), "user", optional=os.path.isfile(user))
    merge_file(user, "user", optional=True)
    if not user_only:
        start = cwd or safe_getcwd()
        top = find_git_top(start) if start else None
        if top:
            merge_file(os.path.join(os.path.dirname(top), ".agentik", "config.yaml"), "tree", optional=True)
            merge_file(os.path.join(top, ".claude", "agentik", "config.yaml"), "repo",
                       host_only=True, optional=True)
            merge_file(os.path.join(top, ".agentik", "config.yaml"), "repo")
            merge_file(os.path.join(top, ".agentik", "config.local.yaml"), "local")
    return merged, layers


_JSON_ESCAPE = re.compile(r"\\.")
_WRITTEN = {"\\b": "\\u0008", "\\f": "\\u000c"}


def _fmt_scalar(v):
    if v is True:
        return "true"
    if v is False:
        return "false"
    if v is None:
        return "null"
    if isinstance(v, float):
        # The reader takes a float only with a dot, so 1e-05 is written 1.0e-05.
        text = str(v)
        if "e" in text and "." not in text:
            text = text.replace("e", ".0e", 1)
        return text
    if isinstance(v, int):
        return str(v)
    s = str(v)
    if (not s or s != s.strip() or s.startswith(("-", "|", ">", "'"))
            or any(c in s for c in ":#[]{},\"\\")
            or any(not c.isprintable() for c in s)
            or not isinstance(_parse_scalar(s), str)):
        # \b and \f stay text for the reader, so a backspace and a form feed are written as \uXXXX.
        text = json.dumps(s, ensure_ascii=False).replace("\u0085", "\\u0085").replace(
            "\u2028", "\\u2028").replace("\u2029", "\\u2029")
        return _JSON_ESCAPE.sub(lambda m: _WRITTEN.get(m[0], m[0]), text)
    return s


def dump_yaml(data, indent=0):
    pad = " " * indent
    lines = []
    if isinstance(data, dict):
        for k, v in data.items():
            if v == {}:
                lines.append("%s%s: {}" % (pad, k))
            elif isinstance(v, dict):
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
                if first_v in ({}, []):
                    lines.append("%s- %s: %s" % (pad, first_k, first_v))
                elif isinstance(first_v, (dict, list)):
                    lines.append("%s- %s:" % (pad, first_k))
                    lines.append(dump_yaml(first_v, indent + 4).rstrip("\n"))
                else:
                    lines.append("%s- %s: %s" % (pad, first_k, _fmt_scalar(first_v)))
                for rest_k, rest_v in items[1:]:
                    if rest_v in ({}, []):
                        lines.append("%s  %s: %s" % (pad, rest_k, rest_v))
                    elif isinstance(rest_v, (dict, list)):
                        lines.append("%s  %s:" % (pad, rest_k))
                        lines.append(dump_yaml(rest_v, indent + 4).rstrip("\n"))
                    else:
                        lines.append("%s  %s: %s" % (pad, rest_k, _fmt_scalar(rest_v)))
            else:
                lines.append("%s- %s" % (pad, _fmt_scalar(item)))
    return "\n".join(lines) + "\n"
