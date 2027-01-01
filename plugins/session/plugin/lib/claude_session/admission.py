"""The admission ledger, in `observe` (design/admission-r1.md §2, §3.1, §5 S25).

`agentik-session admission record --session <id>` is what the session plugin's admission
hooks (plugin/hooks/session.ts, the plugin's one module) run at each hook they keep: one JSON object on stdin,
`{kind, ...}`, appended as one line to the machine's ledger,
`<state>/admission/ledger.jsonl`, under one flock waited for at most 2 s. Each kind has a
fixed key list (absent ones null), as ledger.append_chain does; nothing else is kept, so
a spawn's prompt and a message's text never reach the file. `end` sweeps the session's
open spawns (a `done` with `swept: true` each). The ledger rotates when its first parseable
line is older than 24 hours plus one window. Every value is checked by type and bound as
well as its key (M2's fix round, F4): a nested key, an object where a scalar belongs, a
non-finite number or a string that is not UTF-8 is refused, and the file never holds one.
Nothing here decides: S26's `admit` reads it. Three kinds come from no stdin, so `record`
refuses them: `verdict` (`admit`), `spend` (after a reading) and `back`, which the Stop hook
writes, a hand-back's cost to the coordinator (packet nw4b R4, `record_backs`).
"""
from __future__ import annotations

import bisect
import fcntl
import json
import math
import os
import re
import stat
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, resolver, rules, store
from .ids import SESSION_ID as _SID

DIR = "admission"
LEDGER = "ledger.jsonl"
ROTATED = "ledger.1.jsonl"
LOCK = "ledger.lock"
LOCK_WAIT_S = 2.0
ROTATE_AFTER = timedelta(hours=29)          # 24 hours plus one five-hour window
MAX_STDIN = 64 * 1024

# What stdin may carry per kind; the line is ts, session, kind, then these (null when absent).
INPUT_KEYS = {
    "start": ("interactive",),
    "reading": ("rateLimits",),
    "spawn": ("subagentType", "model", "parentModel", "background", "fork", "description",
              "tool_use_id", "agentId", "context", "rateLimits"),
    "resume": ("to",),
    "done": ("agentId", "tool_use_id", "durationMs", "usage"),
    "end": ("reason",),
}
# Keys the verb sets itself: start's chain (its own environment), done's swept (the sweep),
# spawn's fill (packet FW1b R7: the word in force, set only while it is).
OWN_KEYS = {"start": ("chain",), "done": ("swept",), "spawn": ("fill",)}
LINE_KEYS = {k: v + OWN_KEYS.get(k, ()) for k, v in INPUT_KEYS.items()}


# The value checks (M2's fix round, F1 and F4), shared with measure.py: 2.1.296's types, bounded.
MAX_ITEMS = 16            # a list's length (rateLimits, changed) and an object's keys (usage)
NAME_CAP, LIMIT_CAP, DESCRIPTION_CAP = 128, 64, 200
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")


class Shape(ValueError):
    """A value the types do not admit; the message names the field, never the value."""


def key_name(k) -> str:
    return k if isinstance(k, str) and _NAME.match(k) else "<key>"


def text(v, where: str, cap: int, null: bool = True) -> None:
    if v is None and null:
        return
    if not isinstance(v, str) or len(v) > cap:
        raise Shape(f"{where}: not a string of at most {cap} characters")
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        raise Shape(f"{where}: not UTF-8") from None


def number(v, where: str, null: bool = False, low=None, above=None) -> None:
    if v is None and null:
        return
    ok = isinstance(v, (int, float)) and not isinstance(v, bool)
    try:
        ok = ok and math.isfinite(float(v))
    except OverflowError:
        ok = False
    ok = ok and (low is None or v >= low) and (above is None or v > above)
    if not ok:
        bound = f" >= {low}" if low is not None else f" > {above}" if above is not None else ""
        raise Shape(f"{where}: not a finite number{bound}")


def flag(v, where: str) -> None:
    if v is not None and not isinstance(v, bool):
        raise Shape(f"{where}: not true, false or null")


def only(v, where: str, keys) -> dict:
    if not isinstance(v, dict):
        raise Shape(f"{where}: not an object")
    unknown = sorted({key_name(k) for k in v} - set(keys))
    if unknown:
        raise Shape(f"{where}: unknown keys: " + ", ".join(unknown))
    return v


def items(v, where: str) -> list:
    if not isinstance(v, list) or len(v) > MAX_ITEMS:
        raise Shape(f"{where}: not a list of at most {MAX_ITEMS}")
    return v


def context(v, where: str = "context") -> None:
    """SessionContext: tokens? (>= 0), window (> 0), percent?."""
    only(v, where, ("tokens", "window", "percent"))
    number(v.get("tokens"), f"{where}.tokens", null=True, low=0)
    number(v.get("window"), f"{where}.window", above=0)
    number(v.get("percent"), f"{where}.percent", null=True)


def rate_limits(v, where: str = "rateLimits") -> None:
    """SessionRateLimit[]: kind, percentUsed, resetsAt?; at most MAX_ITEMS. A kind or percent
    that is there and null passes, and the readers skip that entry (packet S42); absent, or
    any other type, it is refused."""
    for i, r in enumerate(items(v, where)):
        w = f"{where}[{i}]"
        only(r, w, ("kind", "percentUsed", "resetsAt"))
        if "kind" not in r or r["kind"] is not None:
            text(r.get("kind"), f"{w}.kind", LIMIT_CAP, null=False)
        if "percentUsed" not in r or r["percentUsed"] is not None:
            number(r.get("percentUsed"), f"{w}.percentUsed")
        text(r.get("resetsAt"), f"{w}.resetsAt", LIMIT_CAP)


def _scalar(v, where: str) -> None:
    if isinstance(v, str):
        text(v, where, LIMIT_CAP)
    elif v is not None and not isinstance(v, bool):
        number(v, where)


def usage(v, where: str = "usage") -> None:
    """A done's usage: counters, and at most one level of them (cache_creation's)."""
    if v is None:
        return
    if not isinstance(v, dict) or len(v) > MAX_ITEMS:
        raise Shape(f"{where}: not an object of at most {MAX_ITEMS} keys")
    for k, x in v.items():
        w = f"{where}.{key_name(k)}"
        if key_name(k) != k:
            raise Shape(f"{where}: a key that is not a name")
        if isinstance(x, dict):
            if len(x) > MAX_ITEMS or any(isinstance(xx, (dict, list)) for xx in x.values()):
                raise Shape(f"{w}: nested past one level, or over {MAX_ITEMS} keys")
            for kk, xx in x.items():
                if key_name(kk) != kk:
                    raise Shape(f"{w}: a key that is not a name")
                _scalar(xx, f"{w}.{kk}")
        elif isinstance(x, list):
            raise Shape(f"{w}: a list")
        else:
            _scalar(x, w)


def _null_or(check):
    return lambda v, w: None if v is None else check(v, w)


# Each input key's check (F4): a scalar field takes its scalar or null, never an object or list.
VALUE_CHECKS = {
    "interactive": flag, "background": flag, "fork": flag,
    "subagentType": lambda v, w: text(v, w, NAME_CAP), "model": lambda v, w: text(v, w, NAME_CAP),
    "parentModel": lambda v, w: text(v, w, NAME_CAP), "tool_use_id": lambda v, w: text(v, w, NAME_CAP),
    "agentId": lambda v, w: text(v, w, NAME_CAP), "to": lambda v, w: text(v, w, NAME_CAP),
    "reason": lambda v, w: text(v, w, LIMIT_CAP),
    "description": lambda v, w: text(v, w, DESCRIPTION_CAP),
    "durationMs": lambda v, w: number(v, w, null=True, low=0),
    "context": _null_or(context), "rateLimits": _null_or(rate_limits), "usage": usage,
}


def decode(text_in: str) -> object:
    """stdin's text as JSON: over the cap, not UTF-8, a non-finite number, too deep or bad
    JSON raises Shape (a refusal, exit 2)."""
    try:
        n = len(text_in.encode("utf-8"))
    except UnicodeEncodeError:
        raise Shape("stdin is not UTF-8") from None
    if n > MAX_STDIN:
        raise Shape(f"stdin is over {MAX_STDIN} bytes")
    try:
        return json.loads(text_in, parse_constant=_non_finite, parse_float=_finite)
    except _NonFinite as e:
        raise Shape(f"stdin carries a non-finite number: {e}") from None
    except RecursionError:
        raise Shape("stdin is nested too deep") from None
    except ValueError as e:
        raise Shape(f"stdin is not JSON: {e}") from None


class AdmissionError(Exception):
    """A refusal: one line for stderr and the exit code (2 refused, 3 the lock or the disk)."""

    def __init__(self, msg: str, code: int):
        super().__init__(msg)
        self.code = code


def directory(env) -> Path:
    return config.state_dir(env) / DIR


def parse(sid, text: str) -> dict:
    """The object stdin carries, checked: a bad id, JSON, kind or key is refused (exit 2)."""
    if not isinstance(sid, str) or not _SID.match(sid):
        raise AdmissionError(f"not a session id: {sid!r}"[:120], 2)
    try:
        obj = decode(text)
    except Shape as e:
        raise AdmissionError(str(e)[:120], 2) from None
    if not isinstance(obj, dict):
        raise AdmissionError("stdin is not one JSON object", 2)
    kind = obj.get("kind")
    if not isinstance(kind, str) or kind not in INPUT_KEYS:
        raise AdmissionError("admission refuses an unknown kind: %r" % str(kind)[:40], 2)
    unknown = sorted(set(obj) - {"kind"} - set(INPUT_KEYS[kind]))
    if unknown:
        raise AdmissionError(f"admission refuses unknown keys for a {kind} line: "
                             + ", ".join(key_name(k)[:40] for k in unknown), 2)
    # The Agent tool sets no length on a description: a long one is clipped, never refused,
    # so observe mode keeps the spawn (M2's verify).
    d = obj.get("description")
    if isinstance(d, str) and len(d) > DESCRIPTION_CAP:
        obj["description"] = d[:DESCRIPTION_CAP]
    try:
        for k in INPUT_KEYS[kind]:
            VALUE_CHECKS[k](obj.get(k), k)
    except Shape as e:
        raise AdmissionError(f"admission refuses a {kind} line: {e}"[:160], 2) from None
    return obj


class _NonFinite(ValueError):
    """NaN, Infinity or a float past the double's range, which json.loads takes by default."""


def _non_finite(word: str):
    raise _NonFinite(word)


def _finite(text: str) -> float:
    x = float(text)
    if not math.isfinite(x):
        raise _NonFinite(text[:40])
    return x


def _ts(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")


def line_for(sid: str, obj: dict, env, now: datetime) -> dict:
    kind = obj["kind"]
    line = {"ts": _ts(now), "session": sid, "kind": kind}
    line.update({k: obj.get(k) for k in INPUT_KEYS[kind]})
    if kind == "start":
        line["chain"] = env.get("CLAUDE_SESSION_CHAIN") or None
    if kind == "done":
        line["swept"] = False
    if kind == "spawn":
        word = _fill_word(env, sid, now)
        if word:                       # packet FW1b R7: the mark, only while fill is on
            line["fill"] = word
    return line


def _fill_word(env, sid: str, now: datetime):
    """The fill word in force for `sid` at `now`, else None; never raises."""
    try:
        from . import fill
        return fill.read(fill.overlay(config.state_dir(env), sid), _session_config(env, sid),
                         env, now)[0]
    except Exception:  # noqa: BLE001 - the mark is advice; the spawn's line stands
        return None


def _lock(d: Path) -> int:
    """The ledger's one lock, held on its own file (rotation renames the ledger)."""
    fd = os.open(d / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.monotonic() + LOCK_WAIT_S
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                raise AdmissionError(f"the admission ledger stayed locked past {LOCK_WAIT_S:.0f} s; "
                                     "nothing written", 3) from None
            time.sleep(0.05)


def _rows(p: Path) -> list:
    try:
        text = p.read_text()
    except OSError:
        return []
    rows = []
    # Unicode separators can occur inside JSON strings. Only physical newlines end a row.
    for ln in text.split("\n"):
        try:
            r = json.loads(ln)
        except ValueError:
            continue                      # a torn line is skipped, as every reader does
        if isinstance(r, dict):
            rows.append(r)
    return rows


def _dated(ln: str):
    """A line's ts, when the line parses and its ts is a dated, zoned time; else None."""
    try:
        then = datetime.fromisoformat(json.loads(ln)["ts"])
    except (ValueError, KeyError, TypeError):
        return None
    return then if then.tzinfo is not None else None


def _rotate(d: Path, now: datetime) -> None:
    """Rename the ledger to ledger.1.jsonl when its first parseable line is past
    ROTATE_AFTER. A torn or unreadable line dates nothing (fix round 1, F5): the file is
    dated by the first line that parses, and a file with none is left as it is."""
    p = d / LEDGER
    then = None
    try:
        with open(p, errors="replace") as f:
            for ln in f:
                then = _dated(ln)
                if then is not None:
                    break
    except OSError:
        return
    if then is not None and now - then > ROTATE_AFTER:
        os.replace(p, d / ROTATED)


def _sweep(d: Path, sid: str, now: datetime) -> list:
    """One swept `done` for each of the session's spawns that has no done of its own."""
    rows = [r for name in (ROTATED, LEDGER) for r in _rows(d / name) if r.get("session") == sid]
    dones = [r for r in rows if r.get("kind") == "done"]
    out = []
    for s in (r for r in rows if r.get("kind") == "spawn"):
        aid, tid = s.get("agentId"), s.get("tool_use_id")
        if any((aid is not None and x.get("agentId") == aid)
               or (tid is not None and x.get("tool_use_id") == tid) for x in dones):
            continue
        out.append({"ts": _ts(now), "session": sid, "kind": "done", "agentId": aid,
                    "tool_use_id": tid, "durationMs": None, "usage": None, "swept": True})
    return out


def _append(d: Path, lines: list) -> None:
    p = d / LEDGER
    fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.fchmod(fd, 0o600)
        data = "".join(json.dumps(x, ensure_ascii=False, allow_nan=False) + "\n" for x in lines).encode()
        if os.fstat(fd).st_size:
            with open(p, "rb") as f:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    data = b"\n" + data   # a torn tail never swallows this line
        # The admission lock covers the entire batch, including any short writes.
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            if not written:
                raise OSError("admission ledger write made no progress")
            view = view[written:]
    finally:
        os.close(fd)


SPEND_KEYS = ("opus", "sonnet", "haiku", "fable")


def spend_shape(v, where: str = "spend") -> None:
    """A reading's `spend` (packet S53): {family: USD}, a known family each, a finite number
    from 0 to 1e9; the verb sets it, never stdin."""
    if not isinstance(v, dict) or len(v) > MAX_ITEMS:
        raise Shape(f"{where}: not an object of at most {MAX_ITEMS} keys")
    for k, x in v.items():
        if k not in SPEND_KEYS:
            raise Shape(f"{where}: {key_name(k)[:40]} is not a family")
        number(x, f"{where}.{k}", low=0)
        if x > 1e9:
            raise Shape(f"{where}.{k}: over 1e9")


def session_spend(env, sid: str, prices: dict) -> dict:
    """The session's cumulative spend by family (packet S53 ruling 2), from the meter's state
    in its session directory (`meter-state.json`, its own turns and its helpers'); {} with
    none or a shape the ledger would refuse."""
    from . import meter
    try:
        sp = meter.spend(meter.load_state(config.state_dir(env) / "sessions" / sid), prices)
        spend_shape(sp)
    except Exception:  # noqa: BLE001 - spend is advice; the reading is kept without it
        return {}
    return sp


def _record_spend(d: Path, env, sid: str, line: dict) -> None:
    """After a reading's line, with the user layer's mix on, one `spend` line: the session's
    cumulative spend by family and the reading's login (packet S53 F1, F4, F5). Guarded:
    nothing here loses the reading's line or raises into the hook."""
    try:
        mx = _user_mix(env)
        if mx and line["kind"] == "reading":
            sp = session_spend(env, sid, mx["prices"])
            if sp:
                _append(d, [{"ts": line["ts"], "session": sid, "kind": "spend",
                             "account": account(line.get("rateLimits")), "spend": sp}])
    except Exception:  # noqa: BLE001 - the spend is advice; the reading stands
        pass


def record(sid, text: str, env, now: datetime | None = None) -> Path:
    """Check stdin's object, then rotate, append, (on `end`) sweep and the spend line inside
    the ledger's lock; band.json is rewritten after it, under its own (packet S54 R6)."""
    obj = parse(sid, text)
    now = now or datetime.now(timezone.utc)
    d = directory(env)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(d, 0o700)
    fd = _lock(d)
    try:
        os.fchmod(fd, 0o600)
        _rotate(d, now)
        line = line_for(sid, obj, env, now)
        swept = _sweep(d, sid, now) if line["kind"] == "end" else []
        _append(d, [line, *swept])
        _record_spend(d, env, sid, line)
    finally:
        os.close(fd)
    _write_band(d, now, rules.admission(_session_config(env, sid)), env)
    return d / LEDGER


# ---- A hand-back's cost (packet nw4b-back-measure R4): the hook's own line kind ----
# `back` is written by the Stop hook alone, as `verdict` and `spend` are by the verbs alone, so
# it is no kind of INPUT_KEYS and `record` refuses it on stdin.
BACK_KEYS = ("ts", "session", "kind", "agentId", "done", "before", "after", "tokens", "shared")


def back_lines(sid: str, stamps: list, after: int, now: datetime) -> list:
    """R4: one `back` line a stamp ((agentId, at, before) triples) read at one turn's end:
    the turn's growth from the least `before` split among them in whole tokens whose sum is
    the growth, the remainder one token each to the earliest stamps (by `at`, then by order),
    and `shared` their count. A share of 0 writes no line, and a growth of zero or less gives
    no line for any of them (fix of review 1 R5)."""
    n = len(stamps)
    growth = after - min(b for _, _, b in stamps) if n else 0
    if growth <= 0:
        return []
    base, extra = divmod(growth, n)
    early = set(sorted(range(n), key=lambda i: (stamps[i][1], i))[:extra])
    out = []
    for i, (aid, at, before) in enumerate(stamps):
        tokens = base + (i in early)
        if tokens > 0:
            out.append({"ts": _ts(now), "session": sid, "kind": "back", "agentId": aid,
                        "done": _ts(datetime.fromtimestamp(at, timezone.utc)), "before": before,
                        "after": after, "tokens": tokens, "shared": n})
    return out


def record_backs(sid: str, stamps: list, after: int, env, now: datetime | None = None) -> int:
    """R4: `back_lines`, appended under the ledger's lock after its rotation, as `admit`
    appends its verdict; band.json is not rewritten. The ledger is written only where it is
    absent or, by lstat, a regular file: a FIFO, a folder or a link gets nothing and the
    rotation is never reached (fix of review 1 R2). Returns the count written; raises
    AdmissionError on the lock, which the hook swallows."""
    now = now or datetime.now(timezone.utc)
    lines = back_lines(sid, stamps, after, now)
    if not lines:
        return 0
    d = directory(env)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(d, 0o700)
    fd = _lock(d)
    try:
        os.fchmod(fd, 0o600)
        try:
            if not stat.S_ISREG(os.lstat(d / LEDGER).st_mode):
                return 0
        except FileNotFoundError:
            pass
        _rotate(d, now)
        _append(d, lines)
    finally:
        os.close(fd)
    return len(lines)


# ---- The fit and the peak (design/admission-r1.md §3.2; packet S26 ruling 2): pure. ----
# Every function below reads the ledger's rows and a `now` passed in; nothing here writes.
FAMILIES = ("opus", "sonnet", "haiku", "fable")
FIVE, SEVEN = "five_hour", "seven_day"
INTERVAL_MIN, INTERVAL_MAX = 10.0, 20.0   # minutes: an interval's least span, and its longest
MIN_INTERVALS = 20                        # below this the seeds stand
ACTIVE = timedelta(minutes=45)            # a main thread is active with a reading this recent
FLOOR = 5.0                               # a running helper's least minutes left
AGE_OUT_SAMPLES = 5                       # dones a type needs before its 95th percentile ages out
WINDOW_MIN = 300.0                        # the age-out of a type with fewer: one five-hour window
SAME_RESET_S = 60                         # two resetsAt this close are one window
EDGE = timedelta(days=1)                  # a time this close to datetime's ends is no time
GRACE = timedelta(minutes=2)              # a stale verdict with no run yet counts this long


def _when(v):
    """A ts or resetsAt as a zoned datetime, else None."""
    if not isinstance(v, str):
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        return None
    try:                                     # in range: a day either side of it is a date
        u = t.astimezone(timezone.utc)
        u - EDGE, u + EDGE
    except OverflowError:
        return None
    return t


def _real(v):
    ok = isinstance(v, (int, float)) and not isinstance(v, bool)
    return float(v) if ok and math.isfinite(v) else None


def _str(v):
    return v if isinstance(v, str) and v else None


def _minutes(d: timedelta) -> float:
    return d.total_seconds() / 60.0


def family(model, parent) -> str:
    """The model family: the first of `model` and `parentModel` that names one (note 8)."""
    for m in (model, parent):
        if isinstance(m, str):
            low = m.lower()
            for f in FAMILIES:
                if f in low:
                    return f
    return "other"


def helper_type(subagent_type, fork) -> str:
    """A helper's type for its life: a fork is its own type, `fork`."""
    return "fork" if fork is True else (_str(subagent_type) or "other")


def limits(lims, kind: str, t: datetime, sid) -> list:
    """(ts, session, percentUsed, resetsAt) for each `kind` window in one rateLimits list;
    a window without a dated resetsAt or a finite percentUsed is not a reading."""
    out = []
    for lim in lims if isinstance(lims, list) else []:
        if not isinstance(lim, dict) or lim.get("kind") != kind:
            continue
        pct, resets = _real(lim.get("percentUsed")), _when(lim.get("resetsAt"))
        if pct is not None and resets is not None:
            out.append((t, sid, pct, resets))
    return out


def readings(rows, kind: str = FIVE, keys: bool = False) -> list:
    """Every reading line's `kind` window, oldest first; with `keys`, each carries its own
    row's `account` key as a fifth element, in the same order (row hb1 L21)."""
    out = []
    for r in rows:
        t = _when(r.get("ts"))
        if r.get("kind") == "reading" and t is not None:
            xs = limits(r.get("rateLimits"), kind, t, r.get("session"))
            out += [x + (account(r.get("rateLimits")),) for x in xs] if keys else xs
    return sorted(out, key=lambda x: x[0])


def runs(rows) -> list:
    """Each helper's run, oldest first: a spawn to its first done (by agentId or
    tool_use_id), or a resume of an ended helper to the helper's next done."""
    dones = sorted(((t, r) for r in rows if r.get("kind") == "done"
                    and (t := _when(r.get("ts"))) is not None), key=lambda x: x[0])
    # Packet S54 R8: the dones indexed once by string agentId and string tool_use_id, each a
    # list of positions in time order; `end` is the lowest position at or after t0 over the
    # two keys, the first match the old scan found, in O(log n).
    times = [t for t, _ in dones]
    by_aid: dict = {}
    by_tid: dict = {}
    for i, (_, d) in enumerate(dones):
        a, u = d.get("agentId"), d.get("tool_use_id")
        if isinstance(a, str):
            by_aid.setdefault(a, []).append(i)
        if isinstance(u, str):
            by_tid.setdefault(u, []).append(i)

    def end(t0, aid, tid):
        lo, best = bisect.bisect_left(times, t0), None
        for key, index in ((aid, by_aid), (tid, by_tid)):
            pos = index.get(key) if key else None
            if pos:
                j = bisect.bisect_left(pos, lo)
                if j < len(pos) and (best is None or pos[j] < best):
                    best = pos[j]
        return dones[best] if best is not None else (None, None)

    def run(t0, aid, tid, fam, typ):
        t1, d = end(t0, aid, tid)
        mins = None
        if d is not None and d.get("swept") is not True:
            ms = _real(d.get("durationMs"))
            mins = ms / 60000.0 if ms is not None and ms >= 0 else _minutes(t1 - t0)
        return {"start": t0, "end": t1, "minutes": mins, "family": fam, "type": typ,
                "agentId": aid, "tool_use_id": tid}

    out, by_agent = [], {}
    events = sorted(((t, r) for r in rows if r.get("kind") in ("spawn", "resume")
                     and (t := _when(r.get("ts"))) is not None), key=lambda x: x[0])
    for t0, r in events:
        if r["kind"] == "spawn":
            x = run(t0, _str(r.get("agentId")), _str(r.get("tool_use_id")),
                    family(r.get("model"), r.get("parentModel")),
                    helper_type(r.get("subagentType"), r.get("fork")))
        else:
            aid = _str(r.get("to"))
            last = by_agent.get(aid)
            if aid is None or (last is not None and (last["end"] is None or last["end"] > t0)):
                continue                      # a message to a running helper starts nothing
            x = run(t0, aid, None, last["family"] if last else "other",
                    last["type"] if last else "other")
        out.append(x)
        if x["agentId"]:
            by_agent[x["agentId"]] = x
    return out


def helper_runs(rows) -> list:
    """Packet hw4-run-is-a-helper P1: each helper's run for the launch line and the report, in
    `runs`' order: its first run of `runs` (its first spawn) to its last `done`, a resume
    between them opening no second run; open (end and minutes None) while a `resume` follows
    its last done, or with no done. A helper whose run is `runs`' one alone, ended by its last
    done, keeps its minutes; any other takes the wall clock from its start to its last done,
    None where that done is swept. A run with no agentId is `runs`' own. Admission's own
    readers (`fit`, the rise, the stale test, the band, `decide`) keep `runs`, so their numbers
    do not change. Pure."""
    rs = runs(rows)
    last_done, last_resume = {}, {}
    for r in rows:
        k = r.get("kind")
        t = _when(r.get("ts")) if k in ("done", "resume") else None
        aid = _str(r.get("agentId") if k == "done" else r.get("to")) if t is not None else None
        if aid is None:
            continue
        if k == "done" and (aid not in last_done or t >= last_done[aid][0]):
            last_done[aid] = (t, r.get("swept") is True)
        elif k == "resume" and (aid not in last_resume or t > last_resume[aid]):
            last_resume[aid] = t
    mine: dict = {}
    for x in rs:
        if x["agentId"]:
            mine.setdefault(x["agentId"], []).append(x)
    out = []
    for x in rs:
        aid = x["agentId"]
        if aid is None:
            out.append(x)
            continue
        group = mine.pop(aid, None)
        if group is None:                         # a later run of a helper already counted
            continue
        ended = [y for y in group if y["end"] is not None]
        last = max(ended, key=lambda y: y["end"]) if ended else None
        t1, swept = (last["end"], last["minutes"] is None) if last else (None, False)
        d = last_done.get(aid)
        if d is not None and d[0] >= x["start"] and (t1 is None or d[0] > t1):
            t1, swept = d
        resumed = last_resume.get(aid)
        if t1 is None or (resumed is not None and resumed > t1):
            out.append({**x, "end": None, "minutes": None})
        elif len(group) == 1 and t1 == x["end"]:
            out.append(x)
        else:
            out.append({**x, "end": t1, "minutes": None if swept else _minutes(t1 - x["start"])})
    return out


def _p95(xs: list) -> float:
    s = sorted(xs)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


def lives(rs: list) -> dict:
    """type -> (L_t, age-out): the median of its dones' minutes, and their 95th percentile
    (nearest rank) once it has AGE_OUT_SAMPLES, else one window."""
    by: dict = {}
    for r in rs:
        if r["minutes"] is not None:
            by.setdefault(r["type"], []).append(r["minutes"])
    out = {}
    for t, xs in by.items():
        s = sorted(xs)
        mid = len(s) // 2
        median = s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2
        out[t] = (median, _p95(s) if len(s) >= AGE_OUT_SAMPLES else WINDOW_MIN)
    return out


def _life(lv: dict, typ: str, seeds: dict) -> tuple:
    return lv.get(typ, (float(seeds["life"]), WINDOW_MIN))


def _until(r: dict, now: datetime, lv: dict, seeds: dict) -> datetime:
    """A run's end: its done, else now, or its age-out when that comes first."""
    if r["end"] is not None:
        return r["end"]
    return min(now, r["start"] + timedelta(minutes=_life(lv, r["type"], seeds)[1]))


def _same(a: datetime, b: datetime) -> bool:
    return abs((a - b).total_seconds()) <= SAME_RESET_S


def intervals(reads: list) -> list:
    """(start, end) reading pairs: each end is the first reading at least INTERVAL_MIN after
    its start, within INTERVAL_MAX, in the same window and not below it; chained end to start."""
    out, i = [], 0
    while i < len(reads):
        s, j = reads[i], i + 1
        while j < len(reads) and _minutes(reads[j][0] - s[0]) < INTERVAL_MIN:
            j += 1
        if j >= len(reads):
            break
        e = reads[j]
        if _minutes(e[0] - s[0]) <= INTERVAL_MAX and _same(s[3], e[3]) and e[2] >= s[2]:
            out.append((s, e))
        i = j
    return out


def ends(rows) -> dict:
    """session -> the times of its end lines."""
    out: dict = {}
    for r in rows:
        t = _when(r.get("ts"))
        if r.get("kind") == "end" and t is not None:
            out.setdefault(r.get("session"), []).append(t)
    return out


def _active(reads: list, t: datetime, gone: dict) -> set:
    """The main threads running at t: a reading in the last ACTIVE, and no end line from its
    newest reading to t. A resumed session reads again, so it runs again."""
    newest: dict = {}
    for x in reads:
        if t - ACTIVE < x[0] <= t:
            newest[x[1]] = max(x[0], newest.get(x[1], x[0]))
    return {s for s, r in newest.items() if not any(r <= e <= t for e in gone.get(s, ()))}


ROW = "relay-row"                         # a relay row's ask (agentik-relay band-pacing-r1 §2.2)


def row_life(rows, seeds: dict) -> float:
    """L_row, a relay row's life (design/fresh-session-r1.md §2.2): the median minutes from
    start line to end line of the sessions with a `relay-row` verdict line, each its first
    start line to the first end line at or after it; the seed life while none has ended. A
    row writes no spawn or done line, so it never reaches `lives`."""
    asked = {s for r in rows if r.get("kind") == "verdict" and r.get("type") == ROW
             and (s := _str(r.get("session")))}
    first: dict = {}
    for r in rows:
        t, s = _when(r.get("ts")), _str(r.get("session"))
        if r.get("kind") == "start" and t is not None and s in asked:
            first[s] = min(t, first.get(s, t))
    gone = ends(rows)
    xs = sorted(_minutes(min(after) - t0) for s, t0 in first.items()
                if (after := [e for e in gone.get(s, ()) if e >= t0]))
    if not xs:
        return float(seeds["life"])
    mid = len(xs) // 2
    return xs[mid] if len(xs) % 2 else (xs[mid - 1] + xs[mid]) / 2


def _solve(X: list, y: list):
    """Least squares by the normal equations, Gauss-Jordan with partial pivots; None when
    singular."""
    k = len(X[0])
    M = [[sum(x[i] * x[j] for x in X) for j in range(k)] + [sum(x[i] * v for x, v in zip(X, y))]
         for i in range(k)]
    for c in range(k):
        p = max(range(c, k), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-9:
            return None
        M[c], M[p] = M[p], M[c]
        for r in range(k):
            if r != c and M[r][c]:
                f = M[r][c] / M[c][c]
                M[r] = [u - f * w for u, w in zip(M[r], M[c])]
    return [M[i][k] / M[i][i] for i in range(k)]


def fit(rows, now: datetime, seeds: dict) -> dict:
    """r = a·m + Σ b_f·n_f over the five-hour intervals, m the active main threads and n_f
    the helpers of family f in flight (time-weighted); a is then refit over the last 45
    minutes with b held. Below MIN_INTERVALS or a singular system: the seeds; a coefficient
    fit below zero is held at its seed and the rest refit, until none is (fix round 1, F3)."""
    seeded = {"a": seeds["a"], "b": dict(seeds["b"])}
    reads = readings(rows, FIVE)
    pairs = [(s, e) for s, e in intervals(reads) if e[0] <= now]
    if len(pairs) < MIN_INTERVALS:
        return {**seeded, "intervals": len(pairs), "seeded": True}
    rs = runs(rows)
    lv = lives(rs)
    spans = [(r["start"], _until(r, now, lv, seeds), r["family"]) for r in rs]
    names = list(seeds["b"])
    X, y, m_of = [], [], []
    gone = ends(rows)
    for s, e in pairs:
        span = _minutes(e[0] - s[0])
        n = dict.fromkeys(names, 0.0)
        for t0, t1, f in spans:
            lap = _minutes(min(t1, e[0]) - max(t0, s[0]))
            if lap > 0 and f in n:
                n[f] += lap / span
        m = max(1, len(_active(reads, e[0], gone)))
        X.append([m] + [n[f] for f in names])
        y.append((e[2] - s[2]) / span)
        m_of.append((e[0], m, n))
    used = [0] + [i + 1 for i, f in enumerate(names) if any(row[i + 1] for row in X)]
    seed_of = [seeds["a"]] + [seeds["b"][f] for f in names]
    held: dict = {}                       # column -> its seed: a coefficient fit below zero
    while True:                           # hold the lowest at its seed, refit the rest
        free = [i for i in used if i not in held]
        rest = [v - sum(row[i] * s for i, s in held.items()) for row, v in zip(X, y)]
        beta = _solve([[row[i] for i in free] for row in X], rest) if free else []
        if beta is None:
            return {**seeded, "intervals": len(pairs), "seeded": True}
        got = dict(zip(free, beta))
        low = min((i for i in free if got[i] < 0), key=lambda i: got[i], default=None)
        if low is None:
            break
        held[low] = seed_of[low]
    got.update(held)
    b = {f: got.get(i + 1, seeds["b"][f]) for i, f in enumerate(names)}
    a = got[0]
    recent = [(m, v - sum(b[f] * n[f] for f in names))
              for (t, m, n), v in zip(m_of, y) if t > now - ACTIVE]
    if recent:
        a = sum(m * v for m, v in recent) / sum(m * m for m, _ in recent)
    return {"a": a if a >= 0 else seeds["a"], "b": b, "intervals": len(pairs), "seeded": False}


def _rise(rows, reads: list, now: datetime, T: float, seeds: dict, sids: set,
          T5: float | None = None) -> tuple:
    """(rise, fit, lives, running) with no new spawn: a·m·T, m the running main threads
    (and `sids`), plus each running helper's b_f·min(T5, max(L_t − age, 5)), T5 the
    five-hour horizon (T when not given: fix round F2); `running` counts the helpers in
    flight, those with no done and not aged out."""
    T5 = T if T5 is None else T5
    f = fit(rows, now, seeds)
    rs = runs(rows)
    lv = lives(rs)
    rise, running = f["a"] * len(_active(reads, now, ends(rows)) | sids) * T, 0
    for r, L, age in _in_flight(rs, lv, now, seeds):
        running += 1
        rise += f["b"].get(r["family"], seeds["b"]["other"]) * min(T5, max(L - age, FLOOR))
    return rise, f, lv, running


def _in_flight(rs: list, lv: dict, now: datetime, seeds: dict):
    """(run, its life, its age) for each helper in flight: no done, and not aged out."""
    for r in rs:
        if r["end"] is None:
            L, out = _life(lv, r["type"], seeds)
            age = _minutes(now - r["start"])
            if 0 <= age <= out:
                yield r, L, age


def horizon(resets: datetime, seven: list, now: datetime) -> tuple:
    """(T, until, bound), the background term's horizon: minutes to the five-hour `resets`,
    or to the newest seven-day reading's resetsAt when that is ahead of now and before it,
    since weekly allowance left at its reset is lost (the owner, 2026-10-14 06:43); within
    SAME_RESET_S they are one moment, and the five-hour bounds it. The newest reading
    decides even when its reset has passed: the week has reset (fix round F1)."""
    until, bound = resets, FIVE
    if seven:
        week = max(enumerate(seven), key=lambda ix: (ix[1][0], ix[0]))[1][3]
        if now < week < resets and not _same(week, resets):
            until, bound = week, SEVEN
    return max(0.0, _minutes(until - now)), until, bound


def project(rows, req: dict, sid, now: datetime, seeds: dict):
    """peak = P + a·T + Σ (running) b_f·min(T5, max(L_t − age, 5)) + b_f·min(T5, L_t) (the
    new spawn), from the newest five-hour reading whose resetsAt is ahead (the request's
    own counts, at `now`): T to `horizon`'s reset (`until`, named by `bound`), T5 to the
    five-hour `resets`, which the texts name (fix round F2). None when there is none.
    A relay row (type `relay-row`) is its own main thread, never a spawn (fresh-session-r1
    §2.1): it joins a·T only once it is active (a ledger reading in ACTIVE and no end line
    since), and until then adds a·min(T5, L_row), `row_life`'s; it adds no b_f term."""
    reads = readings(rows, FIVE)
    fresh = [x for x in reads + limits(req.get("rateLimits"), FIVE, now, sid) if x[3] > now]
    if not fresh:
        return None
    _, _, P, resets = max(enumerate(fresh), key=lambda ix: (ix[1][0], ix[0]))[1]
    seven = readings(rows, SEVEN) + limits(req.get("rateLimits"), SEVEN, now, sid)
    T, until, bound = horizon(resets, seven, now)
    T5 = max(0.0, _minutes(resets - now))
    fam = family(req.get("model"), req.get("parentModel"))
    typ = helper_type(req.get("subagentType"), req.get("fork"))
    row = typ == ROW
    rise, f, lv, _ = _rise(rows, reads, now, T, seeds, set() if row else {sid}, T5)
    if not row:
        rise += f["b"].get(fam, seeds["b"]["other"]) * min(T5, _life(lv, typ, seeds)[0])
    elif sid not in _active(reads, now, ends(rows)):
        rise += f["a"] * min(T5, row_life(rows, seeds))
    return {"peak": P + rise, "P": P, "T": T, "resets": resets, "until": until, "bound": bound,
            "fit": f}


# ---- Accounts (packet S35): a reading's seven-day resetsAt names its login ----
# The statusline names no account, but a login's weekly reset is fixed for its week. With
# two or more keys in the ledger, a session's band and verdict use only its account's lines;
# with fewer, or for a session with no account, every line, as before S35.
MAX_ACCOUNTS = 16                         # band.json's accounts, newest reading first
MAX_SESSIONS = 256                        # band.json's sessions, newest first


def account(lims):
    """A rateLimits list's account key: its seven-day resetsAt in UTC, to the minute
    (`2026-10-20T21:10Z`); None (unknown) without a dated one."""
    for lim in lims if isinstance(lims, list) else []:
        if isinstance(lim, dict) and lim.get("kind") == SEVEN:
            t = _when(lim.get("resetsAt"))
            if t is not None:
                return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    return None


def week_reset(rows, sid, now: datetime):
    """The seven-day reset of `sid`'s login (packet FW1b R2): its own newest seven-day
    reading's resetsAt when that is ahead of `now`; None with no such reading, since a
    passed one says the week has reset and another session's may be another login's."""
    mine = [x for x in readings(rows, SEVEN) if x[1] == sid]
    if not mine:
        return None
    t = _newest(mine)[3]
    return t if t > now else None


def _sid(r):
    s = r.get("session")
    return s if isinstance(s, str) else None


def _keyed(rows) -> tuple:
    """(each row's own key, or None; session -> (time, key) of its newest keyed reading)."""
    own, of = [], {}
    for r in rows:
        t = _when(r.get("ts")) if r.get("kind") == "reading" else None
        k = account(r.get("rateLimits")) if t is not None else None
        own.append(k)
        s = _sid(r)
        if k is not None and s is not None and (s not in of or t >= of[s][0]):
            of[s] = (t, k)
    return own, of


def _current(of: dict):
    """The current login: the key of the newest keyed reading (packet S42); None with none."""
    best = None
    for t, k in of.values():
        if best is None or t >= best[0]:
            best = (t, k)
    return best[1] if best else None


def _login(of: dict, sid, key=None):
    """The key a request is judged on: its own list's, else its session's, else the current
    login's (packet S42; a relay ask has no list and no readings)."""
    return key or of.get(sid, (None, None))[1] or _current(of)


def _split(rows, own: list, of: dict) -> dict:
    """key -> its lines: a keyed reading by its own key, any other line by its session's."""
    out: dict = {}
    for r, k in zip(rows, own):
        k = k if k is not None else of.get(_sid(r), (None, None))[1]
        if k is not None:
            out.setdefault(k, []).append(r)
    return out


def _gate_lines(rows, lines: list, sid, key) -> list:
    """The lines the stale gate reads: `lines`, the request's account's; for a request with no
    key of its own (a relay ask) also those of every session with no key, its sibling rows,
    whose verdicts were judged on the same login, so one spawn at a time holds across logins
    (packet S42 Amendment 1). Only the gate reads them: the projection stays on `lines`."""
    own, of = _keyed(rows)
    if key or sid in of:
        return lines
    current = _current(of)
    return [r for r, k in zip(rows, own)
            if (k or of.get(_sid(r), (None, None))[1]) in (current, None)]


def scoped(rows, sid, key=None) -> list:
    """The lines `sid` is judged on: its account's (`_login`'s) when the ledger holds two or
    more keys; else every line."""
    own, of = _keyed(rows)
    key = _login(of, sid, key)
    if key is None or len({k for _, k in of.values()} | {key}) < 2:
        return rows
    if isinstance(sid, str):
        of[sid] = (None, key)
    return _split(rows, own, of).get(key, [])


# ---- The window mode (packet S42): `five_hour`, or `none` for a login with no such window ----
# Stateless: recomputed from the rows at each call, with no stored mode, and in doubt
# `five_hour`, since a false `none` would switch off a Max login's five-hour pacing.
FIVE_MODE, NO_WINDOW = "five_hour", "none"
RISE_SPAN = timedelta(minutes=30)         # two counted observations at least this far apart
RISE_POINTS = 1.0                         # and the week up by at least this


def slot(key):
    """A login's slot, `Wed-1500Z`: the weekday and minute of its week's reset, which the key
    keeps as the key rolls forward 7 days, spelled to load as a YAML-subset key. None
    without a key."""
    try:
        t = datetime.strptime(key, "%Y-%m-%dT%H:%MZ")
    except (TypeError, ValueError):
        return None
    return f"{DAYS[t.weekday()]}-{t:%H%M}Z"


def window(rows, key, now: datetime, settings: dict) -> str:
    """The login's window mode. The override first: `windows[slot]`, then `window`, when not
    `auto`. Else `none` when, after the key's newest list carrying five_hour (any such entry,
    whatever its percent), one session holds two counted observations (a reading or spawn
    row for the key with seven_day at a finite percent and a future resetsAt, and no
    five_hour entry) at least RISE_SPAN apart with the week up RISE_POINTS from the earlier
    to the later. The pair stays in one session because each session's list moves only on
    its own responses: an idle Max login lists seven_day alone, and those lists differ across
    sessions while nothing moves. An admit request is not a row and is not evidence."""
    forced = (settings.get("windows") or {}).get(slot(key), settings.get("window", "auto"))
    if forced != "auto":
        return forced
    if key is None:
        return FIVE_MODE
    of = _keyed(rows)[1]
    counted, last = {}, None
    for r in rows:
        t, lims, sid = _when(r.get("ts")), r.get("rateLimits"), _sid(r)
        if r.get("kind") not in ("reading", "spawn") or t is None or t > now or not isinstance(lims, list):
            continue
        own = account(lims)
        if any(isinstance(x, dict) and x.get("kind") == FIVE for x in lims):
            # by its own key, else its session's; a session with no key counts for every
            # key, which only delays a `none` (in doubt, `five_hour`)
            if (own or of.get(sid, (None, None))[1]) in (key, None) and (last is None or t > last):
                last = t
        elif own == key and sid is not None:
            seen = [x for x in limits(lims, SEVEN, t, sid) if x[3] > now]
            if seen:
                counted.setdefault(sid, []).append((t, seen[0][2]))
    for obs in counted.values():
        obs = sorted((x for x in obs if last is None or x[0] > last), key=lambda x: x[0])
        low, j = None, 0
        for t, pct in obs:
            while t - obs[j][0] >= RISE_SPAN:
                low = obs[j][1] if low is None else min(low, obs[j][1])
                j += 1
            if low is not None and pct - low >= RISE_POINTS:
                return NO_WINDOW
    return FIVE_MODE


# ---- The verdict and its texts (design/admission-r1.md §3.3; packet S26 ruling 4) ----
# In S26 the mode is `observe`: the verdict is recorded and answered, and nothing refuses.
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WAIT = "admission: not started. The window has no fresh reading yet; retry in a minute."


def _pct(x: float) -> str:
    return str(int(math.floor(x + 0.5)))


def _local(t: datetime, tz, plus: timedelta = timedelta(0)) -> datetime:
    """t + plus in tz; at datetime's ends, t as it came (fix round 1, F1: never raises)."""
    try:
        return (t + plus).astimezone(tz)
    except (OverflowError, ValueError):
        return t


def _hm(t: datetime, tz, plus: timedelta = timedelta(0)) -> str:
    return _local(t, tz, plus).strftime("%H:%M")


def texts(verdict: str, P=None, resets=None, rise=None, tz=None) -> str:
    """§3.3's text for a verdict, word for word; the reset is local HH:MM (`tz` for tests)."""
    if verdict == "wait":
        return WAIT
    if verdict == "denied":
        day = DAYS[_local(resets, tz).weekday()]
        return (f"admission: not started. The seven-day window is at {_pct(P)}% and resets "
                f"{day} {_hm(resets, tz)}. Spawn nothing more; checkpoint and leave the next "
                "step to the owner.")
    head = (f"admission: not started. The five-hour window is at {_pct(P)}% and resets at "
            f"{_hm(resets, tz)}.")
    if verdict == "not-started":
        return head + " Continue in this thread."
    if verdict == "deferred":
        return (head + f" This spawn projects {_pct(rise)} points, past the ceiling. Do not "
                "retry now. It is deferred: a sitting in this chain is woken when it fits, by "
                f"{_hm(resets, tz, timedelta(minutes=1))} at the latest. Work in this thread "
                "is fine.")
    return ""                                    # admitted, unread and stale carry no text


def _stale_run(rows, rs: list, v: dict, t: datetime):
    """The run a stale verdict admitted: the spawn with its tool_use_id; else, for a resume
    (a verdict of family and type `other`), the run of the helper that the verdict's session
    next resumed within GRACE (its `to`, once known); None while neither has landed."""
    tid = _str(v.get("tool_use_id"))
    r = next((r for r in rs if tid is not None and r["tool_use_id"] == tid), None)
    if r is not None or v.get("family") != "other" or v.get("type") != "other":
        return r
    sent = sorted(((tx, x) for x in rows if x.get("kind") == "resume"
                   and x.get("session") == v.get("session")
                   and (tx := _when(x.get("ts"))) is not None and t <= tx <= t + GRACE),
                  key=lambda x: x[0])            # by time alone: two in one second (fix round 1, F1)
    if not sent:
        return None
    tx, x = sent[0]
    aid = _str(x.get("to"))
    theirs = [r for r in rs if aid is not None and r["agentId"] == aid and r["start"] <= tx]
    return theirs[-1] if theirs else None


def _stale_in_flight(rows, req: dict, since: datetime, now: datetime, seeds: dict) -> bool:
    """Another spawn admitted under a stale reading (verdict `stale` since the window's
    reset) whose run has no done and has not aged out; one with no run counts only within
    GRACE of its verdict (fix round 1, F2)."""
    rs = runs(rows)
    lv = lives(rs)
    mine = _str(req.get("tool_use_id"))
    for v in rows:
        t = _when(v.get("ts"))
        tid = _str(v.get("tool_use_id"))
        if v.get("kind") != "verdict" or v.get("verdict") != "stale" or t is None or t < since:
            continue
        if tid is not None and tid == mine:
            continue
        r = _stale_run(rows, rs, v, t)
        if r is None:
            if now - t <= GRACE:
                return True
            continue
        if r["end"] is None and _minutes(now - r["start"]) <= _life(lv, r["type"], seeds)[1]:
            return True
    return False


def _interactive(rows, sid) -> bool:
    starts = [r for r in rows if r.get("kind") == "start" and r.get("session") == sid]
    return bool(starts) and starts[-1].get("interactive") is True


def _stamp(t: datetime, tz) -> str:
    """A time as band.json writes it: zoned ISO, local (`tz` for tests)."""
    return _local(t, tz).isoformat(timespec="seconds")


def decide(rows, req: dict, sid, now: datetime, settings: dict, tz=None) -> dict:
    """The verdict. On a `five_hour` login, in ruling 4's order: unread (a fresh seven-day at
    its ceiling is denied there, packet S42), stale (or wait), denied, deferred or
    not-started, admitted. On a `none` login: denied at `ceiling_7d`, else admitted, no fit
    and no five-hour line read. `peak` is unrounded; None when no fresh reading projects
    one. `resume_at` is the reset a holder waits for: the five-hour one, the week's on a
    weekly denial or a `none` login, None with neither. Only the lines of the request's
    account count (`scoped`, packet S35)."""
    given = account(req.get("rateLimits"))
    mode = window(rows, _login(_keyed(rows)[1], sid, given), now, settings)
    whole, rows = rows, scoped(rows, sid, given)
    fam = family(req.get("model"), req.get("parentModel"))
    typ = helper_type(req.get("subagentType"), req.get("fork"))
    seeds = settings["seeds"]
    out = {"verdict": "admitted", "mode": settings["mode"], "text": "", "peak": None,
           "P": None, "T": None, "family": fam, "type": typ, "window": mode, "resume_at": None}
    seven = [x for x in readings(rows, SEVEN) + limits(req.get("rateLimits"), SEVEN, now, sid)
             if x[3] > now]
    week = _newest(seven) if seven else None

    def weekly(base: dict) -> dict | None:
        if week is not None and week[2] >= settings["ceiling_7d"]:
            return {**base, "verdict": "denied", "resume_at": _stamp(week[3], tz),
                    "text": texts("denied", week[2], week[3], tz=tz)}
        return None
    if mode == NO_WINDOW:
        return weekly(out) or {**out, "resume_at": _stamp(week[3], tz) if week else None}
    five = readings(rows, FIVE) + limits(req.get("rateLimits"), FIVE, now, sid)
    if not five:
        return weekly(out) or {**out, "verdict": "unread"}
    newest = max(enumerate(five), key=lambda ix: (ix[1][0], ix[0]))[1]
    if newest[3] <= now:
        wait = _stale_in_flight(_gate_lines(whole, rows, sid, given), req, newest[3], now, seeds)
        return {**out, "verdict": "wait" if wait else "stale", "text": texts("wait") if wait else ""}
    p = project(rows, req, sid, now, seeds)
    out.update(peak=p["peak"], P=p["P"], T=p["T"], resume_at=_stamp(p["resets"], tz))
    denied = weekly(out)
    if denied:
        return denied
    if p["peak"] + settings["margin"] > settings["ceiling"]:
        v = "deferred" if _interactive(rows, sid) else "not-started"
        return {**out, "verdict": v, "text": texts(v, p["P"], p["resets"], p["peak"] - p["P"], tz)}
    return out


# ---- `admission admit` (packet S26 ruling 5): one verdict, one line, inside the lock ----
ADMIT_KEYS = ("subagentType", "model", "parentModel", "background", "fork", "tool_use_id",
              "rateLimits", "resume")
ADMIT_CHECKS = {**VALUE_CHECKS, "resume": flag}
VERDICT_KEYS = ("tool_use_id", "verdict", "mode", "peak", "P", "T", "family", "type")


def parse_admit(sid, text_in: str) -> dict:
    """admit's stdin, checked as `record`'s lines are: a bad id, JSON or key is refused (2)."""
    if not isinstance(sid, str) or not _SID.match(sid):
        raise AdmissionError(f"not a session id: {sid!r}"[:120], 2)
    try:
        obj = decode(text_in)
    except Shape as e:
        raise AdmissionError(str(e)[:120], 2) from None
    if not isinstance(obj, dict):
        raise AdmissionError("stdin is not one JSON object", 2)
    unknown = sorted(set(obj) - set(ADMIT_KEYS))
    if unknown:
        raise AdmissionError("admission admit refuses unknown keys: "
                             + ", ".join(key_name(k)[:40] for k in unknown), 2)
    try:
        for k in ADMIT_KEYS:
            ADMIT_CHECKS[k](obj.get(k), k)
    except Shape as e:
        raise AdmissionError(f"admission admit refuses its object: {e}"[:160], 2) from None
    for i, lim in enumerate(obj.get("rateLimits") or []):
        r = lim.get("resetsAt")
        if r is not None and _when(r) is None:           # fix round 1, F1
            raise AdmissionError(f"admission admit refuses rateLimits[{i}].resetsAt: not a "
                                 "zoned ISO time within datetime's range", 2)
    return obj


def _session_config(env, sid: str) -> dict:
    """The session's resolved `session` section; with no resolved file, as on a relay row's ask
    before its child starts, the user layer's window override alone (packet S42 Amendment 1),
    so its verdict and band.json read as a resolved session's; else {} (the defaults)."""
    try:
        d = json.loads((config.state_dir(env) / "sessions" / sid / "resolved.json").read_text())
    except (OSError, ValueError):
        return {"admission": resolver.window_override(env)}
    return d.get("session") if isinstance(d, dict) and isinstance(d.get("session"), dict) else {}


def _round(x, n):
    return None if x is None else round(x, n)


def admit(sid, text_in: str, env, now: datetime | None = None) -> dict:
    """Check stdin, then inside the one lock read the ledger, decide and append one
    `verdict` line; the answer is {verdict, mode, text, peak, window, resume_at}, and `notes`
    when the config left any (an `enforce` read as `observe`); no `band` on any login (packet
    rm-busy-hours R2). It never refuses a spawn."""
    req = parse_admit(sid, text_in)
    now = now or datetime.now(timezone.utc)
    notes: list = []
    settings = rules.admission(_session_config(env, sid), notes)
    d = directory(env)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(d, 0o700)
    fd = _lock(d)
    try:
        os.fchmod(fd, 0o600)
        _rotate(d, now)
        rows = [r for name in (ROTATED, LEDGER) for r in _rows(d / name)]
        v = decide(rows, req, sid, now, settings)
        v = {**v, "peak": _round(v["peak"], 2), "T": _round(v["T"], 1),
             "tool_use_id": req.get("tool_use_id")}
        _append(d, [{"ts": _ts(now), "session": sid, "kind": "verdict",
                     **{k: v[k] for k in VERDICT_KEYS}}])
    finally:
        os.close(fd)
    _write_band(d, now, settings, env)            # packet S54 R6: outside the ledger's lock
    out = {k: v[k] for k in ("verdict", "mode", "text", "peak", "window", "resume_at")}
    return {**out, "notes": notes} if notes else out


# ---- The band (design/admission-r1.md §3.5, §3.6; packet S27b): display only ----
# `band()` is pure; `record` and `admit` rewrite band.json from it after the ledger's lock,
# under band.lock (packet S54 R7), and the module's band and the prompt hook draw `band_line`
# from that file. Nothing decides on it.
BAND = "band.json"
BAND_LOCK = "band.lock"
BAND_PASSES = 3                   # builds one holder runs while the ledger moves under it
WINDOW = timedelta(hours=5)
STALE_S = 120                     # the band's age shows past this, as M1's line does
HELD = ("deferred", "wait")       # the verdicts that held a spawn (in observe: would have)
ROOM_CAP = 99                     # room past this reads 99: a pull forward, not a count (F2)
BAND_MAX = 64 * 1024              # band.json past this, or not a regular file, is no band (F4)
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})\Z")


def _newest(xs: list):
    return max(enumerate(xs), key=lambda ix: (ix[1][0], ix[0]))[1]


def _room(peak: float, each: float, T: float, settings: dict):
    """The largest N ≤ ROOM_CAP with peak + N·each + margin ≤ ceiling, at least 0; None when
    one more spawn adds nothing (under a minute to the reset, or b of 0). Counted up, never
    divided, so no b overflows it (fix round 1, F2)."""
    if T < 1 or not each > 0:
        return None
    n = 0
    while n < ROOM_CAP and peak + (n + 1) * each + settings["margin"] <= settings["ceiling"]:
        n += 1
    return n


# ---- The spend mix (packet S53 rulings 3 to 6, fix round 1): advice from one login's rows ----
# A login's seven-day reading names no model, so each family's part of P7 is estimated from
# the sessions' spend (USD by the mix's prices): `spend` lines (or a reading's `spend`). A
# Fable reset, applied by the owner, gives back only Fable's usage: one session's reading
# falls at least RESET_DROP points with its resetsAt unchanged (F3), and a phase starts. The
# ledger keeps about 58 h, so a login-week's resets, last readings and spend points are
# carried in `mix.json` beside band.json (F2), an input to the pure `mix_state`.
RESET_DROP = 2.0
MAX_DROPS = 8                             # band.json's drops, newest kept
MIX_ORDER = ("fable", "opus", "sonnet", "haiku")
MIX_FILE = "mix.json"
CARRY_SESSIONS, CARRY_DROPS = 64, 128


def _spend_point(r):
    """(ts, session, login key, {family: USD}) of a `spend` line (its `account`) or of a
    reading carrying `spend` (its rateLimits' key); else None."""
    kind = r.get("kind")
    if kind not in ("spend", "reading"):
        return None
    key = _str(r.get("account")) if kind == "spend" else account(r.get("rateLimits"))
    sp, t, s = r.get("spend"), _when(r.get("ts")), _sid(r)
    if t is None or s is None or not isinstance(sp, dict):
        return None
    return t, s, key, {f: x for f in SPEND_KEYS
                       if (x := _real(sp.get(f))) is not None and 0 <= x <= 1e9}


def _spend_at(xs: list, t: datetime, strict: bool) -> dict:
    """A session's newest spend at or before `t` (before, when `strict`); {} with none."""
    best: dict = {}
    for u, sp in xs:
        if u < t or (u == t and not strict):
            best = sp
    return best


def _counted(mine: dict, other: dict, start: datetime, phase, upto=None) -> dict:
    """{family: USD}: each session's spend on this login since the week's `start`, Fable's
    since the `phase`, net of its spend on any other login before (F4), over lines before
    `upto`. Spend is cumulative, so each baseline is the largest of the three."""
    out: dict = {}
    for s, xs in mine.items():
        xs = [x for x in xs if upto is None or x[0] < upto]
        if not xs:
            continue
        week, gone = _spend_at(xs, start, True), _spend_at(other.get(s, []), xs[-1][0], True)
        ph = _spend_at(xs, phase, False) if phase is not None else {}
        for f, x in xs[-1][1].items():
            base = max(week.get(f, 0.0), gone.get(f, 0.0), ph.get(f, 0.0) if f == "fable" else 0.0)
            out[f] = out.get(f, 0.0) + max(0.0, x - base)
    return out


def _points(counted: dict, P7, w=None):
    """points[f] = P7 x w[f] x counted[f] / sum(w x counted), w 1 absent; None with P7 0 or None, or no spend."""
    counted = {f: x * (w or {}).get(f, 1) for f, x in counted.items()}
    total = sum(counted.values())
    if not P7 or total <= 0:
        return None
    return {f: P7 * x / total for f, x in counted.items()}


def _carried(carry, week: datetime):
    """(drops, last {sid: (t, pct)}, spend {sid: [(t, spend)]}) from a login-week's carry;
    empty for another week or any shape it does not read."""
    try:
        if not isinstance(carry, dict) or not _same(_when(carry.get("week")), week):
            raise ValueError
        drops = [d for d in carry.get("drops") or [] if isinstance(d, dict)
                 and _when(d.get("at")) is not None]
        last = {s: (_when(v[0]), float(v[1])) for s, v in (carry.get("last") or {}).items()
                if isinstance(v, list) and len(v) == 2 and _when(v[0]) and _real(v[1]) is not None}
        spend = {s: [(_when(p[0]), {f: float(x) for f, x in p[1].items() if f in SPEND_KEYS
                                    and _real(x) is not None and 0 <= x <= 1e9})
                     for p in v if isinstance(p, list) and len(p) == 2 and _when(p[0])
                     and isinstance(p[1], dict)]
                 for s, v in (carry.get("spend") or {}).items() if isinstance(v, list)}
        return drops, last, spend
    except (ValueError, TypeError, AttributeError, OverflowError):
        return [], {}, {}


def _thin(xs: list, marks: list) -> list:
    """A session's spend points kept across rotation: its newest, and its newest at or before
    each mark (the week's start, each reset), all `_counted` reads."""
    keep = {xs[-1][0]: xs[-1]}
    for mk in marks:
        before = [x for x in xs if x[0] <= mk]
        if before:
            keep[before[-1][0]] = before[-1]
    return [[_ts(t), sp] for t, sp in sorted(keep.values(), key=lambda y: y[0])]


def mix_state(rows, now: datetime, m: dict, tz=None, carry=None, key=None, every=None) -> tuple:
    """(band.json's `mix`, the login-week's new carry) for one login's `rows` at `now` under
    `admission.mix` `m` (rules.mix's). `every`: all the ledger's rows, for spend on other
    logins (F4); `carry`: what `mix.json` kept for this login-week (F2). Pure."""
    every = rows if every is None else every
    key = key or _current(_keyed(rows)[1])
    seven = readings(rows, SEVEN)
    cur = [x for x in seven if x[3] > now]
    week = _newest(cur) if cur else None
    shares, cap = m["shares"], m["fable_cap"]
    rest = sum(v for f, v in shares.items() if f != "fable")
    budgets = {f: cap if f == "fable" else (100 - cap) * v / rest for f, v in shares.items()}
    drops, phase, points, new = [], None, None, None
    if week is not None:
        start = week[3] - timedelta(days=7)
        drops, last, mine = _carried(carry, week[3])
        other: dict = {}
        for r in every:
            p = _spend_point(r)
            if p is not None:
                t, s, k, sp = p
                if key is None or k == key:
                    if (t, sp) not in mine.setdefault(s, []):
                        mine[s].append((t, sp))
                elif k is not None:
                    other.setdefault(s, []).append((t, sp))
        for xs in list(mine.values()) + list(other.values()):
            xs.sort(key=lambda x: x[0])
        seq: dict = {}                    # F3: each session's own readings, in time order
        for x in seven:
            if _same(x[3], week[3]) and x[0] >= start and x[1] is not None:
                seq.setdefault(x[1], []).append((x[0], x[2]))
        for s, (t, pct) in last.items():
            if t >= start and (s not in seq or t < seq[s][0][0]):
                seq.setdefault(s, []).insert(0, (t, pct))
        falls = sorted((b[0], a[0], a[1], b[1]) for xs in seq.values()
                       for a, b in zip(xs, xs[1:]) if a[1] - b[1] >= RESET_DROP)
        times = [_when(d["at"]) for d in drops]
        phase = max(times) if times else None
        for t, t0, hi, lo in falls:       # a newer higher reading than the last reset's: new
            if phase is not None and t0 <= phase:
                continue
            est = _points(_counted(mine, other, start, phase, upto=t), hi, m.get("weights"))
            drops.append({"at": _stamp(t, tz), "from": _round(hi, 2), "to": _round(lo, 2),
                          "fable_est": _round(est.get("fable", 0.0), 2) if est else None})
            phase = t
        points = _points(_counted(mine, other, start, phase), week[2], m.get("weights"))
        keep = sorted(mine, key=lambda s: mine[s][-1][0] if mine[s] else start)[-CARRY_SESSIONS:]
        marks = [start] + [_when(d["at"]) for d in drops]
        new = {"week": _ts(week[3]), "drops": drops[-CARRY_DROPS:],
               "last": {s: [_ts(xs[-1][0]), xs[-1][1]] for s, xs in seq.items() if xs},
               "spend": {s: _thin(mine[s], marks) for s in keep if mine[s]}}
        if len(new["last"]) > CARRY_SESSIONS:
            new["last"] = dict(sorted(new["last"].items(), key=lambda kv: kv[1][0])[-CARRY_SESSIONS:])
    left = max(0, m["resets"] - len(drops))
    nxt, reset = None, False
    if points is not None:
        opened = [f for f in shares if points.get(f, 0.0) < budgets[f]]
        nxt = min(opened, key=lambda f: (points.get(f, 0.0) / shares[f], MIX_ORDER.index(f)),
                  default=None)
        fp = points.get("fable", 0.0)
        reset = "fable" in shares and 0 < fp and fp >= cap - 1 and left > 0      # F7
        points = {f: _round(points.get(f, 0.0), 2)
                  for f in MIX_ORDER if f in shares or f in points}
    until = _when(m.get("until"))
    until = until if until is not None and until > now else None                 # F8
    since = phase or (week[3] - timedelta(days=7) if week is not None else None)
    return {"points": points, "budgets": {f: _round(v, 2) for f, v in budgets.items()},
            "shares": dict(shares), "next": nxt, "reset": reset, "resets_left": left,
            "until": _stamp(until, tz) if until is not None else None,
            "phase": {"n": len(drops), "since": _stamp(since, tz) if since else None,
                      "drops": drops[-MAX_DROPS:]}}, new


def mix(rows, now: datetime, m: dict, tz=None, carry=None, key=None, every=None) -> dict:
    """band.json's `mix` alone: `mix_state`'s first part."""
    return mix_state(rows, now, m, tz, carry, key, every)[0]


def _with_mix(entry: dict, rows, now: datetime, settings: dict, tz, key=None) -> dict:
    """`entry` with `mix` when the settings carry one; else `entry` itself, unchanged. The
    login-week's new carry goes into settings' `mix_out` when a writer passed one."""
    m = settings.get("mix")
    if not isinstance(m, dict):
        return entry
    key = key or _current(_keyed(rows)[1])
    carry = settings.get("mix_carry")
    mx, new = mix_state(rows, now, m, tz, carry.get(key) if isinstance(carry, dict) else None,
                        key, settings.get("mix_rows"))
    out = settings.get("mix_out")
    if isinstance(out, dict) and key and new is not None:
        out[key] = new
    return {**entry, "mix": mx}


def _user_mix(env):
    """The user layer's `admission.mix` as it binds (F5); None when off; never raises."""
    try:
        return rules.mix(resolver.user_mix(env))
    except Exception:  # noqa: BLE001 - the mix is advice
        return None


def _load_carry(d: Path) -> dict:
    try:
        p = d / MIX_FILE
        if not stat.S_ISREG(os.lstat(p).st_mode) or os.lstat(p).st_size > BAND_MAX:
            return {}
        c = json.loads(p.read_text())
    except (OSError, ValueError, RecursionError):
        return {}
    return c if isinstance(c, dict) else {}


def _save_carry(d: Path, old: dict, out: dict, now: datetime) -> None:
    """mix.json: each login-week's carry, the week not past, MAX_ACCOUNTS newest, atomic and
    0600, at most BAND_MAX bytes: past it the weeks go until it fits (NICE n20), the
    other logins' first, oldest first, then this call's own (`out`), so the current login's
    carry is the last to go (round 1's F1); a last week past it alone is not written."""
    c = {**old, **out}
    keep = sorted((k for k, v in c.items() if isinstance(v, dict)
                   and (w := _when(v.get("week"))) is not None and w > now),
                  key=lambda k: c[k]["week"])[-MAX_ACCOUNTS:]
    drop = iter(sorted(keep, key=lambda k: k in out))    # stable: oldest first in each
    while True:
        text = json.dumps({k: c[k] for k in keep}, allow_nan=False) + "\n"
        if len(text) <= BAND_MAX:
            store.write_private(d / MIX_FILE, text)
            return
        if len(keep) <= 1:
            return
        gone = next(drop)
        keep = [k for k in keep if k != gone]


def _band_none(rows, now: datetime, settings: dict, tz, out: dict) -> dict:
    """A `none` login's entry (packet S42): the week's reading and reset, its time
    (`week_read_at`, as `band` writes it: row s4-statusline-idle-week R1), and the helpers in
    flight; no fit, no project, no five-hour line read, so no `read_at` or `read_keyed`. No
    `demand`: the schedule is gone (packet rm-busy-hours R1); a band.json an older version
    wrote with one still reads."""
    seven = [x for x in readings(rows, SEVEN) if x[3] > now]
    week = _newest(seven) if seven else None
    reset = _stamp(week[3], tz) if week else None
    rs = runs(rows)
    running = sum(1 for _ in _in_flight(rs, lives(rs), now, settings["seeds"]))
    entry = {"P": None, "peak": None, "room": None, "P7": _round(week[2], 2) if week else None,
             "ceiling_7d": settings["ceiling_7d"], "resetsAt": reset, "until": reset,
             "bound": SEVEN, "running": running,
             "week_read_at": math.floor(week[0].timestamp()) if week else None, **out}
    return entry


def band(rows, now: datetime, settings: dict, tz=None, key=None, mode=None) -> dict:
    """{P, peak, ceiling, resetsAt, until, bound, running, room, deferred, P7, week_resets,
    read_at, read_keyed, week_read_at, mode, at, window, slot}, for `key` (else the rows' current login) at `mode` (else `window`'s reading):
    the newest five-hour reading not past its reset (resetsAt, where a meter wait wakes) and
    its peak with no new spawn, the reset its background term runs to (`horizon`'s: until,
    named by bound; fix round F3), the helpers in flight, the room for spawns of the
    parent's family (each costed over the five-hour window), the held verdicts since the
    window's start, the seven-day reading and its own reset (`week_resets`, packet pl2 R3:
    the line closes with it; null with no seven-day reading ahead); with no such reading, `_band_none`'s week
    under this `window` (packet S51: P, peak and room None, P7, `week_read_at` and the week's reset kept),
    as on a `none` login. The times are local (`tz` for tests), so every
    reader draws the same HH:MM; `read_at` and `week_read_at` alone are UTC epoch seconds (row hb1 L8, L14);
    `read_keyed` says whether the row of the reading behind `read_at` carried `key`'s
    seven-day reset (L17, L21)."""
    key = key or _current(_keyed(rows)[1])
    mode = mode or window(rows, key, now, settings)
    out = {"mode": settings["mode"], "at": _ts(now), "window": mode, "slot": slot(key)}
    if mode == NO_WINDOW:
        return _with_mix(_band_none(rows, now, settings, tz, out), rows, now, settings, tz, key)
    reads = readings(rows, FIVE)
    # row hb1 L21: each reading beside its own row's key, so the pick below names its own row
    fresh = [x for x in readings(rows, FIVE, keys=True) if x[3] > now]
    if not fresh:                      # a new login's week before its first five-hour (S51)
        return _with_mix(_band_none(rows, now, settings, tz, out), rows, now, settings, tz, key)
    read, _, P, resets, rkey = _newest(fresh)
    # row hb1 L17, L21: the newest five-hour reading's own row carried the login's seven-day
    # reset; one without it (a login with no week, after a switch inside one session) is no
    # other's figure, even where a keyed reading shares its whole second
    seeds = settings["seeds"]
    seven = readings(rows, SEVEN)
    T, until, bound = horizon(resets, seven, now)
    T5 = max(0.0, _minutes(resets - now))
    rise, f, lv, running = _rise(rows, reads, now, T, seeds, set(), T5)
    spawns = sorted(((t, r) for r in rows if r.get("kind") == "spawn"
                     and (t := _when(r.get("ts"))) is not None),
                    key=lambda x: x[0])            # by time alone: two in one second (fix round 1, F1)
    last = spawns[-1][1] if spawns else {}
    fam = family(last.get("parentModel"), None)
    fam = "opus" if fam == "other" else fam
    typ = helper_type(last.get("subagentType"), last.get("fork")) if last else "other"
    each = f["b"].get(fam, seeds["b"]["other"]) * min(T5, _life(lv, typ, seeds)[0])
    held = sum(1 for r in rows if r.get("kind") == "verdict" and r.get("verdict") in HELD
               and (t := _when(r.get("ts"))) is not None and resets - WINDOW <= t <= now)
    seven = [x for x in seven if x[3] > now]
    return _with_mix({"P": _round(P, 2), "peak": _round(P + rise, 2), "ceiling": settings["ceiling"],
            "resetsAt": _local(resets, tz).isoformat(timespec="seconds"),
            "until": _local(until, tz).isoformat(timespec="seconds"), "bound": bound,
            "running": running, "room": _room(P + rise, each, T5, settings), "deferred": held,
            "P7": _round(_newest(seven)[2], 2) if seven else None,
            "week_resets": _stamp(_newest(seven)[3], tz) if seven else None,
            # row hb1 L7 (a), L8: the newest five-hour reading's time, whole UTC epoch seconds,
            # which the harness's status line compares with its own sighting of a figure
            "read_at": math.floor(read.timestamp()),
            "read_keyed": bool(key) and rkey == key,
            # row hb1 L14: the newest reading with a seven-day part, which gates the week's
            # figure as read_at gates the five-hour one; null with no such reading ahead
            "week_read_at": math.floor(_newest(seven)[0].timestamp()) if seven else None, **out},
                     rows, now, settings, tz, key)


def _session_map(of: dict, keys) -> dict:
    """band.json's `sessions` {sid: key}: the MAX_SESSIONS newest sessions whose login is
    among `keys`, by their newest keyed reading."""
    sids = sorted((s for s in of if of[s][1] in keys), key=lambda s: of[s][0],
                  reverse=True)[:MAX_SESSIONS]
    return {s: of[s][1] for s in sorted(sids)}


def bands(rows, now: datetime, settings: dict, tz=None) -> dict:
    """band.json's object (packet S35 ruling 4): `band()` over every line, as before; with
    two or more account keys among the keyed readings (packet S51: not only the sessions'
    newest), or any `none` one (packet S42), also `accounts` {key: `band()`
    over its lines} for the MAX_ACCOUNTS newest, and the top level is the current login's
    entry. Every band carries `sessions` {sid: key} for the MAX_SESSIONS newest sessions of
    those logins (row hb1 L16: the single-login band too, so the status line fills only a
    session the map names); a session with no keyed reading is in no map."""
    if isinstance(settings.get("mix"), dict) and "mix_rows" not in settings:
        settings = {**settings, "mix_rows": rows}          # spend on every login (S53 F4)
    own, of = _keyed(rows)
    newest: dict = {}
    for r, k in zip(rows, own):        # every keyed reading's: a session that changed login
        if k is not None:              # keeps the old login's entry (packet S51)
            t = _when(r.get("ts"))
            newest[k] = max(t, newest.get(k, t))
    modes = {k: window(rows, k, now, settings) for k in newest}
    if len(newest) < 2 and NO_WINDOW not in modes.values():
        # row hb1 L11: a session with readings and no keyed one is a login of its own, so
        # beside a keyed login its lines never make the top level's figure or read_at
        alone = {s for r in rows if r.get("kind") == "reading" and (s := _sid(r)) is not None
                 and s not in of} if newest else set()
        one = band([r for r in rows if _sid(r) not in alone] if alone else rows,
                   now, settings, tz)
        return {**one, "sessions": _session_map(of, newest)}
    current = _current(of)
    keep = sorted(newest, key=lambda k: (k == current, newest[k]), reverse=True)[:MAX_ACCOUNTS]
    split = _split(rows, own, of)
    accounts = {k: band(split.get(k, []), now, settings, tz, key=k, mode=modes[k])
                for k in sorted(keep)}
    return {**accounts[current], "accounts": accounts, "sessions": _session_map(of, accounts)}


def session_band(b, sid):
    """The band `sid` draws (packet S35 ruling 5): band.json's `accounts[sessions[sid]]`
    when both are there and it is an object; else `b` itself, the top level (or None)."""
    if not isinstance(b, dict) or not isinstance(sid, str):
        return b
    of, accounts = b.get("sessions"), b.get("accounts")
    k = of.get(sid) if isinstance(of, dict) else None
    a = accounts.get(k) if isinstance(accounts, dict) and isinstance(k, str) else None
    return a if isinstance(a, dict) else b


def _ledger_mark(d: Path):
    """ledger.jsonl's (st_ino, st_size), None when absent: an append grows it, a rotation
    replaces it."""
    try:
        st = os.stat(d / LEDGER)
    except OSError:
        return None
    return (st.st_ino, st.st_size)


def _build_band(d: Path, now: datetime, settings: dict, env=None) -> None:
    rows = [r for name in (ROTATED, LEDGER) for r in _rows(d / name)]
    mx = _user_mix(env) if env is not None else None       # F5: the user layer's, each write
    if mx:
        settings = {**settings, "mix": mx, "mix_carry": _load_carry(d), "mix_out": {}}
    out = bands(rows, now, settings)
    sub = subs(rows, now, settings["seeds"])        # packet al15c-band-words: each session's
    if sub:
        out = {**out, "subs": sub}
    store.write_private(d / BAND, json.dumps(out, allow_nan=False) + "\n")
    if mx:
        try:
            _save_carry(d, settings["mix_carry"], settings["mix_out"], now)
        except Exception:  # noqa: BLE001 - the carry is advice
            pass


def _write_band(d: Path, now: datetime, settings: dict, env=None) -> None:
    """band.json (and mix.json) from the whole ledger, after the caller's ledger lock, under
    `band.lock` taken without waiting (packet S54 R7): held, another build is running and
    this returns silently. The holder marks the ledger, builds, closes the lock, and goes
    round while the mark moved, at most BAND_PASSES builds: closing before the second mark,
    every line appended meanwhile (whose own call met the lock held) and a rotation under the
    read meet a build that read them. At the cap the band may trail: it is display. Atomic
    and 0600 through the private writer. A failure leaves the last band and says so on one
    stderr line: it is display, never the record (fix round 1, F1)."""
    try:
        for _ in range(BAND_PASSES):
            fd = os.open(d / BAND_LOCK, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                os.fchmod(fd, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return                          # the holder goes round for this line
                mark = _ledger_mark(d)
                _build_band(d, now, settings, env)
            finally:
                os.close(fd)
            if _ledger_mark(d) == mark:
                return
    except Exception as e:  # noqa: BLE001 - the band never fails a record or a verdict
        why = " ".join(f"{type(e).__name__}: {e}".split())[:200]
        print(f"admission: band.json not written ({why}); the ledger line is kept", file=sys.stderr)


def read_band(env):
    """band.json as a dict; None when absent, unreadable, not one object, or not a regular
    file of at most BAND_MAX bytes: opened non-blocking, so a FIFO there never hangs a hook
    (fix round 1, F4)."""
    try:
        fd = os.open(directory(env) / BAND, os.O_RDONLY | os.O_NONBLOCK)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > BAND_MAX:
                return None
            data = store.read_up_to(fd, BAND_MAX + 1)
        finally:
            os.close(fd)
        if len(data) > BAND_MAX:
            return None
        b = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError):      # deep nesting fits under BAND_MAX
        return None
    return b if isinstance(b, dict) else None


def _wall(v):
    """A band time: (HH, MM as written, the instant) for a strict zoned ISO string."""
    m = _ISO.match(v) if isinstance(v, str) else None
    t = _when(v) if m else None
    return (m.group(1), m.group(2), t) if t is not None else None


def _count(n: float, one: str, many: str) -> str:
    return f"{_pct(n)} {one if _pct(n) == '1' else many}"


def ceiling_word(c) -> str:
    """The ceiling as the line drew it until pl2 (R1: `status` says it now): a whole number
    bare, else its repr."""
    c = float(c)
    return str(int(c)) if c == int(c) else repr(c)


def clip(line: str, columns: int) -> str:
    return line if columns <= 0 or len(line) <= columns else line[:max(1, columns - 1)] + "…"


# Fixed English names, by `datetime.weekday()`: no locale reaches the line.
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _weekday(v: str) -> str:
    """The weekday of a stamp `_wall` took, from its own date digits: no system zone."""
    return _WEEKDAYS[datetime(int(v[:4]), int(v[5:7]), int(v[8:10])).weekday()]


def _line_end(b: dict, now: datetime) -> list:
    """The line's last part: the age past STALE_S. No mode's word (packet pl1 R1): `status`
    says the mode."""
    parts = []
    a = _wall(b.get("at"))
    age = math.floor((now - a[2]).total_seconds()) if a is not None else None
    if age is not None and age > STALE_S:
        parts.append(f"{age}s old")
    return parts


def draws_week(b) -> bool:
    """Does `band_line` draw this entry by `_line_none`, the line that carried the band until
    pl1: a `none` entry, or a `five_hour` one with no five-hour figure and no ceiling (packet
    S51, `5h no reading`)? `status --json` shows `band: {window}` for exactly these (pl1 review 1,
    F1; packet rm-busy-hours R3: no schedule words)."""
    if not isinstance(b, dict):
        return False
    return b.get("window") == NO_WINDOW or (
        b.get("window") == "five_hour" and _real(b.get("P")) is None
        and _real(b.get("ceiling")) is None)


def mix_status(mx, now: datetime | None = None) -> str | None:
    """`status`'s mix line (packet pl1 R3): `mix: fable 31/50 · opus 10/50 · next opus ·
    resets 2 by Ddd HH:MM`, a part a family of the shares, then `next <family>` (or `reset
    now`), then the resets with ` by Ddd HH:MM` while `until` is ahead; `mix: no reading`
    with no points; None with no mix (mix off). The words the prompt line drew until pl1."""
    if not isinstance(mx, dict):
        return None
    pts, bud = mx.get("points"), mx.get("budgets")
    if not isinstance(pts, dict) or not isinstance(bud, dict):
        return "mix: no reading"
    out = [f"{f} {_pct(_real(pts.get(f)) or 0.0)}/{_pct(_real(bud.get(f)))}"
           for f in MIX_ORDER if _real(bud.get(f)) is not None]
    nxt = mx.get("next")
    out.append("reset now" if mx.get("reset") is True
               else f"next {nxt if isinstance(nxt, str) and nxt in MIX_ORDER else 'none'}")
    tail = _mix_resets(mx, now)
    return "mix: " + " · ".join(out + ([tail] if tail else []))


def _mix_resets(mx: dict, now: datetime | None, line: bool = False) -> str:
    """`resets 2` with ` by Ddd HH:MM` while `until` is ahead; "" with neither. On the line
    (`line`, packet pl2 R2) a count drawn under 1 is nothing, its `by` included; `status`'s
    `mix:` line keeps it at any value."""
    left, u = _real(mx.get("resets_left")), _wall(mx.get("until"))
    if line and left is not None and int(_pct(left)) < 1:
        return ""
    tail = f"resets {_pct(left)}" if left is not None else ""
    if u is not None and (now is None or u[2] > now):
        tail = f"{tail} by {_weekday(mx['until'])} {u[0]}:{u[1]}".strip()
    return tail


def _mix_part(mx, now: datetime | None = None) -> list:
    """The mix's parts on the line, after the 7d part (packet S53 ruling 6, as pl1 R1 left
    it): `reset now` while the mix says so, then `resets 2` with ` by Ddd HH:MM` while
    `until` is ahead, a count under 1 drawn as nothing (packet pl2 R2); [] with no mix (mix
    off) or no points. The shares, `next <family>` and
    `mix no reading` left the line for `status` (`mix_status`)."""
    if not isinstance(mx, dict):
        return []
    if not isinstance(mx.get("points"), dict) or not isinstance(mx.get("budgets"), dict):
        return []
    tail = _mix_resets(mx, now, line=True)
    return (["reset now"] if mx.get("reset") is True else []) + ([tail] if tail else [])


def week_left(t: datetime, now: datetime) -> str:
    """The time left to the week's reset (packet pl2 R3): `(5d4h)` from a day up, whole days
    and whole hours; under a day the five-hour reset's own form, `(4h30)`; never below
    `(0h00)`. Whole minutes, floored, as the five-hour reset's countdown."""
    n = max(0, math.floor((t - now).total_seconds() / 60))
    return f"({n // 1440}d{n % 1440 // 60}h)" if n >= 1440 else f"({n // 60}h{n % 60:02d})"


def _week_part(v, now: datetime):
    """`week resets Ddd HH:MM (NdHh)` from a stamp `_wall` takes; None otherwise."""
    w = _wall(v)
    return None if w is None else f"week resets {_weekday(v)} {w[0]}:{w[1]} {week_left(w[2], now)}"


def _line_none(b: dict, now: datetime, head: str = "no 5h window", lane=None, sub=None) -> list:
    """A `none` entry's parts (packet S43): `no 5h window · 7d P7% · resets N · week resets
    Ddd HH:MM (NdHh) · n helpers`, each left out with no figure (the time left, packet pl2
    R3); `until` first, else `resetsAt`,
    both the week's; the band (packet S44) is `status`'s since pl1. No countdown,
    ceiling, room or deferred. `head` is `5h no reading` on a five-hour login's week
    (packet S51). Packet al15c-band-words: `sub N` in the helpers' place when `sub` is given."""
    parts = [head]
    p7, running = _real(b.get("P7")), _real(b.get("running"))
    if p7 is not None:
        parts.append(f"7d {_pct(p7)}%")
    parts += _mix_part(b.get("mix"), now)
    for v in (b.get("until"), b.get("resetsAt")):
        part = _week_part(v, now)
        if part is not None:
            parts.append(part)
            break
    if sub is not None:                         # packet al15c-band-words B1: this session's
        parts.append(f"sub {sub}")
    elif running is not None:                   # the band's word left (pl1 R1): `status`
        parts.append(_count(running, "helper", "helpers"))
    if lane:                                    # packet al5-band: after the helpers
        parts.append(lane)
    return parts + _line_end(b, now)


# ---- The API lane's running agents of this session (packet al5-band) ----
# The other plugin's live records, read as files: no process, no import. The owner's band
# shows them; the prompt hook's line is the model's and leaves them out (R6), since the
# lane's own hook tells the model. The Mod's apiPart and apiRecords are the twins.
API_SCHEMA = "agentik.api.live/1"
API_BEAT_S = 30                     # a record counts while its beat is this near now
API_FILES = 16                      # the records read, by name
API_MAX = 64 * 1024                 # bytes a record may hold
_API_TYPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_API_BEAT = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?Z\Z",
                       re.ASCII)       # fix 1 R2: ASCII digits alone, as the Mod's \d


def api_folder(sid, home=None) -> Path | None:
    """`<home>/.local/state/agentik-agents/api/live/<sid>`, the home the account's own from
    the password database (never HOME or XDG_STATE_HOME: the lane writes there by that
    rule); None for an id `_SID` refuses, and None, never a raise, where the database has no
    entry for the account or the home it names is not absolute (fix 1 R1: the band never
    fails for the lane's sake)."""
    if not isinstance(sid, str) or not _SID.match(sid):
        return None
    if home is None:
        try:
            import pwd
            home = pwd.getpwuid(os.getuid()).pw_dir
        except (ImportError, KeyError, OSError):
            return None
    if not isinstance(home, (str, os.PathLike)) or not os.path.isabs(home):
        return None
    return Path(home, ".local", "state", "agentik-agents", "api", "live", sid)


def api_records(folder) -> list:
    """The texts of the first API_FILES `.json` regular files of at most API_MAX bytes in
    `folder`, by name, opened non-blocking and never through a link, so a FIFO or a link
    there is no record and never hangs; [] for a folder that cannot be read."""
    try:
        with os.scandir(folder) as it:
            names = sorted(e.name for e in it
                           if e.name.endswith(".json") and e.is_file(follow_symlinks=False)
                           and e.stat(follow_symlinks=False).st_size <= API_MAX)
    except (OSError, TypeError, ValueError):
        return []
    out = []
    for name in names[:API_FILES]:
        try:
            fd = os.open(os.path.join(folder, name), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_size > API_MAX:
                    continue
                data = store.read_up_to(fd, API_MAX + 1)
            finally:
                os.close(fd)
            if len(data) <= API_MAX:
                out.append(data.decode("utf-8"))
        except (OSError, ValueError):
            continue
    return out


def _api_beat_ms(v):
    """A beat, UTC with `Z`, as whole milliseconds since the epoch; None otherwise."""
    m = _API_BEAT.match(v) if isinstance(v, str) else None
    if m is None:
        return None
    try:
        t = datetime(*(int(x) for x in m.groups()[:6]), tzinfo=timezone.utc)
    except ValueError:
        return None
    frac = (m.group(7) or "0")[:3].ljust(3, "0")
    return (t - _EPOCH) // timedelta(milliseconds=1) + int(frac)


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _api_no_constant(name):
    """fix 1 R2: `NaN`, `Infinity` and `-Infinity` are no JSON, and the Mod's JSON.parse
    refuses them, so a record that holds one counts nothing here too."""
    raise ValueError(f"not JSON: {name}")


def api_part(texts, now: datetime, spend=None) -> str | None:
    """`api 3` from the live records' texts: a record counts when its schema is API_SCHEMA,
    its `ended` is present and null and its beat is within API_BEAT_S of now; its agents are
    the entries of `running` with a type; records are summed. None when nothing counts. The
    kinds left the band with packet al15c-band-words B2: `agents status` lists them. Packet
    sb1-band-dollars: `spend`, spend.json's text, adds `spend_part` after the count
    (`api 3 · $3.40 today`), and stands alone as `api · $3.40 today` with none counting."""
    dollars = spend_part(spend, now) if spend is not None else None
    n = _api_count(texts, now)
    if dollars:
        return f"api {n} · {dollars}" if n else f"api · {dollars}"
    return f"api {n}" if n else None


def _api_count(texts, now: datetime) -> int:
    now_ms = (now - _EPOCH) // timedelta(milliseconds=1)
    by: dict = {}
    for text in texts or []:
        try:
            r = json.loads(text, parse_constant=_api_no_constant)
        except (ValueError, RecursionError, TypeError):
            continue
        if not isinstance(r, dict) or r.get("schema") != API_SCHEMA or "ended" not in r \
                or r["ended"] is not None or not isinstance(r.get("running"), list):
            continue
        beat = _api_beat_ms(r.get("beat"))
        if beat is None or abs(now_ms - beat) > API_BEAT_S * 1000:
            continue
        for a in r["running"]:
            typ = a.get("type") if isinstance(a, dict) else None
            if isinstance(typ, str) and _API_TYPE.match(typ):
                by[typ] = by.get(typ, 0) + 1
    return sum(by.values())


# ---- The API lane's dollars today (packet sb1-band-dollars) ----
# `<state>/spend.json`, the lane's day and month sums, written at each reserve and settle; its
# report.band is the reference text. The Mod's spendPart and apiSpend are the twins.
SPEND_SCHEMA = "agentik.api.spend/1"
SPEND_NAME = "spend.json"
SPEND_MAX = 4096                    # bytes the file may hold; the writer's is under 300
_USD_SHOWN = 1e21                   # past it JavaScript's toFixed prints no digits


# The Mod's apiSpend regex (session.ts): an absolute `<state>/live/<session>`, one trailing slash.
_LIVE_STATE = re.compile(r"(/.*)/live/[^/]+/?")


def api_spend(live) -> str | None:
    """spend.json's text from the lane's state folder, the live folder's grandparent
    (`<state>/live/<session>`, at most one trailing slash, as the Mod's `apiSpend` reads it):
    a regular file of at most SPEND_MAX bytes, opened non-blocking and never through a link;
    None for anything else, a path not under `live/` among them, never a raise."""
    try:
        m = _LIVE_STATE.fullmatch(os.fspath(live))
    except (TypeError, ValueError):
        return None
    if m is None:
        return None
    try:
        fd = os.open(f"{m.group(1)}/{SPEND_NAME}",
                     os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except (OSError, TypeError, ValueError):
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > SPEND_MAX:
            return None
        data = store.read_up_to(fd, SPEND_MAX + 1)
        return data.decode("utf-8") if len(data) <= SPEND_MAX else None
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)


def _spend_num(v):
    """A JSON number as the Mod's JSON.parse gives it: a float, an integer too big for one
    infinite; None for anything else, a bool included."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        return float(v)
    except OverflowError:
        return math.inf if v > 0 else -math.inf


def spend_part(text, now: datetime) -> str | None:
    """`$3.40 today` from spend.json's text where its `day` is now's UTC date and `day_usd`
    is above zero, then ` · month over pace` where its `month` is now's, `max_month_usd` is
    above zero and `month_usd` passes the key times the share of the month gone, rounded to
    six places, by 1e-9: the lane's report.band. None otherwise, and for a text that is not
    such a record, a `day_usd` not finite or at 1e21 or past it; never a raise."""
    try:
        r = json.loads(text, parse_constant=_api_no_constant)
    except (ValueError, RecursionError, TypeError):
        return None
    if not isinstance(r, dict) or r.get("schema") != SPEND_SCHEMA:
        return None
    now = now.astimezone(timezone.utc)
    usd = _spend_num(r.get("day_usd"))
    if r.get("day") != f"{now.year:04d}-{now.month:02d}-{now.day:02d}" or usd is None \
            or not 0 < usd < _USD_SHOWN:
        return None
    out = "$%.2f today" % usd
    key = _spend_num(r.get("max_month_usd"))
    if key is not None and key > 0 and r.get("month") == f"{now.year:04d}-{now.month:02d}":
        days = (datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=timezone.utc)
                - datetime(now.year, now.month, 1, tzinfo=timezone.utc)).days
        gone = (now.day - 1) * 86400 + now.hour * 3600 + now.minute * 60 + now.second
        pace = round(key * (gone / float(days * 86400)), 6)
        if (_spend_num(r.get("month_usd")) or 0.0) > pace + 1e-9:
            out += " · month over pace"
    return out


# ---- This session's helpers in flight, the band's `sub N` (packet al15c-band-words) ----
SUBS_MAX = 64                       # sessions band.json's `subs` names, by id


def subs(rows, now: datetime, seeds: dict) -> dict:
    """{session: n}, each session's helpers in flight by `running`'s own rule (`_in_flight`:
    no done, not aged out) over every line, a run matched to its session by its spawn line's
    `agentId` or `tool_use_id`; a session with none is left out, at most SUBS_MAX by id. Pure.
    sw12a, n552: a resume's run is matched first to its resume line's own `session`, so one
    whose spawn left the ledger, or whose `to` is not the spawn's agentId, is counted too."""
    of: dict = {}
    sent: dict = {}
    for r in rows:
        k, sid = r.get("kind"), r.get("session")
        if not (isinstance(sid, str) and sid):
            continue
        if k == "spawn":
            for key in (_str(r.get("agentId")), _str(r.get("tool_use_id"))):
                if key:
                    of.setdefault(key, sid)
        elif k == "resume" and (t := _when(r.get("ts"))) is not None and _str(r.get("to")):
            sent.setdefault((t, _str(r.get("to"))), sid)     # `runs`' start and agentId
    rs = runs(rows)
    n: dict = {}
    for r, _, _ in _in_flight(rs, lives(rs), now, seeds):
        sid = (sent.get((r["start"], r["agentId"])) if r["tool_use_id"] is None else None) \
            or of.get(r["agentId"] or "") or of.get(r["tool_use_id"] or "")
        if sid:
            n[sid] = n.get(sid, 0) + 1
    return {k: n[k] for k in sorted(n)[:SUBS_MAX]}


def sub_count(b, sid) -> int:
    """band.json's `subs[sid]`, the band's `sub N`; 0 where the map, the key or a whole number
    at or above 0 is missing (B4: what cannot be read draws 0, never a failure). The Mod's
    subCount is its twin."""
    of = b.get("subs") if isinstance(b, dict) else None
    n = of.get(sid) if isinstance(of, dict) and isinstance(sid, str) else None
    if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) \
            or n < 0 or n != int(n):
        return 0
    return int(n)


def band_line(b: dict, now: datetime | None = None, columns: int = 0,
              api=None, sub=None, spend=None) -> str:
    """§3.5's line from band.json: `5h P% → peak% · resets HH:MM (h:mm) · helpers n/m ·
    d deferred · 7d P7%`, the mix's parts, `week resets Ddd HH:MM (NdHh)` from
    `week_resets`, then the age past 120 s (no mode's word since pl1). A part with no
    figure is left out; `week resets HH:MM (h:mm), 5h HH:MM` in the reset's slot when the
    seven-day reset bounds the background term (`until`), and then no week part at the end.
    Packet pl2: no ceiling (`status` says it); `helpers n/m`, n running of n plus the room,
    `n helpers` with no room; a deferred or resets count drawn under 1 is left out. An entry whose `window` is the
    string `none` draws `_line_none` instead, as does a `five_hour` one with no five-hour
    figure and no ceiling, under `5h no reading` (packet S51). Packet al5-band: `api`, the
    lane's live records' texts, draws `api_part` after the helpers part, or where it would
    stand; with none counting the line is as before. Packet al15c-band-words: `sub`, this
    session's helpers in flight (`sub_count`), draws `sub N` in the helpers part's place, the
    owner's band's form; with none given (the prompt hook's line, the model's) the login's
    `helpers n/m` stands. Packet sb1-band-dollars: `spend`, spend.json's text, adds the
    lane's dollars today to the api part (`api_part`). admissionLine is its twin."""
    now = now or datetime.now(timezone.utc)
    lane = api_part(api, now, spend) if api or spend is not None else None
    if b.get("window") == "none":
        return clip(" · ".join(_line_none(b, now, lane=lane, sub=sub)), columns)
    P, peak, c = _real(b.get("P")), _real(b.get("peak")), _real(b.get("ceiling"))
    if b.get("window") == "five_hour" and P is None and c is None:
        return clip(" · ".join(_line_none(b, now, "5h no reading", lane, sub)), columns)
    parts = ["5h no reading" if P is None
             else f"5h {_pct(P)}%" + (f" → {_pct(peak)}%" if peak is not None else "")]
    w, u = _wall(b.get("resetsAt")), _wall(b.get("until"))

    def left(x) -> str:
        n = max(0, math.floor((x[2] - now).total_seconds() / 60))
        return f"({n // 60}h{n % 60:02d})"
    slotted = b.get("bound") == SEVEN and u is not None
    if slotted:
        parts.append(f"week resets {u[0]}:{u[1]} {left(u)}"
                     + (f", 5h {w[0]}:{w[1]}" if w is not None else ""))
    elif w is not None:
        parts.append(f"resets {w[0]}:{w[1]} {left(w)}")
    running, room = _real(b.get("running")), _real(b.get("room"))
    if sub is not None:                     # packet al15c-band-words B1, B3
        parts.append(f"sub {sub}")
    elif running is not None and room is not None:
        parts.append(f"helpers {_pct(running)}/{int(_pct(running)) + int(_pct(room))}")
    elif running is not None:
        parts.append(_count(running, "helper", "helpers"))
    if lane:
        parts.append(lane)
    d, p7 = _real(b.get("deferred")), _real(b.get("P7"))
    if d is not None and int(_pct(d)) >= 1:
        parts.append(f"{_pct(d)} deferred")
    if p7 is not None:
        parts.append(f"7d {_pct(p7)}%")
    parts += _mix_part(b.get("mix"), now)
    week = None if slotted else _week_part(b.get("week_resets"), now)
    return clip(" · ".join(parts + ([week] if week else []) + _line_end(b, now)), columns)


# ---- `report`'s window use (design/admission-r1.md §3.6; packet S27b ruling 5) ----
# The target is a floor on use: each five-hour window seen is `held` when a spawn waited in
# it (in observe: would have), else `idle`; a last reading under 90 is marked, never hidden.
FLOOR_PCT = 90


def windows(rows) -> list:
    """One {resetsAt, last, held} per five-hour window in the rows, by resetsAt: its newest
    reading's percentUsed, and whether a `deferred` or `wait` verdict fell inside it, before
    its resetsAt (a verdict at a reset is the next window's)."""
    found: list = []
    for t, _, pct, resets in readings(rows, FIVE):
        w = next((w for w in found if _same(w["resetsAt"], resets)), None)
        if w is None:
            found.append({"resetsAt": resets, "last": pct, "at": t})
        elif t >= w["at"]:
            w.update(last=pct, at=t)
    ws = sorted(found, key=lambda w: w["resetsAt"])
    held = set()                      # each verdict in one window: the earliest whose half-open
    for r in rows:                    # [resetsAt − 5h, resetsAt) holds it (fix round 1, F5)
        t = _when(r.get("ts")) if r.get("kind") == "verdict" and r.get("verdict") in HELD else None
        i = next((i for i, w in enumerate(ws) if t is not None
                  and w["resetsAt"] - WINDOW <= t < w["resetsAt"]), None)
        if i is not None:
            held.add(i)
    return [{"resetsAt": w["resetsAt"], "last": w["last"], "held": i in held}
            for i, w in enumerate(ws)]


def report(env, tz=None) -> str:
    """`report`'s admission section: a row per window, or `admission: no ledger`; then, only
    where the ledger holds a `back` line that counts (packet nw4b R8), a hand-back's cost by
    kind (`back_report`)."""
    d = directory(env)
    if not any((d / name).exists() for name in (ROTATED, LEDGER)):
        return "admission: no ledger"
    rows = [r for name in (ROTATED, LEDGER) for r in _rows(d / name)]
    ws = windows(rows)
    if not ws:
        out = ["admission: no five-hour reading"]
    else:
        out = ["admission: five-hour windows"]
        for w in ws:
            row = (f"  {_local(w['resetsAt'], tz).strftime('%Y-%m-%d %H:%M')}  {_pct(w['last'])}%  "
                   + ("held" if w["held"] else "idle"))
            out.append(row + ("  under 90" if w["last"] < FLOOR_PCT else ""))
    return "\n".join(out + back_report(rows))


def back_report(rows) -> list:
    """Packet nw4b R8: `admission: a hand-back's cost, by kind`, then one row a kind, sorted by
    its key: the count of counted `back` lines, their nearest-rank median in thousands of
    tokens, and, under the room's ten, that the profile's `back` stands. No counted line: []."""
    from . import room                          # room imports admission: no cycle
    by: dict = {}
    for k, t in room.back_pairs(rows):
        by.setdefault(k, []).append(t)
    if not by:
        return []
    out = ["admission: a hand-back's cost, by kind"]
    for k in sorted(by):
        xs = by[k]
        row = f"  {k}  {len(xs)}  median {room._nearest(xs, 0.5) / 1000.0:.1f}k tokens"
        out.append(row + ("  under 10: the profile's back stands" if len(xs) < room.LEDGER_RUNS
                          else ""))
    return out
