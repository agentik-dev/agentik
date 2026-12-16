"""Usage-window pacing (`steady`, `paced`, `conserve`, `reserve`, and `unknown` where no figure is
read) and context metering."""

import contextlib
import datetime
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX hosts run without the meter lock
    fcntl = None

from agentik_term import term

from .term_io import refuse, term_from_args
from .yaml_lite import find_git_top, find_ledger_top, is_ignored_workspace_path, load_merged_preferences

__all__ = [
    "COMPACTION_DROP_CEILING",
    "COMPACTION_PREV_FLOOR",
    "bucket_for_model",
    "classify_auggie_band",
    "classify_band",
    "cmd_band",
    "collect_band_snapshot",
    "extract_agy_pid",
    "extract_launch_id",
    "extract_parent_cid",
    "format_band_markdown",
    "is_interactive_wrapper",
    "modify_meter",
    "normalize_auggie_usage",
    "parse_iso_epoch",
    "patch_meter",
    "read_agy_usage",
    "read_auggie_usage",
    "read_meter",
    "session_dir",
    "state_dir",
    "transcript_parent_cid",
    "update_meter",
    "valid_conversation_id",
]

SEVEN_DAYS_SECONDS = 7 * 86400
COMPACTION_PREV_FLOOR = 350000
COMPACTION_DROP_CEILING = 60000
_O_SERIES_RE = re.compile(r"\bo[134](?:-|\b)", re.I)
_LAUNCH_ID_RE = re.compile(r"\A[A-Za-z0-9-]{8,64}\Z")
_CHILD_SENDER_RE = re.compile(
    r"sender=([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
)


def extract_launch_id(env=None):
    env = os.environ if env is None else env
    raw = str(env.get("AGENTIK_LAUNCH_ID") or "").strip()
    return raw if raw and _LAUNCH_ID_RE.match(raw) else None


def extract_parent_cid(payload):
    if not isinstance(payload, dict):
        return None
    for key in ("parentConversationId", "parent_conversation_id", "parentCid", "parent_cid"):
        val = payload.get(key)
        if val and valid_conversation_id(val):
            return str(val)
    return None


def transcript_parent_cid(conversation_id=None, transcript_path=None, env=None):
    """Return parent UUID from line 1 of a child subagent `transcript.jsonl`, or `None`."""
    candidates = []
    if transcript_path:
        candidates.append(str(transcript_path))
    if conversation_id and valid_conversation_id(conversation_id) and str(conversation_id) != "local":
        env_map = os.environ if env is None else env
        home = env_map.get("HOME") or os.path.expanduser("~")
        candidates.append(
            os.path.join(
                os.path.abspath(home),
                ".gemini",
                "antigravity-cli",
                "brain",
                str(conversation_id),
                ".system_generated",
                "logs",
                "transcript.jsonl",
            )
        )
    path = next((p for p in candidates if p and os.path.isfile(p)), None)
    if not path:
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            raw = fh.readline(32768)
    except OSError:
        return None
    s = raw.strip()
    if not s.startswith("{"):
        return None
    try:
        rec = json.loads(s)
    except ValueError:
        return None
    if not isinstance(rec, dict):
        return None
    step_index = rec.get("step_index")
    if step_index != 0 or isinstance(step_index, bool):
        return None
    if rec.get("source") != "SYSTEM" or rec.get("type") != "SYSTEM_MESSAGE":
        return None
    match = _CHILD_SENDER_RE.search(str(rec.get("content") or ""))
    if not match:
        return None
    pcid = match.group(1)
    if pcid and valid_conversation_id(pcid) and pcid != str(conversation_id or ""):
        return pcid
    return None


def extract_agy_pid(payload=None):
    if isinstance(payload, dict):
        for key in ("agyPid", "agy_pid", "clientPid", "client_pid"):
            val = payload.get(key)
            if val is not None:
                try:
                    pid = int(val)
                    if pid > 0:
                        return pid
                except (TypeError, ValueError):
                    pass
    ppid = os.getppid()
    return ppid if ppid and ppid > 1 else None


def is_interactive_wrapper(env=None):
    env = os.environ if env is None else env
    return bool(
        str(env.get("AGENTIK_INTERACTIVE_WRAPPER") or "") == "1"
        or extract_launch_id(env)
        or env.get("AGENTIK_SUPERVISOR_PID")
    )


def bucket_for_model(model):
    """Map an Antigravity model id or display name to `'claude'` (`3p-*`) or `'gemini'`."""
    if isinstance(model, dict):
        raw = "%s %s" % (model.get("id") or "", model.get("display_name") or "")
    else:
        raw = str(model or "")
    low = raw.strip().lower()
    if not low:
        return "gemini"
    for token in ("claude", "opus", "sonnet", "haiku", "gpt", "3p"):
        if token in low:
            return "claude"
    if _O_SERIES_RE.search(low):
        return "claude"
    return "gemini"


def state_dir(env=None):
    env = os.environ if env is None else env
    xdg = env.get("XDG_STATE_HOME")
    if xdg:
        base = os.path.abspath(os.path.expanduser(xdg))
    else:
        home = env.get("HOME") or os.path.expanduser("~")
        base = os.path.join(os.path.abspath(home), ".local", "state")
    return os.path.join(base, "agentik-harness")


_SAFE_CID_RE = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}\Z")


def valid_conversation_id(conversation_id):
    """True for ids safe as one path segment: `[A-Za-z0-9_.-]`, no leading dot, no `..`."""
    cid = str(conversation_id or "")
    return bool(_SAFE_CID_RE.match(cid)) and ".." not in cid


def session_dir(conversation_id, env=None):
    """Return `$XDG_STATE_HOME/agentik-harness/sessions/<cid>` (never created here).

    Raises `ValueError` for an id that could leave the sessions folder.
    """
    if not valid_conversation_id(conversation_id):
        raise ValueError("unsafe conversation id %r" % (conversation_id,))
    return os.path.join(state_dir(env), "sessions", str(conversation_id))


@contextlib.contextmanager
def _locked(sdir):
    """Hold an exclusive `flock` on `<sdir>/meter.json.lock` (creating `sdir` 0700)."""
    fd = None
    try:
        os.makedirs(sdir, mode=0o700, exist_ok=True)
        fd = os.open(os.path.join(sdir, "meter.json.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError:
        if fd is not None:
            os.close(fd)
        fd = None
    try:
        yield
    finally:
        if fd is not None:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


def modify_meter(conversation_id, fn, env=None, create=True):
    """Read, transform with `fn(prev_doc) -> new_doc`, and replace `meter.json` under one lock.

    Every meter writer (statusline, hooks, respawn) goes through here so a refresh
    can never write back a doc that predates another writer's fields. Returns the new
    doc, or `None` for an unsafe id, a missing meter with `create` false, or a failed write.
    """
    if not valid_conversation_id(conversation_id):
        return None
    sdir = session_dir(conversation_id, env)
    mpath = os.path.join(sdir, "meter.json")
    if not create and not os.path.isfile(mpath):
        return None
    with _locked(sdir):
        prev = {}
        if os.path.isfile(mpath):
            try:
                with open(mpath, encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    prev = loaded
            except (OSError, ValueError):
                prev = {}
        elif not create:
            return None
        doc = fn(dict(prev))
        if not isinstance(doc, dict):
            return None
        try:
            os.makedirs(sdir, mode=0o700, exist_ok=True)
            tmp = mpath + ".tmp.%d.%d" % (os.getpid(), threading.get_ident())
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, indent=2)
            os.replace(tmp, mpath)
        except OSError:
            return None
    return doc


def patch_meter(conversation_id, updates, env=None, create=True):
    """Merge `updates` into `sessions/<cid>/meter.json` atomically and return the new doc.

    Keys mapped to `None` are removed. Returns `None` for an unsafe id, when the
    meter is absent and `create` is false, or when the write fails.
    """
    if not conversation_id:
        return None

    def apply(doc):
        doc.setdefault("conversation_id", str(conversation_id))
        for key, val in (updates or {}).items():
            if val is None:
                doc.pop(key, None)
            else:
                doc[key] = val
        return doc

    return modify_meter(conversation_id, apply, env=env, create=create)


def parse_iso_epoch(ts):
    if not ts or not isinstance(ts, str):
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _fmt_duration(seconds):
    if seconds is None or seconds <= 0:
        return "now"
    sec = int(seconds)
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return "%dd%dh" % (days, hours)
    if hours > 0:
        return "%dh%02dm" % (hours, mins)
    return "%dm" % max(1, mins)


def read_agy_usage(refresh=False, ttl_seconds=180, env=None, now=None):
    """Return parsed `agy usage --json` snapshot, cached under state_dir for `ttl_seconds`."""
    env = os.environ if env is None else env
    now = time.time() if now is None else float(now)

    override = env.get("AGENTIK_AGY_USAGE_JSON")
    if override:
        # an override that does not parse is no figure, never a raise (qa2-harness-sanitization R5)
        try:
            if os.path.isfile(override):
                with open(override, encoding="utf-8") as fh:
                    return json.load(fh), "override"
            return json.loads(override), "override"
        except (OSError, ValueError, RecursionError):
            return None, "unreadable"

    sdir = state_dir(env)
    cache_path = os.path.join(sdir, "agy-usage.json")
    if not refresh and os.path.isfile(cache_path):
        try:
            age = now - os.path.getmtime(cache_path)
            if age <= ttl_seconds:
                with open(cache_path, encoding="utf-8") as fh:
                    return json.load(fh), "cache"
        except (OSError, ValueError, RecursionError):
            pass

    search_path = env.get("PATH", "")
    home_bin = os.path.join(env.get("HOME") or os.path.expanduser("~"), ".local", "bin")
    full_path = "%s:%s" % (search_path, home_bin) if search_path else home_bin
    agy_bin = env.get("AGY_BIN") or shutil.which("agy", path=full_path)
    if not agy_bin:
        return None, "unavailable"

    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            env=dict(env),
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            try:
                os.makedirs(sdir, exist_ok=True)
                tmp = cache_path + ".tmp.%d" % os.getpid()
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(data, fh)
                os.replace(tmp, cache_path)
            except OSError:
                pass
            return data, "live"
    except (OSError, subprocess.TimeoutExpired, ValueError, RecursionError):
        pass

    if os.path.isfile(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as fh:
                return json.load(fh), "stale-cache"
        except (OSError, ValueError, RecursionError):
            pass
    return None, "unavailable"


_AUGGIE_CONTAINERS = (
    "usage", "credits", "quota", "billing", "allowance", "balance", "subscription",
    "data", "account", "plan",
)
_AUGGIE_USED_KEYS = (
    "credits_used", "creditsUsed", "usedCredits", "used_credits", "consumed", "used",
)
_AUGGIE_CEILING_KEYS = (
    "credits_limit", "creditsLimit", "credit_limit", "totalCredits", "total_credits",
    "creditsTotal", "includedCredits", "included_credits",
    "allowance", "limit", "ceiling", "quota",
)
_AUGGIE_REMAINING_KEYS = (
    "credits_remaining", "creditsRemaining", "remainingCredits", "remaining_credits",
    "remaining", "balance",
)
_AUGGIE_RATIO_KEYS = (
    "used_ratio", "usedRatio", "used_percent", "usedPercent",
    "used_percentage", "usedPercentage", "percentUsed", "percentage", "percent",
)
_AUGGIE_RESET_KEYS = ("reset_at", "resetAt", "renewsAt", "periodEnd", "billingCycleEnd")
_AUGGIE_SLASH_RE = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*/\s*(\d[\d,]*(?:\.\d+)?)\s*credits?\b", re.I
)
_AUGGIE_CREDITS_SLASH_RE = re.compile(
    r"\bcredits?\b[^\n]*?(\d[\d,]*(?:\.\d+)?)\s*/\s*(\d[\d,]*(?:\.\d+)?)", re.I
)
_AUGGIE_USED_RE = re.compile(r"\b(?:credits?\s+)?used\s*[:=]\s*(\d[\d,]*(?:\.\d+)?)", re.I)
_AUGGIE_REM_RE = re.compile(
    r"\b(?:credits?\s+)?(?:remaining|balance)\s*[:=]\s*(\d[\d,]*(?:\.\d+)?)", re.I
)
_AUGGIE_LIMIT_RE = re.compile(
    r"\b(?:credits?\s+)?(?:limit|ceiling|quota|allowance|total)\s*[:=]\s*(\d[\d,]*(?:\.\d+)?)", re.I
)
_AUGGIE_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%(\s*(?:remaining|left))?", re.I)


def _as_num(val):
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        s = val.strip().replace(",", "")
        if s.endswith("%"):
            s = s[:-1].strip()
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _safe_reset_at(val):
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return val
    if isinstance(val, str):
        s = val.strip()
        if s.isdigit():
            return int(s)
        if parse_iso_epoch(s) is not None:
            return s
    return None


def _scrub_shape_key(key):
    s = str(key)
    if "/" in s or "\\" in s:
        return "<path>"
    if "@" in s or len(s) > 64:
        return "<redacted_key>"
    return s


def _key_shape(obj, depth=0):
    """Map dict keys strictly to value type names up to depth 3; never keep raw strings."""
    if isinstance(obj, bool):
        return "bool"
    if isinstance(obj, int):
        return "int"
    if isinstance(obj, float):
        return "float"
    if isinstance(obj, str):
        return "str"
    if obj is None:
        return "none"
    if isinstance(obj, list):
        return "list"
    if isinstance(obj, dict):
        if depth >= 3:
            return "dict"
        return {_scrub_shape_key(k): _key_shape(v, depth + 1) for k, v in list(obj.items())[:40]}
    return type(obj).__name__


def _sanitize_user_tier(val):
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s or "@" in s or "/" in s or "\\" in s:
        return None
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_")[:24]
    return cleaned or None


def _walk_auggie_dicts(root):
    """Yield candidate dicts breadth-first, prioritizing named quota/usage containers."""
    queue = [(root, 0)]
    seen = set()
    while queue:
        node, depth = queue.pop(0)
        if not isinstance(node, dict) or id(node) in seen:
            continue
        seen.add(id(node))
        yield node
        if depth >= 5:
            continue
        priority = []
        rest = []
        for k, v in node.items():
            if isinstance(v, dict):
                if str(k) in _AUGGIE_CONTAINERS or str(k).lower() in _AUGGIE_CONTAINERS:
                    priority.append((v, depth + 1))
                else:
                    rest.append((v, depth + 1))
        queue.extend(priority + rest)


def normalize_auggie_usage(raw):
    """Normalize Auggie JSON dict or plain-text status into `{credits_used, credits_ceiling,
    credits_remaining, used_ratio, reset_at}`, or `None` when nothing matches.
    """
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return None
        if stripped.startswith("{"):
            try:
                loaded = json.loads(stripped)
                if isinstance(loaded, dict):
                    raw = loaded
            except ValueError:
                pass
    if isinstance(raw, str):
        used = None
        ceiling = None
        remaining = None
        ratio = None
        m = _AUGGIE_SLASH_RE.search(raw) or _AUGGIE_CREDITS_SLASH_RE.search(raw)
        if m:
            used = _as_num(m.group(1))
            ceiling = _as_num(m.group(2))
        if used is None:
            mu = _AUGGIE_USED_RE.search(raw)
            if mu:
                used = _as_num(mu.group(1))
        mr = _AUGGIE_REM_RE.search(raw)
        if mr:
            remaining = _as_num(mr.group(1))
        if ceiling is None:
            ml = _AUGGIE_LIMIT_RE.search(raw)
            if ml:
                ceiling = _as_num(ml.group(1))
        mp = _AUGGIE_PCT_RE.search(raw)
        if mp:
            pct = _as_num(mp.group(1))
            if pct is not None:
                frac = pct / 100.0
                ratio = (1.0 - frac) if mp.group(2) else frac
        if ratio is None and used is not None and ceiling is not None and ceiling > 0:
            ratio = used / ceiling
        elif ratio is None and ceiling is not None and ceiling > 0 and remaining is not None:
            ratio = (ceiling - remaining) / ceiling
        if ratio is not None:
            ratio = round(max(0.0, min(1.0, ratio)), 4)
        if used is None and ceiling is None and remaining is None and ratio is None:
            return None
        return {
            "credits_used": used,
            "credits_ceiling": ceiling,
            "credits_remaining": remaining,
            "used_ratio": ratio,
            "reset_at": None,
        }

    if not isinstance(raw, dict):
        return None

    used = None
    ceiling = None
    remaining = None
    ratio = None
    reset_at = None
    for node in _walk_auggie_dicts(raw):
        if used is None:
            for k in _AUGGIE_USED_KEYS:
                if k in node:
                    used = _as_num(node[k])
                    if used is not None:
                        break
        if ceiling is None:
            for k in _AUGGIE_CEILING_KEYS:
                if k in node:
                    ceiling = _as_num(node[k])
                    if ceiling is not None:
                        break
        if remaining is None:
            for k in _AUGGIE_REMAINING_KEYS:
                if k in node:
                    remaining = _as_num(node[k])
                    if remaining is not None:
                        break
        if ratio is None:
            for k in _AUGGIE_RATIO_KEYS:
                if k in node:
                    val = _as_num(node[k])
                    if val is not None:
                        is_pct = ("percent" in k.lower()) or val > 1.0
                        ratio = (val / 100.0) if is_pct else val
                        break
        if reset_at is None:
            for k in _AUGGIE_RESET_KEYS:
                if k in node:
                    reset_at = _safe_reset_at(node[k])
                    if reset_at is not None:
                        break

    if ratio is None and used is not None and ceiling is not None and ceiling > 0:
        ratio = used / ceiling
    elif ratio is None and ceiling is not None and ceiling > 0 and remaining is not None:
        ratio = (ceiling - remaining) / ceiling
    if ratio is not None:
        ratio = round(max(0.0, min(1.0, ratio)), 4)
    if used is None and ceiling is None and remaining is None and ratio is None:
        return None
    return {
        "credits_used": used,
        "credits_ceiling": ceiling,
        "credits_remaining": remaining,
        "used_ratio": ratio,
        "reset_at": reset_at,
    }


def _has_portal_url(obj, depth=0):
    if depth >= 5 or not isinstance(obj, dict):
        return False
    for k, v in obj.items():
        if str(k) in ("portalUrl", "portal_url") and v:
            return True
        if isinstance(v, dict) and _has_portal_url(v, depth + 1):
            return True
    return False


def _discover_auggie_help(help_text):
    """Extract scrubbed alphanumeric subcommands and --flags from `auggie --help` output."""
    subcommands = []
    flags = []
    seen_cmd = set()
    seen_flag = set()
    for m in re.finditer(r"(?<![A-Za-z0-9_-])--([a-z0-9][a-z0-9-]{0,30})\b", help_text or ""):
        flag = "--" + m.group(1)
        if flag not in seen_flag:
            seen_flag.add(flag)
            flags.append(flag)
    for line in (help_text or "").splitlines():
        m = re.match(r"^\s{1,8}([a-z][a-z0-9_-]{1,24})\b", line)
        if m:
            word = m.group(1)
            if word not in seen_cmd and word not in ("usage", "options", "commands", "flags", "examples"):
                seen_cmd.add(word)
                subcommands.append(word)
            elif word == "usage" and not line.lstrip().startswith("usage:") and word not in seen_cmd:
                seen_cmd.add(word)
                subcommands.append(word)
    return subcommands[:30], flags[:40]


def _run_auggie_json_cmd(label, argv, env):
    exit_code = None
    key_shape = None
    parsed = False
    error_kind = None
    norm = None
    try:
        proc = subprocess.run(
            argv,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=4,
        )
        exit_code = proc.returncode
        out = (proc.stdout or "").strip()
        doc = None
        if out:
            try:
                loaded = json.loads(out)
                if isinstance(loaded, dict):
                    doc = loaded
                    key_shape = _key_shape(doc)
                    if _has_portal_url(doc):
                        key_shape["has_portal_url"] = True
            except ValueError:
                doc = None
        if exit_code != 0:
            error_kind = "nonzero_exit"
        elif doc is not None:
            norm = normalize_auggie_usage(doc)
            if norm and norm.get("used_ratio") is not None:
                parsed = True
            else:
                norm = None
                error_kind = "unrecognized_schema"
        else:
            error_kind = "empty_output" if not out else "invalid_json"
    except subprocess.TimeoutExpired:
        error_kind = "timeout"
    except OSError:
        error_kind = "not_executable"

    attempt = {
        "cmd": label,
        "exit_code": exit_code,
        "format": "json",
        "parsed": parsed,
        "key_shape": key_shape,
        "error_kind": error_kind,
    }
    return norm if parsed else None, attempt


def _probe_auggie_cli(auggie_bin, env):
    """Discover Auggie CLI capabilities via `--help` (2s), probing `--json` only if advertised."""
    attempts = []
    help_text = ""
    help_exit = None
    help_err = None
    subcommands = []
    flags = []
    try:
        proc = subprocess.run(
            [auggie_bin, "--help"],
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=2,
        )
        help_exit = proc.returncode
        help_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
        subcommands, flags = _discover_auggie_help(help_text)
        if help_exit != 0:
            help_err = "nonzero_exit"
    except subprocess.TimeoutExpired:
        help_err = "timeout"
    except OSError:
        help_err = "not_executable"

    attempts.append({
        "cmd": "auggie --help",
        "exit_code": help_exit,
        "format": "text",
        "parsed": False,
        "key_shape": {"subcommands": subcommands, "flags": flags} if (subcommands or flags) else None,
        "error_kind": help_err,
    })

    if help_err is not None or "--json" not in flags:
        return None, None, attempts

    probes = []
    if re.search(r"\baccount\b", help_text):
        probes.append(("auggie account status --json", [auggie_bin, "account", "status", "--json"]))
    if re.search(r"\busage\b", help_text) and "usage" in subcommands:
        probes.append(("auggie usage --json", [auggie_bin, "usage", "--json"]))

    for label, argv in probes:
        norm, attempt = _run_auggie_json_cmd(label, argv, env)
        attempts.append(attempt)
        if norm is not None:
            return norm, "live", attempts
    return None, None, attempts


def _augment_home(env):
    home = env.get("HOME") or os.path.expanduser("~")
    return env.get("AUGMENT_HOME") or os.path.join(os.path.abspath(home), ".augment")


def _load_auggie_session_auth(env):
    """Read `(tenantURL, accessToken)` from `$AUGMENT_SESSION_AUTH` or `$AUGMENT_HOME/session.json`."""
    raw_auth = str(env.get("AUGMENT_SESSION_AUTH") or "").strip()
    doc = None
    if raw_auth:
        if raw_auth.startswith("{"):
            try:
                loaded = json.loads(raw_auth)
                if isinstance(loaded, dict):
                    doc = loaded
            except ValueError:
                doc = None
        elif os.path.isfile(raw_auth):
            try:
                with open(raw_auth, encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    doc = loaded
            except (OSError, ValueError):
                doc = None
    if doc is None:
        spath = os.path.join(_augment_home(env), "session.json")
        if os.path.isfile(spath):
            try:
                with open(spath, encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    doc = loaded
            except (OSError, ValueError):
                doc = None
    if not isinstance(doc, dict):
        return None, None
    tenant = doc.get("tenantURL") or doc.get("tenantUrl") or doc.get("tenant_url")
    token = doc.get("accessToken") or doc.get("access_token")
    if isinstance(tenant, str) and tenant.strip() and isinstance(token, str) and token.strip():
        return tenant.strip().rstrip("/"), token.strip()
    return None, None


def _is_allowed_auggie_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme == "https" and bool(parsed.netloc):
        return True
    if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
        return True
    return False


_AUGGIE_BUNDLE_EXTS = (".js", ".mjs", ".cjs")
_AUGGIE_BUNDLE_READ_CAP = 25 * 1024 * 1024
_AUGGIE_BUNDLE_RE = re.compile(
    r"""["']/?((?:get-|billing|credit|usage|subscription|quota|balance|plan|account)[a-z0-9/_-]{2,48})["']"""
)
_AUGGIE_BUNDLE_NOISE = frozenset({
    "get-models", "get-model", "get-version", "get-help", "get-started",
    "get-item", "get-items", "get-value", "get-values",
    "get-attribute", "get-attributes", "get-property", "get-properties",
    "get-element", "get-elements", "get-state", "get-config",
    "get-option", "get-options", "get-setting", "get-settings",
    "get-name", "get-type", "get-id", "get-key", "get-keys",
    "get-data", "get-text", "get-url", "get-path", "get-paths",
    "get-file", "get-files", "get-dir", "get-line", "get-lines",
    "get-size", "get-count", "get-index", "get-node", "get-nodes",
    "get-parent", "get-child", "get-children", "get-style", "get-class",
    "get-error", "get-errors", "get-message", "get-messages",
    "get-header", "get-headers", "get-body", "get-user", "get-token",
    "get-session", "get-sessions", "get-workspace", "get-clipboard",
    "get-env", "get-now", "get-time", "get-date",
    "account-id", "account_id", "billing-id", "billing_id",
    "credit-card", "credit_card", "plan-id", "plan_id",
    "plan-mode", "plan_mode", "subscription-id", "subscription_id",
    "usage-count", "usage_count",
})


def _auggie_endpoint_priority(ep):
    if any(tok in ep for tok in ("credit", "billing", "usage", "balance")):
        return (0, len(ep), ep)
    if any(tok in ep for tok in ("quota", "subscription")):
        return (1, len(ep), ep)
    if any(tok in ep for tok in ("plan", "account")):
        return (2, len(ep), ep)
    return (3, len(ep), ep)


def _is_valid_bundle_endpoint(cand):
    if not cand or cand in _AUGGIE_BUNDLE_NOISE:
        return False
    if cand.endswith(("-", "_", "/")) or "//" in cand or "__" in cand:
        return False
    if cand.startswith(("get-element", "get-attr", "get-prop", "get-react", "get-dom", "get-css")):
        return False
    if not cand.startswith("get-") and "-" not in cand and "/" not in cand and "_" not in cand:
        return False
    return True


def _discover_auggie_bundle_endpoints(auggie_bin):
    """Inspect `.js`/`.mjs`/`.cjs` files around `realpath(auggie_bin)` for RPC/API path literals."""
    if not auggie_bin:
        return []
    try:
        real_bin = os.path.realpath(str(auggie_bin))
    except OSError:
        return []
    if not os.path.isfile(real_bin):
        return []

    bin_dir = os.path.dirname(real_bin)
    pkg_root = bin_dir
    cur = bin_dir
    for _ in range(3):
        if os.path.isfile(os.path.join(cur, "package.json")):
            pkg_root = cur
            break
        parent = os.path.dirname(cur)
        if not parent or parent == cur:
            break
        cur = parent

    candidates = []
    seen_real = set()

    def _add_file(fpath):
        if not fpath.endswith(_AUGGIE_BUNDLE_EXTS) or not os.path.isfile(fpath):
            return
        try:
            rf = os.path.realpath(fpath)
        except OSError:
            return
        if rf not in seen_real:
            seen_real.add(rf)
            candidates.append(rf)

    _add_file(real_bin)
    try:
        for fn in sorted(os.listdir(bin_dir)):
            _add_file(os.path.join(bin_dir, fn))
    except OSError:
        pass

    for dirpath, dirnames, filenames in os.walk(pkg_root, followlinks=False):
        rel = os.path.relpath(dirpath, pkg_root)
        depth = 0 if rel == "." else len(rel.split(os.sep))
        dirnames[:] = sorted(d for d in dirnames if d not in ("node_modules", ".git"))
        if depth >= 2:
            dirnames[:] = []
        for fn in sorted(filenames):
            _add_file(os.path.join(dirpath, fn))

    found = set()
    bytes_read = 0
    for fpath in candidates:
        if bytes_read >= _AUGGIE_BUNDLE_READ_CAP:
            break
        remaining = _AUGGIE_BUNDLE_READ_CAP - bytes_read
        try:
            with open(fpath, "rb") as fh:
                raw = fh.read(remaining)
        except OSError:
            continue
        bytes_read += len(raw)
        text = raw.decode("utf-8", errors="ignore")
        for m in _AUGGIE_BUNDLE_RE.finditer(text):
            ep = m.group(1)
            if _is_valid_bundle_endpoint(ep):
                found.add(ep)

    if not found:
        return []
    ranked = sorted(found, key=_auggie_endpoint_priority)
    return sorted(ranked[:25])


def _do_auggie_http_request(label, method, url, body, headers, timeout):
    status_code = None
    key_shape = None
    parsed = False
    error_kind = None
    norm = None
    raw_body = ""
    user_tier = None
    try:
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status_code = getattr(resp, "status", None) or resp.getcode()
            raw_bytes = resp.read(262144)
            raw_body = raw_bytes.decode("utf-8", "replace").strip()
    except urllib.error.HTTPError as exc:
        status_code = exc.code
        error_kind = "http_%d" % exc.code
    except urllib.error.URLError:
        error_kind = "network_error"
    except (OSError, TimeoutError, ValueError):
        error_kind = "request_error"

    if status_code == 200:
        doc = None
        if raw_body:
            try:
                loaded = json.loads(raw_body)
                if isinstance(loaded, dict):
                    doc = loaded
                    key_shape = _key_shape(doc)
                    if _has_portal_url(doc):
                        key_shape["has_portal_url"] = True
                    if label == "https:POST /get-models" and "user_tier" in doc:
                        user_tier = _sanitize_user_tier(doc.get("user_tier"))
            except ValueError:
                doc = None
        if doc is not None:
            norm = normalize_auggie_usage(doc)
            if norm and norm.get("used_ratio") is not None:
                parsed = True
            else:
                norm = None
                error_kind = "unrecognized_schema"
        else:
            error_kind = "empty_output" if not raw_body else "invalid_json"
    elif status_code is not None and error_kind is None:
        error_kind = "http_%d" % status_code

    attempt = {
        "cmd": label,
        "exit_code": status_code,
        "format": "json",
        "parsed": parsed,
        "key_shape": key_shape,
        "error_kind": error_kind,
    }
    if user_tier:
        attempt["user_tier"] = user_tier
    return (norm if parsed else None), attempt, status_code


def _probe_auggie_https(tenant_url, access_token, extra_endpoints=None):
    """Probe read-only Auggie HTTPS endpoints in-process without logging URLs, hosts, or tokens."""
    if not tenant_url or not access_token or not _is_allowed_auggie_url(tenant_url):
        return None, None, []
    endpoints = (
        ("https:POST /get-credit-info", "POST", tenant_url + "/get-credit-info", b"{}"),
        ("https:POST /get-credits", "POST", tenant_url + "/get-credits", b"{}"),
        ("https:POST /get-subscription-info", "POST", tenant_url + "/get-subscription-info", b"{}"),
        ("https:POST /get-models", "POST", tenant_url + "/get-models", b"{}"),
        ("https:GET /api/subscription", "GET", "https://app.augmentcode.com/api/subscription", None),
    )
    builtin_paths = {"get-credit-info", "get-credits", "get-subscription-info", "get-models"}
    attempts = []
    headers = {
        "Authorization": "Bearer %s" % access_token,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    for label, method, url, body in endpoints:
        norm, attempt, _status = _do_auggie_http_request(
            label, method, url, body, headers, timeout=3
        )
        attempts.append(attempt)
        if norm is not None:
            return norm, "live", attempts

    candidates = []
    for ep in extra_endpoints or ():
        clean_ep = str(ep or "").lstrip("/")
        if clean_ep and clean_ep not in builtin_paths and _auggie_endpoint_priority(clean_ep)[0] <= 1:
            candidates.append(clean_ep)
    candidates = sorted(set(candidates), key=_auggie_endpoint_priority)[:6]

    for ep in candidates:
        url = tenant_url + "/" + ep
        norm, attempt, status = _do_auggie_http_request(
            "https:POST /" + ep, "POST", url, b"{}", headers, timeout=2.5
        )
        attempts.append(attempt)
        if norm is not None:
            return norm, "live", attempts
        if status == 405:
            norm_g, attempt_g, _status_g = _do_auggie_http_request(
                "https:GET /" + ep, "GET", url, None, headers, timeout=2.5
            )
            attempts.append(attempt_g)
            if norm_g is not None:
                return norm_g, "live", attempts
    return None, None, attempts


def _probe_auggie_local_files(env, try_parse=True):
    """Inspect `$AUGMENT_HOME` `.json` files: record scrubbed filenames + `key_shape` only."""
    aug_home = _augment_home(env)
    attempts = []
    if not os.path.isdir(aug_home):
        return None, None, attempts
    try:
        entries = sorted(fn for fn in os.listdir(aug_home) if fn.endswith(".json"))
    except OSError:
        return None, None, attempts

    priority = [fn for fn in ("usage.json", "account.json") if fn in entries]
    ordered = priority + [fn for fn in entries if fn not in priority]
    found_norm = None
    found_src = None
    for fname in ordered[:20]:
        fpath = os.path.join(aug_home, fname)
        if not os.path.isfile(fpath) or os.path.islink(fpath):
            continue
        key_shape = None
        parsed = False
        error_kind = None
        norm = None
        try:
            if os.path.getsize(fpath) > 1048576:
                error_kind = "too_large"
            else:
                with open(fpath, encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    key_shape = _key_shape(loaded)
                    if _has_portal_url(loaded):
                        key_shape["has_portal_url"] = True
                    if try_parse and found_norm is None and fname not in ("session.json", "settings.json"):
                        norm = normalize_auggie_usage(loaded)
                        if norm and norm.get("used_ratio") is not None:
                            parsed = True
                            found_norm = norm
                            found_src = "local"
                        else:
                            norm = None
                            error_kind = "unrecognized_schema"
                else:
                    error_kind = "invalid_json"
        except ValueError:
            error_kind = "invalid_json"
        except OSError:
            error_kind = "read_error"
        attempts.append({
            "cmd": "local:" + fname,
            "exit_code": None,
            "format": "json",
            "parsed": parsed,
            "key_shape": key_shape,
            "error_kind": error_kind,
        })
    return found_norm, found_src, attempts


def read_auggie_usage(refresh=False, ttl_seconds=180, env=None, now=None):
    """Probe Auggie credit usage best-effort and cache scrubbed results in `auggie-usage.json`."""
    env = os.environ if env is None else env
    now = time.time() if now is None else float(now)

    sdir = state_dir(env)
    cache_path = os.path.join(sdir, "auggie-usage.json")
    if not refresh and os.path.isfile(cache_path):
        try:
            age = now - os.path.getmtime(cache_path)
            if age <= ttl_seconds:
                with open(cache_path, encoding="utf-8") as fh:
                    cached = json.load(fh)
                if isinstance(cached, dict):
                    res = dict(cached)
                    res["source"] = "cache"
                    return res
        except (OSError, ValueError):
            pass

    if "AGENTIK_AUGGIE_BIN" in env:
        auggie_bin = env.get("AGENTIK_AUGGIE_BIN") or None
    else:
        search_path = env.get("PATH", "")
        home_bin = os.path.join(env.get("HOME") or os.path.expanduser("~"), ".local", "bin")
        full_path = "%s:%s" % (search_path, home_bin) if search_path else home_bin
        auggie_bin = shutil.which("auggie", path=full_path)

    norm, source, attempts = (None, None, [])
    if auggie_bin:
        norm, source, attempts = _probe_auggie_cli(auggie_bin, env)
    if norm is None:
        bundle_endpoints = _discover_auggie_bundle_endpoints(auggie_bin) if auggie_bin else []
        if bundle_endpoints:
            attempts.append({
                "cmd": "bundle:endpoints",
                "exit_code": None,
                "format": "js",
                "parsed": False,
                "key_shape": {"endpoints": bundle_endpoints[:25]},
                "error_kind": None,
            })
        tenant_url, access_token = _load_auggie_session_auth(env)
        if tenant_url and access_token:
            hnorm, hsrc, hattempts = _probe_auggie_https(
                tenant_url, access_token, extra_endpoints=bundle_endpoints
            )
            attempts.extend(hattempts)
            if hnorm is not None:
                norm, source = hnorm, hsrc
    lnorm, lsrc, lattempts = _probe_auggie_local_files(env, try_parse=(norm is None))
    attempts.extend(lattempts)
    if norm is None and lnorm is not None:
        norm, source = lnorm, lsrc

    user_tier = None
    for att in attempts:
        if att.get("user_tier"):
            user_tier = att["user_tier"]
            break

    available = bool(auggie_bin or any(
        a["cmd"].startswith(("local:", "https:", "bundle:")) for a in attempts
    ))
    parsed = bool(norm is not None and norm.get("used_ratio") is not None)
    if source is None:
        source = "unavailable"
    result = {
        "available": available,
        "parsed": parsed,
        "source": source,
        "credits_used": norm["credits_used"] if norm else None,
        "credits_ceiling": norm["credits_ceiling"] if norm else None,
        "credits_remaining": norm["credits_remaining"] if norm else None,
        "used_ratio": norm["used_ratio"] if norm else None,
        "reset_at": norm["reset_at"] if norm else None,
        "user_tier": user_tier,
        "probe_attempts": attempts,
        "updated_at_epoch": round(now, 3),
    }

    if available:
        try:
            os.makedirs(sdir, mode=0o700, exist_ok=True)
            tmp = cache_path + ".tmp.%d" % os.getpid()
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(result, fh, indent=2)
            os.chmod(tmp, 0o600)
            os.replace(tmp, cache_path)
        except OSError:
            pass
    return result


def classify_auggie_band(used_ratio, prefs=None):
    """Classify Auggie credit usage ratio into `(band, action, max_workers, routine_only)`."""
    prefs = prefs or {}
    pacing = prefs.get("pacing") or {}
    alignment = prefs.get("alignment") or {}
    res_7d = float(pacing.get("reserve_7d", 0.95))
    con_7d = float(pacing.get("conserve_max_7d", 0.85))
    steady_5h = float(pacing.get("steady_max_5h", 0.65))
    frac = max(0.0, min(1.0, float(used_ratio)))
    if frac >= res_7d:
        return {
            "band": "reserve",
            "max_workers": 0,
            "routine_only": True,
            "action": "finish atomic commit, update sitting charter, and pause until Auggie credits reset",
        }
    if frac >= con_7d:
        return {
            "band": "conserve",
            "max_workers": 1,
            "routine_only": bool(pacing.get("routine_pivot_in_conserve", True)),
            "action": "step down model tier and pivot to well-scoped implementation and NICE_TO_HAVE.md items",
        }
    if frac >= steady_5h:
        cd = int(pacing.get("paced_cooldown_seconds", 90))
        return {
            "band": "paced",
            "max_workers": 1,
            "routine_only": False,
            "action": "1 serial worker, fast workhorse builds, %ds cooldown between packets" % cd,
        }
    return {
        "band": "steady",
        "max_workers": int(alignment.get("max_parallel_workers", 1)),
        "routine_only": False,
        "action": "continue",
    }


USAGE_GROUPS = ("gemini-5h", "gemini-weekly", "3p-5h", "3p-weekly")
UNKNOWN_ACTION = ("usage unread: run `agentik harness band --refresh`; no parallel workers and "
                  "routine work only until it reads a figure")


def _extract_groups(raw):
    """{id: group} of each group and bucket with an id; a shape this does not know gives none."""
    if not isinstance(raw, dict):
        return {}
    cmd = raw.get("command")
    data = cmd.get("data") if isinstance(cmd, dict) else raw.get("data", raw)
    groups = data.get("groups") if isinstance(data, dict) else []
    by_id = {}
    for g in groups if isinstance(groups, list) else []:
        if not isinstance(g, dict):
            continue
        if g.get("id"):
            by_id[str(g["id"])] = g
        buckets = g.get("buckets")
        for b in buckets if isinstance(buckets, list) else []:
            if isinstance(b, dict) and b.get("id"):
                by_id[str(b["id"])] = b
    return by_id


def _remaining_fraction(group):
    """A group's `remaining_fraction` where it is a finite number from 0 to 1 (not a bool), else
    None: a missing or malformed figure is no figure, never nothing used (R5)."""
    val = group.get("remaining_fraction")
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        num = float(val)
    except OverflowError:
        return None
    return num if math.isfinite(num) and 0.0 <= num <= 1.0 else None


def _unknown_band(wanted, models):
    """The answer where usage gives no figure (qa2-harness-sanitization R5): fail closed, no
    parallel spend on a window nobody can read."""
    fast = models.get("workhorse_fast", "flash_lite")
    return {
        "band": "unknown",
        "bucket": wanted,
        "buckets": {},
        "source_available": False,
        "used_5h": None,
        "used_7d": None,
        "pace_delta_7d": None,
        "reset_5h": None,
        "reset_7d": None,
        "reset_5h_in": None,
        "sleep_seconds": 0,
        "max_workers": 0,
        "cooldown_seconds": 0,
        "design_model": fast,
        "build_model": fast,
        "routine_only": True,
        "action": UNKNOWN_ACTION,
    }


def _eval_quota_pair(b5, bw, pacing, models, alignment, now):
    rem_5h = float(b5.get("remaining_fraction", 1.0)) if b5 else 1.0
    rem_7d = float(bw.get("remaining_fraction", 1.0)) if bw else 1.0
    rem_5h = round(max(0.0, min(1.0, rem_5h)), 4)
    rem_7d = round(max(0.0, min(1.0, rem_7d)), 4)
    used_5h = round(max(0.0, min(1.0, 1.0 - rem_5h)), 4)
    used_7d = round(max(0.0, min(1.0, 1.0 - rem_7d)), 4)

    reset_5h = b5.get("reset_time") if b5 else None
    reset_7d = bw.get("reset_time") if bw else None
    ep_5h = parse_iso_epoch(reset_5h)
    ep_7d = parse_iso_epoch(reset_7d)

    pace_delta = 0.0
    if ep_7d is not None:
        rem_sec = max(0.0, min(float(SEVEN_DAYS_SECONDS), ep_7d - now))
        elapsed_frac = 1.0 - (rem_sec / float(SEVEN_DAYS_SECONDS))
        pace_delta = round(used_7d - elapsed_frac, 4)

    res_5h = float(pacing.get("reserve_5h", 0.92))
    res_7d = float(pacing.get("reserve_7d", 0.95))
    con_5h = float(pacing.get("conserve_max_5h", 0.92))
    con_7d = float(pacing.get("conserve_max_7d", 0.85))
    pac_5h = float(pacing.get("paced_max_5h", 0.82))
    steady_5h = float(pacing.get("steady_max_5h", 0.65))
    steady_delta = float(pacing.get("steady_max_pace_delta", 0.08))
    buf = int(pacing.get("reset_buffer_seconds", 60))
    _ = con_5h

    base = {
        "used_5h": used_5h,
        "used_7d": used_7d,
        "remaining_5h": rem_5h,
        "remaining_7d": rem_7d,
        "pace_delta_7d": pace_delta,
        "reset_5h": reset_5h,
        "reset_7d": reset_7d,
        "reset_5h_in": _fmt_duration((ep_5h - now) if ep_5h else None),
    }

    if used_5h >= res_5h or used_7d >= res_7d:
        target_ep = ep_5h if (used_5h >= res_5h and ep_5h) else (ep_7d or ep_5h)
        sleep_s = max(buf, int((target_ep - now) + buf)) if target_ep else 900
        base.update({
            "band": "reserve",
            "sleep_seconds": sleep_s,
            "max_workers": 0,
            "cooldown_seconds": sleep_s,
            "design_model": models.get("workhorse_fast", "flash_lite"),
            "build_model": models.get("workhorse_fast", "flash_lite"),
            "routine_only": True,
            "action": "finish atomic commit, update sitting charter, and schedule wakeup in %ds" % sleep_s,
        })
        return base

    if used_5h >= pac_5h or used_7d >= con_7d or pace_delta >= float(pacing.get("paced_max_pace_delta", 0.15)):
        base.update({
            "band": "conserve",
            "sleep_seconds": 0,
            "max_workers": 1,
            "cooldown_seconds": int(pacing.get("paced_cooldown_seconds", 90)) * 2,
            "design_model": models.get("workhorse", "flash"),
            "build_model": models.get("workhorse_fast", "flash_lite"),
            "routine_only": bool(pacing.get("routine_pivot_in_conserve", True)),
            "action": "step down model tier and pivot to well-scoped implementation and NICE_TO_HAVE.md items",
        })
        return base

    if used_5h >= steady_5h or pace_delta >= steady_delta:
        cd = int(pacing.get("paced_cooldown_seconds", 90))
        base.update({
            "band": "paced",
            "sleep_seconds": 0,
            "max_workers": 1,
            "cooldown_seconds": cd,
            "design_model": models.get("frontier", "pro"),
            "build_model": models.get("workhorse_fast", "flash_lite"),
            "routine_only": False,
            "action": "1 serial worker, fast workhorse builds, %ds cooldown between packets" % cd,
        })
        return base

    base.update({
        "band": "steady",
        "sleep_seconds": 0,
        "max_workers": int(alignment.get("max_parallel_workers", 1)),
        "cooldown_seconds": 0,
        "design_model": models.get("frontier", "pro"),
        "build_model": models.get("workhorse", "flash"),
        "routine_only": False,
        "action": "continue",
    })
    return base


def classify_band(raw_usage, prefs=None, now=None, model=None):
    """Compute band (`steady`, `paced`, `conserve`, `reserve`), model routing, and sleep timer;
    `unknown` where the answer gives no figure: no answer, none of USAGE_GROUPS, or a present
    group whose `remaining_fraction` is no number from 0 to 1 (R5). Never raises on content."""
    now = time.time() if now is None else float(now)
    prefs = prefs or {}
    pacing = prefs.get("pacing") or {}
    models = (prefs.get("models") or {}).get("agy") or {}
    alignment = prefs.get("alignment") or {}
    wanted = bucket_for_model(model)

    groups = _extract_groups(raw_usage)
    present = [groups[k] for k in USAGE_GROUPS if groups.get(k)]
    if not present or any(_remaining_fraction(g) is None for g in present):
        return _unknown_band(wanted, models)
    buckets = {}
    if groups.get("gemini-5h") or groups.get("gemini-weekly"):
        buckets["gemini"] = _eval_quota_pair(
            groups.get("gemini-5h"), groups.get("gemini-weekly"), pacing, models, alignment, now
        )
    if groups.get("3p-5h") or groups.get("3p-weekly"):
        buckets["claude"] = _eval_quota_pair(
            groups.get("3p-5h"), groups.get("3p-weekly"), pacing, models, alignment, now
        )


    active_key = wanted if wanted in buckets else ("gemini" if "gemini" in buckets else "claude")
    chosen = buckets[active_key]
    summary_buckets = {
        k: {
            "band": v["band"],
            "used_5h": v["used_5h"],
            "used_7d": v["used_7d"],
            "remaining_5h": v["remaining_5h"],
            "remaining_7d": v["remaining_7d"],
            "pace_delta_7d": v["pace_delta_7d"],
            "reset_5h": v["reset_5h"],
            "reset_7d": v["reset_7d"],
            "reset_5h_in": v["reset_5h_in"],
        }
        for k, v in buckets.items()
    }
    return {
        "band": chosen["band"],
        "bucket": active_key,
        "buckets": summary_buckets,
        "source_available": True,
        "used_5h": chosen["used_5h"],
        "used_7d": chosen["used_7d"],
        "pace_delta_7d": chosen["pace_delta_7d"],
        "reset_5h": chosen["reset_5h"],
        "reset_7d": chosen["reset_7d"],
        "reset_5h_in": chosen["reset_5h_in"],
        "sleep_seconds": chosen["sleep_seconds"],
        "max_workers": chosen["max_workers"],
        "cooldown_seconds": chosen["cooldown_seconds"],
        "design_model": chosen["design_model"],
        "build_model": chosen["build_model"],
        "routine_only": chosen["routine_only"],
        "action": chosen["action"],
    }


def _estimate_transcript_tokens(transcript_path):
    """Read exact `PLANNER_RESPONSE` token counts from `transcript.jsonl`, or estimate from size."""
    if not transcript_path or not os.path.isfile(transcript_path):
        return 0
    try:
        size = os.path.getsize(transcript_path)
        with open(transcript_path, "rb") as fh:
            if size > 131072:
                fh.seek(size - 131072)
            tail = fh.read().decode("utf-8", errors="replace")
        for line in reversed(tail.splitlines()):
            s = line.strip()
            if not s or '"PLANNER_RESPONSE"' not in s:
                continue
            try:
                rec = json.loads(s)
            except ValueError:
                continue
            if rec.get("type") == "PLANNER_RESPONSE" and "input_tokens" in rec:
                exact = (
                    int(rec.get("input_tokens") or 0)
                    + int(rec.get("cache_read_tokens") or 0)
                    + int(rec.get("output_tokens") or 0)
                )
                if exact > 0:
                    return exact
    except OSError:
        pass

    full_cand = os.path.join(os.path.dirname(transcript_path), "transcript_full.jsonl")
    target = full_cand if os.path.isfile(full_cand) else transcript_path
    try:
        size_bytes = os.path.getsize(target)
    except OSError:
        return 0
    # Empirical JSONL ratio (~4.2 bytes per token across tool outputs + messages).
    return int(size_bytes / 4.2)


def update_meter(conversation_id, transcript_path=None, workspace=None, model_name=None,
                 prefs=None, env=None, band_name=None, band_info=None,
                 agy_pid=None, launch_id=None, parent_cid=None):
    prefs = prefs or {}
    ctx_cfg = prefs.get("context") or {}
    ceiling = int(ctx_cfg.get("ceiling_tokens", 350000))
    cp_pct = float(ctx_cfg.get("checkpoint_pct", 0.80))
    rs_pct = float(ctx_cfg.get("respawn_pct", 0.90))

    has_transcript = bool(
        transcript_path and os.path.isfile(transcript_path) and os.path.getsize(transcript_path) > 0
    )
    tokens = _estimate_transcript_tokens(transcript_path)
    ratio = round(tokens / float(ceiling), 4) if ceiling > 0 else 0.0
    if ratio >= rs_pct:
        mark = "RESPAWN"
    elif ratio >= cp_pct:
        mark = "CHECKPOINT"
    else:
        mark = "OK"

    cid = conversation_id or (env or os.environ).get("ANTIGRAVITY_CONVERSATION_ID") or "local"
    now_ep = round(time.time(), 3)
    fields = {
        "conversation_id": cid,
        "model": model_name,
        "estimated_tokens": tokens,
        "ceiling_tokens": ceiling,
        "ratio": ratio,
        "mark": mark,
        "band": band_name or (band_info or {}).get("band"),
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "updated_at_epoch": now_ep,
    }

    def merge(prev):
        doc = dict(prev)
        prev_tokens = int(prev.get("estimated_tokens") or 0)
        compacted = int(prev.get("compacted_count") or 0)
        doc.update(fields)
        if not has_transcript and prev_tokens > 0 and tokens == 0:
            doc["estimated_tokens"] = prev_tokens
            doc["ratio"] = round(prev_tokens / float(ceiling), 4) if ceiling > 0 else 0.0
        if (
            has_transcript
            and prev_tokens >= COMPACTION_PREV_FLOOR
            and 0 < tokens < COMPACTION_DROP_CEILING
            and not prev.get("successor_cid")
        ):
            compacted += 1
            doc["compacted_count"] = compacted
            doc["pre_compaction_tokens"] = prev_tokens
            doc["last_compacted_at_epoch"] = now_ep
        elif compacted > 0:
            doc["compacted_count"] = compacted
        if compacted > 0:
            doc["mark"] = "RESPAWN"

        prev_ws = prev.get("workspace") or ""
        if prev_ws and is_ignored_workspace_path(prev_ws, env):
            prev_ws = ""
        cand_ws = workspace if (workspace and not is_ignored_workspace_path(workspace, env)) else ""
        try:
            cwd_now = os.getcwd()
        except OSError:
            cwd_now = ""
        fallback_ws = "" if (not cwd_now or is_ignored_workspace_path(cwd_now, env)) else cwd_now
        doc["workspace"] = cand_ws or prev_ws or fallback_ws
        doc["model"] = model_name or prev.get("model") or "auto"
        doc["last_notified_mark"] = prev.get("last_notified_mark", "OK")
        doc["last_notified_band"] = prev.get("last_notified_band", "steady")
        doc["band"] = fields["band"] or prev.get("band", "steady")
        doc.setdefault("started_at_epoch", now_ep)
        if agy_pid is not None:
            doc["agy_pid"] = int(agy_pid)
        if launch_id:
            doc["launch_id"] = str(launch_id)
        if parent_cid and valid_conversation_id(parent_cid):
            doc["parent_cid"] = str(parent_cid)
        if band_info:
            doc["quota_bucket"] = band_info.get("bucket") or prev.get("quota_bucket", "gemini")
            if band_info.get("source_available"):
                doc["used_5h"] = band_info.get("used_5h")
                doc["used_7d"] = band_info.get("used_7d")
                doc["reset_5h"] = band_info.get("reset_5h")
        return doc

    if valid_conversation_id(cid):
        meter_path = os.path.join(session_dir(cid, env), "meter.json")
        doc = modify_meter(cid, merge, env=env)
        if doc is None:
            doc = merge({})
    else:
        meter_path = None
        doc = merge({})
    return doc, meter_path


def read_meter(conversation_id=None, env=None):
    env = os.environ if env is None else env
    cid = conversation_id or env.get("ANTIGRAVITY_CONVERSATION_ID")
    if not cid or not valid_conversation_id(cid):
        return None
    meter_path = os.path.join(session_dir(cid, env), "meter.json")
    if not os.path.isfile(meter_path):
        return None
    try:
        with open(meter_path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _count_open_questions(cwd):
    # The ledger's folder, as `ask` reads it (the bounded lookup, hq ruling R2a). The status
    # bar starts no subprocess, so its top is the walk's over the resolved path, not git's.
    real = os.path.realpath(cwd)
    git_top = find_git_top(real)
    top = (find_ledger_top(real, top=git_top) if git_top else None) or cwd
    qpath = os.path.join(top, "OPEN-QUESTIONS.md")
    if not os.path.isfile(qpath):
        return 0
    count = 0
    try:
        with open(qpath, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("## ") and line[3:4].isdigit():
                    count += 1
                elif line.startswith("## Decided") or line.startswith("## Answered"):
                    break
    except OSError:
        return 0
    return count


def _count_open_gates(env=None):
    env = os.environ if env is None else env
    home = env.get("HOME") or os.path.expanduser("~")
    xdg = env.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state")
    for folder in ("agentik-session", "claude-code-session"):
        gdir = os.path.join(xdg, folder, "gate")
        if not os.path.isdir(gdir):
            continue
        open_count = 0
        try:
            for entry in os.listdir(gdir):
                jdir = os.path.join(gdir, entry)
                if not os.path.isdir(jdir):
                    continue
                if os.path.isfile(os.path.join(jdir, "job.json")) and not os.path.isfile(
                    os.path.join(jdir, "result.json")
                ):
                    open_count += 1
        except OSError:
            pass
        return open_count
    return 0


def collect_band_snapshot(cwd=None, refresh=False, conversation_id=None, transcript_path=None,
                          env=None, model=None, agy_pid=None, launch_id=None, parent_cid=None, host=None):
    env = os.environ if env is None else env
    try:
        raw_cwd = os.getcwd()
    except OSError:
        raw_cwd = "."
    pref_cwd = os.path.abspath(cwd) if cwd else raw_cwd
    raw_ws = cwd if cwd is not None else raw_cwd
    clean_ws = "" if (not raw_ws or is_ignored_workspace_path(raw_ws, env)) else os.path.abspath(raw_ws)
    prefs, _layers = load_merged_preferences(cwd=pref_cwd, env=env)
    ttl = int((prefs.get("pacing") or {}).get("cache_ttl_seconds", 180))
    explicit_host = (host or "").strip().lower()
    if explicit_host == "auto":
        explicit_host = ""
    cfg_host = str(((prefs.get("defaults") or {}).get("host") or "")).strip().lower()
    env_host = str(env.get("AGENTIK_HOST") or "").strip().lower()
    active_host = explicit_host or env_host or ("" if cfg_host == "auto" else cfg_host)
    if not active_host and (env.get("AUGGIE_SESSION_ID") or env.get("AUGMENT_SESSION_ID")):
        active_host = "auggie"
    if active_host == "auggie" and not env.get("AGENTIK_AGY_USAGE_JSON"):
        raw_usage, source = None, "unavailable"
    else:
        raw_usage, source = read_agy_usage(refresh=refresh, ttl_seconds=ttl, env=env)
    auggie_usage = read_auggie_usage(refresh=refresh, ttl_seconds=ttl, env=env)
    meter = read_meter(conversation_id=conversation_id, env=env)
    eff_parent = (
        parent_cid
        or (meter or {}).get("parent_cid")
        or transcript_parent_cid(conversation_id, transcript_path, env=env)
    )
    active_model = model or (meter or {}).get("model") or env.get("ANTIGRAVITY_MODEL")
    band_info = classify_band(raw_usage, prefs=prefs, model=active_model)
    if active_host == "auggie":
        if auggie_usage.get("used_ratio") is not None:
            aug_cls = classify_auggie_band(auggie_usage["used_ratio"], prefs=prefs)
            band_info.update({
                "band": aug_cls["band"],
                "bucket": "auggie",
                "source_available": True,
                "max_workers": aug_cls["max_workers"],
                "routine_only": aug_cls["routine_only"],
                "action": aug_cls["action"],
            })
        else:
            band_info["bucket"] = "auggie"
    if transcript_path or (conversation_id and meter is None):
        meter, _ = update_meter(
            conversation_id=conversation_id,
            transcript_path=transcript_path,
            workspace=clean_ws,
            model_name=model,
            prefs=prefs,
            env=env,
            band_name=band_info["band"],
            band_info=band_info,
            agy_pid=agy_pid,
            launch_id=launch_id,
            parent_cid=eff_parent,
        )
    elif conversation_id and valid_conversation_id(conversation_id) and conversation_id != "local" and meter is not None:
        live_patch = {}
        if agy_pid is not None and meter.get("agy_pid") != int(agy_pid):
            live_patch["agy_pid"] = int(agy_pid)
        if launch_id and meter.get("launch_id") != str(launch_id):
            live_patch["launch_id"] = str(launch_id)
        if eff_parent and valid_conversation_id(eff_parent) and meter.get("parent_cid") != str(eff_parent):
            live_patch["parent_cid"] = str(eff_parent)
        prev_ws = meter.get("workspace") or ""
        if prev_ws and is_ignored_workspace_path(prev_ws, env):
            live_patch["workspace"] = clean_ws
        elif not prev_ws and clean_ws:
            live_patch["workspace"] = clean_ws
        if live_patch:
            meter = patch_meter(conversation_id, live_patch, env=env, create=False) or meter
    if meter is None:
        ceiling = int((prefs.get("context") or {}).get("ceiling_tokens", 350000))
        meter = {
            "estimated_tokens": 0,
            "ceiling_tokens": ceiling,
            "ratio": 0.0,
            "mark": "OK",
        }
    return {
        "schema": "agentik.harness.band/1",
        "ok": True,
        "host": active_host or "auto",
        "usage_source": source,
        "band": band_info,
        "auggie_usage": auggie_usage,
        "probe_attempts": list(auggie_usage.get("probe_attempts") or []),
        "context": meter,
        "open_gates": _count_open_gates(env=env),
        "open_questions": _count_open_questions(clean_ws) if clean_ws else 0,
    }


def format_band_markdown(snap):
    b = snap["band"]
    c = snap["context"]
    buckets = b.get("buckets") or {}
    aug = snap.get("auggie_usage") if isinstance(snap.get("auggie_usage"), dict) else {}
    if aug.get("used_ratio") is not None:
        aug_part = "auggie %d%%" % int(round(aug["used_ratio"] * 100))
    elif aug.get("available") or snap.get("host") == "auggie":
        aug_part = "auggie ?"
    else:
        aug_part = None

    if b.get("used_5h") is not None:
        if "gemini" in buckets and "claude" in buckets:
            act = b.get("bucket") if b.get("bucket") in ("claude", "gemini") else "gemini"
            other = "gemini" if act == "claude" else "claude"
            ba, bo = buckets[act], buckets[other]
            quota_part = "%s 5h %d%% wk %d%% · %s 5h %d%% wk %d%%, reset %s" % (
                act,
                int(round((ba.get("used_5h") or 0.0) * 100)),
                int(round((ba.get("used_7d") or 0.0) * 100)),
                other,
                int(round((bo.get("used_5h") or 0.0) * 100)),
                int(round((bo.get("used_7d") or 0.0) * 100)),
                b.get("reset_5h_in") or "n/a",
            )
        else:
            quota_part = "5h %d%% · wk %d%%, reset %s" % (
                int(round(b["used_5h"] * 100)),
                int(round((b["used_7d"] or 0.0) * 100)),
                b.get("reset_5h_in") or "n/a",
            )
        if aug_part:
            quota_part = "%s · %s" % (quota_part, aug_part)
    elif aug_part:
        quota_part = aug_part
    else:
        quota_part = "usage unprobed"
    ctx_k = int(round(c.get("estimated_tokens", 0) / 1000.0))
    ceil_k = int(round(c.get("ceiling_tokens", 350000) / 1000.0))
    pct = int(round(c.get("ratio", 0.0) * 100))
    mark = c.get("mark", "OK")
    mark_str = "" if mark == "OK" else " [%s]" % mark
    return (
        "**Agentik** · band `%s` (%s) · ctx `%dk/%dk` (%d%%%s) · gate `%d open` · decisions `%d open`"
        % (
            b["band"],
            quota_part,
            ctx_k,
            ceil_k,
            pct,
            mark_str,
            snap.get("open_gates", 0),
            snap.get("open_questions", 0),
        )
    )


def cmd_band(args, out, err):
    env = getattr(args, "_env", None)
    t = term_from_args(args, out=out, err=err, env=env)
    if getattr(args, "plain", False) and getattr(args, "json", False):
        return refuse(t, "band", "--json and --plain name two surfaces: give one")
    snap = collect_band_snapshot(
        cwd=args.repo,
        refresh=args.refresh,
        model=getattr(args, "model", None),
        host=getattr(args, "host", None),
        env=env,
    )
    if args.json:
        t.json(snap)
        return 0
    b = snap["band"]
    c = snap["context"]
    aug = snap.get("auggie_usage") or {}
    grade_map = {"steady": "healthy", "paced": "degraded", "conserve": "degraded", "reserve": "unhealthy"}
    band_state = {"steady": "ok", "reserve": "fail", "unknown": "unknown"}
    grade = grade_map.get(b["band"], "unknown")
    ctx_k = int(round(c.get("estimated_tokens", 0) / 1000.0))
    ceil_k = int(round(c.get("ceiling_tokens", 350000) / 1000.0))
    pct = int(round(c.get("ratio", 0.0) * 100))
    rows = [
        {"state": band_state.get(b["band"], "warn"),
         "label": "band",
         "finding": "%s (%s)" % (b["band"], b.get("bucket") or "auto")},
        {"state": "ok" if c.get("mark") == "OK" else ("fail" if c.get("mark") == "RESPAWN" else "warn"),
         "label": "context",
         "finding": "%dk/%dk (%d%% %s)" % (ctx_k, ceil_k, pct, c.get("mark", "OK"))},
        {"state": "ok", "label": "gate", "finding": "%d open" % snap.get("open_gates", 0)},
        {"state": "ok", "label": "decisions", "finding": "%d open" % snap.get("open_questions", 0)},
    ]
    if snap.get("host") == "auggie" or aug.get("available"):
        if aug.get("used_ratio") is not None:
            rows.append({"state": "ok", "label": "auggie", "finding": "%d%%" % int(round(aug["used_ratio"] * 100))})
        else:
            rows.append({"state": "unknown", "label": "auggie", "finding": "usage unread"})
    if b.get("action") and b["action"] != "continue":
        rows.append({"state": "warn", "label": "pacing", "finding": b["action"]})
    t.reading(
        header="agentik harness band",
        grade=grade,
        say=format_band_markdown(snap),
        rows=rows,
        all_rows=True,
    )
    return 0
