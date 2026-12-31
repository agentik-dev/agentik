"""One read of requests for input and source ages. No actions or persistent state."""
import json
import re
import time

from observer import guard, headline, sources, verdict
from observer.agentik_term import term

CODEX = ["agentik-session", "status", "--all", "--host", "codex", "--json"]
CODEX_INSPECT = "agentik session status --all --host codex --json"
# Match the foreground collector's minimum freshness interval. Activity alone
# cannot establish liveness, approval, guard coverage or a successful handoff.
FRESH_S = headline.WATCH_FRESH_MIN
OPEN_S = 1800  # Session activity window
THREAD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


def _age(now, at, ttl):
    if at is None or at > now:
        return {"age_s": None, "state": "unknown"}
    age = now - at
    return {"age_s": int(age), "state": "fresh" if age < ttl else "stale"}


def _headline(now):
    data = headline.read() or {}
    ttl = sources.epoch(data.get("fresh_s"))
    if (type(data.get("v")) is not int or data["v"] != headline.VERSION
            or data.get("writer") not in ("watch", "report") or ttl is None
            or not isinstance(data.get("line"), str) or type(data.get("waits")) is not bool):
        return _age(now, None, 0)
    return dict(_age(now, sources.epoch(data.get("at")), ttl), writer=data["writer"])


# Only a current supervisor hold can add a Codex request for review.
# A concurrent turn can resolve by itself and needs no owner intervention.
REVIEW = {"stop file": "Check whether the stop file should still hold the restart",
          "restart cap": "Review the restart limit with the running session",
          "unreadable record": "Check why the supervisor cannot read another record"}
NOTICE_S = 6


def _supervisor(row, doc, now):
    if doc is None:
        return True
    if not isinstance(doc, dict):
        return False
    gen, at = doc.get("generation"), sources.epoch(doc.get("at"))
    stamp, hold = sources.epoch(doc.get("guard_at")), doc.get("hold")
    if (type(gen) is not int or not 1 <= gen < 2**63 or at is None
            or hold not in (*REVIEW, "another turn", None)
            or (doc.get("guard_at") is not None and (stamp is None or stamp > at))):
        return False
    age = _age(now, at, NOTICE_S)
    if now - at == NOTICE_S:  # Session accepts the exact boundary.
        age["state"] = "fresh"
    row["supervisor"] = dict(age, generation=gen, guard_age_s=_age(now, stamp, FRESH_S)["age_s"],
                             hold=hold)
    if age["state"] == "fresh" and hold in REVIEW:
        row.update(owner="you", decision=REVIEW[hold])
    return True


def codex(now):
    """Accept only the Session listing. Omit ambiguous IDs and retain unrelated rows."""
    reply = guard.run(CODEX, timeout=2)
    if now is None:
        now = time.time()
    if reply.code:
        return ("timeout" if reply.code == 124 else "unavailable"), []
    try:
        data = json.loads(reply.out)
    except (ValueError, RecursionError):
        return "invalid", []
    if (not isinstance(data, dict) or data.get("schema") != "agentik.session.sittings/1"
            or data.get("ok") is not True or not isinstance(data.get("sittings"), list)):
        return "invalid", []
    rows, seen = {}, set()
    state = "ok"
    for row in data["sittings"]:
        if not isinstance(row, dict) or row.get("host") != "codex":
            state = "partial"
            continue
        sid = row.get("session_id")
        if not isinstance(sid, str) or not THREAD.fullmatch(sid):
            state = "partial"
            continue
        if sid in seen:
            state = "partial"
            rows.pop(sid, None)
            continue
        seen.add(sid)
        at, zone = sources.epoch(row.get("at")), row.get("zone")
        if at is None or zone not in sources.ZONES + ("unknown",):
            state = "partial"
            continue
        rows[sid] = dict(_age(now, at, FRESH_S), sid=sid, zone=zone, source="session", decision=None,
                         owner=None, inspect=CODEX_INSPECT)
        if not _supervisor(rows[sid], row.get("observation"), now):
            state = "partial"
    return state, list(rows.values())


def _decision(move, sessions, now):
    sid = move.get("sid")
    session = sessions.get(sid)
    stamp = verdict.newest(verdict.stamps(session)) if session else None
    inspect = "agentik observer status --json"
    if isinstance(sid, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", sid):
        inspect = "agentik observer inspect " + sid
    # The stamp dates session activity. Repository questions may have no clock.
    return dict(_age(now, sources.epoch(stamp[1]) if stamp else None, FRESH_S),
                owner="you", decision=term.clean(move["text"]), inspect=inspect)


def snapshot(now, sessions, moves, meta, saved, fixed=False):
    state, observations = ("skipped", []) if saved else codex(now if fixed else None)
    if not fixed:
        now = time.time()
    if state in ("timeout", "unavailable", "invalid"):
        # Existing hook activity is independent of the failed listing. Keep
        # its own age and never resurrect an old meter or a Claude verdict.
        for session in sessions:
            stamp = session.get("activity") or {}
            sid = session["sid"]
            at = sources.epoch(stamp.get("at"))
            if (stamp.get("host") == "codex" and THREAD.fullmatch(sid)
                    and at is not None and 0 <= now - at <= OPEN_S):
                observations.append(dict(_age(now, at, FRESH_S), sid=sid, zone="unknown",
                                         source="hook", owner=None, decision=None, inspect=CODEX_INSPECT))
    by_sid = {s["sid"]: s for s in sessions}
    items = [_decision(move, by_sid, now) for move in sorted(moves, key=lambda m: m["rank"])]
    for row in observations:
        if row["decision"] is not None:
            items.append({"age_s": row["supervisor"]["age_s"], "state": "fresh",
                          "owner": "you", "decision": row["decision"], "sid": row["sid"],
                          "inspect": row["inspect"]})
    return {"now": sources.iso(now), "attention": items, "observations": observations,
            "sources": {"codex": state, "headline": _headline(now),
                        "processes": meta["processes"], "roots": meta["roots"]}}


def _when(row):
    if row["age_s"] is None:
        return "age unknown"
    return "%s, %ds ago" % (row["state"], row["age_s"])


def lines(data):
    evidence = data["sources"]
    last = evidence["headline"]
    yield "Attention | items for review: %d" % len(data["attention"])
    yield "Processes %s | roots %s | Codex %s | headline (%s) %s" % (
        evidence["processes"], evidence["roots"], evidence["codex"],
        last.get("writer", "unknown"), _when(last))
    for row in data["attention"]:
        yield "%s | %s | %s" % (row["owner"], _when(row), row["decision"])
        if "sid" in row:
            yield "  Codex " + row["sid"]
        yield "  " + row["inspect"]
    if data["observations"]:
        yield "Codex activity"
        for row in data["observations"]:
            review = "review above" if row["decision"] else "owner and decision unknown"
            yield "  %s | %s | %s | meter %s | %s" % (
                row["sid"], row["source"], _when(row), row["zone"], review)
            sample = row.get("supervisor")
            if sample:
                age = sample["guard_age_s"]
                guard_age = "unknown" if age is None else "%ds ago" % age
                yield "    generation %d | supervisor %s | pre-tool guard %s | hold %s" % (
                    sample["generation"], _when(sample), guard_age, sample["hold"] or "none reported")
        yield "  " + CODEX_INSPECT
