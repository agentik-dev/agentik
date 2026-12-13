"""Machine resource metering, cache scanning, and CPU-bound session tagging.

Pure + non-blocking readers: CPU and disk stats read instantaneously (<5 ms),
build/artifact caches use fast mounted-volume shortcuts and a background cache
under `$XDG_STATE_HOME/agentik-observer/resources-cache.json` (TTL 300s), and
writes always go through `guard.write`.
"""
import json
import os
import shutil
import threading
import time

from observer import guard, roots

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
_BG_STATE = {"thread": None, "last_at": None}


def _strip_quotes(val):
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1]
    return val


def _strip_comment(line):
    in_quote = None
    for idx, ch in enumerate(line):
        if ch in ("'", '"'):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
        elif ch == "#" and in_quote is None:
            return line[:idx]
    return line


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
    return [_strip_quotes(p) for p in inner.split(",") if p.strip()]


def _parse_inline_dict(raw):
    inner = raw.strip()[1:-1].strip()
    out = {}
    if not inner:
        return out
    for part in inner.split(","):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        out[k.strip()] = _parse_scalar(v)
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
        cleaned = _strip_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        stripped = cleaned.strip()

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
                out["caches"] = []
            elif not val:
                out["caches"] = []
                sub_key = "caches"
                sub_indent = indent
        elif key in ("disk_warn_free_gb", "disk_crit_free_gb", "cache_warn_gb"):
            parsed = _parse_scalar(val)
            if isinstance(parsed, (int, float)) and not isinstance(parsed, bool):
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
        if parsed.get("caches"):
            cfg["caches"] = parsed["caches"]
    return cfg


def cpu_snapshot():
    """Instant CPU load and band snapshot using `os.getloadavg()` and `os.cpu_count()`."""
    cores = max(1, os.cpu_count() or 1)
    try:
        load_1m = float(os.getloadavg()[0])
    except (OSError, AttributeError):
        load_1m = 0.0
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
        return {"total_gb": 0.0, "free_gb": 0.0, "used_pct": 0.0, "band": "steady"}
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
    stack = []
    for p in paths:
        if p and os.path.isdir(p):
            try:
                with os.scandir(p) as it:
                    for entry in it:
                        top_count += 1
                        stack.append(entry)
            except OSError:
                continue
    while stack:
        if seen_entries >= max_entries or time.monotonic() >= deadline:
            break
        entry = stack.pop()
        seen_entries += 1
        try:
            if entry.is_dir(follow_symlinks=False):
                with os.scandir(entry.path) as it:
                    for sub in it:
                        stack.append(sub)
            elif entry.is_file(follow_symlinks=False):
                st = entry.stat(follow_symlinks=False)
                blocks = getattr(st, "st_blocks", 0)
                total += blocks * 512 if blocks else st.st_size
        except OSError:
            continue
    return total, top_count


def _cache_specs(cfg, home, sessions=None, check_volumes=True):
    langs = {str(x).lower() for x in (cfg.get("languages") or DEFAULT_LANGUAGES)}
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
        specs.append({
            "name": cname,
            "label": "%s cache" % cname,
            "paths": [cpath],
            "clean_cmd": str(custom.get("clean_cmd") or RECLAIM_CMD),
            "warn_gb": float(custom.get("warn_gb") or default_warn),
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


def _measure_all_caches(specs):
    gib = float(1024 ** 3)
    out = []
    for spec in specs:
        size_bytes, count = _measure_spec_bytes(spec, quick_only=False)
        if size_bytes is None:
            size_bytes = 0
        out.append({
            "name": spec["name"],
            "label": spec["label"],
            "bytes": int(size_bytes),
            "gb": round(float(size_bytes) / gib, 2),
            "count": int(count),
            "clean_cmd": spec["clean_cmd"],
            "warn_gb": float(spec["warn_gb"]),
        })
    return out


def cache_path():
    """Return `<observer_root>/resources-cache.json`."""
    return os.path.join(roots.observer_root(), CACHE_NAME)


def read_cache(path, now, ttl=CACHE_TTL_S):
    """Read `resources-cache.json` when present and fresh (`<= ttl`); else None."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("schema") != CACHE_SCHEMA:
        return None
    at = data.get("at")
    caches = data.get("caches")
    if not isinstance(at, (int, float)) or isinstance(at, bool) or not isinstance(caches, list):
        return None
    if now - float(at) > ttl or float(at) - now > 60.0:
        return None
    return caches


def refresh_caches_async(specs, now, path=None):
    """Refresh `resources-cache.json` in a background daemon thread; non-blocking."""
    target = path or cache_path()
    with _BG_LOCK:
        prev = _BG_STATE.get("thread")
        if prev is not None and prev.is_alive():
            return False
        last = _BG_STATE.get("last_at")
        if last is not None and abs(now - last) < 10.0:
            return False
        _BG_STATE["last_at"] = now

        def _worker():
            try:
                caches = _measure_all_caches(specs)
                guard.write(target, json.dumps({"schema": CACHE_SCHEMA, "at": int(now), "caches": caches}, sort_keys=True) + "\n")
            except Exception:
                pass

        thread = threading.Thread(target=_worker, daemon=True)
        _BG_STATE["thread"] = thread
        thread.start()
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
    else:
        caches = read_cache(target_cache, now)
        if caches is None:
            caches = []
            gib = float(1024 ** 3)
            for spec in specs:
                size_bytes, count = _measure_spec_bytes(spec, quick_only=True)
                if size_bytes is not None:
                    caches.append({
                        "name": spec["name"],
                        "label": spec["label"],
                        "bytes": int(size_bytes),
                        "gb": round(float(size_bytes) / gib, 2),
                        "count": int(count),
                        "clean_cmd": spec["clean_cmd"],
                        "warn_gb": float(spec["warn_gb"]),
                    })
            if allow_bg:
                refresh_caches_async(specs, now, path=target_cache)

    return {
        "cpu": cpu,
        "disk": disk,
        "caches": caches,
        "config": {
            "disk_warn_free_gb": float(cfg.get("disk_warn_free_gb", DEFAULT_DISK_WARN_FREE_GB)),
            "disk_crit_free_gb": float(cfg.get("disk_crit_free_gb", DEFAULT_DISK_CRIT_FREE_GB)),
            "cache_warn_gb": float(cfg.get("cache_warn_gb", DEFAULT_CACHE_WARN_GB)),
        },
    }


def attach_session_cpu(sessions, proc_rows):
    """Sum subtree `%cpu` for each live session PID and tag CPU-bound sessions."""
    if not sessions or not proc_rows:
        return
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

    for s in sessions:
        pid = (s.get("process") or {}).get("pid")
        if not isinstance(pid, int) or pid not in by_pid:
            continue
        queue = [pid]
        visited = {pid}
        total_cpu = 0.0
        heavy_name = None
        heavy_cpu = 0.0
        while queue:
            cur = queue.pop(0)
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
            s["cpu_pct"] = round(total_cpu, 1)
            if heavy_name:
                s["cpu_heavy_child"] = heavy_name
                s["cpu_tag"] = "CPU %.0f%% \u00b7 %s" % (total_cpu, heavy_name)
            else:
                s["cpu_tag"] = "CPU %.0f%%" % total_cpu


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
    free_gb = float(disk.get("free_gb", 0.0))
    free_str = fmt_gb(free_gb)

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
            moves.append({"rank": 3, "sid": None, "repo": name, "text": text, "paste": paste})

    if not moves and free_gb < warn_free:
        text = "disk  %s disk free (%.0f%% used) - preview or run cleanup" % (
            free_str, float(disk.get("used_pct") or 0.0))
        moves.append({"rank": 3, "sid": None, "repo": "disk", "text": text, "paste": RECLAIM_CMD})
    return moves
