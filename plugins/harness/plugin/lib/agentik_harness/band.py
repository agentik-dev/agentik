"""Usage-window pacing (`steady`, `paced`, `conserve`, `reserve`, and `unknown` where no figure is
read) and context metering."""

import json
import math
import os
import re
import time

from . import agy_banner, drivers
from .meter import (
    COMPACTION_DROP_CEILING, COMPACTION_PREV_FLOOR, meter_number, meter_roster, meter_text,
    modify_meter, patch_meter, read_meter, session_dir, update_meter, valid_client_pid,
    valid_conversation_id,
)
from .pacing import bucket_for_model, classify_auggie_band, classify_band
from .state import parse_iso_epoch, state_dir
from .usage_agy import read_agy_usage
from .usage_auggie import empty_auggie_usage, normalize_auggie_usage, read_auggie_usage
from .term_io import refuse, term_from_args
from .yaml_lite import (
    find_git_top, find_ledger_top, is_ignored_workspace_path, preferences_or_defaults, resolve_clean_workspace,
    safe_getcwd,
)

__all__ = [
    "COMPACTION_DROP_CEILING",
    "COMPACTION_PREV_FLOOR",
    "agy_next_dir",
    "bucket_for_model",
    "classify_auggie_band",
    "classify_band",
    "cmd_band",
    "collect_band_snapshot",
    "extract_agy_pid",
    "extract_launch_id",
    "extract_parent_cid",
    "format_band_markdown",
    "format_meter",
    "handover_unattached_minutes",
    "is_interactive_wrapper",
    "meter_number",
    "meter_roster",
    "meter_text",
    "modify_meter",
    "normalize_auggie_usage",
    "parse_iso_epoch",
    "patch_meter",
    "read_agy_next_records",
    "read_agy_usage",
    "read_auggie_usage",
    "read_meter",
    "resolve_agy_next_move",
    "session_dir",
    "state_dir",
    "transcript_parent_cid",
    "update_meter",
    "valid_conversation_id",
]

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
                if valid_client_pid(val):
                    return val
    ppid = os.getppid()
    return ppid if valid_client_pid(ppid) else None


def is_interactive_wrapper(env=None):
    env = os.environ if env is None else env
    return bool(
        str(env.get("AGENTIK_INTERACTIVE_WRAPPER") or "") == "1"
        or extract_launch_id(env)
        or env.get("AGENTIK_SUPERVISOR_PID")
    )


def _expand_home(raw_path, env):
    if raw_path == "~" or raw_path.startswith("~/") or (os.sep != "/" and raw_path.startswith("~" + os.sep)):
        home = (env.get("HOME") or "").strip()
        if not home:
            home = os.path.expanduser("~")
        if not home or home == "~":
            return ""
        tail = raw_path[2:] if len(raw_path) > 1 else ""
        return os.path.abspath(os.path.join(home, tail)) if tail else os.path.abspath(home)
    return os.path.abspath(raw_path)


def agy_next_dir(env=None):
    """Resolve `$AGENTIK_AGY_NEXT_DIR` defaulting to `$HOME/.local/state/agentik/agy-next`."""
    env = os.environ if env is None else env
    override = (env.get("AGENTIK_AGY_NEXT_DIR") or "").strip()
    if override:
        return _expand_home(override, env)
    home = (env.get("HOME") or "").strip() or os.path.expanduser("~")
    if not home or home == "~":
        return ""
    return os.path.abspath(os.path.join(home, ".local", "state", "agentik", "agy-next"))


_AGY_NEXT_MAX_BYTES = 65536
_AGY_NEXT_MAX_DEPTH = 64


def _reject_json_constant(val):
    raise ValueError("invalid JSON constant %s" % val)


def read_agy_next_records(env=None):
    """Return `(valid_records, invalid_count)` from `$AGENTIK_AGY_NEXT_DIR/*.json` safely."""
    ndir = agy_next_dir(env)
    if not ndir or os.path.islink(ndir) or not os.path.isdir(ndir):
        return [], 0
    try:
        names = sorted(os.listdir(ndir))
    except OSError:
        return [], 0
    records = []
    invalid = 0
    for name in names:
        if name.startswith(".") or not name.endswith(".json"):
            continue
        fpath = os.path.join(ndir, name)
        if os.path.islink(fpath) or not os.path.isfile(fpath):
            invalid += 1
            continue
        try:
            if os.path.getsize(fpath) > _AGY_NEXT_MAX_BYTES:
                invalid += 1
                continue
            with open(fpath, encoding="utf-8") as fh:
                raw = fh.read(_AGY_NEXT_MAX_BYTES + 1)
            if len(raw.encode("utf-8")) > _AGY_NEXT_MAX_BYTES:
                invalid += 1
                continue
            loaded = json.loads(raw, parse_constant=_reject_json_constant)
            drivers._check_doc_depth(loaded, limit=_AGY_NEXT_MAX_DEPTH)
        except (OSError, UnicodeDecodeError, ValueError, RecursionError):
            invalid += 1
            continue
        rec = agy_banner.load_record(loaded)
        if rec is None:
            invalid += 1
            continue
        records.append(rec)
    return records, invalid


def resolve_agy_next_move(here=None, env=None):
    """Evaluate `agy_banner.next_move` across `$AGENTIK_AGY_NEXT_DIR` records and local meters."""
    records, _invalid = read_agy_next_records(env=env)
    here_cid = str(here or "").strip()
    eff_here = here_cid if (here_cid and here_cid != "local" and valid_conversation_id(here_cid)) else None
    if not records:
        return agy_banner.next_move([], here=eff_here)
    sessions = []
    seen_here_meter = False
    for rec in records:
        rcid = rec["conversation_id"]
        meter = read_meter(rcid, env=env)
        if isinstance(meter, dict):
            m_copy = dict(meter)
            m_copy.setdefault("conversation_id", rcid)
            sessions.append((m_copy, rec))
            if eff_here and rcid == eff_here:
                seen_here_meter = True
        else:
            sessions.append(({"conversation_id": rcid}, rec))
    if eff_here and not seen_here_meter:
        hmeter = read_meter(eff_here, env=env)
        if isinstance(hmeter, dict):
            hm_copy = dict(hmeter)
            hm_copy.setdefault("conversation_id", eff_here)
            sessions.append((hm_copy, None))
    return agy_banner.next_move(sessions, here=eff_here)


def handover_unattached_minutes(meter, env=None, now=None):
    """Return whole minutes `> 15m` when a handed-over successor has 0 attached turns, else None."""
    if not isinstance(meter, dict):
        return None
    succ = (meter_text(meter.get("successor_cid")) or "").strip()
    if not succ or not valid_conversation_id(succ):
        return None
    state = meter_text(meter.get("handover_state")) or "none"
    if state not in ("completed", "none"):
        return None
    if meter.get("successor_attached_at"):
        return None
    succ_meter = read_meter(succ, env=env)
    if isinstance(succ_meter, dict):
        ut = succ_meter.get("user_turns")
        if (type(ut) is int and ut > 0) or bool(succ_meter.get("initial_prompt_consumed")):
            return None
    created_ep = parse_iso_epoch(meter.get("created_at") or meter.get("handover_created_at"))
    if created_ep is None:
        return None
    now_ep = time.time() if now is None else float(now)
    age = now_ep - created_ep
    if age <= 900.0:
        return None
    return max(15, int(age // 60))


def resolve_hook_workspace(payload, env=None, *, status=False, host="agy") -> str:
    """Prefer native workspace fields, then this conversation and its parent."""

    payload = payload if isinstance(payload, dict) else {}
    ws = payload.get("workspace") if isinstance(payload.get("workspace"), dict) else {}
    candidates = [
        ws.get("project_dir"),
        ws.get("current_dir"),
    ]
    roots = [payload.get("workspace_root"), payload.get("workspaceRoot")]
    cwd = [payload.get("cwd")]
    candidates.extend(roots + cwd if status else cwd + roots)
    wpaths = payload.get("workspacePaths")
    if isinstance(wpaths, list):
        candidates.extend(wpaths)
    fallbacks = []
    if host != "agy":
        return resolve_clean_workspace(candidates, env=env)
    if status:
        cid = payload.get("conversation_id") or payload.get("conversationId") or payload.get("session_id")
    else:
        cid = payload.get("conversationId") or payload.get("conversation_id")
    if cid and valid_conversation_id(cid) and cid != "local":
        cur_meter = read_meter(cid, env=env)
        if cur_meter and cur_meter.get("workspace"):
            fallbacks.append(cur_meter["workspace"])
        parent_from_meter = meter_text((cur_meter or {}).get("parent_cid"))
        if parent_from_meter and valid_conversation_id(parent_from_meter):
            pmeter = read_meter(parent_from_meter, env=env)
            if pmeter and pmeter.get("workspace"):
                fallbacks.append(pmeter["workspace"])
    pcid = extract_parent_cid(payload) or transcript_parent_cid(
        cid, payload.get("transcriptPath") or payload.get("transcript_path"), env=env
    )
    if pcid:
        pmeter = read_meter(pcid, env=env)
        if pmeter and pmeter.get("workspace"):
            fallbacks.append(pmeter["workspace"])
    return resolve_clean_workspace(candidates, env=env, fallback_workspaces=fallbacks)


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
    xdg = env.get("XDG_STATE_HOME")
    base = os.path.expanduser(xdg) if xdg else os.path.join(home, ".local", "state")
    # Match Session's state_dir even before the first gate creates its queue.
    root = os.path.join(base, "agentik-session")
    legacy = os.path.join(base, "claude-code-session")
    if not os.path.exists(root) and os.path.exists(legacy):
        root = legacy
    # Session gate.entries keeps both queued and running jobs here until completion.
    queue = os.path.join(root, "gate", "queue")
    open_count = 0
    try:
        with os.scandir(queue) as entries:
            for entry in entries:
                if not re.fullmatch(r"\d{8}-\d{6}-[1-9]\d{0,11}\.json", entry.name):
                    continue
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    with open(entry.path, encoding="utf-8") as fh:
                        job = json.load(fh)
                except (OSError, ValueError, RecursionError):
                    continue
                if isinstance(job, dict) and job.get("id") == entry.name[:-5]:
                    open_count += 1
    except OSError:
        pass
    return open_count


def collect_band_snapshot(cwd=None, refresh=False, conversation_id=None, transcript_path=None,
                          env=None, model=None, agy_pid=None, launch_id=None, parent_cid=None,
                          host=None, driver=None):
    env = os.environ if env is None else env
    raw_cwd = safe_getcwd()
    pref_cwd = os.path.abspath(cwd) if cwd else raw_cwd
    raw_ws = cwd if cwd is not None else raw_cwd
    clean_ws = "" if (not raw_ws or is_ignored_workspace_path(raw_ws, env)) else os.path.abspath(raw_ws)
    prefs, _layers = preferences_or_defaults(cwd=pref_cwd, env=env)
    ttl = int((prefs.get("pacing") or {}).get("cache_ttl_seconds", 180))
    explicit_host = (driver or host or "").strip().lower()
    if explicit_host == "auto":
        explicit_host = ""
    cfg_host = str(((prefs.get("defaults") or {}).get("host") or "")).strip().lower()
    env_host = str(env.get("AGENTIK_DRIVER") or env.get("AGENTIK_HOST") or "").strip().lower()
    active_host = explicit_host or env_host or ("" if cfg_host == "auto" else cfg_host)
    if not active_host and (env.get("AUGGIE_SESSION_ID") or env.get("AUGMENT_SESSION_ID")):
        active_host = "auggie"
    auggie_usage = (read_auggie_usage(refresh=refresh, ttl_seconds=ttl, env=env)
                    if active_host == "auggie" else empty_auggie_usage(time.time()))
    # Explicit conversation and transcript arguments belong to Antigravity hooks.
    agy_hook = bool(conversation_id or transcript_path)
    if active_host == "auggie" and not agy_hook:
        from .auggie_session import band_context
        meter = band_context((find_git_top(clean_ws) or clean_ws) if clean_ws else "", env)
    else:
        meter = read_meter(conversation_id=conversation_id, env=env)
    eff_parent = (
        parent_cid
        or meter_text((meter or {}).get("parent_cid"))
        or transcript_parent_cid(conversation_id, transcript_path, env=env)
    )
    if active_host == "auggie":
        source = auggie_usage.get("source") or "unavailable"
        band_info = classify_auggie_band(auggie_usage.get("used_ratio"), prefs=prefs)
    else:
        raw_usage, source = read_agy_usage(refresh=refresh, ttl_seconds=ttl, env=env)
        active_model = model or meter_text((meter or {}).get("model")) or env.get("ANTIGRAVITY_MODEL")
        band_info = classify_band(raw_usage, prefs=prefs, model=active_model)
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
        if valid_client_pid(agy_pid) and meter.get("agy_pid") != agy_pid:
            live_patch["agy_pid"] = agy_pid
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
        **({"context_host": "agy"} if agy_hook else {}),
        "ok": True,
        "available": bool(band_info.get("source_available")),
        "host": active_host or "auto",
        "usage_source": source,
        "band": band_info,
        "auggie_usage": auggie_usage,
        "probe_attempts": list(auggie_usage.get("probe_attempts") or []),
        "context": meter,
        "open_gates": _count_open_gates(env=env),
        "open_questions": _count_open_questions(clean_ws) if clean_ws else 0,
    }


def _meter_percent(tokens, ceiling):
    """Round the exact ratio half up, independently of threshold decisions."""
    return (200 * tokens + ceiling) // (2 * ceiling)


def format_meter(tokens, ceiling):
    pct = _meter_percent(tokens, ceiling)
    return "[meter: %d / %d (%d%%)]" % (tokens, ceiling, pct)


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
    context_host = snap.get("context_host", snap.get("host"))
    context = _auggie_context(c, markdown=True) if context_host == "auggie" else _context_markdown(c)
    return (
        "**Agentik** · band `%s` (%s) · ctx %s · gate `%d open` · decisions `%d open`"
        % (b["band"], quota_part, context, snap.get("open_gates", 0), snap.get("open_questions", 0))
    )


def _auggie_context(c, markdown=False):
    """Use compact thousands only where they preserve the hook's exact counts."""
    if c.get("estimated_tokens") is None:
        return c["reason"]

    tokens, ceiling, mark = c["estimated_tokens"], c["ceiling_tokens"], c["mark"]
    if tokens % 1000 == ceiling % 1000 == 0:
        usage = "%dk/%dk" % (tokens // 1000, ceiling // 1000)
    else:
        usage = "%d/%d" % (tokens, ceiling)
    pct = _meter_percent(tokens, ceiling)
    if markdown:
        return "`%s` (%d%%%s)" % (usage, pct, "" if mark == "OK" else " [%s]" % mark)
    return "%s (%d%% %s)" % (usage, pct, mark)


def _context_markdown(c):
    ctx_k = int(round(meter_number(c.get("estimated_tokens", 0)) / 1000.0))
    ceil_k = int(round(meter_number(c.get("ceiling_tokens", 350000), 350000) / 1000.0))
    tokens = meter_number(c.get("estimated_tokens"), None)
    ceiling = meter_number(c.get("ceiling_tokens"), None)
    if tokens is not None and tokens >= 0 and ceiling is not None and int(ceiling) > 0:
        pct = _meter_percent(int(tokens), int(ceiling))
    else:
        pct_f = meter_number(c.get("ratio", 0.0), 0.0) * 100
        pct = int(round(pct_f)) if math.isfinite(pct_f) else 0
    mark = c.get("mark", "OK")
    if not isinstance(mark, str):
        mark = "OK"
    mark_str = "" if mark == "OK" else " [%s]" % mark
    return "`%dk/%dk` (%d%%%s)" % (ctx_k, ceil_k, pct, mark_str)


def cmd_band(args, out, err):
    env = getattr(args, "_env", None)
    env_map = os.environ if env is None else env
    t = term_from_args(args, out=out, err=err, env=env_map)
    verb_name = getattr(args, "verb", None) or "band"
    as_json = bool(getattr(args, "json", False))
    if getattr(args, "plain", False) and as_json:
        return refuse(t, verb_name, "--json and --plain name two surfaces: give one")

    raw_drv = env_map.get("AGENTIK_DRIVER")
    if raw_drv is not None and raw_drv != "" and raw_drv not in drivers.DRIVERS:
        if as_json:
            t.json({"schema": "agentik.harness.band/1", "ok": False, "error": "AGENTIK_DRIVER: not a known driver"})
            return 2
        return refuse(t, verb_name, "AGENTIK_DRIVER: not a known driver")

    raw_role = env_map.get("AGENTIK_ROLE")
    if raw_role is not None and raw_role != "" and raw_role not in drivers.ROLES:
        if as_json:
            t.json({"schema": "agentik.harness.band/1", "ok": False, "error": "AGENTIK_ROLE: not a known role"})
            return 2
        return refuse(t, verb_name, "AGENTIK_ROLE: not a known role")

    explicit_host = getattr(args, "driver", None) or getattr(args, "host", None)
    snap = collect_band_snapshot(
        cwd=args.repo,
        refresh=args.refresh,
        model=getattr(args, "model", None),
        host=explicit_host,
        env=env_map,
    )
    aug = snap.get("auggie_usage") or {}
    auggie_unread = (snap.get("host") == "auggie" and aug.get("used_ratio") is None)
    rc = 0
    unattended_auggie = False
    remedies = [
        "auggie account status",
        "agentik harness quota --driver claude",
    ]
    if auggie_unread:
        snap["available"] = False
        role = raw_role if raw_role in drivers.ROLES else None
        unattended_auggie = (
            role in ("worker", "service")
            or (role is None and str(env_map.get("AGENTIK_SESSION_MODE") or "").strip().lower() == "unattended")
        )
        if unattended_auggie:
            rc = 1
            snap["ok"] = False
            snap["remedies"] = list(remedies)
        else:
            rc = 3

    if as_json:
        t.json(snap)
        return rc

    b = snap["band"]
    c = snap["context"]
    grade_map = {"steady": "healthy", "paced": "degraded", "conserve": "degraded", "reserve": "unhealthy"}
    band_state = {"steady": "ok", "reserve": "fail", "unknown": "unknown"}
    grade = grade_map.get(b["band"], "unknown")
    if snap["host"] == "auggie":
        context = _auggie_context(c)
    else:
        ctx_k = int(round(c.get("estimated_tokens", 0) / 1000.0))
        ceil_k = int(round(c.get("ceiling_tokens", 350000) / 1000.0))
        pct = int(round(c.get("ratio", 0.0) * 100))
        context = "%dk/%dk (%d%% %s)" % (ctx_k, ceil_k, pct, c.get("mark", "OK"))
    rows = [
        {"state": band_state.get(b["band"], "warn"),
         "label": "band",
         "finding": "%s (%s)" % (b["band"], b.get("bucket") or "auto")},
        {"state": "ok" if c.get("mark") == "OK" else ("fail" if c.get("mark") == "RESPAWN" else "warn"),
         "label": "context",
         "finding": context},
        {"state": "ok", "label": "gate", "finding": "%d open" % snap.get("open_gates", 0)},
        {"state": "ok", "label": "decisions", "finding": "%d open" % snap.get("open_questions", 0)},
    ]
    tail = []
    if snap.get("host") == "auggie" or aug.get("available"):
        if aug.get("used_ratio") is not None:
            rows.append({"state": "ok", "label": "auggie", "finding": "%d%%" % int(round(aug["used_ratio"] * 100))})
        elif unattended_auggie:
            grade = "unhealthy"
            rows.append({
                "state": "fail",
                "label": "auggie",
                "finding": "credit usage unreadable (available: false); failing closed for unattended run",
            })
            tail.extend([
                "",
                "Next commands:",
                "  Inspect Augment account status interactively or query another driver:",
                "    %s" % remedies[0],
                "    %s" % remedies[1],
            ])
        else:
            grade = "unknown"
            rows.append({"state": "unknown", "label": "auggie", "finding": "usage unread (available: false)"})
    if b.get("action") and b["action"] != "continue":
        rows.append({"state": "warn", "label": "pacing", "finding": b["action"]})
    t.reading(
        header="agentik harness %s" % verb_name,
        grade=grade,
        say=format_band_markdown(snap),
        rows=rows,
        tail=tail,
        all_rows=True,
    )
    return rc
