"""Quota interpretation and model routing independent of host probes."""
from __future__ import annotations

import math
import re
import time
from typing import Optional, TypedDict

from .state import parse_iso_epoch


class Band(TypedDict):
    band: str
    bucket: str
    buckets: dict
    source_available: bool
    used_5h: Optional[float]
    used_7d: Optional[float]
    pace_delta_7d: Optional[float]
    reset_5h: object
    reset_7d: object
    reset_5h_in: Optional[str]
    sleep_seconds: int
    max_workers: int
    cooldown_seconds: int
    design_model: str
    build_model: str
    routine_only: bool
    action: str


SEVEN_DAYS_SECONDS = 7 * 86400
_O_SERIES_RE = re.compile(r"\bo[134](?:-|\b)", re.I)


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


def format_duration(seconds):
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


def classify_auggie_band(used_ratio: Optional[float], prefs=None) -> Band:
    """Route by Auggie credits alone, using the configured model tiers."""
    prefs = prefs or {}
    pacing = prefs.get("pacing") or {}
    alignment = prefs.get("alignment") or {}
    models = (prefs.get("models") or {}).get("agy") or {}
    base = unknown_band("auggie", models)
    if used_ratio is None:
        return base
    base["source_available"] = True
    cd = int(pacing.get("paced_cooldown_seconds", 90))
    frontier = models.get("frontier", "pro")
    workhorse = models.get("workhorse", "flash")
    res_7d = float(pacing.get("reserve_7d", 0.95))
    con_7d = float(pacing.get("conserve_max_7d", 0.85))
    steady_5h = float(pacing.get("steady_max_5h", 0.65))
    frac = max(0.0, min(1.0, float(used_ratio)))
    if frac >= res_7d:
        return {
            **base,
            "band": "reserve",
            "max_workers": 0,
            "routine_only": True,
            "action": "finish atomic commit, update sitting charter, and pause until Auggie credits reset",
        }
    if frac >= con_7d:
        return {
            **base,
            "band": "conserve",
            "design_model": workhorse, "cooldown_seconds": 2 * cd,
            "max_workers": 1,
            "routine_only": bool(pacing.get("routine_pivot_in_conserve", True)),
            "action": "step down model tier and pivot to well-scoped implementation and NICE_TO_HAVE.md items",
        }
    if frac >= steady_5h:
        return {
            **base,
            "band": "paced",
            "design_model": frontier, "cooldown_seconds": cd,
            "max_workers": 1,
            "routine_only": False,
            "action": "1 serial worker, fast workhorse builds, %ds cooldown between packets" % cd,
        }
    return {
        **base,
        "band": "steady",
        "design_model": frontier, "build_model": workhorse,
        "max_workers": int(alignment.get("max_parallel_workers", 1)),
        "routine_only": False,
        "action": "continue",
    }


USAGE_GROUPS = ("gemini-5h", "gemini-weekly", "3p-5h", "3p-weekly")
UNKNOWN_ACTION = ("usage unread: run `agentik harness band --refresh`; no parallel workers and "
                  "routine work only until it reads a figure")


def extract_groups(raw):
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


def unknown_band(wanted, models) -> Band:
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
        "reset_5h_in": format_duration((ep_5h - now) if ep_5h else None),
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


def classify_band(raw_usage, prefs=None, now=None, model=None) -> Band:
    """Compute band (`steady`, `paced`, `conserve`, `reserve`), model routing, and sleep timer;
    `unknown` where the answer gives no figure: no answer, none of USAGE_GROUPS, or a present
    group whose `remaining_fraction` is no number from 0 to 1 (R5). Never raises on content."""
    now = time.time() if now is None else float(now)
    prefs = prefs or {}
    pacing = prefs.get("pacing") or {}
    models = (prefs.get("models") or {}).get("agy") or {}
    alignment = prefs.get("alignment") or {}
    wanted = bucket_for_model(model)

    groups = extract_groups(raw_usage)
    present = [groups[k] for k in USAGE_GROUPS if groups.get(k)]
    if not present or any(_remaining_fraction(g) is None for g in present):
        return unknown_band(wanted, models)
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
