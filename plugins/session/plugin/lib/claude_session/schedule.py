"""`agentik session schedule [--json]` (packet sq3-schedule, hq design/36 section 3 C): one
screen of advice in four parts. The balance: each login's points used, Fable's and Opus's
against their halves, the gap and the rate. Who spent it: dollars and points by tree and
family over the hour, today and the week. The gate's queue by repo. The trees, each with a
word. A read: it writes no file, queues no job and starts no process but the rows tool's one
bounded call. `gather` makes the dict from the state root, the clock and the time zone passed
in; `lines` draws it; `gap_part` is the prompt line's one part (C7)."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import admission, gate, hooks, ledger, meter, resolver, rules

SCHEMA = "agentik.session.schedule/1"
TREE_PROFILES = ("orchestrator", "orchestrator-opus", "frontier")
OPUS_STATES = ("briefed", "built", "ready", "to fix", "train")  # a builder, a review, a landing
FABLE_STATES = ("to rule",)                              # a ruling to make (S1)
CLOSED_STATES = ("pushed",)                              # past every act a tree starts
LEVELS = {"S1": 4, "S2": 3, "S3": 2, "S4": 1}            # a level's rank, 0 for none
LEVEL_OF = {rank: level for level, rank in LEVELS.items()}
GAP = 3.0                                                # points either way that ask for one
ROWS_TOOL = "agentik-decisions"
ASK = "ask"                                              # an ask's mark among the listed (op3b)
ASK_KEYS = ("kind", "level", "row", "file")              # the keys of an ask it reads (op3a A3)
ROWS_TIMEOUT = 20                                        # seconds for one tree's rows
GIT_TIMEOUT = 5                                          # seconds for a live tree's one git read
TREE_DAYS = 7
RATE_BACK = timedelta(hours=1)
SANE = 1e15                                              # no figure on disk is larger
POINTS_MAX = 100.0                                       # no point, P7 or budget is larger


def now() -> datetime:
    return datetime.now(timezone.utc)


def _whole(x: float) -> int:
    """Half away from zero, as printed: 3.5 is 4, never Python's even 4 of 4.5."""
    return int(math.floor(abs(x) + 0.5)) * (1 if x >= 0 else -1)


def _num(x):
    """A finite number of a sane size, else None; never raises (S2)."""
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return None
    try:
        f = float(x)
    except OverflowError:
        return None
    return x if math.isfinite(f) and abs(f) <= SANE else None


def _point(x):
    """A point, P7 or a budget: a number from 0 to 100, else None; a negative point is no
    figure (S4), nor one above 100 (build 4)."""
    n = _num(x)
    return n if n is not None and 0 <= n <= POINTS_MAX else None


def _split(mx):
    """(points, gap, why) of a band entry's `mix`: Fable's points less Opus's as the gap; why
    is `no family split` with no points and `unread` where they cannot be read (S2)."""
    if mx is None or (isinstance(mx, dict) and mx.get("points") is None):
        return None, None, "no family split"
    pts = mx.get("points") if isinstance(mx, dict) else None
    if not isinstance(pts, dict):
        return None, None, "unread"
    good = {f: _point(x) for f, x in pts.items()}
    good = {f: x for f, x in good.items() if x is not None}
    if "fable" not in good or "opus" not in good:
        return None, None, "unread"
    return good, good["fable"] - good["opus"], None


def _gap(mx):
    """Fable's points less Opus's from a band entry's `mix`; None without both."""
    return _split(mx)[1]


def _over(g):
    """S4: the gap rounded whole, then held against GAP: 1, -1, or 0 for even."""
    n = _whole(g)
    return 1 if n > GAP else -1 if n < -GAP else 0


def _gap_word(g) -> str:
    n = _whole(g)
    return "even" if n == 0 else (f"fable +{n}" if n > 0 else f"opus +{-n}")


def gap_part(b) -> str | None:
    """C7: `fable +<n>` or `opus +<n>`, the band entry's gap rounded whole, when it is over
    GAP points; else None."""
    g = _gap(b.get("mix") if isinstance(b, dict) else None)
    if g is None or _over(g) == 0:
        return None
    return _gap_word(g)


def _stamp(t: datetime | None, tz) -> str | None:
    return t.astimezone(tz).isoformat(timespec="minutes") if t is not None else None


def _key_time(key):
    try:
        return datetime.strptime(key, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _key_of(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


# ---- C2: the balance and the rate ----------------------------------------------------------

def _blank(key) -> dict:
    return {"key": key, "state": "no reading", "used": None, "of": 100, "points": None,
            "budgets": None, "gap": None, "split": None, "rate": None, "end": None,
            "after_reset": None}


def _login(key, e: dict, seven: list, at: datetime, tz) -> dict:
    """One login's balance, built inside a guard: any shape it cannot read is `unread` (S2)."""
    try:
        return _login_of(key, e, seven, at, tz)
    except Exception:  # noqa: BLE001 - a part it cannot read says so
        return {**_blank(key), "state": "unread"}


def _login_of(key, e: dict, seven: list, at: datetime, tz) -> dict:
    out = _blank(key)
    reset = _key_time(key)
    mine = [x for x in seven if _key_of(x[3]) == key]
    if reset is None or reset <= at or not mine:
        return out
    if not isinstance(e, dict):
        return {**out, "state": "unread"}
    P7 = _point(e.get("P7"))
    if P7 is None:
        return {**out, "state": "no reading" if e.get("P7") is None else "unread"}
    out.update(state="ok", used=P7)
    mx = e.get("mix")
    out["points"], out["gap"], out["split"] = _split(mx)
    if out["points"] is not None:
        bud = mx.get("budgets")
        out["budgets"] = ({f: x for f, x in bud.items() if _point(x) is not None}
                          if isinstance(bud, dict) else {})
    last = mine[-1]
    base = [x for x in mine if x[0] <= last[0] - RATE_BACK]
    hours = (last[0] - base[-1][0]).total_seconds() / 3600 if base else 0
    raw = (last[2] - base[-1][2]) / hours if base and hours > 0 else None
    rate = round(raw, 1) if raw is not None and math.isfinite(raw) else None
    if rate is None or not rate > 0:             # one that rounds to 0.0 is none (build 4)
        out["state"] = "no rate"
        return out
    left = (100 - P7) / rate                     # P7 is at most 100, the rate at least 0.05
    if left >= (reset - last[0]).total_seconds() / 3600:
        out.update(rate=rate, after_reset=True)
        return out
    try:
        end = last[0] + timedelta(hours=left)
    except (OverflowError, ValueError):
        end = None
    if end is None or end < at:                  # no time this week can hold: no rate
        out["state"] = "no rate"
        return out
    out.update(rate=rate, end=_stamp(end, tz), after_reset=False)
    return out


def _entries(band) -> dict:
    """{key: entry}: band.json's `accounts`; with none, its top level as the current login's."""
    if not isinstance(band, dict):
        return {}
    acc = band.get("accounts")
    if isinstance(acc, dict):
        return {k: v for k, v in acc.items() if isinstance(v, dict)}
    return {}


# ---- C4: who spent it ----------------------------------------------------------------------

def _points_of(rows: list, carry: dict, logins: dict, current) -> dict:
    """{session: [(t, key, {family: USD})]}, oldest first: the ledger's spend points and each
    login-week's carried ones (`_carried`), a line with no key on the current login."""
    out: dict = {}
    for k, (reset, _) in logins.items():
        _, _, sp = admission._carried(carry.get(k), reset)
        for s, xs in sp.items():
            out.setdefault(s, []).extend((t, k, v) for t, v in xs)
    for r in rows:
        p = admission._spend_point(r)
        if p is not None:
            t, s, k, v = p
            out.setdefault(s, []).append((t, k or current, v))
    for s, xs in out.items():
        seen, keep = set(), []
        for x in sorted(xs, key=lambda y: y[0]):
            sig = (x[0], x[1], json.dumps(x[2], sort_keys=True))
            if sig not in seen:
                seen.add(sig)
                keep.append(x)
        out[s] = keep
    return out


def _deltas(xs: list) -> list:
    """[(t, key, {family: USD})]: each point's rise over the one before; the first's in full,
    and a fall's in full, since a cumulative figure that falls starts a new count (S3)."""
    out, prev = [], {}
    for t, k, v in xs:
        out.append((t, k, {f: (x if x < prev.get(f, 0.0) else x - prev.get(f, 0.0))
                           for f, x in v.items()}))
        prev = {**prev, **v}                     # a line lacking a family keeps its last
    return out


def _add(into: dict, d: dict, by: float = 1.0) -> None:
    for f, x in d.items():
        into[f] = into.get(f, 0.0) + x * by


def _priced(usage, p) -> float:
    if not isinstance(usage, dict) or not isinstance(p, dict):
        return 0.0
    return sum((_num(usage.get(k)) or 0) * p[q] for k, q in zip(meter.SPEND, meter.PRICE)) / 1e6


def _helpers_by_done(rows: list, prices: dict) -> dict:
    """{session: [(t, family, USD)]}: each done line's usage, priced for its spawn's model."""
    model = {}
    for r in rows:
        if r.get("kind") == "spawn":
            for k in ("agentId", "tool_use_id"):
                if isinstance(r.get(k), str):
                    model[(k, r[k])] = r.get("model")
    out: dict = {}
    for r in rows:
        t = admission._when(r.get("ts")) if r.get("kind") == "done" else None
        s = r.get("session")
        if t is None or not isinstance(s, str):
            continue
        m = next((model[(k, r[k])] for k in ("agentId", "tool_use_id")
                  if isinstance(r.get(k), str) and (k, r[k]) in model), None)
        fam = admission.family(m, None)
        usd = _priced(r.get("usage"), prices.get(fam))
        if usd > 0:
            out.setdefault(s, []).append((t, fam, usd))
    return out


def _meter_shares(sdir: Path, prices: dict):
    """{family: the helpers' share} from meter-state.json where it gives `own` and
    `builders` both; else None."""
    try:
        st = meter.load_state(sdir)
    except Exception:  # noqa: BLE001 - a session's state is read or passed over
        return None
    own, help_ = st.get("own"), st.get("builders")
    if not isinstance(own, dict) or not isinstance(help_, dict) or not own or not help_:
        return None
    a, b = meter.spend({"own": own}, prices), meter.spend({"builders": help_}, prices)
    return {f: b.get(f, 0.0) / (a.get(f, 0.0) + b.get(f, 0.0))
            for f in set(a) | set(b) if a.get(f, 0.0) + b.get(f, 0.0) > 0}


def _tree_of(sid, repos: dict, state: Path, tops: dict):
    if isinstance(repos.get(sid), str):
        return repos[sid]
    req = resolver.load_request(state / "sessions" / sid) if hooks._SID.match(sid) else None
    cwd = req.get("cwd") if isinstance(req, dict) else None
    if not isinstance(cwd, str) or not cwd:
        return "unknown"
    if cwd not in tops:
        tops[cwd] = _toplevel(cwd) or cwd
    return tops[cwd]


def _toplevel(cwd):
    """D3: the one git read, `git rev-parse --show-toplevel` in a live session's cwd, bounded,
    with GIT_OPTIONAL_LOCKS=0, so no index of a live checkout is written; None where it fails."""
    try:
        p = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True,
                           text=True, timeout=GIT_TIMEOUT, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return (p.stdout.strip() or None) if p.returncode == 0 else None


def _spent(rows, carry, band_logins, current, m, env, at: datetime, tz, repos, tops) -> dict:
    if m is None:
        return {"mix": "off", "weight": None, "trees": []}
    w, prices = m["weights"], m["prices"]
    logins = {}                                   # key -> (reset, P7), the weeks not past
    for k, e in band_logins.items():
        reset = _key_time(k)
        if reset is not None and reset > at:
            logins[k] = (reset, _point(e.get("P7")))
    pts = _points_of(rows, carry, logins, current)
    scale = {}
    for k, (reset, P7) in logins.items():
        start = reset - timedelta(days=7)
        mine = {s: [(t, v) for t, kk, v in xs if kk == k] for s, xs in pts.items()}
        other = {s: [(t, v) for t, kk, v in xs if kk != k and kk is not None]
                 for s, xs in pts.items()}
        counted = admission._counted({s: x for s, x in mine.items() if x}, other, start, None)
        total = sum(w.get(f, 1) * x for f, x in counted.items())
        scale[k] = P7 / total if P7 and total > 0 else None
    day = at.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    wins = {"hour": (at - timedelta(hours=1), None), "today": (day, None)}
    done = _helpers_by_done(rows, prices)
    state = resolver.state_dir(env)
    trees: dict = {}
    for s, xs in pts.items():
        tree = _tree_of(s, repos, state, tops)
        shares = _meter_shares(state / "sessions" / s, prices) if hooks._SID.match(s) else None
        t = trees.setdefault(tree, {n: {"usd": {}, "points": {}, "coordinator": {},
                                        "helpers": {}, "scaled": True}
                                    for n in ("hour", "today", "week")})
        for n in ("hour", "today", "week"):
            usd: dict = {}
            for when, k, d in _deltas(xs):
                if n == "week":
                    if k not in logins or not (logins[k][0] - timedelta(days=7) <= when <= at):
                        continue
                elif not (wins[n][0] <= when <= at):
                    continue
                _add(usd, d)
                sc = scale.get(k)
                if sc is None:
                    t[n]["scaled"] = False
                else:
                    _add(t[n]["points"], {f: x * w.get(f, 1) for f, x in d.items()}, sc)
            _add(t[n]["usd"], usd)
            if shares is not None:
                h = {f: x * shares.get(f, 0.0) for f, x in usd.items()}
            else:
                lo = (min(logins[k][0] for k in logins) - timedelta(days=7)
                      if n == "week" and logins else wins.get(n, (at, None))[0])
                h = {}
                for when, fam, x in done.get(s, []):
                    if lo <= when <= at:
                        h[fam] = h.get(fam, 0.0) + x
            _add(t[n]["helpers"], h)
            _add(t[n]["coordinator"], {f: max(0.0, x - h.get(f, 0.0)) for f, x in usd.items()})
    out = []
    for tree in sorted(trees):
        windows = {}
        for n, x in trees[tree].items():
            usd = {f: round(v, 6) for f, v in x["usd"].items() if v > 0}
            pts_ = ({f: round(x["points"].get(f, 0.0), 6) for f in usd}
                    if x["scaled"] and usd else None)
            fab, opu = usd.get("fable", 0.0), usd.get("opus", 0.0)
            windows[n] = {"usd": usd, "points": pts_,
                          "coordinator": {f: round(v, 6) for f, v in x["coordinator"].items()},
                          "helpers": {f: round(v, 6) for f, v in x["helpers"].items()},
                          "opus_per_fable": round(opu / fab, 6) if fab > 0 else None}
        out.append({"tree": tree, "windows": windows})
    return {"mix": "on", "weight": w.get("fable"), "trees": out}


# ---- C5: the queue -------------------------------------------------------------------------

def _queue(root, at: datetime, tz) -> dict:
    try:
        st = gate.status(root, at.timestamp(), alive=gate._alive)
        est = gate.key_estimates(root)
        es = {e["id"]: e for e in gate.entries(root)}
        held = gate._load(gate.gate_dir(root) / gate.HOLDS) or {}
    except Exception as e:  # noqa: BLE001 - a part it cannot read says so
        return {"unread": str(e)[:120], "repos": [], "holds": [], "held": []}
    repos: dict = {}
    for kind, items in (("running", st.get("running") or []), ("queued", st.get("queued") or [])):
        for it in items:
            e = es.get(it.get("id"), it)
            k = gate.entry_key(e)
            r = repos.setdefault(k, {"repo": gate.key_name(e), "key": k, "running": 0,
                                     "queued": 0})
            r[kind] += 1
    out = []
    for k, r in repos.items():
        med = est.get(k, (None, 0))[0]
        n = r["running"] + r["queued"]
        out.append({**r, "median_s": med, "drain_min": n * med / 60 if med is not None else None})
    holds = []
    for gid, h in sorted(held.items()) if isinstance(held, dict) else ():
        if not isinstance(h, dict) or not isinstance(h.get("what"), str):
            continue
        since = _num(h.get("since")) if 0 <= (_num(h.get("since")) or 0) < 2.5e11 else None
        holds.append({"id": gid, "repo": gate.key_name(es.get(gid, {})) or None,
                      "what": h["what"],
                      "since": _stamp(datetime.fromtimestamp(since, timezone.utc), tz)
                      if since is not None else None,
                      **{k: h[k] for k in gate.LOAD_KEYS if _num(h.get(k)) is not None}})
    res = [{"id": x.get("id"), "repo": Path(x["repo"]).name if isinstance(x.get("repo"), str)
            else None, **{k: x[k] for k in gate.LOAD_KEYS if _num(x.get(k)) is not None}}
           for x in st.get("done") or [] if all(_num(x.get(k)) is not None for k in gate.HOLD_KEYS)]
    return {"unread": None, "repos": sorted(out, key=lambda r: r["repo"]), "holds": holds,
            "held": res}


# ---- C3 and C6: the trees, the lists and the words -------------------------------------------

def _rows(tree: str, which, got: dict | None = None):
    """(open rows or None, word or None): `agentik-decisions rows --json` in the tree. Into
    `got`, where given, `asks`: the same JSON's `asks` list (op3b Q1), None where it has no
    list or the rows are unread; an item that is no object, whose four keys are not text or
    null, or whose `file` is null or empty (review 1 F4), is left out."""
    got = {} if got is None else got
    got["asks"] = None
    exe = which(ROWS_TOOL)
    if exe is None:
        return None, "rows tool absent"
    try:
        p = subprocess.run([exe, "rows", "--json"], cwd=tree, capture_output=True, text=True,
                           timeout=ROWS_TIMEOUT, stdin=subprocess.DEVNULL)
        d = json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        d = None
    rows = d.get("rows") if isinstance(d, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and all(isinstance(
            r.get(f), (str, type(None))) for f in ("state", "level")) for r in rows):
        return None, "rows unread"                    # a row that is no object too (S5)
    asks = d.get("asks")
    got["asks"] = [a for a in asks if isinstance(a, dict) and all(isinstance(
        a.get(f), (str, type(None))) for f in ASK_KEYS)
        and a.get("file")] if isinstance(asks, list) else None
    return [r for r in rows if r.get("state") not in CLOSED_STATES], None


def _family_of(r: dict):
    """The family of a row's next act: `opus` (a builder, a fix's builder, a review, a
    landing), `fable` (a wait with no cut, a ruling to make: the tool's `to rule`, an open ask),
    else None."""
    if r.get(ASK):
        return "fable"
    if r.get("state") in OPUS_STATES:
        return "opus"
    if r.get("state") in FABLE_STATES or (r.get("state") == "waits" and r.get("cut") is None):
        return "fable"
    return None


def _level(r) -> int:
    return LEVELS.get(r.get("level"), 0)


def _ordered(rows: list) -> list:
    return sorted(rows, key=lambda r: -_level(r))                  # stable: the tool's order


def _items(rows, asks) -> list:
    """A tree's open asks, each marked, then its rows (op3b Q2, Q3): `_ordered` keeps a
    level's asks before its rows."""
    return [{**a, ASK: True} for a in asks or ()] + list(rows)


def _what(r) -> str:
    """An item as a word's reason names it: a row's name and state, an ask's kind and file."""
    if r.get(ASK):
        return " ".join(p for p in ("ask", r.get("kind"), r.get("file") and Path(r["file"]).name)
                        if p)
    return f"{r.get('row')} {r.get('state')}"


def _word(rows, word, asks=None):
    """(word, why) for a tree's open rows and open asks under the Mac's balance word."""
    if rows is None:
        return None, None
    items = _items(rows, asks)
    if not items:
        return "idle", "no open row"
    want = {"opus next": ("opus",), "fable next": ("fable",)}.get(word, ("opus", "fable"))
    fam = [r for r in _ordered(items) if _family_of(r) is not None]
    listed = [r for r in fam if _family_of(r) in want]
    top = max(_level(r) for r in items)
    if listed:
        return "run", _what(listed[0])
    if fam and len(want) == 1:
        first = fam[0]
        if 0 < top <= LEVELS["S3"]:
            name = _what(first) if first.get(ASK) else first.get("row")
            return "later", (f"{name} is {_family_of(first)}'s and the balance asks "
                             f"for {want[0]}; open to {LEVEL_OF[top]}")
        return "run", (f"{_what(first)}; "
                       + (f"{LEVEL_OF[top]} is never later" if top else "no item has a level"))
    gates = [r.get("gate") for r in rows]
    if all(isinstance(g, dict) and g.get("exit") is None for g in gates):
        return "wait", "only checks open"
    return "wait", "no row to start"


def _trees(env, at: datetime, state: Path, which, tops: dict) -> list:
    found: dict = {}
    try:
        rows = ledger.read(state)
    except Exception:  # noqa: BLE001 - the session ledger is read or passed over
        rows = []
    for r in rows:
        ended = admission._when(r.get("ended"))
        if r.get("profile") in TREE_PROFILES and isinstance(r.get("repo"), str) and \
                ended is not None and at - timedelta(days=TREE_DAYS) <= ended <= at + timedelta(hours=1):
            found.setdefault(r["repo"], None)
    for s in hooks.sittings(env, at.timestamp()):
        if s.get("profile") not in TREE_PROFILES:
            continue
        tree = _tree_of(s["session_id"], {}, state, tops)
        if tree == "unknown":
            continue
        m = meter.load(state / "sessions" / s["session_id"]) or {}
        if found.get(tree) is None:
            found[tree] = {"session": s["session_id"], "zone": s.get("zone"),
                           "pct_context": s.get("pct_context"),
                           "family": admission.family(m.get("model"), None)}
    return [{"tree": t, "sitting": found[t]} for t in sorted(found)]


# ---- the whole -----------------------------------------------------------------------------

def gather(env, at: datetime, tz, which=None) -> dict:
    """The schedule's dict at `at` in `tz`: each part read on its own, an unreadable source
    said in its part, never raised."""
    path = env.get("PATH")
    which = which or (lambda name: shutil.which(name, path=path))
    state = resolver.state_dir(env)
    d = admission.directory(env)
    rows = [r for name in (admission.ROTATED, admission.LEDGER) for r in admission._rows(d / name)]
    band = admission.read_band(env)
    current = admission._current(admission._keyed(rows)[1])
    entries = _entries(band)
    if not entries and isinstance(band, dict) and current:
        entries = {current: band}
    seven = admission.readings(rows, admission.SEVEN)
    logins = [_login(k, entries[k], seven, at, tz) for k in sorted(entries)]
    try:                                     # the Mac's gap, inside a guard (S2)
        mac = entries.get(current) if current else None
        _, g, why = _split(mac.get("mix")) if isinstance(mac, dict) else (None, None, None)
        word = ("unread" if why == "unread" else None if g is None else
                {1: "opus next", -1: "fable next", 0: "even"}[_over(g)])
    except Exception:  # noqa: BLE001 - a part it cannot read says so
        g, word = None, "unread"
    tops: dict = {}
    try:
        m = rules.mix(resolver.user_mix(env))
    except Exception:  # noqa: BLE001 - the mix is advice
        m = None
    try:
        repos = {r.get("session"): r.get("repo") for r in ledger.read(state)}
        spent = _spent(rows, admission._load_carry(d), entries, current, m, env, at, tz, repos, tops)
    except Exception as e:  # noqa: BLE001 - a part it cannot read says so
        spent = {"mix": "unread", "weight": None, "trees": [], "unread": str(e)[:120]}
    trees, listed = [], []
    for t in _trees(env, at, state, which, tops):
        got: dict = {}
        open_rows, rows_word = _rows(t["tree"], which, got)
        asks = got["asks"]
        w, why = _word(open_rows, word, asks)
        by: dict = {}
        for r in open_rows or []:
            by[r.get("state")] = by.get(r.get("state"), 0) + 1
        top = max((_level(r) for r in (open_rows or []) + (asks or [])), default=0)
        tree = {"tree": t["tree"], "live": t["sitting"] is not None, "sitting": t["sitting"],
                "rows": by if open_rows is not None else None}
        if asks is not None:                     # op3b Q4: the list as the rows tool gave it
            tree["asks"] = asks
        trees.append({**tree, "rows_word": rows_word, "top_level": LEVEL_OF.get(top),
                      "word": w, "why": why})
        want = {"opus next": "opus", "fable next": "fable"}.get(word)
        if want == "fable":                      # op3b Q2: a level's asks before its rows
            listed.extend({"tree": t["tree"], ASK: True, **{k: a.get(k) for k in ASK_KEYS},
                           "family": "fable"} for a in asks or [])
        for r in _ordered(open_rows or []):
            if want is not None and _family_of(r) == want:
                listed.append({"tree": t["tree"], "row": r.get("row"), "state": r.get("state"),
                               "level": r.get("level"), "family": want})
    listed.sort(key=lambda r: -_level(r))
    return {"schema": SCHEMA, "ok": True, "advice": True, "at": _stamp(at, tz),
            "logins": logins,
            "balance": {"login": current, "gap": g, "word": word, "rows": listed},
            "spent": spent, "queue": _queue(state, at, tz), "trees": trees}


def _hm(stamp) -> str:
    return stamp[11:16] if isinstance(stamp, str) else "?"


def _fams(d: dict, pts) -> str:
    return ", ".join(f"{f} ${x:.2f}" + (f" {pts[f]:.1f} pts" if pts and f in pts else "")
                     for f, x in d.items())


def _login_line(lo: dict) -> str:
    if lo["state"] in ("no reading", "unread"):
        return lo["state"]
    parts = [f"{_whole(lo['used'])} of {lo['of']}"]
    if lo["points"] is not None:
        p, b = lo["points"], lo["budgets"] or {}
        fam = ", ".join(f"{f} {_whole(p.get(f, 0.0))} of {_whole(b[f])}"
                        for f in ("fable", "opus") if f in b)
        parts.append((fam or "budgets unread")
                     + (f", {_gap_word(lo['gap'])}" if lo["gap"] is not None else ""))
    else:
        parts.append(lo["split"])
    if lo["rate"] is None:
        parts.append("no rate")
    else:
        parts.append(f"{lo['rate']:.1f} an hour, " + ("the week resets first"
                                                      if lo["after_reset"] else
                                                      f"ends {_hm(lo['end'])}"))
    return "; ".join(parts)


def lines(d: dict) -> list:
    """The schedule as text: `advice` first, then the four parts."""
    out = [f"schedule at {d.get('at') or '?'}: advice; it starts, holds and stops nothing"]
    out.append("balance")
    for lo in d["logins"]:
        try:
            out.append(f"  {lo['key']}: " + _login_line(lo))
        except Exception:  # noqa: BLE001 - a line it cannot draw says so (S2)
            out.append(f"  {lo.get('key')}: unread")
    b = d["balance"]
    out.append(f"  balance: {b['word'] or 'no reading'}"
               + (f" ({_gap_word(b['gap'])} on {b['login']})" if b["gap"] is not None else ""))
    for r in b["rows"]:
        if r.get(ASK):                           # op3b Q2: an absent part left out
            out.append("    " + " ".join(p for p in (Path(r["tree"]).name, "ask", r["level"],
                                                     r["kind"], r["row"], r["file"]) if p))
            continue
        out.append(f"    {Path(r['tree']).name} {r['row']} {r['state']} {r['level']}")
    sp = d["spent"]
    if sp["mix"] != "on":
        out.append(f"spent: mix {sp['mix']}")
    else:
        out.append(f"spent (a Fable dollar weighs {sp['weight']:.2f} Opus dollars)")
        for t in sp["trees"]:
            for n, x in t["windows"].items():
                if not x["usd"]:
                    continue
                ratio = (f"; opus/fable {x['opus_per_fable']:.2f}"
                         if x["opus_per_fable"] is not None else "")
                out.append(f"  {Path(t['tree']).name} {n}: {_fams(x['usd'], x['points'])}; "
                           f"coordinator {_fams(x['coordinator'], None) or '$0.00'}, "
                           f"helpers {_fams(x['helpers'], None) or '$0.00'}{ratio}")
    q = d["queue"]
    out.append("queue" + (f": unread, {q['unread']}" if q.get("unread") else ""))
    for r in q["repos"]:
        drain = (f"{_whole(r['drain_min'])} min to drain" if r["drain_min"] is not None
                 else "no median")
        out.append(f"  {r['repo']}: {r['running']} running, {r['queued']} queued, {drain}")
    for h in q["holds"]:
        out.append(f"  {h['id']} {h['repo'] or '?'}: held, {h['what']} since {_hm(h['since'])}"
                   + gate._held_text(h, "; "))
    for x in q["held"]:
        out.append(f"  {x['id']} {x['repo'] or '?'}:" + gate._held_text(x, " "))
    out.append("trees")
    for t in d["trees"]:
        s = t["sitting"]
        head = f"{t['word']} ({t['why']})" if t["word"] else t["rows_word"]
        live = (f"; live, zone {s['zone'] or '-'}, context {s['pct_context']}%, {s['family']}"
                if s else "")
        rows = (", ".join(f"{k} {n}" for k, n in t["rows"].items()) if t["rows"] else "")
        out.append(f"  {Path(t['tree']).name}: {head}{live}"
                   + (f"; rows {rows}" if rows else "")
                   + (f"; top {t['top_level']}" if t["top_level"] else ""))
    return out
