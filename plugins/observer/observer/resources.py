"""Machine resource metering, cache scanning, and CPU-bound session tagging.

Pure + non-blocking readers: CPU and disk stats read instantaneously (<5 ms),
build/artifact caches use fast mounted-volume shortcuts and a background cache
under `$XDG_STATE_HOME/agentik-observer/resources-cache.json` (TTL 300s), and
writes always go through `guard.write`.
"""
from collections import deque
import json
import os
import shutil
import sys
import threading
import time

from observer import guard, roots, verdict

DEFAULT_LANGUAGES = ("go", "python", "node", "rust")
DEFAULT_DISK_WARN_FREE_GB = 100.0
DEFAULT_DISK_CRIT_FREE_GB = 50.0
DEFAULT_CACHE_WARN_GB = 15.0
CACHE_TTL_S = 300.0
SCAN_MAX_SECONDS = 1.5
SCAN_MAX_ENTRIES = 25000
CACHE_NAME = "resources-cache.json"
CACHE_SCHEMA = "agentik.observer.resources/2"
RECLAIM_CMD = "agentik session machine reclaim --dry-run"
UV_PRUNE_CMD = "uv cache prune"
HEAVY_PROCS = frozenset({"go", "compile", "link", "make", "pytest", "cargo", "rustc", "tsc", "node"})

_BG_LOCK = threading.Lock()
_BG_STATE: dict[str, tuple[threading.Thread, float]] = {}
RETRY_S = 10.0


def _strip_quotes(val):
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1]
    return val


def _parts(text: str, delimiter: str):
    """Split the supported single-line YAML flow values outside quotes and maps."""
    quote = None
    start = depth = 0
    escaped = False
    for i, ch in enumerate(text):
        if escaped:
            escaped = False
        elif quote:
            if ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
        elif ch in ("'", '"') and (not i or text[i - 1] in " :,[{"):
            quote = ch
        elif ch == "#" and (not i or text[i - 1].isspace()):
            break
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == delimiter and depth == 0:
            yield text[start:i].strip()
            start = i + 1
    else:
        i = len(text)
    yield text[start:i].strip()


def _parse_scalar(raw):
    val = _strip_quotes(raw.strip())
    try:
        return float(val) if ("." in val or "e" in val.lower()) else int(val)
    except ValueError:
        return val


def _parse_inline_list(raw):
    inner = raw.strip()[1:-1].strip()
    if not inner:
        return []
    return [_strip_quotes(p) for p in _parts(inner, ",") if p]


def _parse_inline_dict(raw):
    inner = raw.strip()[1:-1].strip()
    out = {}
    if not inner:
        return out
    for part in _parts(inner, ","):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        out[_strip_quotes(k)] = _parse_scalar(v)
    return out


def _parse_resources_yaml(text):
    """Parse the `resources:` block from a YAML config string using stdlib only."""
    out = {}
    lines = text.splitlines()
    in_res = False
    res_indent = 0
    sub_key = None
    sub_indent = 0
    cur_item = None

    for raw_line in lines:
        stripped = next(_parts(raw_line, ""))
        if not stripped:
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))

        if not in_res:
            if indent == 0 and stripped == "resources:":
                in_res = True
            continue

        if indent <= res_indent:
            break

        if sub_key == "languages" and indent > sub_indent and stripped.startswith("- "):
            out.setdefault("languages", []).append(_strip_quotes(stripped[2:]))
            continue

        if sub_key == "caches" and indent > sub_indent:
            if stripped.startswith("- "):
                rest = stripped[2:].strip()
                if rest.startswith("{") and rest.endswith("}"):
                    out.setdefault("caches", []).append(_parse_inline_dict(rest))
                    cur_item = None
                elif ":" in rest:
                    k, v = rest.split(":", 1)
                    cur_item = {k.strip(): _parse_scalar(v)}
                    out.setdefault("caches", []).append(cur_item)
                else:
                    cur_item = {}
                    out.setdefault("caches", []).append(cur_item)
            elif cur_item is not None and ":" in stripped:
                k, v = stripped.split(":", 1)
                cur_item[k.strip()] = _parse_scalar(v)
            continue

        sub_key = None
        cur_item = None
        if ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        key = key.strip()
        val = val.strip()

        if key == "languages":
            if val.startswith("[") and val.endswith("]"):
                out["languages"] = _parse_inline_list(val)
            elif not val:
                out["languages"] = []
                sub_key = "languages"
                sub_indent = indent
        elif key == "caches":
            if val.startswith("[") and val.endswith("]"):
                out["caches"] = [_parse_inline_dict(item) for item in _parts(val[1:-1], ",")
                                 if item.startswith("{") and item.endswith("}")]
            elif not val:
                out["caches"] = []
                sub_key = "caches"
                sub_indent = indent
        elif key in ("disk_warn_free_gb", "disk_crit_free_gb", "cache_warn_gb"):
            parsed = _parse_scalar(val)
            if type(parsed) in (int, float) and 0 <= parsed <= sys.float_info.max:
                out[key] = float(parsed)
    return out


def default_config_paths():
    """Return `[~/.config/agentik/config.yaml, ~/.config/agentik/observer/config.yaml]`."""
    cfg_home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    cfg_home = os.path.expanduser(cfg_home)
    return [
        os.path.join(cfg_home, "agentik", "config.yaml"),
        os.path.join(cfg_home, "agentik", "observer", "config.yaml"),
    ]


def load_config(config_paths=None):
    """Load `resources:` settings from agentik/observer YAML config files."""
    cfg = {
        "languages": list(DEFAULT_LANGUAGES),
        "disk_warn_free_gb": DEFAULT_DISK_WARN_FREE_GB,
        "disk_crit_free_gb": DEFAULT_DISK_CRIT_FREE_GB,
        "cache_warn_gb": DEFAULT_CACHE_WARN_GB,
        "caches": [],
    }
    paths = default_config_paths() if config_paths is None else config_paths
    for path in paths:
        if not path or not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                parsed = _parse_resources_yaml(fh.read())
        except OSError:
            continue
        if "languages" in parsed:
            cfg["languages"] = [str(x).lower() for x in parsed["languages"] if str(x).strip()]
        for k in ("disk_warn_free_gb", "disk_crit_free_gb", "cache_warn_gb"):
            if k in parsed:
                cfg[k] = float(parsed[k])
        if "caches" in parsed:
            cfg["caches"] = parsed["caches"]
    return cfg


def cpu_snapshot():
    """Instant CPU load and band snapshot using `os.getloadavg()` and `os.cpu_count()`."""
    cores = max(1, os.cpu_count() or 1)
    try:
        load_1m = float(os.getloadavg()[0])
    except (OSError, AttributeError):
        return {"pct": None, "load_1m": None, "cores": cores, "band": "unavailable"}
    pct = min(100.0, 100.0 * load_1m / float(cores))
    band = "reserve" if pct >= 88.0 else ("conserve" if pct >= 70.0 else "steady")
    return {
        "pct": round(pct, 1),
        "load_1m": round(load_1m, 2),
        "cores": cores,
        "band": band,
    }


def disk_snapshot(home=None, cfg=None):
    """Instant disk usage snapshot for `home` using `shutil.disk_usage()`."""
    cfg = cfg or {}
    target = os.path.expanduser(home) if home else os.path.expanduser("~")
    if not os.path.exists(target):
        target = "/"
    try:
        usage = shutil.disk_usage(target)
        total = float(usage.total)
        free = float(usage.free)
    except OSError:
        return {"total_gb": None, "free_gb": None, "used_pct": None, "band": "unavailable"}
    gib = float(1024 ** 3)
    total_gb = total / gib
    free_gb = free / gib
    used_pct = (100.0 * (total - free) / total) if total > 0 else 0.0
    warn_free = float(cfg.get("disk_warn_free_gb", DEFAULT_DISK_WARN_FREE_GB))
    crit_free = float(cfg.get("disk_crit_free_gb", DEFAULT_DISK_CRIT_FREE_GB))
    if free_gb < crit_free or used_pct >= 90.0:
        band = "reserve"
    elif free_gb < warn_free or used_pct >= 78.0:
        band = "conserve"
    else:
        band = "steady"
    return {
        "total_gb": round(total_gb, 2),
        "free_gb": round(free_gb, 1),
        "used_pct": round(used_pct, 1),
        "band": band,
    }


def _expand_home(path, home):
    if not isinstance(path, str):
        return ""
    if path == "~":
        return home
    if path.startswith("~/"):
        return os.path.join(home, path[2:])
    return os.path.expanduser(path)


def _dir_size_bounded(paths, max_seconds=SCAN_MAX_SECONDS, max_entries=SCAN_MAX_ENTRIES):
    """Bounded directory byte sum using `os.scandir`, returning `(bytes, item_count)`."""
    total = 0
    seen_entries = 0
    top_count = 0
    deadline = time.monotonic() + max_seconds
    stack = [(path, True) for path in paths if path]
    while stack:
        if time.monotonic() >= deadline:
            return None, top_count
        path, top = stack.pop()
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    if seen_entries >= max_entries or time.monotonic() >= deadline:
                        return None, top_count
                    seen_entries += 1
                    if top:
                        top_count += 1
                    if entry.is_dir(follow_symlinks=False):
                        stack.append((entry.path, False))
                    elif entry.is_file(follow_symlinks=False):
                        st = entry.stat(follow_symlinks=False)
                        blocks = getattr(st, "st_blocks", 0)
                        total += blocks * 512 if blocks else st.st_size
        except FileNotFoundError:
            continue
        except OSError:
            return None, top_count
    return total, top_count


def _cache_specs(cfg, home, sessions=None, check_volumes=True):
    langs = {str(x).lower() for x in (cfg.get("languages", DEFAULT_LANGUAGES))}
    default_warn = float(cfg.get("cache_warn_gb", DEFAULT_CACHE_WARN_GB))
    specs = []

    if "go" in langs:
        go_paths = []
        env_go = os.environ.get("GOCACHE") if check_volumes else None
        if env_go:
            go_paths.append(env_go)
        go_paths.extend([
            os.path.join(home, "Library", "Caches", "go-build"),
            os.path.join(home, ".cache", "go-build"),
        ])
        specs.append({
            "name": "go",
            "label": "go build cache",
            "paths": go_paths,
            "volume": "/Volumes/GoCache" if check_volumes else None,
            "clean_cmd": RECLAIM_CMD,
            "warn_gb": default_warn,
        })

    if "python" in langs:
        specs.append({
            "name": "python",
            "label": "python cache",
            "paths": [
                os.path.join(home, ".cache", "uv"),
                os.path.join(home, ".cache", "agentik", "pycache"),
            ],
            "clean_cmd": UV_PRUNE_CMD,
            "warn_gb": default_warn,
        })

    if "node" in langs:
        specs.append({
            "name": "node",
            "label": "node cache",
            "paths": [
                os.path.join(home, ".npm", "_cacache"),
                os.path.join(home, ".pnpm-store"),
            ],
            "clean_cmd": RECLAIM_CMD,
            "warn_gb": default_warn,
        })

    if "rust" in langs:
        specs.append({
            "name": "rust",
            "label": "rust cargo cache",
            "paths": [os.path.join(home, ".cargo", "registry", "cache")],
            "clean_cmd": RECLAIM_CMD,
            "warn_gb": default_warn,
        })

    wt_paths = [os.path.join(home, ".gemini", "antigravity-cli", "worktrees")]
    seen_wt = set(wt_paths)
    for s in sessions or ():
        repo = s.get("repo")
        if isinstance(repo, str) and repo.startswith("/"):
            cand = os.path.join(repo, ".claude", "worktrees")
            if cand not in seen_wt:
                seen_wt.add(cand)
                wt_paths.append(cand)
    specs.append({
        "name": "worktrees",
        "label": "worktrees",
        "paths": wt_paths,
        "clean_cmd": RECLAIM_CMD,
        "warn_gb": default_warn,
    })

    for custom in cfg.get("caches") or []:
        cname = str(custom.get("name") or "").strip()
        cpath = _expand_home(custom.get("path") or "", home)
        if not cname or not cpath:
            continue
        try:
            threshold = float(custom.get("warn_gb", default_warn))
        except (ValueError, TypeError, OverflowError):
            threshold = default_warn
        specs.append({
            "name": cname,
            "label": "%s cache" % cname,
            "paths": [cpath],
            "clean_cmd": str(custom.get("clean_cmd") or RECLAIM_CMD),
            "warn_gb": threshold if 0 < threshold <= sys.float_info.max else default_warn,
        })
    return specs


def _volume_used_bytes(vol):
    """Return used bytes on mounted `vol` via `df -Pk`, or None on failure."""
    try:
        res = guard.run(["df", "-Pk", vol], timeout=2)
    except guard.GuardError:
        return None
    if res.code != 0 or not res.out:
        return None
    lines = [ln for ln in res.out.splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    parts = lines[-1].split()
    if len(parts) < 5 or not parts[2].isdigit():
        return None
    return int(parts[2]) * 1024


def _measure_spec_bytes(spec, quick_only=False):
    vol = spec.get("volume")
    if vol and os.path.ismount(vol):
        used = _volume_used_bytes(vol)
        if used is not None:
            return used, 1
    if quick_only:
        return None, 0
    return _dir_size_bounded(spec.get("paths") or [])


def _measure_all_caches(specs, *, quick_only=False):
    out = []
    for spec in specs:
        size_bytes, count = _measure_spec_bytes(spec, quick_only=quick_only)
        if size_bytes is None:
            continue
        out.append({
            "name": spec["name"],
            "label": spec["label"],
            "bytes": int(size_bytes),
            "gb": round(size_bytes / 1024 ** 3, 2),
            "count": int(count),
            "clean_cmd": spec["clean_cmd"],
            "warn_gb": float(spec["warn_gb"]),
        })
    return out


def cache_path():
    """Return `<observer_root>/resources-cache.json`."""
    return os.path.join(roots.observer_root(), CACHE_NAME)


def _cached(path, now, ttl):
    """Return only fresh readings. Keep the reason for a cache miss for display."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, RecursionError):
        return None, "unavailable"
    if not isinstance(data, dict) or data.get("schema") != CACHE_SCHEMA:
        return None, "unavailable"
    at = data.get("at")
    rows = data.get("caches")
    if (type(at) not in (int, float) or not 0 <= at <= now + 60
            or not isinstance(rows, list) or not all(_valid_cache(row) for row in rows)):
        return None, "unavailable"
    if now - at > ttl:
        return None, "stale"
    return rows, "fresh" if rows else "unavailable"


def _valid_cache(row):
    return (isinstance(row, dict) and isinstance(row.get("name"), str)
            and all(type(row.get(k)) in (int, float) and 0 <= row[k] <= sys.float_info.max for k in ("gb", "warn_gb"))
            and isinstance(row.get("clean_cmd", ""), str) and isinstance(row.get("label", ""), str))


def read_cache(path, now, ttl=CACHE_TTL_S):
    """Read fresh cache rows or return None."""
    return _cached(path, now, ttl)[0]


def refresh_caches_async(specs, now, path=None):
    """Start at most one scan per target and throttle retries after a failure."""
    target = os.path.realpath(path or cache_path())

    def _worker():
        try:
            caches = _measure_all_caches(specs)
            data = {"schema": CACHE_SCHEMA, "at": int(now), "caches": caches}
            guard.write(target, json.dumps(data, sort_keys=True) + "\n")
        except (guard.GuardError, OSError) as exc:
            print(f"watch: resource cache was not written: {exc}", file=sys.stderr)

    with _BG_LOCK:
        for key, (thread, last) in list(_BG_STATE.items()):
            if not thread.is_alive() and abs(now - last) >= RETRY_S:
                del _BG_STATE[key]
        if target in _BG_STATE:
            return False
        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        _BG_STATE[target] = thread, now
        return True


def snapshot(now, sessions=None, cfg=None, home=None, allow_bg=False, sync_caches=False,
             check_volumes=None, cpath=None):
    """Fast machine resource snapshot: CPU, disk, and cached/volume-shortcut caches."""
    cfg = cfg if cfg is not None else load_config()
    eff_home = os.path.expanduser(home) if home else os.path.expanduser("~")
    eff_volumes = (home is None) if check_volumes is None else bool(check_volumes)
    specs = _cache_specs(cfg, eff_home, sessions=sessions, check_volumes=eff_volumes)
    cpu = cpu_snapshot()
    disk = disk_snapshot(home=eff_home, cfg=cfg)
    target_cache = cpath or cache_path()

    if sync_caches:
        caches = _measure_all_caches(specs)
        cache_state = "fresh" if caches else "unavailable"
    else:
        caches, cache_state = _cached(target_cache, now, CACHE_TTL_S)
        if caches is None:
            caches = _measure_all_caches(specs, quick_only=True)
            if allow_bg:
                refresh_caches_async(specs, now, path=target_cache)

    return {
        "cpu": cpu,
        "disk": disk,
        "caches": caches,
        "cache_state": cache_state,
        "config": {
            "disk_warn_free_gb": float(cfg.get("disk_warn_free_gb", DEFAULT_DISK_WARN_FREE_GB)),
            "disk_crit_free_gb": float(cfg.get("disk_crit_free_gb", DEFAULT_DISK_CRIT_FREE_GB)),
            "cache_warn_gb": float(cfg.get("cache_warn_gb", DEFAULT_CACHE_WARN_GB)),
        },
    }


def with_session_cpu(sessions, proc_rows):
    """Tag copies of CPU-bound sessions with their process subtree totals."""
    tagged = sessions.copy()
    if not sessions or not proc_rows:
        return tagged
    by_pid = {}
    children = {}
    for row in proc_rows:
        pid = row.get("pid")
        ppid = row.get("ppid")
        if not isinstance(pid, int) or pid <= 0:
            continue
        by_pid[pid] = row
        if isinstance(ppid, int) and ppid > 0 and ppid != pid:
            children.setdefault(ppid, []).append(row)

    for index, s in enumerate(sessions):
        pid = (s.get("process") or {}).get("pid")
        if not isinstance(pid, int) or pid not in by_pid:
            continue
        queue = deque([pid])
        visited = {pid}
        total_cpu = 0.0
        heavy_name = None
        heavy_cpu = 0.0
        while queue:
            cur = queue.popleft()
            row = by_pid.get(cur)
            if not row:
                continue
            cpu_val = float(row.get("cpu") or 0.0)
            total_cpu += cpu_val
            comm = os.path.basename(str(row.get("comm") or "").strip())
            if comm in HEAVY_PROCS and cpu_val >= 25.0 and cpu_val > heavy_cpu:
                heavy_cpu = cpu_val
                heavy_name = comm
            for child in children.get(cur, ()):
                cpid = child.get("pid")
                if isinstance(cpid, int) and cpid not in visited:
                    visited.add(cpid)
                    queue.append(cpid)

        if total_cpu >= 80.0 or (heavy_name is not None and heavy_cpu >= 50.0):
            s = tagged[index] = s.copy()
            s["cpu_pct"] = round(total_cpu, 1)
            if heavy_name:
                s["cpu_heavy_child"] = heavy_name
                s["cpu_tag"] = "CPU %.0f%% \u00b7 %s" % (total_cpu, heavy_name)
            else:
                s["cpu_tag"] = f"CPU {total_cpu:.0f}%"
    return tagged


def fmt_gb(gb):
    """Format GB cleanly (`340 GB`, `17.4 GB`, or `1.86 TB` when >= 1000 GB)."""
    val = float(gb or 0.0)
    if val >= 1000.0:
        return "%.2f TB" % (val / 1000.0)
    if val >= 100.0:
        return "%.0f GB" % val
    return "%.1f GB" % val


def resource_moves(resources_data):
    """Emit rank-3 `YOU` cleanup moves when free disk or any cache breaches thresholds."""
    if not resources_data:
        return []
    disk = resources_data.get("disk") or {}
    cfg = resources_data.get("config") or {}
    warn_free = float(cfg.get("disk_warn_free_gb", DEFAULT_DISK_WARN_FREE_GB))
    default_cache_warn = float(cfg.get("cache_warn_gb", DEFAULT_CACHE_WARN_GB))
    free_gb = disk.get("free_gb")
    free_str = fmt_gb(free_gb) if free_gb is not None else "unknown"

    moves = []
    caches = sorted(resources_data.get("caches") or (), key=lambda c: c.get("gb", 0.0), reverse=True)
    for c in caches:
        c_gb = float(c.get("gb") or 0.0)
        c_warn = float(c.get("warn_gb") or default_cache_warn)
        if c_gb >= c_warn:
            name = "disk / %s" % c["name"]
            label = c.get("label") or ("%s cache" % c["name"])
            text = "%s  %s is %.1f GB (%s disk free) - preview or run cleanup" % (name, label, c_gb, free_str)
            paste = c.get("clean_cmd") or RECLAIM_CMD
            moves.append({"rank": verdict.RANK["question"], "sid": None, "repo": name, "text": text, "paste": paste})

    if not moves and free_gb is not None and free_gb < warn_free:
        text = "disk  %s disk free (%.0f%% used) - preview or run cleanup" % (
            free_str, float(disk.get("used_pct") or 0.0))
        moves.append({"rank": verdict.RANK["question"], "sid": None, "repo": "disk", "text": text, "paste": RECLAIM_CMD})
    return moves
