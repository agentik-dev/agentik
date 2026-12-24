"""Unified single-line TUI status bar renderer for Antigravity, Claude Code, and Auggie.

Reads host status/hook JSON from `stdin` in <5 ms (zero subprocess calls), updates
live telemetry where applicable, and renders one compact ANSI line across all hosts:
`Agentik · <repo> · <STATE> · <Model> · ctx ██░░░░░░ <tok>k/<ceil>k (<pct>% <MARK>) · band <band> (<quota>)`
"""

import json
import math
import os
import re
import sys
import time
from decimal import Decimal, ROUND_HALF_UP

from agentik_term import term

from . import auggie_meter, drivers
from .band import (
    COMPACTION_DROP_CEILING,
    COMPACTION_PREV_FLOOR,
    SEVEN_DAYS_SECONDS,
    USAGE_GROUPS,
    _count_open_gates,
    _count_open_questions,
    _estimate_transcript_tokens,
    _extract_groups,
    _fmt_duration,
    bucket_for_model,
    classify_auggie_band,
    classify_band,
    extract_agy_pid,
    extract_launch_id,
    extract_parent_cid,
    format_meter,
    handover_unattached_minutes,
    is_interactive_wrapper,
    modify_meter,
    parse_iso_epoch,
    read_agy_usage,
    read_auggie_usage,
    read_meter,
    resolve_agy_next_move,
    state_dir,
    valid_conversation_id,
)
from .session_loop import bind_launch
from .yaml_lite import (
    is_ignored_workspace_path,
    load_merged_preferences,
    resolve_clean_workspace,
)

__all__ = ["cmd_statusline", "detect_statusline_host", "render_statusline"]

_DATE_SUFFIX_RE = re.compile(r"-20\d{6}\Z")
_OBS_SESSIONS_RE = re.compile(r"(\d+)\s+sessions?\b")
_OBS_STUCK_RE = re.compile(r"(\d+)\s+stuck\b")
_OBS_LIMITED_RE = re.compile(r"(\d+)\s+limited\b")
_OBS_WAITING_RE = re.compile(r"(\d+)\s+wait(?:s|ing)?\s+on\s+you\b")
_OBS_HELPERS_RE = re.compile(r"(\d+)\s+wait(?:s|ing)?\s+on\s+(?:a\s+)?helpers?\b")
_OBS_QUESTIONS_RE = re.compile(r"(\d+)\s+open\s+questions?\b")
_OBS_FIRST_RE = re.compile(r"first:\s*([A-Za-z0-9_./-]+)")


def _xdg_state_base(env=None):
    env = os.environ if env is None else env
    xdg = env.get("XDG_STATE_HOME")
    if xdg:
        return os.path.abspath(os.path.expanduser(xdg))
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(os.path.abspath(home), ".local", "state")


def _find_claude_state_root(sid="", env=None):
    base = _xdg_state_base(env)
    legacy_folder = "-".join(("claude", "code", "session"))
    roots = [
        os.path.join(base, "agentik-session"),
        os.path.join(base, legacy_folder),
    ]
    if sid:
        for r in roots:
            if os.path.isdir(os.path.join(r, "sessions", sid)):
                return r
    for r in roots:
        if os.path.isdir(r):
            return r
    return None


def detect_statusline_host(payload, explicit_host="auto", env=None):
    """Identify target host (`agy`, `claude`, or `auggie`) from explicit flag, payload, or env."""
    if explicit_host in ("agy", "claude", "auggie"):
        return explicit_host
    env = os.environ if env is None else env
    if isinstance(payload, dict):
        if "rate_limits" in payload or "cost" in payload or payload.get("hook_event_name") == "Status":
            return "claude"
        tpath = str(payload.get("transcript_path") or payload.get("transcriptPath") or "")
        if "/.claude/" in tpath:
            return "claude"
        client_hint = str(payload.get("client") or payload.get("host") or "").lower()
        if (
            "augment_version" in payload
            or "credits" in payload
            or "/.augment/" in tpath
            or "auggie" in client_hint
            or "augment" in client_hint
        ):
            return "auggie"
        if (
            payload.get("session_id")
            and "conversation_id" not in payload
            and "quota" not in payload
        ):
            sid = str(payload["session_id"])
            root = _find_claude_state_root(sid, env=env)
            if root and os.path.isdir(os.path.join(root, "sessions", sid)):
                return "claude"
    if env.get("AGENTIK_DRIVER") in ("agy", "claude", "auggie"):
        return env["AGENTIK_DRIVER"]
    if env.get("AUGMENT_SESSION_ID") or env.get("AUGGIE_SESSION_ID"):
        return "auggie"
    if env.get("CLAUDE_CODE_SESSION_ID") and not env.get("ANTIGRAVITY_CONVERSATION_ID"):
        return "claude"
    return "agy"


def _resolve_hook_workspace(payload, env=None):
    payload = payload if isinstance(payload, dict) else {}
    ws = payload.get("workspace") if isinstance(payload.get("workspace"), dict) else {}
    candidates = [
        ws.get("project_dir"),
        ws.get("current_dir"),
        payload.get("workspace_root"),
        payload.get("workspaceRoot"),
        payload.get("cwd"),
    ]
    wpaths = payload.get("workspacePaths")
    if isinstance(wpaths, list):
        candidates.extend(wpaths)
    fallbacks = []
    cid = str(
        payload.get("conversation_id")
        or payload.get("conversationId")
        or payload.get("session_id")
        or ""
    )
    if cid and valid_conversation_id(cid) and cid != "local":
        cur_meter = read_meter(cid, env=env)
        if cur_meter and cur_meter.get("workspace"):
            fallbacks.append(cur_meter["workspace"])
        parent_from_meter = (cur_meter or {}).get("parent_cid")
        if parent_from_meter and valid_conversation_id(parent_from_meter):
            pmeter = read_meter(parent_from_meter, env=env)
            if pmeter and pmeter.get("workspace"):
                fallbacks.append(pmeter["workspace"])
    pcid = extract_parent_cid(payload)
    if pcid:
        pmeter = read_meter(pcid, env=env)
        if pmeter and pmeter.get("workspace"):
            fallbacks.append(pmeter["workspace"])
    return resolve_clean_workspace(candidates, env=env, fallback_workspaces=fallbacks)


_pick_workspace = _resolve_hook_workspace


def _format_model_name(display_name, model_id, fallback="auto"):
    disp = (display_name or "").strip()
    mid = (model_id or "").strip()
    if disp and (" " in disp or not mid):
        return disp
    raw = mid or disp
    if not raw:
        return fallback
    clean = raw.split("[", 1)[0]
    clean = _DATE_SUFFIX_RE.sub("", clean)
    low = clean.lower()
    alias_map = {
        "opus": "Claude Opus",
        "sonnet": "Claude Sonnet",
        "haiku": "Claude Haiku",
        "auggie": "Auggie",
    }
    if low in alias_map:
        return alias_map[low]
    if low.startswith("claude-"):
        tokens = clean.split("-")[1:]
        if tokens:
            family = tokens[0].capitalize()
            nums = [t for t in tokens[1:] if t.isdigit()]
            ver = ".".join(nums) if nums else "-".join(tokens[1:])
            return ("Claude %s %s" % (family, ver)).strip()
    return disp or raw


def _quota_map_to_usage_doc(quota_map):
    if not isinstance(quota_map, dict) or not quota_map:
        return None
    buckets = []
    for bid, info in quota_map.items():
        if not isinstance(info, dict):
            continue
        entry = {"id": str(bid)}
        if "remaining_fraction" in info and info["remaining_fraction"] is not None:
            entry["remaining_fraction"] = info["remaining_fraction"]
        if info.get("reset_time"):
            entry["reset_time"] = info["reset_time"]
        buckets.append(entry)
    if not buckets:
        return None
    return {"command": {"data": {"groups": [{"name": "Antigravity", "buckets": buckets}]}}}


def _cache_usage_doc(usage_doc, env=None):
    if not usage_doc:
        return
    sdir = state_dir(env)
    cache_path = os.path.join(sdir, "agy-usage.json")
    try:
        os.makedirs(sdir, exist_ok=True)
        tmp = cache_path + ".tmp.%d" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(usage_doc, fh)
        os.replace(tmp, cache_path)
    except OSError:
        pass


def _extract_exact_tokens(payload):
    cw = payload.get("context_window")
    if isinstance(cw, dict):
        cur = cw.get("current_usage")
        if isinstance(cur, dict):
            total = (
                int(cur.get("input_tokens") or 0)
                + int(cur.get("cache_read_input_tokens") or 0)
                + int(cur.get("cache_creation_input_tokens") or 0)
                + int(cur.get("output_tokens") or 0)
            )
            if total > 0:
                return total
        used_pct = cw.get("used_percentage")
        win_size = cw.get("context_window_size")
        if used_pct is not None and win_size:
            est = int(round((float(used_pct) / 100.0) * float(win_size)))
            if est > 0:
                return est
    usage = payload.get("usage")
    if isinstance(usage, dict):
        total_u = (
            int(usage.get("input_tokens") or 0)
            + int(usage.get("cache_read_tokens") or usage.get("cache_read_input_tokens") or 0)
            + int(usage.get("output_tokens") or 0)
        )
        if total_u > 0:
            return total_u
        if usage.get("total_tokens"):
            return int(usage["total_tokens"])
    return None


def _bar(ratio, width=8):
    clamped = max(0.0, min(1.0, float(ratio)))
    filled = int(round(clamped * width))
    return ("\u2588" * filled) + ("\u2591" * (width - filled))


def _persist_live_telemetry(cid, payload, workspace, model_label, tokens, ceiling, mark, band_info,
                            env=None, has_token_reading=True):
    if not cid or not valid_conversation_id(cid):
        return None
    subagents = payload.get("subagents") if isinstance(payload.get("subagents"), list) else []
    running_subs = [s for s in subagents if isinstance(s, dict) and s.get("status") == "running"]
    agy_pid = extract_agy_pid(payload)
    launch_id = extract_launch_id(env)
    parent_cid = extract_parent_cid(payload)

    def merge(prev):
        # Start from the previous doc (read under the meter lock) so handover, lineage,
        # and swarm fields written by `respawn` and the hooks survive every refresh.
        doc = dict(prev)
        now_ep = round(time.time(), 3)
        prev_tokens = int(prev.get("estimated_tokens") or 0)
        compacted = int(prev.get("compacted_count") or 0)
        eff_tokens = int(tokens)
        if not has_token_reading and prev_tokens > 0 and eff_tokens == 0:
            eff_tokens = prev_tokens
        eff_ratio = round(eff_tokens / float(ceiling), 4) if ceiling > 0 else 0.0
        eff_mark = mark
        if (
            has_token_reading
            and prev_tokens >= COMPACTION_PREV_FLOOR
            and 0 < eff_tokens < COMPACTION_DROP_CEILING
            and not prev.get("successor_cid")
        ):
            compacted += 1
            doc["compacted_count"] = compacted
            doc["pre_compaction_tokens"] = prev_tokens
            doc["last_compacted_at_epoch"] = now_ep
        elif compacted > 0:
            doc["compacted_count"] = compacted
        if compacted > 0:
            eff_mark = "RESPAWN"

        prev_ws = prev.get("workspace") or ""
        if prev_ws and is_ignored_workspace_path(prev_ws, env):
            prev_ws = ""
        cand_ws = workspace if (workspace and not is_ignored_workspace_path(workspace, env)) else ""

        doc.update({
            "conversation_id": cid,
            "conversation_title": payload.get("conversation_title") or prev.get("conversation_title", ""),
            "workspace": cand_ws or prev_ws,
            "model": model_label,
            "agent_state": payload.get("agent_state") or "idle",
            "tool_confirmation_pending": bool(payload.get("tool_confirmation_pending", False)),
            "running_subagents": len(running_subs),
            "task_count": int(payload.get("task_count") or 0),
            "estimated_tokens": eff_tokens,
            "ceiling_tokens": int(ceiling),
            "ratio": eff_ratio,
            "mark": eff_mark,
            "last_notified_mark": prev.get("last_notified_mark", "OK"),
            "last_notified_band": prev.get("last_notified_band", "steady"),
            "band": band_info.get("band", "steady"),
            "quota_bucket": band_info.get("bucket", "gemini"),
            "used_5h": band_info.get("used_5h"),
            "used_7d": band_info.get("used_7d"),
            "reset_5h": band_info.get("reset_5h"),
            "updated_at_epoch": now_ep,
        })
        if agy_pid is not None:
            doc["agy_pid"] = agy_pid
        if launch_id:
            doc["launch_id"] = launch_id
        if parent_cid:
            doc["parent_cid"] = parent_cid
        doc.setdefault("started_at_epoch", doc["updated_at_epoch"])
        return doc

    return modify_meter(cid, merge, env=env)


def handover_segment(meter, env=None, now=None):
    """Return `(text, tone)` for a meter's handover state, or `(None, None)`.

    `tone` is `"handed"`, `"pending"`, or `"unspawned"`. A completed handover
    renders `HANDED -> agy -r <successor[:8]>`, or `HANDED -> type /exit to switch
    to <successor[:8]>` under the `agentik harness agy` / `session` wrapper, appending
    `(unattached <N>m)` when Draft 155 UTC `created_at` exceeds 15 minutes unattached.
    """
    env = os.environ if env is None else env
    if not isinstance(meter, dict):
        return None, None
    succ = str(meter.get("successor_cid") or "").strip()
    state = str(meter.get("handover_state") or "none")
    if succ:
        unattached = handover_unattached_minutes(meter, env=env, now=now)
        suffix = (" (unattached %dm)" % unattached) if unattached is not None else ""
        if is_interactive_wrapper(env):
            return "HANDED -> type /exit to switch to %s%s" % (succ[:8], suffix), "handed"
        return "HANDED -> agy -r %s%s" % (succ[:8], suffix), "handed"
    if state == "written_unspawned":
        return "HANDOVER unspawned", "unspawned"
    if state == "requested":
        return "HANDOVER requested", "pending"
    return None, None


def _is_ascii_terminal(env=None):
    env = os.environ if env is None else env
    if str(env.get("TERM") or "").strip().lower() == "dumb":
        return True
    lc_all = str(env.get("LC_ALL") or "").strip()
    if lc_all in ("C", "POSIX"):
        return True
    lang = str(env.get("LANG") or "").strip()
    return (not lc_all) and lang in ("C", "POSIX")


def _int_count(val):
    try:
        return max(0, int(val or 0))
    except (TypeError, ValueError):
        return 0


def _extract_observer_counts(doc, headline):
    counts = doc.get("counts")
    if isinstance(counts, dict):
        return {
            "sessions": _int_count(counts.get("sessions")),
            "stuck": _int_count(counts.get("stuck")),
            "limited": _int_count(counts.get("limited")),
            "waiting": _int_count(counts.get("waiting")),
            "helpers": _int_count(counts.get("helpers")),
            "questions": _int_count(counts.get("questions")),
            "first_repo": str(counts.get("first_repo") or "").strip(),
        }
    if not headline:
        return None

    def _rx_int(rx):
        match = rx.search(headline)
        return int(match.group(1)) if match else 0

    m_first = _OBS_FIRST_RE.search(headline)
    parsed = {
        "sessions": _rx_int(_OBS_SESSIONS_RE),
        "stuck": _rx_int(_OBS_STUCK_RE),
        "limited": _rx_int(_OBS_LIMITED_RE),
        "waiting": _rx_int(_OBS_WAITING_RE),
        "helpers": _rx_int(_OBS_HELPERS_RE),
        "questions": _rx_int(_OBS_QUESTIONS_RE),
        "first_repo": m_first.group(1).strip() if m_first else "",
    }
    if not any(
        parsed[k] for k in ("sessions", "stuck", "limited", "waiting", "helpers", "questions")
    ) and not parsed["first_repo"]:
        return None
    return parsed


def _truncate_words(text, limit=48, ellipsis="\u2026"):
    if len(text) <= limit:
        return text
    cut = text[: max(1, limit - len(ellipsis))].rsplit(" ", 1)[0].rstrip(" ,;:")
    if not cut:
        cut = text[: max(1, limit - len(ellipsis))]
    return cut + ellipsis


def _format_observer_alert(parsed, headline, ascii_mode=False):
    if parsed is not None:
        tokens = []
        if ascii_mode:
            if parsed["sessions"] > 0:
                tokens.append("%ds" % parsed["sessions"])
            if parsed["stuck"] > 0:
                tokens.append("x%d" % parsed["stuck"])
            if parsed["limited"] > 0:
                tokens.append("L%d" % parsed["limited"])
            if parsed["waiting"] > 0:
                tokens.append("!%d" % parsed["waiting"])
            if parsed["helpers"] > 0 and parsed["stuck"] == 0 and parsed["waiting"] == 0:
                tokens.append("~%d" % parsed["helpers"])
            if parsed["questions"] > 0:
                tokens.append("?%d" % parsed["questions"])
            if parsed["first_repo"]:
                tokens.append("-> %s" % parsed["first_repo"])
        else:
            if parsed["sessions"] > 0:
                tokens.append("\u25c9%d" % parsed["sessions"])
            if parsed["stuck"] > 0:
                tokens.append("\u2717%d" % parsed["stuck"])
            if parsed["limited"] > 0:
                tokens.append("\u2298%d" % parsed["limited"])
            if parsed["waiting"] > 0:
                tokens.append("\u23f8%d" % parsed["waiting"])
            if parsed["helpers"] > 0 and parsed["stuck"] == 0 and parsed["waiting"] == 0:
                tokens.append("\u29d6%d" % parsed["helpers"])
            if parsed["questions"] > 0:
                tokens.append("\u2696%d" % parsed["questions"])
            if parsed["first_repo"]:
                tokens.append("\u2192 %s" % parsed["first_repo"])
        if tokens:
            return " ".join(tokens)
    if not headline:
        return None
    return _truncate_words(headline, limit=48, ellipsis="..." if ascii_mode else "\u2026")


def _observer_alert(env=None, now=None):
    """Return a compact width-1 glyph alert string when `headline.json` is fresh and `waits` is true."""
    env = os.environ if env is None else env
    base = _xdg_state_base(env)
    now = time.time() if now is None else float(now)
    hpath = os.path.join(base, "agentik-observer", "headline.json")
    if not os.path.isfile(hpath):
        return None
    try:
        age = now - os.path.getmtime(hpath)
        if age < -60 or age > 86400:
            return None
        with open(hpath, encoding="utf-8") as fh:
            doc = json.load(fh)
        if not isinstance(doc, dict) or doc.get("waits") is not True:
            return None
        fresh_s = int(doc.get("fresh_s") or 300)
        if age > fresh_s:
            return None
        headline = str(doc.get("headline") or doc.get("line") or "").strip()
        if headline.startswith("Observer:"):
            headline = headline[len("Observer:"):].strip()
        parsed = _extract_observer_counts(doc, headline)
        return _format_observer_alert(parsed, headline, ascii_mode=_is_ascii_terminal(env))
    except (OSError, ValueError):
        return None


EPOCH_MAX = 253402300799.0         # 9999-12-31T23:59:59Z, the last second a datetime holds


def _finite(val):
    """A JSON number as a finite float, else None: a bool, an int too large for a float, NaN
    and the infinities are no number (row hb1 F2)."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        out = float(val)
    except OverflowError:
        return None
    return out if math.isfinite(out) else None


def _payload_fraction(val):
    """A payload `used_percentage` as a fraction clamped to [0, 1]: a finite number, or a string
    that reads as one; anything else (a word, a list, a bool, NaN, an infinity, an int too
    large for a float) is no figure, so the line never raises on it (row hb1 L5)."""
    if isinstance(val, str):
        try:
            val = float(val)
        except ValueError:
            return None
    pct = _finite(val)
    return None if pct is None else max(0.0, min(1.0, pct / 100.0))


def _band_fraction(val):
    """A band.json percent (P, P7) as a fraction: finite and at least 0, else None (row hb1
    F2); above 100 shows 100, as before."""
    pct = _finite(val)
    if pct is None or pct < 0:
        return None
    return min(1.0, pct / 100.0)


def _parse_reset_epoch(val):
    """An epoch from a number, a digit string or an ISO time; None unless it is finite and in
    (0, EPOCH_MAX], so no content of band.json or the payload raises here (row hb1 F2)."""
    try:
        if isinstance(val, str):
            s = val.strip()
            ep = float(int(s)) if s.isdigit() else parse_iso_epoch(s)
        else:
            ep = _finite(val)
    except (ValueError, OverflowError):
        return None
    if ep is None or not 0 < ep <= EPOCH_MAX:
        return None
    return ep


def _classify_fractions(used_5h, used_7d, ep_5h, ep_7d, prefs, now):
    pacing = (prefs or {}).get("pacing") or {}
    res_5h = float(pacing.get("reserve_5h", 0.92))
    res_7d = float(pacing.get("reserve_7d", 0.95))
    con_7d = float(pacing.get("conserve_max_7d", 0.85))
    pac_5h = float(pacing.get("paced_max_5h", 0.82))
    steady_5h = float(pacing.get("steady_max_5h", 0.65))
    steady_delta = float(pacing.get("steady_max_pace_delta", 0.08))
    paced_delta = float(pacing.get("paced_max_pace_delta", 0.15))

    u5 = float(used_5h) if used_5h is not None else 0.0
    u7 = float(used_7d) if used_7d is not None else 0.0
    pace_delta = 0.0
    if used_7d is not None and ep_7d is not None:
        rem_sec = max(0.0, min(float(SEVEN_DAYS_SECONDS), ep_7d - now))
        elapsed_frac = 1.0 - (rem_sec / float(SEVEN_DAYS_SECONDS))
        pace_delta = u7 - elapsed_frac

    if (used_5h is not None and u5 >= res_5h) or (used_7d is not None and u7 >= res_7d):
        return "reserve"
    if (
        (used_5h is not None and u5 >= pac_5h)
        or (used_7d is not None and u7 >= con_7d)
        or pace_delta >= paced_delta
    ):
        return "conserve"
    if (used_5h is not None and u5 >= steady_5h) or pace_delta >= steady_delta:
        return "paced"
    return "steady"


def _read_json_quiet(path):
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, RecursionError):  # deep nesting raises on 3.9 (row hb1 F2)
        return None


def _select_claude_account_band(aband, sid):
    if not isinstance(aband, dict):
        return {}
    sessions = aband.get("sessions")
    accounts = aband.get("accounts")
    if (isinstance(sessions, dict) and isinstance(accounts, dict) and sid
            and isinstance(sessions.get(sid), str)):
        acct = accounts.get(sessions[sid])
        if isinstance(acct, dict):
            return acct
    return aband


def _display_percent(fraction):
    return int((Decimal(str(fraction)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _weekly(used, mode):
    if used is None:
        return "7d ?"
    pct = _display_percent(used)
    tone = term.TokenBroken if pct >= 95 else term.TokenWarn if pct >= 81 else term.TokenOK
    return term.paint_token("7d %d%% used" % pct, tone, mode)


def _windows(used_5h, used_7d, reset_5h, reset_7d, now, mode, show_missing=False):
    # Keep the reset beside its own figure. A missing reset is not a reset right now.
    parts = []
    if used_5h is not None or show_missing:
        text = "5h ?" if used_5h is None else "5h %d%%" % _display_percent(used_5h)
        if used_5h is not None and reset_5h is not None:
            text += ", " + _fmt_duration(reset_5h - now)
        parts.append(text)
    if used_7d is not None or show_missing:
        text = _weekly(used_7d, mode)
        if used_7d is not None and reset_7d is not None:
            text += ", " + _fmt_duration(reset_7d - now)
        parts.append(text)
    return " · ".join(parts)


def _agy_used(group):
    # Pacing defaults an absent bucket to full allowance. Only a reading belongs on screen.
    value = group.get("remaining_fraction")
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    remaining = _finite(value)
    if remaining is None or not 0 <= remaining <= 1:
        return None
    return 1 - Decimal(str(remaining))


def _agy_windows(groups, family, now, mode, secondary=False):
    prefix = "3p" if family == "claude" else "gemini"
    five = groups.get(prefix + "-5h", {})
    week = groups.get(prefix + "-weekly", {})
    used_7d = _agy_used(week)
    # Keep the secondary summary compact unless its only reading is five-hour.
    if secondary and used_7d is not None:
        return _weekly(used_7d, mode)
    return _windows(
        _agy_used(five), used_7d, _parse_reset_epoch(five.get("reset_time")),
        _parse_reset_epoch(week.get("reset_time")), now, mode, show_missing=True,
    )


def _build_agy_state(payload, workspace, prefs, ctx_cfg, cp_pct, rs_pct, width, env, now, mode):
    ceiling = int(ctx_cfg.get("ceiling_tokens", 350000))
    exact_tokens = _extract_exact_tokens(payload)
    tpath = payload.get("transcript_path") or payload.get("transcriptPath")
    has_token_reading = exact_tokens is not None or bool(
        tpath and os.path.isfile(tpath) and os.path.getsize(tpath) > 0
    )
    tokens = exact_tokens if exact_tokens is not None else _estimate_transcript_tokens(tpath)
    ratio = (tokens / float(ceiling)) if ceiling > 0 else 0.0
    if ratio >= rs_pct:
        mark = "RESPAWN"
    elif ratio >= cp_pct:
        mark = "CHECKPOINT"
    else:
        mark = "OK"

    raw_usage = _quota_map_to_usage_doc(payload.get("quota"))
    if raw_usage is not None:
        _cache_usage_doc(raw_usage, env=env)
    else:
        raw_usage, _ = read_agy_usage(refresh=False, ttl_seconds=600, env=env, now=now)

    model_obj = payload.get("model") if isinstance(payload.get("model"), dict) else {}
    model_id = str(model_obj.get("id") or "")
    model_display = str(model_obj.get("display_name") or "")
    raw_model_str = str(payload.get("model")) if isinstance(payload.get("model"), str) else ""
    model_label = _format_model_name(model_display, model_id or raw_model_str, fallback="auto")
    groups = _extract_groups(raw_usage)
    try:
        band_info = classify_band(raw_usage, prefs=prefs, now=now, model=(model_id or model_label))
    except (ValueError, TypeError, OverflowError):
        # Only retry a malformed host reading. Never edit the cached groups or pacing defaults.
        clean = []
        for group in groups.values():
            if "remaining_fraction" in group and _agy_used(group) is None:
                group = dict(group)
                group.pop("remaining_fraction")
            clean.append(group)
        band_info = classify_band({"groups": clean}, prefs=prefs, now=now, model=(model_id or model_label))
    cid = str(payload.get("conversation_id") or payload.get("session_id") or "")
    meter_doc = _persist_live_telemetry(
        cid, payload, workspace, model_label, tokens, ceiling, mark, band_info,
        env=env, has_token_reading=has_token_reading,
    )
    if isinstance(meter_doc, dict):
        tokens = int(meter_doc.get("estimated_tokens", tokens))
        ratio = float(meter_doc.get("ratio", ratio))
        mark = str(meter_doc.get("mark") or mark)
    handover_txt, handover_tone = handover_segment(meter_doc, env=env, now=now)
    next_mv = resolve_agy_next_move(here=cid, env=env)
    next_move_txt = next_mv.segment if (next_mv.kind != "none" and next_mv.segment) else None
    if cid and env.get("AGENTIK_LAUNCH_ID"):
        bind_launch(cid, workspace=workspace, env=env, agy_pid=extract_agy_pid(payload))

    raw_state = str(payload.get("agent_state") or "idle")
    if payload.get("tool_confirmation_pending"):
        state_lbl, state_tok = "APPROVE?", term.TokenWarn
    elif raw_state in ("working", "tool_use", "reviewing", "initializing"):
        state_lbl, state_tok = "BUSY", term.TokenAccent
    elif raw_state == "error":
        state_lbl, state_tok = "ERROR", term.TokenBroken
    else:
        state_lbl, state_tok = "READY", term.TokenOK

    bname = band_info["band"]
    # One malformed group leaves the band unknown (qa2-harness-sanitization R5); the figures the
    # other groups do give still show beside it.
    read = {"claude" if k.startswith("3p-") else "gemini" for k in USAGE_GROUPS
            if _agy_used(groups.get(k) or {}) is not None}
    buckets = band_info.get("buckets") or read
    quota_txt = ""
    if band_info.get("source_available") or read:
        # Pacing can fall back to the other family. Keep the explicit model on screen.
        model = model_id or raw_model_str or model_display
        active = bucket_for_model(model) if model else band_info["bucket"]
        quota_txt = active + " " + _agy_windows(groups, active, now, mode)
        other = "gemini" if active == "claude" else "claude"
        if other in buckets and (width == 0 or width >= 135):
            quota_txt += " · %s %s" % (other, _agy_windows(groups, other, now, mode, secondary=True))

    subagents = payload.get("subagents") if isinstance(payload.get("subagents"), list) else []
    running_subs = sum(1 for s in subagents if isinstance(s, dict) and s.get("status") == "running")
    tasks = int(payload.get("task_count") or 0)
    helpers_txt = ("helpers %d/%d" % (running_subs, tasks)) if (running_subs or tasks) else None

    return {
        "state_lbl": state_lbl,
        "state_tok": state_tok,
        "model_label": model_label,
        "tokens": tokens,
        "ceiling": ceiling,
        "ratio": ratio,
        "mark": mark,
        "bname": bname,
        "quota_txt": quota_txt,
        "helpers_txt": helpers_txt,
        "handover_txt": handover_txt,
        "handover_tone": handover_tone,
        "next_move_txt": next_move_txt,
    }


BAND_FRESH_SECONDS = 15 * 60      # a band.json entry older than this never overrides the payload
SAME_RESET_SECONDS = 60           # two resets this close name the same window


def _band_is_own_and_fresh(aband, sband, sid, now):
    """Whether band.json's entry `sband` may override this session's payload (row hb1 R1):
    it is the session's login (no `accounts`, or `sid` mapped in `sessions`) and its `at` is
    at most BAND_FRESH_SECONDS old."""
    if not isinstance(aband, dict) or not isinstance(sband, dict):
        return False
    if isinstance(aband.get("accounts"), dict):
        sessions = aband.get("sessions")
        if not (isinstance(sessions, dict) and sid and sid in sessions):
            return False
    at = _parse_reset_epoch(sband.get("at"))
    return at is not None and 0 <= now - at <= BAND_FRESH_SECONDS


def _stamped_ahead(sband, now):
    """Whether a band entry carries a time later than the reader's own clock (landing L13): its
    `at`, its `read_at` or its `week_read_at` (L14). After the clock is set back such an entry
    may hold an older figure under a newer stamp, so it is not used at all."""
    if not isinstance(sband, dict):
        return False
    at = _parse_reset_epoch(sband.get("at"))
    return ((at is not None and at > now) or _epoch_or_zero(sband.get("read_at")) > now
            or _epoch_or_zero(sband.get("week_read_at")) > now)


def _band_ties_session(aband, sid):
    """Whether band.json itself ties an entry to `sid` (landing L12): `sessions[sid]` names an
    entry of its `accounts` map, or, in a band of one login (no `accounts`, landing L16), names
    a login at all, whose entry is the top level. A file with no `sessions` map, or one that
    does not name `sid`, ties no entry to it."""
    if not isinstance(aband, dict) or not sid:
        return False
    sessions, accounts = aband.get("sessions"), aband.get("accounts")
    if not isinstance(sessions, dict):
        return False
    key = sessions.get(sid)
    if not (isinstance(key, str) and key):
        return False
    if "accounts" not in aband:
        return True
    return isinstance(accounts, dict) and isinstance(accounts.get(key), dict)


def _same_reset(ep, band_ep):
    """Whether two resets name the same window: both known and within SAME_RESET_SECONDS."""
    return ep is not None and band_ep is not None and abs(band_ep - ep) <= SAME_RESET_SECONDS


def _band_week_epoch(sband):
    """The band entry's seven-day reset: `week_resets`, else `until` where `bound` is seven_day."""
    week = sband.get("week_resets")
    if week is None and sband.get("bound") == "seven_day":
        week = sband.get("until")
    return _parse_reset_epoch(week)


def _larger_in_same_window(used, ep, band_used, band_ep):
    """One window's (fraction, reset) from the payload's and a fresh band entry's (row hb1
    R4): the band's figure replaces the payload's only where both resets name the same window
    and the band's is larger, since usage inside one window only rises. A different reset may
    be another login's window, so the payload's figure stands."""
    if used is None or band_used is None or not _same_reset(ep, band_ep):
        return used, ep
    return (band_used, band_ep) if band_used > used else (used, ep)


SEEN_DIR = "statusline"           # under the harness's state folder: one file per session
SEEN_WINDOWS = ("five_hour", "seven_day")


def _epoch_or_zero(val):
    """A stamped time (a band entry's `read_at` or `week_read_at`, a sighting's `seen_at`) as
    epoch seconds; a time missing on disk, or one that is no time, reads as 0 (row hb1 L8)."""
    ep = _parse_reset_epoch(val) if not isinstance(val, str) else None
    return ep if ep is not None else 0


def _first_seen(sid, pairs, now, env):
    """Per window, the time this session first saw its payload's (fraction, reset) pair (row
    hb1 L7 (b)): the record's `seen_at` where its pair is the same, else `now` as whole UTC
    epoch seconds (L8), and the record is rewritten only when a pair changed. A record's pair
    with no `seen_at` reads as 0. With no session id, or a record that cannot be written, the
    sighting is now."""
    stamp = int(now)
    seen = {w: stamp for w in pairs}
    if not sid or not valid_conversation_id(sid) or not pairs:
        return seen
    path = os.path.join(state_dir(env), SEEN_DIR, sid + ".json")
    doc = _read_json_quiet(path) or {}
    out = {}
    changed = False
    for window, (used, ep) in pairs.items():
        prev = doc.get(window)
        if (isinstance(prev, dict) and _finite(prev.get("used")) == used
                and _finite(prev.get("resets")) == ep):
            seen_at = prev.get("seen_at")
            seen[window] = _epoch_or_zero(seen_at)
            out[window] = prev
        else:
            out[window] = {"used": used, "resets": ep, "seen_at": stamp}
            changed = True
    if changed:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = "%s.tmp.%d" % (path, os.getpid())
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(out, fh, allow_nan=False)
            os.replace(tmp, path)
        except (OSError, ValueError):
            return {w: stamp for w in pairs}
    return seen


def _build_claude_state(payload, prefs, ctx_cfg, cp_pct, rs_pct, env, now, mode):
    sid = str(
        payload.get("session_id")
        or (env.get("CLAUDE_CODE_SESSION_ID") if env else "")
        or ""
    )
    sroot = _find_claude_state_root(sid, env=env)
    sdir = os.path.join(sroot, "sessions", sid) if (sroot and sid) else None
    smeter = _read_json_quiet(os.path.join(sdir, "meter.json")) if sdir else None
    aband = _read_json_quiet(os.path.join(sroot, "admission", "band.json")) if sroot else None
    is_limited = bool(sdir and os.path.isfile(os.path.join(sdir, "limited.json")))
    is_respawn = bool(sdir and os.path.isfile(os.path.join(sdir, "respawn.json")))

    cw = payload.get("context_window") if isinstance(payload.get("context_window"), dict) else {}
    win_size = int(cw.get("context_window_size") or (smeter or {}).get("window") or 0)
    smeter_ceil = 0
    if isinstance((smeter or {}).get("ceilings"), dict):
        smeter_ceil = int(smeter["ceilings"].get("context") or 0)

    if smeter_ceil > 0:
        ceiling = smeter_ceil
    elif ctx_cfg.get("claude_ceiling_tokens"):
        ceiling = int(ctx_cfg["claude_ceiling_tokens"])
    elif win_size >= 900000:
        ceiling = 400000
    elif 0 < win_size <= 250000:
        ceiling = 180000
    else:
        ceiling = int(ctx_cfg.get("ceiling_tokens", 350000))

    tokens = _extract_exact_tokens(payload)
    if tokens is None and smeter and smeter.get("context") is not None:
        tokens = int(smeter.get("context") or 0)
    if tokens is None:
        tokens = _estimate_transcript_tokens(
            payload.get("transcript_path") or payload.get("transcriptPath")
        )

    ratio = (tokens / float(ceiling)) if ceiling > 0 else 0.0
    zone = str((smeter or {}).get("zone") or "").lower()
    if is_respawn or zone == "respawn" or ratio >= rs_pct:
        mark = "RESPAWN"
    elif zone == "checkpoint" or ratio >= cp_pct:
        mark = "CHECKPOINT"
    else:
        mark = "OK"

    raw_state = str(payload.get("agent_state") or "")
    if is_limited:
        state_lbl, state_tok = "LIMITED", term.TokenBroken
    elif payload.get("tool_confirmation_pending"):
        state_lbl, state_tok = "APPROVE?", term.TokenWarn
    elif raw_state in ("working", "tool_use", "reviewing", "initializing"):
        state_lbl, state_tok = "BUSY", term.TokenAccent
    elif raw_state == "error":
        state_lbl, state_tok = "ERROR", term.TokenBroken
    else:
        state_lbl, state_tok = "READY", term.TokenOK

    model_obj = payload.get("model") if isinstance(payload.get("model"), dict) else {}
    model_id = str(model_obj.get("id") or "")
    model_display = str(model_obj.get("display_name") or "")
    raw_model_str = (
        str(payload.get("model"))
        if isinstance(payload.get("model"), str)
        else str((smeter or {}).get("model") or "")
    )
    model_label = _format_model_name(
        model_display, model_id or raw_model_str, fallback="Claude"
    )

    used_5h = None
    used_7d = None
    ep_5h = None
    ep_7d = None
    rl = payload.get("rate_limits")
    if isinstance(rl, dict):
        rl5 = rl.get("five_hour")
        used_5h = _payload_fraction(rl5.get("used_percentage")) if isinstance(rl5, dict) else None
        if used_5h is not None:
            ep_5h = _parse_reset_epoch(rl5.get("resets_at"))
        rl7 = rl.get("seven_day")
        used_7d = _payload_fraction(rl7.get("used_percentage")) if isinstance(rl7, dict) else None
        if used_7d is not None:
            ep_7d = _parse_reset_epoch(rl7.get("resets_at"))

    # Landing L7 (b), L14: the time this session first saw each window's payload figure; a band
    # figure replaces it only where the entry's newest reading of that window (`read_at` for
    # the five-hour, `week_read_at` for the week) is later.
    pairs = {w: (u, e) for w, u, e in (("five_hour", used_5h, ep_5h), ("seven_day", used_7d, ep_7d))
             if u is not None}
    seen = _first_seen(sid, pairs, now, env)
    sband = _select_claude_account_band(aband, sid)
    ahead = _stamped_ahead(sband, now)
    if not ahead and _band_is_own_and_fresh(aband, sband, sid, now):
        band_week = _band_week_epoch(sband)
        read_at = _epoch_or_zero(sband.get("read_at"))
        # The seven-day reset is the writer's account key, the login's one identity both sides
        # carry: a different one, or one missing on either side, may be another login (or
        # another week), so neither window is replaced from this entry (row hb1 L3).
        same_login = _same_reset(ep_7d, band_week)
        # Landing L17: only from a reading that carried the login's seven-day reset; a reading
        # without it (a login with no week, after a switch inside one session) or an entry with
        # no stamp (an older session component) never replaces the five-hour figure.
        keyed = sband.get("read_keyed") is True
        if (same_login and keyed and sband.get("window") != "none"
                and read_at > seen.get("five_hour", now)):
            used_5h, ep_5h = _larger_in_same_window(
                used_5h, ep_5h,
                _band_fraction(sband.get("P")),
                _parse_reset_epoch(sband.get("resetsAt")),
            )
        # Landing L14: the week's figure is gated by the newest reading with a seven-day part.
        if _epoch_or_zero(sband.get("week_read_at")) > seen.get("seven_day", now):
            used_7d, ep_7d = _larger_in_same_window(
                used_7d, ep_7d, _band_fraction(sband.get("P7")), band_week,
            )
    # Landing L12: a window the payload lacks is filled only from an entry band.json itself
    # ties to this session (its id in the file's `sessions` map); else it stays empty.
    fill = sband if _band_ties_session(aband, sid) and not ahead else {}
    if used_5h is None:
        used_5h = _band_fraction(fill.get("P"))
    if used_7d is None:
        used_7d = _band_fraction(fill.get("P7"))
    five_reset = ep_5h
    if ep_5h is None and fill.get("window") != "none":
        ep_5h = _parse_reset_epoch(fill.get("resetsAt"))
        # Before the first five-hour reading, Session puts the weekly reset in
        # both time fields even on a five-hour login. Keep the policy input.
        if fill.get("P") is not None or fill.get("bound") != "seven_day":
            five_reset = ep_5h
    # The policy fallback may name a five-hour reset. Use it for display only
    # when the legacy band explicitly reports no five-hour window.
    week_reset = ep_7d or _band_week_epoch(fill)
    if ep_7d is None:
        ep_7d = _parse_reset_epoch(fill.get("until") or fill.get("resetsAt"))
        if week_reset is None and fill.get("window") == "none":
            week_reset = ep_7d

    bname = _classify_fractions(used_5h, used_7d, ep_5h, ep_7d, prefs, now)
    if used_5h is None and used_7d is None:
        # neither window from the payload nor band.json: the band is unread, and this line
        # omits its segment, so a fresh session or a login with no windows shows no warning
        # before its first answer (qa2-harness-sanitization R6, as hq settled it)
        bname, quota_txt = "unknown", None
    else:
        quota_txt = _windows(used_5h, used_7d, five_reset, week_reset, now, mode)

    helpers_n = 0
    subagents = payload.get("subagents") if isinstance(payload.get("subagents"), list) else []
    if subagents:
        helpers_n = sum(1 for s in subagents if isinstance(s, dict) and s.get("status") == "running")
    elif isinstance(aband, dict):
        subs_map = aband.get("subs")
        if isinstance(subs_map, dict) and sid in subs_map and isinstance(subs_map[sid], int):
            helpers_n = max(0, subs_map[sid])
        elif _finite(sband.get("running")) is not None:
            helpers_n = max(0, int(_finite(sband["running"])))
    elif smeter and isinstance(smeter.get("builders"), list):
        helpers_n = len(smeter["builders"])
    helpers_txt = ("helpers %d" % helpers_n) if helpers_n > 0 else None

    return {
        "state_lbl": state_lbl,
        "state_tok": state_tok,
        "model_label": model_label,
        "tokens": tokens,
        "ceiling": ceiling,
        "ratio": ratio,
        "mark": mark,
        "bname": bname,
        "quota_txt": quota_txt,
        "helpers_txt": helpers_txt,
    }


def _auggie_log_tokens(workspace, sid, env):
    return auggie_meter.log_reading(workspace, sid, env)[0]


def _build_auggie_state(payload, workspace, prefs, ctx_cfg, cp_pct, rs_pct, env, now):
    try:
        sid = drivers.contract_for_hook("auggie", payload, env=env).session_id
    except drivers.ContractError:
        sid = None
    # A normalized cache id (possibly hashed) is never a native log filename.
    native = drivers.auggie_native_id(payload, env)
    if not sid and not env.get("AGENTIK_DRIVER") and isinstance(native, str) and valid_conversation_id(native):
        sid = native
    cache_dir = os.path.join(state_dir(env), "statusline")
    cache_name = "auggie-%s" % sid if sid == native else sid
    cache_path = os.path.join(cache_dir, cache_name + ".json") if sid else None
    launch = env.get("AGENTIK_AUGGIE_LAUNCH")
    if launch:
        # The supervised session owns its model even when its display cache is stale.
        from .auggie_session import launch_state
        prev = launch_state(payload, sid, workspace, env)
    elif auggie_meter.parent_event(payload, env):
        prev = _read_json_quiet(cache_path) or {}
        if prev.get("launch") or prev.get("session_id") != sid or prev.get("workspace") != workspace:
            prev = {}
    else:
        prev = None
    if prev is None:
        # A helper can have the same session id as its parent.
        cache_path = None
        native = None
        prev = {}

    model = payload.get("model")
    model_obj = model if isinstance(model, dict) else {}
    model_id = auggie_meter.model_id(payload) or prev.get("model_id")
    model_id = model_id.strip() if isinstance(model_id, str) else ""
    ceiling = auggie_meter.ceiling_for(model_id, ctx_cfg)
    tokens = auggie_meter.payload_tokens(payload)
    reason = None
    if tokens is None:
        tokens, reason = auggie_meter.log_reading(workspace, native if native == sid else None, env)

    ratio = tokens / ceiling if tokens is not None else 0.0
    if tokens is None:
        mark = None
    elif ratio >= rs_pct:
        mark = "RESPAWN"
    elif ratio >= cp_pct:
        mark = "CHECKPOINT"
    else:
        mark = "OK"

    ev = str(payload.get("hook_event_name") or payload.get("hookEventName") or "")
    raw_state = str(payload.get("agent_state") or "")
    if payload.get("tool_confirmation_pending"):
        state_lbl, state_tok = "APPROVE?", term.TokenWarn
    elif raw_state in ("working", "tool_use", "reviewing", "initializing") or ev in (
        "UserPromptSubmit",
        "PreToolUse",
        "PostToolUse",
    ):
        state_lbl, state_tok = "BUSY", term.TokenAccent
    elif raw_state == "error" or payload.get("error"):
        state_lbl, state_tok = "ERROR", term.TokenBroken
    else:
        state_lbl, state_tok = "READY", term.TokenOK

    auggie_cfg = ((prefs.get("models") or {}).get("auggie")) or {}
    default_model = str(auggie_cfg.get("default") or auggie_cfg.get("workhorse") or "Auggie")
    model_display = str(model_obj.get("display_name") or "")
    model_label = _format_model_name(model_display, model_id, fallback=default_model)

    budget_usd = float(auggie_cfg.get("monthly_budget_usd", 200))
    credits = payload.get("credits") if isinstance(payload.get("credits"), dict) else {}
    used_usd = credits.get("used_usd")
    if used_usd is None and env and env.get("AGENTIK_AUGGIE_USED_USD"):
        try:
            used_usd = float(env["AGENTIK_AUGGIE_USED_USD"])
        except ValueError:
            used_usd = None
    limit_usd = float(credits.get("monthly_limit_usd") or budget_usd or 200.0)
    used_pct = credits.get("used_percentage")

    if used_usd is not None and limit_usd > 0:
        frac = max(0.0, min(1.0, float(used_usd) / float(limit_usd)))
        bname = _classify_fractions(None, frac, None, None, prefs, now)
        quota_txt = "$%d/$%d mo · %d%%" % (
            int(round(float(used_usd))), int(round(limit_usd)), int(round(frac * 100))
        )
    elif used_pct is not None:
        frac = max(0.0, min(1.0, float(used_pct) / 100.0))
        bname = _classify_fractions(None, frac, None, None, prefs, now)
        quota_txt = "mo %d%% of $%d" % (
            int(round(frac * 100)), int(round(limit_usd))
        )
    else:
        auggie_usage = read_auggie_usage(refresh=False, ttl_seconds=600, env=env, now=now)
        if auggie_usage.get("used_ratio") is not None:
            frac = max(0.0, min(1.0, float(auggie_usage["used_ratio"])))
            bname = classify_auggie_band(frac, prefs=prefs)["band"]
            quota_txt = "auggie %d%%" % int(round(frac * 100))
        else:
            bname = "unknown"  # no figure read: never `steady` (qa2-harness-sanitization R6)
            quota_txt = "auggie ?"

    if cache_path:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            tmp = cache_path + ".tmp.%d" % os.getpid()
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({
                    "session_id": sid,
                    "host": "auggie",
                    "launch": launch,
                    "workspace": workspace,
                    "model": model_label,
                    "model_id": model_id,
                    "estimated_tokens": tokens,
                    "ceiling_tokens": ceiling,
                    "mark": mark,
                    "band": bname,
                    "updated_at_epoch": round(now, 3),
                }, fh, indent=2)
            os.replace(tmp, cache_path)
        except OSError:
            pass

    return {
        "reason": reason,
        "workspace": workspace,
        "respawn_pct": rs_pct,
        "state_lbl": state_lbl,
        "state_tok": state_tok,
        "model_label": model_label,
        "tokens": tokens,
        "ceiling": ceiling,
        "ratio": ratio,
        "mark": mark,
        "bname": bname,
        "quota_txt": quota_txt,
        "helpers_txt": None,
    }


def render_statusline(payload, color=True, host="auto", env=None, now=None,
                      plain=False, ascii_mode=False, force_color=False, driver=None):
    """Render the unified single-line status bar across Antigravity, Claude Code, and Auggie."""
    return statusline_with_state(payload, color, host, env, now, plain, ascii_mode, force_color, driver)[0]


def statusline_with_state(payload, color=True, host="auto", env=None, now=None,
                          plain=False, ascii_mode=False, force_color=False, driver=None):
    """Give hooks the same reading as the display even if the cache cannot be written."""
    env = os.environ if env is None else env
    now = time.time() if now is None else float(now)
    payload = payload if isinstance(payload, dict) else {}
    eff_host = driver if driver is not None else host
    mode = term.choose_mode(
        plain=bool(plain),
        no_color=(not color) or (bool(env.get("NO_COLOR")) and not force_color),
        force_color=(bool(force_color) and not plain) or (
            bool(color) and not plain and not env.get("NO_COLOR") and env.get("TERM") != "dumb"
        ),
        ascii_mode=bool(ascii_mode),
        stdout_tty=False,
        stdin_tty=False,
        env=env,
    )

    resolved_host = detect_statusline_host(payload, explicit_host=eff_host, env=env)
    workspace = _pick_workspace(payload, env=env)
    try:
        fallback_cwd = os.getcwd()
    except OSError:
        fallback_cwd = "."
    pref_cwd = workspace or fallback_cwd
    repo_label = os.path.basename(workspace.rstrip(os.sep)) if workspace else "unassigned"
    prefs, _ = load_merged_preferences(cwd=pref_cwd, env=env)
    ctx_cfg = prefs.get("context") or {}
    cp_pct = float(ctx_cfg.get("checkpoint_pct", 0.80))
    rs_pct = float(ctx_cfg.get("respawn_pct", 0.90))
    width = int(payload.get("terminal_width") or 0)

    if resolved_host == "claude":
        st = _build_claude_state(payload, prefs, ctx_cfg, cp_pct, rs_pct, env, now, mode)
    elif resolved_host == "auggie":
        st = _build_auggie_state(payload, workspace, prefs, ctx_cfg, cp_pct, rs_pct, env, now)
    else:
        st = _build_agy_state(payload, workspace, prefs, ctx_cfg, cp_pct, rs_pct, width, env, now, mode)

    tokens = st["tokens"]
    ceiling = st["ceiling"]
    ratio = st["ratio"]
    mark = st["mark"]
    bname = st["bname"]
    state_lbl = st["state_lbl"]
    state_tok = st["state_tok"]
    model_label = st["model_label"]
    quota_txt = st["quota_txt"]
    helpers_txt = st["helpers_txt"]

    mark_tok = (
        term.TokenBroken if mark == "RESPAWN"
        else (term.TokenWarn if mark == "CHECKPOINT" else term.TokenOK)
    )
    band_tok = (
        term.TokenBroken if bname == "reserve"
        else (term.TokenWarn if bname in ("conserve", "paced", "unknown") else term.TokenOK)
    )

    if tokens is None:
        ctx_body = st["reason"]
        mark_tok = term.TokenWarn
    else:
        ctx_k = int(round(tokens / 1000.0))
        ceil_k = round(Decimal(ceiling) / 1000)
        pct_i = _display_percent(Decimal(tokens) / ceiling) if ceiling > 0 else 0
        ctx_body = "%s %dk/%dk (%d%% %s)" % (_bar(ratio), ctx_k, ceil_k, pct_i, mark)

    open_g = _count_open_gates(env=env)
    open_q = _count_open_questions(workspace) if workspace else 0
    obs_alert = _observer_alert(env=env, now=now)

    parts = [
        term.paint_token("Agentik", term.TokenTitle, mode),
        term.paint_token(repo_label, term.TokenAccent, mode),
        term.paint_token(state_lbl, state_tok, mode),
        model_label,
        "ctx %s" % term.paint_token(ctx_body, mark_tok, mode),
    ]
    if quota_txt is not None:  # None: Claude Code with no window read (R6)
        parts.append("band " + term.paint_token(bname, band_tok, mode)
                     + (" (%s)" % quota_txt if quota_txt else ""))

    handover_txt = st.get("handover_txt")
    if handover_txt:
        tone = st.get("handover_tone")
        htok = (
            term.TokenAccent if tone == "handed"
            else (term.TokenBroken if tone == "unspawned" else term.TokenWarn)
        )
        # Right after ctx so narrow terminals keep it when the model name drops.
        bold_prefix = term.BOLD if mode.color else ""
        parts.insert(5, bold_prefix + term.paint_token(handover_txt, htok, mode))
    if tokens is not None and ceiling > 0:
        parts.append(format_meter(tokens, ceiling))
    use_ascii = mode.ascii
    tight = 0 < width < 120
    if helpers_txt:
        if tight:
            h_val = helpers_txt.split(" ", 1)[1] if " " in helpers_txt else helpers_txt
            parts.append(("h%s" if use_ascii else "\u29d6%s") % h_val)
        else:
            parts.append(helpers_txt)
    if open_g:
        parts.append(("machine gates %d" if tight else "machine gates %d open") % open_g)
    if open_q:
        if tight:
            parts.append(("q%d" if use_ascii else "\u2696%d") % open_q)
        else:
            parts.append("questions %d open" % open_q)
    if obs_alert:
        parts.append(term.paint_token("obs %s" % obs_alert, term.TokenWarn, mode))
    next_move_txt = st.get("next_move_txt")
    if next_move_txt:
        parts.append(term.paint_token(next_move_txt, term.TokenWarn, mode))

    if 0 < width < 110 and len(parts) > 5:
        # Drop model name first on narrow terminals so ctx + quota always fit on one line.
        parts.pop(3)

    sep = " %s " % term.paint_token("\u00b7", term.TokenMuted, mode)
    return sep.join(parts), st


def cmd_statusline(args, out, err):
    _ = err
    env = getattr(args, "_env", None)
    host = getattr(args, "driver", None) or getattr(args, "host", "auto") or "auto"
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
        drivers._check_doc_depth(payload)
    except (ValueError, RecursionError):
        payload = {}
    gflags = getattr(args, "_global_flags", None)
    if not isinstance(gflags, dict):
        gflags = {}
    plain = bool(getattr(args, "plain", gflags.get("plain", False)))
    no_color = bool(getattr(args, "no_color", False)) or bool(gflags.get("no_color", False)) or plain
    force_color = (bool(getattr(args, "color", False)) or bool(gflags.get("force_color", False))) and not plain
    ascii_mode = bool(getattr(args, "ascii", gflags.get("ascii_mode", False)))
    line = render_statusline(
        payload,
        color=(not no_color),
        host=host,
        env=env,
        plain=plain,
        ascii_mode=ascii_mode,
        force_color=force_color,
    )
    out.write(line + "\n")
    return 0
