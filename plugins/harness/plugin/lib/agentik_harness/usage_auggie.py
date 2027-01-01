"""Auggie credit readings from the local cache, supported CLI and local JSON."""

import json
import math
import os
import re
import shutil
import subprocess
import time
from collections import deque
from typing import Optional, TypedDict, Union

from .io_util import atomic_write_json
from .state import parse_iso_epoch, state_dir


class Credits(TypedDict):
    credits_used: Optional[float]
    credits_ceiling: Optional[float]
    credits_remaining: Optional[float]
    used_ratio: Optional[float]
    reset_at: Optional[Union[float, str]]


class AuggieUsage(Credits, total=False):
    available: bool
    parsed: bool
    source: str
    user_tier: Optional[str]
    probe_attempts: list[dict]
    updated_at_epoch: float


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


def _as_num(val) -> Optional[float]:
    if isinstance(val, bool) or not isinstance(val, (int, float, str)):
        return None
    if isinstance(val, str):
        val = val.strip().replace(",", "").removesuffix("%")
    try:
        number = float(val)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _safe_reset_at(val):
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return val
    if isinstance(val, str):
        s = val.strip()
        if s.isascii() and s.isdigit() and len(s) <= 20:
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


def key_shape_of(obj, depth=0):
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
        return {_scrub_shape_key(k): key_shape_of(v, depth + 1) for k, v in list(obj.items())[:40]}
    return type(obj).__name__


def _walk_auggie_dicts(root):
    """Yield candidate dicts breadth-first, prioritizing named quota/usage containers."""
    queue = deque([(root, 0)])
    seen = set()
    while queue:
        node, depth = queue.popleft()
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


def normalize_auggie_usage(raw) -> Optional[Credits]:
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


def _run_auggie_json_cmd(label, argv, env, timeout):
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
            timeout=timeout,
        )
        exit_code = proc.returncode
        out = (proc.stdout or "").strip()
        doc = None
        if out:
            try:
                loaded = json.loads(out)
                if isinstance(loaded, dict):
                    doc = loaded
                    key_shape = key_shape_of(doc)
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
    except (ValueError, RecursionError):
        error_kind = "invalid_json"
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
    deadline = time.monotonic() + 6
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
    except ValueError:
        help_err = "invalid_output"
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
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        norm, attempt = _run_auggie_json_cmd(label, argv, env, min(4, remaining))
        attempts.append(attempt)
        if norm is not None:
            return norm, "live", attempts
    return None, None, attempts


def _augment_home(env):
    home = env.get("HOME") or os.path.expanduser("~")
    return env.get("AUGMENT_HOME") or os.path.join(os.path.abspath(home), ".augment")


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
                    key_shape = key_shape_of(loaded)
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
        except (ValueError, RecursionError):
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


def empty_auggie_usage(now: float) -> AuggieUsage:
    """Keep the JSON shape when no Auggie reading was requested or cached."""
    return {
        "available": False, "parsed": False, "source": "unavailable",
        "credits_used": None, "credits_ceiling": None, "credits_remaining": None,
        "used_ratio": None, "reset_at": None, "user_tier": None,
        "probe_attempts": [], "updated_at_epoch": round(now, 3),
    }


def read_auggie_usage(refresh=False, ttl_seconds=180, env=None, now=None, *, cache_only=False) -> AuggieUsage:
    """Probe Auggie credit usage via CLI/local files (zero JS/HTTPS scraping) and cache readable ratios."""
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
                ratio = cached.get("used_ratio") if isinstance(cached, dict) else None
                if type(ratio) in (float, int) and 0 <= ratio <= 1:
                    res = empty_auggie_usage(now - age)
                    res.update(cached)
                    res["available"] = True
                    res["parsed"] = True
                    res["source"] = "cache"
                    return res
        except (OSError, ValueError, RecursionError):
            pass

    if cache_only:
        return empty_auggie_usage(now)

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
    lnorm, lsrc, lattempts = _probe_auggie_local_files(env, try_parse=(norm is None))
    attempts.extend(lattempts)
    if norm is None and lnorm is not None:
        norm, source = lnorm, lsrc

    parsed = bool(norm is not None and norm.get("used_ratio") is not None)
    available = parsed
    if source is None:
        source = "unavailable"
    result: AuggieUsage = {
        "available": available,
        "parsed": parsed,
        "source": source,
        "credits_used": norm["credits_used"] if norm else None,
        "credits_ceiling": norm["credits_ceiling"] if norm else None,
        "credits_remaining": norm["credits_remaining"] if norm else None,
        "used_ratio": norm["used_ratio"] if norm else None,
        "reset_at": norm["reset_at"] if norm else None,
        "user_tier": None,
        "probe_attempts": attempts,
        "updated_at_epoch": round(now, 3),
    }

    if available:
        try:
            os.makedirs(sdir, mode=0o700, exist_ok=True)
            atomic_write_json(cache_path, result, indent=2, durable=False)
        except OSError:
            pass
    return result
