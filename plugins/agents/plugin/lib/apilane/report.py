"""The API lane's report (design/21 items 18 to 21): one line for a session, and the status rows.

Reads `live/<session>/<fanout>.json` and `runs/<run>/run.json` under `roots.state`. A run counts
while its pid lives with its recorded start time (`alive`, al1's `proc.alive`). A record is live
while its fan-out or any run of it lives (packet al7, R6); one whose fan-out is gone and no run of
which lives, and that left no close, is lost. Every copy of the line is drawn here.
"""
import calendar
import functools
import os
import re
import stat
import time

from agents_common import FIELDS
from apilane.fs import read_own as _read

SESSION = re.compile(r"[A-Za-z0-9-]{1,128}\Z")
DAY = 86400


def _alive(alive):
    if alive is None:
        from apilane import proc
        alive = proc.alive
    return alive


def records(folder):
    """[(path, record)] of a session's live folder, by name; a dot file is never a record."""
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json") and not n.startswith("."))
    except OSError:
        return []
    found = []
    for name in names:
        rec = _read(os.path.join(folder, name))
        if rec is not None:
            found.append((os.path.join(folder, name), rec))
    return found


def epoch(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ"):
            try:
                return float(calendar.timegm(time.strptime(v, fmt)))
            except ValueError:
                continue
    return None


def _usd(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def _run(roots, run):
    if not isinstance(run, str) or "/" in run or run.startswith("."):
        return None
    return _read(os.path.join(roots.state, "runs", run, "run.json"))


def running_helpers(roots, rec, alive, starting=None):
    """[(run id, type, run.json)] of the record's runs whose process lives; the run `starting`
    counts while its run.json is not yet written (ab1 R3)."""
    found = []
    items = rec.get("running")
    for item in items if isinstance(items, list) else ():
        if not isinstance(item, dict):
            continue
        run = _run(roots, item.get("run"))
        if run and alive(run.get("pid"), run.get("pid_started")):
            found.append((item.get("run"), item.get("type") or run.get("type") or "?", run))
        elif run is None and starting is not None and item.get("run") == starting:
            found.append((starting, item.get("type") or "?", {}))
    return found


def _types(names, phases=None):
    """`2 explore, 1 review`; al24 R5: a writing helper's phase after its type, `1 implement:
    check`, several joined by `/` in the order they run. n192: where writers share a phase,
    each phase is counted once (`8 implement: 5 turn/2 check/1 screen`), so the line is
    bounded by the phases, not by the writers. n254: where a type's phases do not cover its
    writers, or any type on the line is counted, every type's phases are counted."""
    counts = {}
    for n in names:
        counts[n] = counts.get(n, 0) + 1
    order = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    phases = list(phases or []) + [None] * len(names)
    got = {kind: {} for kind in counts}
    for n, p in zip(names, phases):
        if isinstance(p, str) and p:
            got[n][p] = got[n].get(p, 0) + 1
    counted = any(len(g) < sum(g.values()) or 0 < sum(g.values()) < counts[k]
                  for k, g in got.items())

    def ph(kind):
        g = got[kind]
        if counted:
            return ": " + "/".join("%d %s" % (c, p) for p, c in g.items()) if g else ""
        return ": " + "/".join(g) if g else ""
    if len(names) == 1:
        return order[0][0] + ph(order[0][0])
    return ", ".join("%d %s%s" % (c, n, ph(n)) for n, c in order)


PHASES = ("queued", "worktree", "turn", "screen", "check", "commit", "done")
PLACE = "place"     # an endpoint's helper alone: its turn waits for a place of the server's


def view(rec, run_id):
    """A writing helper's view in the live record (al24 R5), else None: a reading helper's line
    is main's (al24 R10)."""
    shards = rec.get("shards") if isinstance(rec, dict) else None
    for v in shards if isinstance(shards, list) else ():
        if isinstance(v, dict) and v.get("run") == run_id and v.get("branch") \
                and v.get("phase") in PHASES + (PLACE,):
            return v
    return None


def _money(v):
    return "$%.2f" % v


def free(rec):
    """True for a record of a job on an endpoint, which has no price."""
    return rec.get("kind") == "endpoint"


def waiting_text(waits):
    """`2 waiting for a place on box`, the shards that wait for a turn of their provider's."""
    return "%d waiting for a place on %s" % (len(waits), ", ".join(
        sorted({str(w.get("provider")) for w in waits})))


def line(session, roots, *, consume=False, alive=None, now=None, starting=None):
    """The session's line, or None. A live line first; then each ended or lost record once, each
    its own line. With `consume`, each ended or lost record reported is removed, and an ended
    record older than a day is removed unreported. `starting` is the run id of a shard the caller
    has just started, counted though its run.json is not yet written (the foreground's line at a
    `shard.start`, ab1 R3)."""
    if not isinstance(session, str) or not SESSION.match(session):
        return None
    now = time.time() if now is None else now
    live, closed, gone = [], [], []
    for path, rec in records(os.path.join(roots.state, "live", session)):
        ended = rec.get("ended")
        if ended:
            at = epoch(ended)
            if at is not None and now - at > DAY:
                if consume:
                    _remove(path)
                continue
            closed.append((path, rec, "ended"))
            continue
        alive = _alive(alive)
        if alive(rec.get("pid"), rec.get("pid_started")):
            live.append(rec)
        elif running_helpers(roots, rec, alive):
            live.append(rec)
            gone.append(rec)
        else:
            closed.append((path, rec, "lost"))
    out = []
    if live:
        held = [(t, (view(rec, r) or {}).get("phase")) for rec in live
                for r, t, _j in running_helpers(roots, rec, alive, starting)]
        names = [t for t, _p in held]
        n = len(names)
        text = "api lane: %d agent%s running" % (n, "" if n == 1 else "s")
        if n:
            text += " (%s)" % _types(names, [p for _t, p in held])
        queued = sum(count(rec.get("queued")) for rec in live if not any(rec is g for g in gone))
        if queued:
            text += ", %d queued" % queued
        waits = [w for rec in live if not any(rec is g for g in gone)
                 for w in rec.get("waiting") or [] if isinstance(w, dict)]
        if waits:
            text += ", " + waiting_text(waits)
        priced = [r for r in live if not free(r)]
        if priced:      # a job on an endpoint has no price
            text += ", %s of %s spent" % (_money(sum(_usd(r.get("spent_usd")) for r in priced)),
                                          _money(sum(_usd(r.get("budget_usd")) for r in priced)))
        if len(live) > 1:
            text += " in %d fan-outs" % len(live)
        for rec in gone:
            text += "; fan-out %s is gone: agentik agents fanout stop %s" % (
                rec.get("fanout"), rec.get("fanout"))
        out.append(text)
    head = "api lane: " if live else "api lane: 0 agents running; "
    for path, rec, kind in sorted(closed, key=lambda c: str(c[1].get("fanout"))):
        name = rec.get("fanout") or os.path.basename(path)[:-len(".json")]
        if free(rec):
            out.append("%sfan-out %s %s" % (head, name, "ended: %d ok, %d failed" % (
                count(rec.get("ok")), count(rec.get("failed"))) if kind == "ended" else
                "stopped without a close; its provider has no price, so nothing counts today"))
        elif kind == "ended":
            out.append("%sfan-out %s ended: %d ok, %d failed, %s of %s spent" % (
                head, name, count(rec.get("ok")), count(rec.get("failed")),
                _money(_usd(rec.get("spent_usd"))), _money(_usd(rec.get("budget_usd")))))
        else:
            out.append("%sfan-out %s stopped without a close: its whole %s counts against today"
                       % (head, name, _money(_usd(rec.get("budget_usd")))))
        if consume:
            _remove(path)
    return "\n".join(out) if out else None


def band(spend, now=None):
    """al17 B4: the text the band owes beside its api count, from `<state>/spend.json`:
    "$3.40 today", with " · month over pace" when the month is past its pace; None at zero, on
    another UTC day, or for a record that is not one. The band itself is agentik-session's."""
    if not isinstance(spend, dict) or spend.get("schema") != "agentik.api.spend/1":
        return None
    from apilane import ledger, month
    dt = ledger.utcnow(now)
    usd = _usd(spend.get("day_usd"))
    if spend.get("day") != dt.strftime("%Y-%m-%d") or not usd > 0:
        return None
    text = "%s today" % _money(usd)
    key = spend.get("max_month_usd")
    if (isinstance(key, (int, float)) and not isinstance(key, bool) and key > 0
            and spend.get("month") == dt.strftime("%Y-%m")
            and month.standing(_usd(spend.get("month_usd")), key, now)["over_pace"]):
        text += " · month over pace"
    return text


def _remove(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _failure(path):
    rec = _read(path)
    if rec is None:
        raise ValueError("unreadable run")  # retry transient faults on the next redraw
    if rec.get("state") != "failed":
        return None
    reason = rec.get("reason")
    at = rec.get("ended") or rec.get("started")
    run = rec.get("id") or os.path.basename(os.path.dirname(path))
    if all(isinstance(v, str) and v for v in (reason, at, run)):
        return (epoch(at) or 0.0, 0, at, reason, run)
    return None


@functools.lru_cache(maxsize=4096)
def _cached_failure(path, stamp):
    """Cache only the verdict of a small unchanged record, never the full run."""
    return _failure(path)


def last_refusal(roots):
    """Latest failed-shard refusal {"reason", "at", "run"} from `<state>/last-refusal.json`
    or `<state>/runs/*/run.json`, or None. The summary is best effort. Replacing a
    run in place need not change the runs directory's mtime, so stat each record."""
    best = None
    rec = _read(os.path.join(roots.state, "last-refusal.json"))
    if rec:
        reason, at, run = rec.get("reason"), rec.get("at"), rec.get("run")
        if all(isinstance(v, str) and v for v in (reason, at, run)):
            best = (epoch(at) or 0.0, 1, at, reason, run)
    runs_dir = os.path.join(roots.state, "runs")
    try:
        with os.scandir(runs_dir) as it:
            entries = sorted(it, key=lambda e: e.name)
    except OSError:
        entries = []
    for e in entries:
        try:
            if not e.is_dir(follow_symlinks=False):
                continue
            path = os.path.join(e.path, "run.json")
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                continue
            stamp = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            cand = _cached_failure(path, stamp) if st.st_size <= 8192 else _failure(path)
        except (OSError, ValueError):
            continue
        if cand and (best is None or cand[:3] > best[:3]):
            best = cand
    return {"reason": best[3], "at": best[2], "run": best[4]} if best else None


def rows(roots, *, alive=None, now=None):
    """One dict a live shard, in the status tool's FIELDS: lane `api`, parent and session_id the
    session, id the run, what `api <type>: <label>`, state `running`, or `orphan` when its
    fan-out is gone."""
    now = time.time() if now is None else now
    base = os.path.join(roots.state, "live")
    try:
        sessions = sorted(os.listdir(base))
    except OSError:
        return []
    found = []
    for session in sessions:
        if not SESSION.match(session):
            continue
        for _path, rec in records(os.path.join(base, session)):
            alive = _alive(alive)
            gone = not alive(rec.get("pid"), rec.get("pid_started"))
            sid = None if session == "none" else session
            for run_id, kind, run in running_helpers(roots, rec, alive):
                started = epoch(run.get("started"))
                r = dict.fromkeys(FIELDS)
                r.update(id=run_id, session_id=sid, parent=sid, lane="api", model=run.get("model"),
                         started=run.get("started") if started is not None else None,
                         elapsed_s=int(now - started) if started is not None else None,
                         state="orphan" if gone else "running",
                         what="api %s: %s" % (kind, run.get("label") or ""))
                v = view(rec, run_id)
                if isinstance(run.get("provider"), str):
                    r["provider"] = run["provider"]
                if v is not None:   # al24 R5: a writing helper's row gains its phase
                    r.update(what="%s (%s)" % (r["what"], v["phase"]),
                             turns=v.get("turns") if isinstance(v.get("turns"), int) else None,
                             cost_usd=_usd(v.get("cost_usd")), last_tool=v.get("last"),
                             last_tool_at=v.get("changed"))
                found.append(r)
    return found
