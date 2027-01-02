"""The one reader of a Codex session's record (row s2-codex-respawn, ruling R1).

Codex writes each session to `$CODEX_HOME/sessions/YYYY/MM/DD/rollout-<local time>-<id>.jsonl`
(CODEX_HOME defaults to `~/.codex`), one JSON object a line, `{timestamp, type, payload}`.
Its format "isn't a stable interface", so this module alone reads it, pinned by a sample of
version 0.179.0 (the tests hold a made-up copy of each kind of line read here):

- the first line, `type: session_meta`: `payload.id`, `payload.cwd`, `payload.timestamp`
  (ISO 8601, UTC) and `payload.cli_version`;
- `type: turn_context`: `payload.model`, the model of the turn;
- `type: event_msg`, `payload.type` `task_started` (or `turn_started`): a turn begins, with
  `payload.model_context_window`; `task_complete`, `turn_complete` or `turn_aborted`: the
  turn has ended;
- `type: event_msg`, `payload.type: user_message`: `payload.message`, the person's prompt
  (codex-rs `EventMsg::UserMessage`); the first is the start prompt, which holds the
  launcher's tag (`tagged`); a `response_item` of `role: user` whose `input_text` holds the
  tag is taken as well;
- `type: event_msg`, `payload.type: token_count`: `payload.info` (null before the first
  answer) with `last_token_usage.total_tokens` and `model_context_window`, and
  `payload.rate_limits` with `primary` and `secondary`, each null or `{used_percent,
  window_minutes, resets_at}`.

Nothing is written at Codex's exit: the launcher learns it from its child. Any other line
kind is passed over; a first line of another form, or a line that is not JSON before the
last, is `Unread`, which ends the chain with words, never a restart.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

PINNED = "0.179.0"                   # the version whose record the sample was taken from
TURN_START = ("task_started", "turn_started")
TURN_END = ("task_complete", "turn_complete", "turn_aborted")
FIVE_HOURS, WEEK = 300, 10080        # `window_minutes` of the two windows the band names
SLACK = 2.0                          # seconds a file's mtime may precede the launch (a pre-filter)
_FRACTION = re.compile(r"T\d\d:\d\d:\d\d(?:[.,](\d+))?")
NAME = re.compile(r"^rollout-.*\.jsonl$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class Unread(ValueError):
    """A record this reader does not know, in one line."""


def home(env) -> Path:
    h = env.get("CODEX_HOME")
    return Path(h) if h else Path(env.get("HOME") or os.path.expanduser("~")) / ".codex"


def sessions(env) -> Path:
    return home(env) / "sessions"


def _epoch(iso) -> float | None:
    if not isinstance(iso, str):
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _digits(iso) -> int:
    """The fraction digits of an ISO time (0 to 6): the precision the record writes."""
    m = _FRACTION.search(iso) if isinstance(iso, str) else None
    return min(len(m.group(1) or ""), 6) if m else 0


def at_or_after(started: float, digits: int, since: float) -> bool:
    """R6: a start is at or after `since` compared at the start's own precision, so a
    start written in whole seconds counts from the second the launch fell in."""
    unit = 10 ** digits       # 1e-3 of a unit: a float's error, never a millisecond's worth
    return round(started * unit) >= math.floor(since * unit + 1e-3)


def _real(p) -> str:
    try:
        return os.path.realpath(str(p))
    except (OSError, ValueError):
        return str(p)


def meta(path) -> dict:
    """The first line's id, cwd, start (epoch) and version. Raises Unread."""
    try:
        with open(path, "rb") as f:
            first = f.readline(1 << 20)
    except OSError as e:
        raise Unread(f"the record cannot be read ({e.strerror or e})") from None
    return _parse_meta(first)


def _record_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Unread("duplicate field in Codex record")
    return obj


def _parse_meta(first: bytes) -> dict:
    try:
        d = json.loads(first, object_pairs_hook=_record_object)
    except Unread:
        raise
    except (ValueError, RecursionError):
        raise Unread("the record's first line is not JSON") from None
    p = d.get("payload") if isinstance(d, dict) else None
    if not (isinstance(d, dict) and d.get("type") == "session_meta" and isinstance(p, dict)
            and isinstance(p.get("id"), str) and isinstance(p.get("cwd"), str)
            and _epoch(p.get("timestamp")) is not None):
        raise Unread("the record's first line is not a session_meta of the form "
                     f"{PINNED} writes")
    return {"id": p["id"], "cwd": p["cwd"], "started": _epoch(p["timestamp"]),
            "digits": _digits(p["timestamp"]),
            "version": p.get("cli_version") if isinstance(p.get("cli_version"), str) else None}


def _days(since: float, now: float) -> list:
    d, out = datetime.fromtimestamp(since) - timedelta(days=1), []
    while d.date() <= (datetime.fromtimestamp(now) + timedelta(days=1)).date():
        out.append(d.strftime("%Y/%m/%d"))
        d += timedelta(days=1)
    return out


def files(root: Path, since: float, now: float | None = None) -> list:
    """The record files under `root`'s day folders from the day before `since` on, whose
    mtime is at or after `since` less SLACK, oldest first."""
    now = time.time() if now is None else now
    return _records((root / day for day in _days(since, now)), since)


def _records(days, since):
    """Sort by the observed mtime. A concurrent removal must not abort the scan."""
    found = []
    for day in days:
        try:
            names = os.listdir(day)
        except OSError:
            continue
        for name in names:
            if not NAME.match(name):
                continue
            path = day / name
            try:
                modified = path.stat().st_mtime
            except OSError:
                continue
            if modified >= since - SLACK:
                found.append((modified, path))
    return [path for _, path in sorted(found, key=lambda item: item[0])]


def started_here(root: Path, cwd, since: float) -> list:
    """The records of the folder `cwd` that began at or after `since`, compared at each
    record's own precision (R6): the one a start made is among them, and one begun before
    it never is. A record whose first line is unread is passed over here."""
    want, out = _real(cwd), []
    for p in files(root, since):
        try:
            m = meta(p)
        except Unread:
            continue
        if _real(m["cwd"]) == want and at_or_after(m["started"], m["digits"], since):
            out.append(p)
    return out


def recent(root: Path, since: float) -> list:
    """The record files under every day folder of `root` whose mtime is at or after `since`
    less SLACK, oldest first: a thread Codex resumes is appended to in the day folder it
    began in, however old (build 4, C1)."""
    days = (day for year in _subdirs(root, 4) for month in _subdirs(year, 2)
            for day in _subdirs(month, 2))
    return _records(days, since)


def _subdirs(d: Path, width: int) -> list:
    try:
        return [d / n for n in os.listdir(d) if len(n) == width and n.isdigit()]
    except OSError:
        return []


def _written_since(p: Path, r: "Reader", since: float) -> bool:
    """The record was written to at or after `since`: its mtime, or its newest line's time
    compared at that time's own precision (R6)."""
    try:
        if p.stat().st_mtime >= since:
            return True
    except OSError:
        pass
    return r.last_at is not None and at_or_after(r.last_at, r.last_digits, since)


_CWD = re.compile(rb'"cwd"\s*:\s*("(?:[^"\\]|\\.)*")')


def _cwd_hint(p: Path) -> str | None:
    """The folder a record's first line names, read even where that line does not parse (a
    line Codex has not finished, or one past the reader's cap); None where it names none."""
    try:
        with open(p, "rb") as f:
            head = f.read(1 << 20).split(b"\n", 1)[0]
    except OSError:
        return None
    m = _CWD.search(head)
    try:
        v = json.loads(m.group(1)) if m else None
    except ValueError:
        return None
    return v if isinstance(v, str) else None


def _unread_hold(p: Path, e: Unread, want: str, since: float, now: float,
                 settle: float) -> str | None:
    """C2: a record whose first line does not read holds only where it may be this folder's:
    written at or after `since`, and either its first line names this folder, or it names
    none and began under `settle` seconds ago (a Codex that has not written its first line)."""
    try:
        st = p.stat()
    except OSError:
        return None                                      # gone: nothing to wait for
    if st.st_mtime < since:
        return None
    hint = _cwd_hint(p)
    if hint is not None:
        if _real(hint) != want:
            return None
        return f"a Codex record of this folder written to since this start cannot be read ({p}: {e})"
    born = getattr(st, "st_birthtime", None) or st.st_mtime
    if now - born >= settle:
        return None
    return (f"a Codex record begun under {settle:g} s ago that may be this folder's cannot be "
            f"read yet ({p}: {e})")


def other_open(root: Path, cwd, since: float, own, now: float | None = None,
               settle: float = 0) -> str | None:
    """Why a restart must wait for another record (review 2, F3): a record of the folder
    `cwd`, other than `own`, whose turn is open and which either began at or after `since`
    or began before it and was written to since (a resumed older thread, build 4 C1); or a
    record that cannot be read and may be this folder's (C2, `_unread_hold`); None where
    there is none. Each reason names the record's path."""
    now = time.time() if now is None else now
    want = _real(cwd)
    for p in recent(root, since):
        if own is not None and _real(p) == _real(own):
            continue
        try:
            m = meta(p)
        except Unread as e:
            why = _unread_hold(p, e, want, since, now, settle)
            if why is not None:
                return why
            continue
        if _real(m["cwd"]) != want:
            continue
        after = at_or_after(m["started"], m["digits"], since)
        try:
            r = Reader(p).read()
        except Unread as e:
            try:
                touched = p.stat().st_mtime >= since
            except OSError:
                touched = False
            if after or touched:
                return ("a Codex record of this folder written to since this start cannot "
                        f"be read ({p}: {e})")
            continue
        if not (r.turn_open or r.partial) or not (after or _written_since(p, r, since)):
            continue
        if r.partial and not r.turn_open:
            return f"a Codex record of this folder has an unfinished line ({p})"
        if after:
            return ("another Codex record of this folder begun at or after this start "
                    f"has its turn open ({p})")
        return ("a Codex record of this folder begun before this start was written to "
                f"since, a resumed thread, and has its turn open ({p})")
    return None


def _holds(item, tag: str) -> bool:
    """A `response_item` user message one of whose `input_text` parts holds `tag`."""
    if item.get("type") != "message" or item.get("role") != "user":
        return False
    parts = item.get("content") if isinstance(item.get("content"), list) else []
    return any(isinstance(c, dict) and isinstance(c.get("text"), str) and tag in c["text"]
               for c in parts)


def tagged(path, tag: str, limit: int = 8 << 20) -> bool | None:
    """Whether the record is the one a start whose prompt held `tag` made (review 2, F2):
    True where its first user message event (or a user `response_item` before it) holds the
    tag, False where that first event does not, None while none is written yet or the
    record cannot be read. The tag is random per chain, so no other Codex holds it."""
    try:
        with open(path, "rb") as f:
            data = f.read(limit)
    except OSError:
        return None
    end = data.rfind(b"\n")
    for raw in (data[:end].split(b"\n") if end >= 0 else ()):
        try:
            d = json.loads(raw, object_pairs_hook=_record_object)
        except Unread:
            return None
        except (ValueError, RecursionError):
            continue
        p = d.get("payload") if isinstance(d, dict) else None
        if not isinstance(p, dict):
            continue
        if d.get("type") == "response_item" and _holds(p, tag):
            return True
        if d.get("type") == "event_msg" and (texts := said(p)) is not None:
            return any(tag in t for t in texts)
    return None


def said(p: dict) -> list | None:
    """The texts of the user message an `event_msg` payload holds, None where it holds none:
    `user_message`, or the `item_completed` of a `UserMessage` that Codex 0.180 writes instead."""
    if p.get("type") == "user_message":
        return [p["message"]] if isinstance(p.get("message"), str) else []
    item = p.get("item") if p.get("type") == "item_completed" else None
    if not isinstance(item, dict) or item.get("type") != "UserMessage":
        return None
    parts = item.get("content") if isinstance(item.get("content"), list) else []
    return [c["text"] for c in parts if isinstance(c, dict) and isinstance(c.get("text"), str)]


def by_thread(root: Path, thread: str) -> Path | None:
    """The record whose file name ends with the thread's id (`CODEX_THREAD_ID`)."""
    if not re.match(r"^[A-Za-z0-9-]{8,80}$", thread or ""):
        return None
    try:
        hits = sorted(root.glob(f"*/*/*/rollout-*-{thread}.jsonl"),
                      key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    return hits[-1] if hits else None


def newest(root: Path, cwd=None) -> Path | None:
    """The newest record, of the folder `cwd` where it is given."""
    try:
        all_ = sorted(root.glob("*/*/*/rollout-*.jsonl"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    for p in reversed(all_):
        if cwd is None:
            return p
        try:
            if _real(meta(p)["cwd"]) == _real(cwd):
                return p
        except Unread:
            continue
    return None


class Reader:
    """What a record says so far, read from where the last call stopped."""

    def __init__(self, path):
        self.path = Path(path)
        self.offset = 0
        self._identity = None
        self._revision = None
        self._prefix = hashlib.sha256()
        self.meta: dict | None = None
        self.partial = False            # the next event has no terminating newline yet
        self.turn_open = False          # a turn has begun and not ended
        self.turns_ended = 0
        self.ended_at: float | None = None   # the last turn end's record time
        self.context: int | None = None
        self.window: int | None = None
        self.model: str | None = None
        self.limits: dict | None = None      # the last rate_limits seen
        self.last_at: float | None = None    # the newest line's record time (C1)
        self.last_digits = 0
        # design/71 section 6: asked at each read for the turns refused wakes began, which count
        # as no ended turn. A hook writes its refusal before Codex ends the turn in the record, so
        # it is asked after the record's bytes are read and before the ends in them are counted.
        self.skip = set
        # Of each ended turn: {"turn": its ID, "at", "how": clean, error or interrupted, "wake":
        # the tag of the wake that began it, or None}.
        self.last: dict | None = None        # the last that ended
        self.asked: dict | None = None       # the last that ended and held a prompt
        self.woke: list = []                 # each that a wake began, the newest last
        self._first: str | None = None       # the open turn's first prompt, None for none yet

    def read(self) -> "Reader":
        """Read the lines added since the last call. Raises Unread."""
        try:
            with open(self.path, "rb") as f:
                st = os.fstat(f.fileno())
                identity = (st.st_dev, st.st_ino)
                revision = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                if self._identity is None:
                    self.meta = _parse_meta(f.readline(1 << 20))
                    self._identity = identity
                elif identity != self._identity or st.st_size < self.offset:
                    raise Unread("the record was replaced or truncated")
                elif revision != self._revision:
                    # Growth alone cannot distinguish append from rewrite and regrowth.
                    # Only completed lines contribute to the saved turn state.
                    prefix = hashlib.sha256()
                    left = self.offset
                    while left:
                        chunk = f.read(min(left, 1 << 20))
                        if not chunk:
                            raise Unread("the record was truncated")
                        prefix.update(chunk)
                        left -= len(chunk)
                    if prefix.digest() != self._prefix.digest():
                        raise Unread("previous lines of the record changed")
                f.seek(self.offset)
                data = f.read()
                self._revision = revision
        except OSError as e:
            raise Unread(f"the record cannot be read ({e.strerror or e})") from None
        end = data.rfind(b"\n")
        self.partial = end + 1 < len(data)
        if end < 0:
            return self
        self._skipped = self.skip()
        for raw in data[:end].split(b"\n"):
            if not raw.strip():
                continue
            try:
                d = json.loads(raw, object_pairs_hook=_record_object)
            except Unread:
                raise
            except (ValueError, RecursionError):
                raise Unread("a line of the record is not JSON") from None
            if isinstance(d, dict):
                at = _epoch(d.get("timestamp"))
                if at is not None:
                    self.last_at, self.last_digits = at, _digits(d["timestamp"])
                self._line(d)
        self._prefix.update(memoryview(data)[:end + 1])
        self.offset += end + 1
        return self

    def _line(self, d: dict) -> None:
        t, p = d.get("type"), d.get("payload")
        if not isinstance(p, dict):
            return
        if t == "turn_context" and isinstance(p.get("model"), str):
            self.model = p["model"]
        if t != "event_msg":
            return
        k = p.get("type")
        if k in TURN_START:
            if self.turn_open:
                self._first = None      # the turn before it has no end in the record
            self.turn_open = True
            if _int(p.get("model_context_window")):
                self.window = p["model_context_window"]
        elif k in TURN_END:
            self.turn_open = False
            self._end(k, p, d)
        elif (texts := said(p)) is not None:
            if self._first is None:
                self._first = texts[0] if len(texts) == 1 else ""
        elif k == "token_count":
            info = p.get("info")
            if isinstance(info, dict):
                last = info.get("last_token_usage")
                if isinstance(last, dict) and _int(last.get("total_tokens")):
                    self.context = last["total_tokens"]
                if _int(info.get("model_context_window")):
                    self.window = info["model_context_window"]
            if isinstance(p.get("rate_limits"), dict):
                self.limits = p["rate_limits"]

    def _end(self, kind: str, p: dict, d: dict) -> None:
        first, self._first = self._first, None
        tid = p.get("turn_id") if isinstance(p.get("turn_id"), str) else None
        if tid is not None and tid in self._skipped:
            return
        self.turns_ended += 1
        self.ended_at = _epoch(d.get("timestamp")) or time.time()
        from . import codex_wake
        # A wake is one whole, as the prompt hook knows it: an edited copy is the owner's.
        wake = codex_wake.TAG.search(first) if first and codex_wake.WAKE.match(first) else None
        self.last = {"turn": tid, "at": self.ended_at, "wake": wake and wake[1],
                     "how": "interrupted" if kind == "turn_aborted" else
                            "error" if p.get("error") is not None else "clean"}
        if first is not None:
            self.asked = self.last
        if wake:
            self.woke.append(self.last)

    def pct(self) -> float | None:
        if self.context is None or not self.window:
            return None
        return round(100.0 * self.context / self.window, 1)


def _int(v) -> bool:
    return type(v) is int and 0 < v <= sys.maxsize


def last_limits(path) -> dict | None:
    """The last rate_limits a record holds, or None."""
    try:
        r = Reader(path).read()
    except Unread:
        return None
    return r.limits


# ---- the band (K7) ------------------------------------------------------------------------

def windows(limits) -> dict:
    """{FIVE_HOURS: window, WEEK: window} of a rate_limits object, by `window_minutes`."""
    out = {}
    if not isinstance(limits, dict):
        return out
    for slot in ("primary", "secondary"):
        w = limits.get(slot)
        if isinstance(w, dict) and w.get("window_minutes") in (FIVE_HOURS, WEEK):
            out[w["window_minutes"]] = w
    return out


def reset_time(r) -> datetime | None:
    """A `resets_at` (epoch seconds) as local time, or None where it is no such time: not a
    number, negative, not finite, or past what the platform's time takes (a millisecond
    count among them); never raises (review 2, F1)."""
    if not isinstance(r, (int, float)) or isinstance(r, bool):
        return None
    try:
        if not math.isfinite(r) or r < 0:
            return None
        return datetime.fromtimestamp(r)
    except (OverflowError, ValueError, OSError):
        return None


def _use(w, now: float, day: bool) -> str:
    if not isinstance(w, dict):
        return "unknown"
    u = w.get("used_percent")
    if type(u) not in (int, float) or not 0 <= u <= sys.maxsize:
        return "unknown"
    s = f"{u:.0f}%"
    r = w.get("resets_at")
    if r is None:
        return s
    at = reset_time(r)
    if at is None:
        s += " (resets unknown)"
    elif r > now:
        s += " (resets " + at.strftime("%a %H:%M" if day else "%H:%M") + ")"
    return s


def clean(s, limit: int = 60) -> str:
    return " ".join(_CONTROL.sub("", str(s)).split())[:limit]


def project(cwd) -> str:
    """The folder's repository name: its Git top's base name, else the folder's own."""
    try:
        from agentik_core import gitguard   # D1: git refuses a planted folder (way W1)
        p = subprocess.run(gitguard.git_argv(str(cwd), ["rev-parse", "--show-toplevel"]),
                           env=gitguard.git_env(), capture_output=True, text=True, timeout=5)
        top = p.stdout.strip() if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        top = ""
    return clean(Path(top or cwd).name)


def configured_model(env) -> str | None:
    """`model` at the top of `$CODEX_HOME/config.toml`, the one key of it read here."""
    try:
        text = (home(env) / "config.toml").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            return None
        m = re.match(r'^model\s*=\s*"([^"]{1,80})"\s*(#.*)?$', s)
        if m:
            return m.group(1)
    return None


def five_hour(limits) -> str:
    """A weekly window alone says nothing about a five-hour allowance."""
    window = windows(limits).get(FIVE_HOURS, {})
    if window.get("unlimited") is True:
        return "absent"
    used = window.get("used_percent")
    if type(used) in (int, float) and 0 <= used <= 100:
        return "present"
    return "unknown"


def band(cwd, model, limits, now: float | None = None) -> str:
    """`band: <project> · <model> · 5h <use> · week <use>`; a use not in the record is
    `unknown`, never 0."""
    now = time.time() if now is None else now
    w = windows(limits)
    five = ("no five-hour limit" if five_hour(limits) == "absent"
            else "5h " + _use(w.get(FIVE_HOURS), now, False))
    return (f"band: {project(cwd)} · {clean(model) if model else 'model unknown'} · "
            f"{five} · week {_use(w.get(WEEK), now, True)}")
