"""The record, for agentik-hq (observer-r1 section 3.6).

One append-only file, `<state>/record.jsonl`, readable while the observer is not
running, with no handling state on the observer's side. `report` and `watch`
append; `status` never writes; `findings` prints the tool lines. Two kinds of line:

    {"ts", "kind": "session", "session": {"sid", "chain", "repo"}, "verdict",
     "why", "level", "evidence": [{"path", "line"}]}
    {"ts", "kind": "tool", "tool", "what", "evidence": [{"path", "line"}]}

The repo is a bare name; the paths are as the observer read them (the record
lives outside every repo). One tool line per sighting, no deduplication across
runs, no level. Appending goes through `guard.append`, which opens the file
`O_APPEND` and never reads it first, so two writers (`watch` and a hand-run
`report`) lose no line. A write that fails partway may leave a fragment with no
newline; the next append in the same process starts with one, so only the
fragment is lost, and `read` skips it.
"""
import json
import os

from observer import guard, roots, sources

NAME = "record.jsonl"
SESSION_TOOL = "agentik-session"
RELAY_TOOL = "agentik-relay"
HARNESS_TOOL = "agentik-harness"
METER_LAG = 600
_torn = False  # an append failed partway: the next one starts with a newline


def path():
    return os.path.join(roots.observer_root(), NAME)


def _text():
    try:
        with open(path(), encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def append(lines):
    """Add the lines (dicts) to the record; its resolved path, or None when there is nothing to add."""
    global _torn
    if not lines:
        return None
    text = "".join(json.dumps(line, sort_keys=True) + "\n" for line in lines)
    try:
        written = guard.append(path(), ("\n" if _torn else "") + text)
    except BaseException:
        _torn = True
        raise
    _torn = False
    return written


def read(since=None, kind=None):
    """The record's lines, oldest first; from `since` (an epoch) and of one kind when given."""
    out = []
    for line in _text().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if kind and row.get("kind") != kind:
            continue
        if since is not None:
            ts = sources.parse_iso(row.get("ts"))
            if ts is None or ts < since:
                continue
        out.append(row)
    return out


def session_line(session, verdict, now):
    return {"ts": sources.iso(now), "kind": "session",
            "session": {"sid": session["sid"], "chain": session.get("chain"), "repo": session.get("repo_name")},
            "verdict": verdict.name, "why": verdict.why, "level": verdict.level,
            "evidence": [{"path": e["path"], "line": e["line"]} for e in verdict.evidence]}


def tool_line(tool, what, evidence, now):
    return {"ts": sources.iso(now), "kind": "tool", "tool": tool, "what": what, "evidence": evidence}


def sightings(sessions, verdict_by_sid, now):
    """The tool lines for one look: each tool misbehaving as the sources show it.

    A chain stalled at RESPAWN (stuck a); a repo's newest night stopped, after a
    sitting there started, on lock-moved, measure-timeout or another failure
    (stuck e); a live claude with a known sid and
    no state directory while the plugin's root exists; a stamp file unreadable or
    misshapen; `meter.json` more than ten minutes behind `activity.json` while the
    session is busy. A night is one sighting however many sessions share it.
    """
    out, nights_seen = [], set()
    for s in sessions:
        v = verdict_by_sid[s["sid"]]
        if v.name == "stuck" and v.why.startswith("(a)"):
            out.append(tool_line(SESSION_TOOL, "chain %s stalled at RESPAWN: %s" % (s.get("chain"), v.why[4:]),
                                 v.evidence, now))
        night = s.get("night")
        if v.name == "stuck" and v.why.startswith("(e)") and night["path"] not in nights_seen:
            nights_seen.add(night["path"])
            out.append(tool_line(RELAY_TOOL, "night %s stopped on %s" % (night["night"], night.get("reason") or "no reason"),
                                 v.evidence, now))
        tool = HARNESS_TOOL if s.get("host") == "agy" else SESSION_TOOL
        if s.get("host", "claude") == "claude" and s.get("process") and not s.get("exists") and s.get("root_exists"):
            out.append(tool_line(SESSION_TOOL, "a live claude (pid %s) with no state directory" % s["process"]["pid"],
                                 [{"path": s.get("dir"), "line": "absent for sid %s" % s["sid"]}], now))
        for error in s.get("errors") or []:
            out.append(tool_line(tool, "%s %s" % (os.path.basename(error["path"]), error["what"]),
                                 [{"path": error["path"], "line": error["what"]}], now))
        activity = s.get("activity")
        ts = (s.get("meter") or {}).get("ts_at")
        if v.name == "busy" and activity and ts is not None and activity["at"] - ts > METER_LAG:
            out.append(tool_line(SESSION_TOOL, "meter.json %d min behind activity.json while busy"
                                 % ((activity["at"] - ts) // 60),
                                 [{"path": os.path.join(s["dir"], "meter.json"), "line": "ts %s" % sources.iso(ts)},
                                  {"path": os.path.join(s["dir"], "activity.json"),
                                   "line": "at %s" % sources.iso(activity["at"])}], now))
    return out
