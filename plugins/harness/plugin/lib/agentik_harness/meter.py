"""Session meter storage, transcript counts and context transitions."""
from __future__ import annotations

import contextlib
import datetime
import json
import math
import os
import re
import time
from typing import Callable, Optional, TypedDict

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX hosts run without the meter lock
    fcntl = None

from .io_util import atomic_write_json
from .state import state_dir
from .yaml_lite import is_ignored_workspace_path, safe_getcwd

COMPACTION_PREV_FLOOR = 350000
COMPACTION_DROP_CEILING = 60000


class ContextReading(TypedDict):
    estimated_tokens: int
    ceiling_tokens: int
    ratio: float
    mark: str
    updated_at_epoch: float


def valid_client_pid(val):
    return type(val) is int and 1 < val < 2 ** 31


def meter_number(value, default=0):
    """A pointer field read as a number: `value` where it is an `int` or `float` (not `bool`) that
    converts to a finite float, else `default`, the site's reading of an absent field. It never
    raises, and it never renders a value it refuses."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    try:
        if not math.isfinite(float(value)):
            return default
    except (OverflowError, ValueError):
        return default
    return value


def meter_text(value):
    """A pointer field read as text: `value` where it is a `str`, else `None` (read as absent)."""
    return value if isinstance(value, str) else None


def meter_roster(value):
    """A pointer field read as a roster: the `str` names of a list, in order; anything else is an
    empty roster."""
    if not isinstance(value, list):
        return []
    return [name for name in value if isinstance(name, str)]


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
        try:
            os.makedirs(sdir, mode=0o700, exist_ok=True)
            fd = os.open(os.path.join(sdir, "meter.json.lock"), os.O_RDWR | os.O_CREAT, 0o600)
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError:
            yield False
            return
        yield True
    finally:
        if fd is not None:
            os.close(fd)  # closing the sole descriptor releases the flock


def modify_meter(conversation_id, fn: Callable[[dict], Optional[dict]], env=None, create=True) -> Optional[dict]:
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
    with _locked(sdir) as acquired:
        if not acquired:
            return None
        prev = {}
        if os.path.isfile(mpath):
            try:
                with open(mpath, encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    prev = loaded
            except (OSError, ValueError, RecursionError):  # deep nesting raises on 3.9
                prev = {}
        elif not create:
            return None
        doc = fn(dict(prev))
        if not isinstance(doc, dict):
            return None
        try:
            os.makedirs(sdir, mode=0o700, exist_ok=True)
            atomic_write_json(mpath, doc, indent=2)
        except (OSError, RecursionError):
            # An over-deep document must leave the previous meter intact.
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


def estimate_transcript_tokens(transcript_path):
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
            except (ValueError, RecursionError):
                continue
            if isinstance(rec, dict) and rec.get("type") == "PLANNER_RESPONSE" and "input_tokens" in rec:
                try:
                    exact = sum(int(rec.get(k) or 0)
                                for k in ("input_tokens", "cache_read_tokens", "output_tokens"))
                except (TypeError, ValueError, OverflowError):
                    continue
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


def merge_context(prev: dict, fields: ContextReading, has_reading: bool) -> dict:
    """Preserve lineage, count a real drop once and keep a compaction at RESPAWN."""
    doc = {**prev, **fields}
    tokens = fields["estimated_tokens"]
    ceiling = fields["ceiling_tokens"]
    now_ep = fields["updated_at_epoch"]
    prev_tokens = int(meter_number(prev.get("estimated_tokens")))
    compacted = int(meter_number(prev.get("compacted_count")))

    if not has_reading and prev_tokens > 0 and tokens == 0:
        doc["estimated_tokens"] = prev_tokens
        doc["ratio"] = round(prev_tokens / float(ceiling), 4) if ceiling > 0 else 0.0
    if (
        has_reading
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
    return doc


def update_meter(conversation_id, transcript_path=None, workspace=None, model_name=None,
                 prefs=None, env=None, band_name=None, band_info=None,
                 agy_pid=None, launch_id=None, parent_cid=None):
    prefs = prefs or {}
    ctx_cfg = prefs.get("context") or {}
    ceiling = int(ctx_cfg.get("ceiling_tokens", 350000))
    cp_pct = float(ctx_cfg.get("checkpoint_pct", 0.80))
    rs_pct = float(ctx_cfg.get("respawn_pct", 0.90))

    try:
        has_transcript = bool(transcript_path and os.path.getsize(transcript_path) > 0
                              and os.path.isfile(transcript_path))
    except OSError:
        has_transcript = False
    tokens = estimate_transcript_tokens(transcript_path)
    ratio = tokens / float(ceiling) if ceiling > 0 else 0.0
    if ratio >= rs_pct:
        mark = "RESPAWN"
    elif ratio >= cp_pct:
        mark = "CHECKPOINT"
    else:
        mark = "OK"

    cid = conversation_id or (os.environ if env is None else env).get("ANTIGRAVITY_CONVERSATION_ID") or "local"
    now_ep = round(time.time(), 3)
    fields = {
        "conversation_id": cid,
        "model": model_name,
        "estimated_tokens": tokens,
        "ceiling_tokens": ceiling,
        "ratio": round(ratio, 4),
        "mark": mark,
        "band": band_name or (band_info or {}).get("band"),
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "updated_at_epoch": now_ep,
    }

    def merge(prev):
        doc = merge_context(prev, fields, has_transcript)
        prev_ws = prev.get("workspace") or ""
        if prev_ws and is_ignored_workspace_path(prev_ws, env):
            prev_ws = ""
        cand_ws = workspace if (workspace and not is_ignored_workspace_path(workspace, env)) else ""
        cwd_now = safe_getcwd()
        fallback_ws = "" if (not cwd_now or is_ignored_workspace_path(cwd_now, env)) else cwd_now
        doc["workspace"] = cand_ws or prev_ws or fallback_ws
        doc["model"] = model_name or prev.get("model") or "auto"
        doc["last_notified_mark"] = prev.get("last_notified_mark", "OK")
        doc["last_notified_band"] = prev.get("last_notified_band", "steady")
        doc["band"] = fields["band"] or prev.get("band", "steady")
        doc.setdefault("started_at_epoch", now_ep)
        if valid_client_pid(agy_pid):
            doc["agy_pid"] = agy_pid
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
            # A failed write (a newer parser loads a field too deep for the indented encoder)
            # leaves the file as it was; the caller still judges by the meter as loaded.
            doc = merge(read_meter(cid, env) or {})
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
            doc = json.load(fh)
    except (OSError, ValueError, RecursionError):  # a file nested too deep to decode is no meter
        return None
    # A top value that is not a mapping is no meter, as `modify_meter` already reads it.
    return doc if isinstance(doc, dict) else None
