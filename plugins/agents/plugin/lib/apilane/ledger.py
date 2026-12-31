"""The day's log: `<state>/usage.jsonl`, appended under a flock on `usage.lock`.

design/21 items 6, 18 and 24, R1-F1. A fan-out reserves its whole budget here,
synced, before its first shard starts; its end appends a settle. The day's sum
is, for each reservation of the UTC day, its settle's `spent_usd`, else its
whole `budget_usd`. Nothing releases a reservation: a fan-out that dies has
already counted, and goes on counting whole for its day. A line that cannot be
read is `log.fault`, never an empty day.
"""
import contextlib
import fcntl
import json
import math
import os
from datetime import datetime, timedelta, timezone

from apilane.fs import atomic_write, write_all

SCHEMA = "agentik.api.usage/1"
LOG = "usage.jsonl"
LOCK = "usage.lock"
KEEP_DAYS = 7
# The keys each kind of line holds (seams section 8), and the money among them.
KINDS = {
    "reserve": ("fanout", "day", "at", "budget_usd", "pid", "pid_started", "session"),
    "shard": ("fanout", "run", "type", "model", "state", "cost_usd", "estimated", "at"),
    "settle": ("fanout", "day", "at", "spent_usd"),
}
MONEY = ("budget_usd", "cost_usd", "spent_usd")


class LedgerError(Exception):
    def __init__(self, code, **fields):
        Exception.__init__(self, code)
        self.code = code
        self.fields = fields

    def __str__(self):
        return self.code


def utcnow(now=None):
    """`now` is a datetime, a function that returns one, or None."""
    if callable(now):
        now = now()
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def stamp(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _path(roots, name):
    return os.path.join(roots.state, name)


def _good(obj):
    if not isinstance(obj, dict) or obj.get("schema") != SCHEMA:
        return False
    if not isinstance(obj.get("kind"), str):
        return False
    keys = KINDS.get(obj["kind"])
    if keys is None or any(k not in obj for k in keys):
        return False
    for k in MONEY:
        if k in obj:
            v = obj[k]
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                return False
            try:
                if not math.isfinite(v):
                    return False
            except OverflowError:   # an int too large for a float (review 1, R1-F4)
                return False
            if v < 0:   # the day's sum never falls (review 1, N3)
                return False
    for k in ("fanout", "day", "at"):
        if k in obj and not isinstance(obj[k], str):
            return False
    return True


def _read(roots, *, faults=None):
    """Only settlement may skip damaged complete rows. Never append to a torn tail."""
    path = _path(roots, LOG)
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return []
    except OSError:
        raise LedgerError("log.fault", path=path, line=0)
    lines = []
    for n, text in enumerate(raw.split(b"\n"), start=1):
        if not text.strip():
            continue
        try:
            obj = json.loads(text.decode("utf-8"))
        except (ValueError, RecursionError):
            obj = None
        if not _good(obj):
            if faults is None:
                raise LedgerError("log.fault", path=path, line=n)
            faults.append(n)
            continue
        lines.append(obj)
    if raw and not raw.endswith(b"\n"):
        raise LedgerError("log.fault", path=path, line=raw.count(b"\n") + 1)
    return lines


def _sum(lines, day):
    settles = {}
    for x in lines:
        if x["kind"] == "settle":
            settles[x["fanout"]] = x["spent_usd"]
    total = settled = held = 0.0
    unsettled = []
    for x in lines:
        if x["kind"] != "reserve" or x["day"] != day:
            continue
        if x["fanout"] in settles:
            settled += settles[x["fanout"]]
        else:
            held += x["budget_usd"]
            unsettled.append({k: x[k] for k in
                              ("fanout", "budget_usd", "at", "pid", "pid_started")})
    total = settled + held
    return round(total, 6), round(settled, 6), round(held, 6), unsettled


def _month_sum(lines, month):
    days = sorted({x["day"] for x in lines if x["kind"] == "reserve" and x["day"][:7] == month})
    return round(sum(_sum(lines, d)[0] for d in days), 6)


def _mkdir(roots):
    os.makedirs(roots.state, mode=0o700, exist_ok=True)
    os.chmod(roots.state, 0o700)


@contextlib.contextmanager
def locked(roots, create=True):
    """The log's lock, exclusive. With create false it is shared, and taken
    only where the lock file already exists, so a reader makes nothing."""
    path = _path(roots, LOCK)
    if create:
        _mkdir(roots)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        mode = fcntl.LOCK_EX
    else:
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            yield
            return
        mode = fcntl.LOCK_SH
    try:
        if create:
            os.fchmod(fd, 0o600)
        fcntl.flock(fd, mode)
        yield
    finally:
        os.close(fd)


def _append(roots, obj):
    if not _good(obj):
        raise ValueError("Invalid usage record")
    data = (json.dumps(obj, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(_path(roots, LOG), os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.fchmod(fd, 0o600)
        before = os.fstat(fd).st_size
        # Shards do not total the log before appending. Avoid joining a new
        # record to a partial one, without scanning all history for each shard.
        if before and os.pread(fd, 1, before - 1) != b"\n":
            _read(roots)  # report the damaged line
            raise LedgerError("log.fault", path=_path(roots, LOG), line=0)
        try:
            write_all(fd, data)
            os.fsync(fd)
        except BaseException:
            # The caller still holds usage.lock, so only our bytes can follow before.
            os.ftruncate(fd, before)
            os.fsync(fd)
            raise
    finally:
        os.close(fd)


def _prune(roots, lines, dt):
    """Drop lines older than KEEP_DAYS and than the calendar month (al17 B3), by one rename.
    Returns what is kept."""
    cutoff = min((dt - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d"), dt.strftime("%Y-%m-01"))
    kept = [x for x in lines if x["at"][:10] >= cutoff]
    if len(kept) == len(lines):
        return lines
    data = "".join(json.dumps(x, sort_keys=True) + "\n" for x in kept)
    atomic_write(_path(roots, LOG), data.encode("utf-8"))
    return kept


def reserve(roots, *, fanout, budget_usd, max_day_usd, session, pid, pid_started,
            now=None, soft=1.0, warn=None, max_month_usd=None, asked_usd=None):
    """Under the lock: refuse `id.used` or `budget.day`, the day held at `soft` times
    `max_day_usd` (al17 B2) for the budget as asked (`asked_usd`, before a raise to the floors,
    which never refuses: review 1 F1), else append the reservation, with the plan's `warn` codes and
    the day's as the locked total gives it, and sync it to disk. Returns {"warn": the codes written,
    "day_sum_usd": the locked total before it, "hard_usd": the day's hard bound}."""
    dt = utcnow(now)
    day = dt.strftime("%Y-%m-%d")
    with locked(roots):
        lines = _read(roots)
        for x in lines:
            if x["kind"] == "reserve" and x["fanout"] == fanout:
                raise LedgerError("id.used", id=fanout, day=x["day"])
        total = _sum(lines, day)[0]
        hard = round(max_day_usd * soft, 6)
        asked = budget_usd if asked_usd is None else asked_usd
        if asked + total > hard + 1e-9:
            raise LedgerError("budget.day", budget_usd=asked, day_sum_usd=total,
                              max_day_usd=max_day_usd, hard_usd=hard)
        # review 1 F3: the day's warning decided again from the locked total, so a day another
        # fan-out's reserve took past its ceiling since the plan still warns
        codes = list(warn or [])
        if budget_usd + total > hard + 1e-9:
            codes.append("raise.day")
        elif budget_usd + total > max_day_usd + 1e-9:
            codes.append("soft.day")
        codes = [c for i, c in enumerate(codes) if c not in codes[:i]
                 and not (c == "soft.day" and "raise.day" in codes)]
        _prune(roots, lines, dt)
        line = {"schema": SCHEMA, "kind": "reserve", "fanout": fanout,
                "day": day, "at": stamp(dt),
                "budget_usd": round(float(budget_usd), 6), "pid": pid,
                "pid_started": pid_started, "session": session}
        if codes:
            line["warn"] = codes
        _append(roots, line)
        _spend(roots, lines + [line], dt, max_month_usd)
    return {"warn": codes, "day_sum_usd": total, "hard_usd": hard}


def book(roots, *, fanout, run, type, model, state, cost_usd, estimated, now=None):
    """One shard's cost, appended under the lock."""
    dt = utcnow(now)
    with locked(roots):
        _append(roots, {"schema": SCHEMA, "kind": "shard", "fanout": fanout,
                        "run": run, "type": type, "model": model, "state": state,
                        "cost_usd": round(float(cost_usd), 6),
                        "estimated": bool(estimated), "at": stamp(dt)})


def settle(roots, *, fanout, spent_usd, now=None, max_month_usd=None):
    """A fan-out's end: what it spent, on its reservation's day."""
    dt = utcnow(now)
    day = dt.strftime("%Y-%m-%d")
    with locked(roots):
        faults = []
        lines = _read(roots, faults=faults)
        spent = round(float(spent_usd), 6)
        settled = False
        for row in lines:
            if row["fanout"] != fanout:
                continue
            if row["kind"] == "reserve":
                day = row["day"]
            elif row["kind"] == "settle":
                if row["spent_usd"] != spent:
                    raise LedgerError("id.used", id=fanout, day=row["day"])
                settled = True
        if not settled:
            entry = {"schema": SCHEMA, "kind": "settle", "fanout": fanout,
                     "day": day, "at": stamp(dt), "spent_usd": spent}
            _append(roots, entry)
            lines.append(entry)
        # A damaged history cannot yield a reliable total. Strict readers still report it.
        if not faults:
            _spend(roots, lines, dt, max_month_usd)


SPEND = "spend.json"
SPEND_SCHEMA = "agentik.api.spend/1"


def _spend(roots, lines, dt, max_month_usd):
    """al17 B4: the day's and the month's sums, for the band (agentik-session), which reads this
    one small file rather than the log. Written under the lock at a reserve and a settle."""
    day, name = dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m")
    obj = {"schema": SPEND_SCHEMA, "day": day, "day_usd": _sum(lines, day)[0], "month": name,
           "month_usd": _month_sum(lines, name), "max_month_usd": max_month_usd, "at": stamp(dt)}
    try:
        atomic_write(_path(roots, SPEND), json.dumps(obj, sort_keys=True).encode())
    except OSError:
        pass


def month(roots, *, now=None):
    """The UTC month's sum, each of its days by the day's rule (al17 B3). Writes nothing."""
    name = utcnow(now).strftime("%Y-%m")
    with locked(roots, create=False):
        lines = _read(roots)
    return {"month": name, "sum_usd": _month_sum(lines, name)}


def ids(roots):
    """Every job id the log holds a reservation of. Writes nothing (al20 review 1 B4)."""
    with locked(roots, create=False):
        lines = _read(roots)
    return {x["fanout"] for x in lines if x["kind"] == "reserve"}


def day(roots, *, now=None):
    """The day's sum and its unsettled reservations. Writes nothing."""
    today = utcnow(now).strftime("%Y-%m-%d")
    with locked(roots, create=False):
        lines = _read(roots)
    total, settled, held, unsettled = _sum(lines, today)
    return {"day": today, "sum_usd": total, "settled_usd": settled,
            "held_usd": held, "unsettled": unsettled}
