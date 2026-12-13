"""The verdicts (observer-r1 section 3.3, as amended by sections 9 and 10).

`decide(session, now, config)` reads one session dict from `sources.gather` and
returns its Verdict: the first rule that fires, in this order, wins:

    gone, limited, stuck (a) to (f), waiting on you, waiting on a helper, idle,
    busy, unknown

Each rule is one function, the stuck rules with their letter in the name; each
returns a Verdict or None. Every comparison takes `now`. "A stamp" is
`activity.json`, `helper-activity.json` or `turn-ended.json`; "a main stamp" is
the first or the last; a session with no stamp file reads its transcript tail's
last timed line as a main stamp. `past 80%` and `dirty` are attributes, never
verdicts, and an open question is a move (`moves`), never a verdict.
"""
import collections
import os
import re
import shlex
import time

from observer.agentik_term import term
from observer.sources import CALL_BAND, CLAUDE_VALUED, NO_WINDOW, SID, SUCCESSOR_SETTLE, WAKE_GRACE

DEFAULTS = {"quiet_minutes": 30, "wake_ceiling_minutes": 65, "horizon_hours": 6, "waiting_count": 3}
RESPAWN_FLOOR, RESPAWN_SETTLE, RESPAWN_SLACK = 600, 60, 600
NOTICE = ("notice", "wind-down", "reserve", "exhausted", "CHECKPOINT", "RESPAWN")
AGY_BUSY_STATES = ("working", "tool_use", "reviewing", "initializing")
AGY_LIMITED_STATES = ("limited", "rate_limited", "quota_exceeded")
NIGHT_DONE = ("queue-empty", "count-reached", "until-reached", "owner-kill")
NIGHT_LIMIT = "usage-limit"
METER_WHY = ("limit", "rate_limit", NIGHT_LIMIT)  # a `why` the usage meter holds; a `server_error` is not one
WAKE_TOOL = "ScheduleWakeup"
HELPER_TOOLS = ("Agent", "Task")
# The call that opens the selector for the owner: waiting on you at once (slice 4 ruling 1b).
ASK_TOOL = "AskUserQuestion"
SELECTOR = "a question in the selector"
S2 = "S2"
# The ledger tool's command the You line names for an open question (section 3.5).
ASK = "/decisions:ask"
LOOP_CUT = 120
WHY_CUT = 80

# The verdicts by name, in the table's order; the report's urgency follows it.
ORDER = ("gone", "limited", "stuck", "waiting on you", "waiting on a helper", "idle", "busy", "unknown")
COLON = ("limited", "stuck", "waiting on you", "unknown")

Verdict = collections.namedtuple("Verdict", "name why level evidence attributes")


def config(overrides=None):
    """The thresholds in seconds: quiet, wake_ceiling, horizon; and waiting_count."""
    merged = dict(DEFAULTS, **(overrides or {}))
    return {"quiet": merged["quiet_minutes"] * 60, "wake_ceiling": merged["wake_ceiling_minutes"] * 60,
            "horizon": merged["horizon_hours"] * 3600, "waiting_count": merged["waiting_count"]}


def label(v):
    """`stuck: <why>`, `limited: <error>`, ...; the bare name for the others."""
    return "%s: %s" % (v.name, v.why) if v.name in COLON and v.why else v.name


# ---- small readers ---------------------------------------------------------

def cut(text, n=LOOP_CUT):
    """The text cut to n characters, its last one an ellipsis when cut."""
    return text if len(text) <= n else text[:n - 1] + "\u2026"


def hhmm(epoch, form="%H:%M"):
    """The local `HH:MM` of an epoch; `?` without one or for one the clock cannot place."""
    if epoch is None:
        return "?"
    try:
        return time.strftime(form, time.localtime(epoch))
    except (ValueError, OverflowError, OSError):
        return "?"


def age(now, epoch):
    """`N min`, or `N h` past two hours; `?` without a time."""
    if epoch is None:
        return "?"
    minutes = int(max(0, now - epoch) // 60)
    if minutes < 120:
        return "%d min" % minutes
    return "%d h" % (minutes // 60)


# Exactly the ages `age` writes into a why (0 to 119 min, 2 h and on): in parentheses after a time,
# or bare after rule (c)'s `quiet`; a charter's own `5 min` is none of them (slice 4 ruling 4a).
_AGE_MIN, _AGE_H = r"(?:1[01]\d|[1-9]?\d) min", r"(?:[2-9]|[1-9]\d+) h"
AGE_RE = re.compile(r"\((?:%s|%s)\)|(?<=quiet )(?:%s|%s)\b" % (_AGE_MIN, _AGE_H, _AGE_MIN, _AGE_H))


def article(word):
    """`an` before a word that starts with a vowel letter, else `a`."""
    first = str(word)[:1].lower()
    return "an" if first and first in "aeiou" else "a"


def helper_signs(s, now, cfg):
    """The helper signs within the quiet window: the fresh calls, and whether helper activity is fresh
    (newer than activity). Rule (b) and waiting on a helper both read it."""
    calls = [c for c in s.get("calls") or [] if c.get("at") is not None and now - c["at"] <= cfg["quiet"]]
    helper, activity = _at(s.get("helper_activity")), _at(s.get("activity"))
    fresh = helper is not None and now - helper <= cfg["quiet"] and (activity is None or helper > activity)
    return calls, fresh


def _at(stamp):
    return stamp.get("at") if stamp else None


def _path(session, name):
    return os.path.join(session.get("dir") or "", name)


def _ev(path, line):
    return {"path": path, "line": line}


def is_agy(session):
    """Whether the session is an Antigravity (`agy`) session."""
    return session.get("host") == "agy"


def is_auggie(session):
    """Whether the session is an interactive Auggie (`auggie`) session."""
    return session.get("host") == "auggie" and not session.get("is_script") and not session.get("is_helper")


def _agy_activity_at(session):
    """The primary turn-activity stamp for an Antigravity session: transcript tail when present, else meter."""
    tx = session.get("agy_transcript") or {}
    if tx.get("at") is not None:
        return ("transcript.jsonl", tx["at"])
    ts = (session.get("meter") or {}).get("ts_at")
    if ts is not None:
        return ("meter.json", ts)
    return None


def stamps(session):
    """`[(file, at)]` for the stamps present; the transcript tail when there is none."""
    if is_agy(session):
        out = []
        ts = (session.get("meter") or {}).get("ts_at")
        if ts is not None:
            out.append(("meter.json", ts))
        tx = session.get("agy_transcript") or {}
        if tx.get("at") is not None:
            out.append(("transcript.jsonl", tx["at"]))
        return out
    if is_auggie(session):
        ts = (session.get("meter") or {}).get("ts_at")
        return [("meter.json", ts)] if ts is not None else []
    out = [(name, _at(session.get(key))) for name, key in
           (("activity.json", "activity"), ("helper-activity.json", "helper_activity"),
            ("turn-ended.json", "turn_ended")) if _at(session.get(key)) is not None]
    if not out and session.get("transcript"):
        out.append(("transcript", session["transcript"]["at"]))
    return out


def main_stamps(session):
    return [(n, t) for n, t in stamps(session) if n != "helper-activity.json"]


def newest(pairs):
    return max(pairs, key=lambda p: p[1]) if pairs else None


def _stamp_path(session, name):
    if name == "transcript":
        return session["transcript"]["path"]
    if name == "transcript.jsonl" and session.get("agy_transcript"):
        return session["agy_transcript"]["path"]
    if name == "meter.json" and session.get("source_path"):
        return session["source_path"]
    return _path(session, name)


def _transcript_path(session):
    return ((session.get("meter") or {}).get("transcript") or {}).get("path") \
        or (session.get("request") or {}).get("transcript_path")


def _stamp_ev(session, pair, now, what=None):
    name, at = pair
    activity = session.get("activity") or {}
    if what is None and name == "activity.json":
        what = "%s %s" % (activity.get("event", "?"), activity.get("tool", "?"))
    elif what is None and name == "transcript":
        what = "the transcript's last timed line"
    elif what is None and name == "transcript.jsonl":
        what = "transcript activity"
    elif what is None and name == "meter.json":
        state = (session.get("meter") or {}).get("agent_state")
        what = "agent_state %s" % state if state else "meter updated"
    elif what is None:
        what = name.replace(".json", "")
    return _ev(_stamp_path(session, name), "%s at %s (%s)" % (what, hhmm(at), age(now, at)))


def turn_ended_after_activity(session):
    ended, act = _at(session.get("turn_ended")), _at(session.get("activity"))
    return ended is not None and (act is None or ended >= act)


def last_tool(session):
    return (session.get("activity") or {}).get("tool")


def wake_stopped(session):
    """The last wake call stopped the loop (`stop: true`, read from the transcript back to the wake stamp's time)."""
    return session.get("wake_stop") is not None


def asleep(session):
    """The last tool armed a wake and the turn ended after it."""
    return last_tool(session) == WAKE_TOOL and not wake_stopped(session) and turn_ended_after_activity(session)


def wake_pending(session, now):
    """A wake an earlier turn armed (`sources.wake_pending`, read from the transcript), due after the
    turn's end and not stopped since. None otherwise, or when the newest tool is the wake tool, which
    `asleep` reads. Whether it is still due at `now` is the reader's: `wake_due`, then rule (d)."""
    pending = session.get("wake_pending")
    if not pending or last_tool(session) == WAKE_TOOL:
        return None
    return pending


# A directory born a little after `now` (the tick's clock read before the stat) is still starting.
BORN_SKEW = 60


def starting(session, now, cfg):
    """The age in seconds of a session with no stamp at all (no stamp file, no transcript line) whose
    state directory is younger than the quiet window (nice-1 ruling 2): the earliest of the sitting's
    start and the directory's `born`. None otherwise; older, the other rules read it (unknown, or gone)."""
    if stamps(session):
        return None
    times = [t for t in (session.get("started"), session.get("born")) if t is not None]
    if not times:
        return None
    seconds = now - min(times)
    if -BORN_SKEW <= seconds <= cfg["quiet"]:
        return max(0, seconds)
    return None


def zone(session):
    return (session.get("meter") or {}).get("zone")


def holding_stop(session):
    """The STOP file that holds the session's chain: its mtime at or after the sitting's start."""
    started = session.get("started")
    for stop in session.get("stops") or []:
        if stop.get("mtime") is not None and (started is None or stop["mtime"] >= started):
            return stop
    return None


def _night_stopped(session):
    night = session.get("night")
    if not night or not night.get("state", "").startswith("stopped"):
        return None
    started = session.get("started")
    if night.get("mtime") is None or started is None or night["mtime"] <= started:
        return None
    return night


def _night_ev(night, now):
    return _ev(night["path"], "night %s %s, its last write %s (%s)"
               % (night["night"], night["state"], hhmm(night["mtime"]), age(now, night["mtime"])))


# ---- the rules -------------------------------------------------------------

def _is_unattached_respawn_successor(s):
    """True only for a detached Antigravity `respawn` successor the user has not interacted with
    and that has not handed over further."""
    if not is_agy(s) or s.get("parent_cid") is not None or s.get("process") is not None:
        return False
    if s.get("parked_for_predecessor"):
        return False
    meter = s.get("meter") or {}
    if meter.get("successor_cid"):
        return False
    tags = meter.get("tags") or ()
    if not ("respawn" in tags or s.get("predecessor_cid")):
        return False
    tx = s.get("agy_transcript") or {}
    turns = tx.get("user_turns") or 0
    if meter.get("session_mode") == "unattended":
        return turns <= 1
    return turns == 0


def is_headless_coordinator(s):
    """True for a detached un-interacted `respawn` successor (legacy alias)."""
    return _is_unattached_respawn_successor(s)


def _agy_has_open_attention(s):
    """True when an unattached Antigravity session holds an active blocker within the horizon."""
    if not is_agy(s) or s.get("parked_for_predecessor"):
        return False
    meter = s.get("meter") or {}
    tx = s.get("agy_transcript") or {}
    state = (meter.get("agent_state") or "").lower()
    return bool(
        tx.get("open_ask_question") is not None
        or meter.get("tool_confirmation_pending")
        or tx.get("pending_approval") is not None
        or tx.get("open_command") is not None
        or tx.get("error") is not None
        or state == "error"
        or (zone(s) == "RESPAWN" and meter.get("handover_state") == "requested")
    )


def _agy_live_worker(s):
    """True when an unkilled `/swarm` worker is actively working or asleep on the board."""
    if not is_agy(s) or not s.get("parent_cid") or s.get("worker_killed"):
        return False
    if s.get("worker_role") != "swarm_worker":
        return False
    meter = s.get("meter") or {}
    tx = s.get("agy_transcript") or {}
    state = (meter.get("agent_state") or "").lower()
    return bool(tx.get("swarm_waiting") is not None or state in AGY_BUSY_STATES or tx.get("open_command"))


def _agy_live_worker_any_child(s, now=None, cfg=None):
    """True when an Antigravity coordinator still has active children/workers."""
    if not is_agy(s) or s.get("parent_cid") is not None:
        return False
    if s.get("has_active_children") or (s.get("working_children_count") or 0) > 0:
        return True
    meter = s.get("meter") or {}
    tx = s.get("agy_transcript") or {}
    quiet = (cfg or {}).get("quiet", DEFAULTS["quiet_minutes"] * 60)
    if (meter.get("running_subagents") or 0) > 0:
        ts = meter.get("ts_at")
        if now is None or (ts is not None and now - ts <= quiet):
            return True
    open_sub = tx.get("open_subagents")
    if open_sub:
        sub_at = open_sub.get("at")
        if now is None or (sub_at is not None and now - sub_at <= quiet):
            return True
    return False


def rule_worker_done(s, now, cfg):
    """A killed `/swarm` worker or a completed/canceled `invoke_subagent` child is `gone` unless `--all`."""
    if not is_agy(s):
        return None
    tx = s.get("agy_transcript") or {}
    meter = s.get("meter") or {}
    if s.get("worker_killed"):
        ev_path = tx.get("path") or (_path(s, "meter.json") if s.get("exists") else s.get("dir") or "")
        return Verdict("gone", "swarm worker killed", "", [_ev(ev_path, "killed on swarm board")], [])
    if s.get("parent_cid") and s.get("worker_role") == "subagent":
        if tx.get("canceled") and s.get("process") is None:
            cat = tx.get("canceled_at") or tx.get("at")
            return Verdict("gone", "subagent canceled", "",
                           [_ev(tx["path"], "canceled at %s (%s)" % (hhmm(cat), age(now, cat)))], [])
        if s.get("parent_gone") and s.get("process") is None:
            ev_path = tx.get("path") or (_path(s, "meter.json") if s.get("exists") else s.get("dir") or "")
            return Verdict("gone", "subagent parent gone", "",
                           [_ev(ev_path, "parent %s gone" % s["parent_cid"][:8])], [])
        no_blocker = (
            s.get("process") is None
            and tx.get("open_ask_question") is None
            and tx.get("pending_approval") is None
            and not meter.get("tool_confirmation_pending")
        )
        ended_at = tx.get("turn_ended_at")
        if no_blocker and ended_at is not None and tx.get("error") is None:
            return Verdict("gone", "subagent completed", "",
                           [_ev(tx["path"], "turn ended at %s (%s)" % (hhmm(ended_at), age(now, ended_at)))], [])
        if no_blocker and meter.get("handover_state") == "requested":
            ev_path = tx.get("path") or (_path(s, "meter.json") if s.get("exists") else s.get("dir") or "")
            return Verdict("gone", "subagent completed", "",
                           [_ev(ev_path, "handover requested on subagent")], [])
        top = newest(stamps(s))
        top_at = top[1] if top else None
        if no_blocker and top_at is not None and now - top_at > cfg["quiet"]:
            ev_path = _stamp_path(s, top[0]) if top else (tx.get("path") or _path(s, "meter.json"))
            return Verdict("gone", "subagent completed", "",
                           [_ev(ev_path, "quiet since %s (%s)" % (hhmm(top_at), age(now, top_at)))], [])
    return None


def rule_helper_or_run(s, now, cfg):
    """Verdict for nested Claude/local/API helper children, parentless API-lane runs, and script runs."""
    is_synth = (
        s.get("is_helper")
        or s.get("is_script")
        or s.get("host") in ("api", "local")
        or str(s.get("sid") or "").startswith("pid-")
    )
    if not is_synth:
        return None
    state = (s.get("state") or "").lower()
    last_at = s.get("last_tool_at") or s.get("ended") or s.get("started")
    ev_path = s.get("source_path") or s.get("dir") or ""
    what = s.get("what") or s.get("worker_name") or s["sid"]
    ended = s.get("ended")
    reason = s.get("reason")
    if s.get("is_helper"):
        if state in ("done", "ok", "completed", "killed", "skipped", "ended"):
            return Verdict("gone", "%s (%s)" % (state, what), "", [_ev(ev_path, "%s: %s" % (state, what))], [])
        if state in ("busy", "running", "starting"):
            if last_at is not None and now - last_at > cfg["quiet"]:
                return Verdict("stuck", "quiet since %s (%s)" % (hhmm(last_at), age(now, last_at)), S2,
                               [_ev(ev_path, "%s quiet since %s (%s)" % (what, hhmm(last_at), age(now, last_at)))], [])
            why = "%s %s" % (s.get("last_tool") or state, age(now, last_at)) if last_at is not None else state
            return Verdict("busy", why, "", [_ev(ev_path, "%s (%s)" % (what, state))], [])
        if state == "quiet":
            if last_at is not None and now - last_at > cfg["quiet"]:
                return Verdict("gone", "quiet past %d min" % (cfg["quiet"] // 60), "",
                               [_ev(ev_path, "%s quiet" % what)], [])
            return Verdict("idle", "quiet %s" % age(now, last_at) if last_at is not None else "quiet",
                           "", [_ev(ev_path, "%s (quiet)" % what)], [])
        if state in ("orphan", "failed", "wall", "timeout", "leak", "ceiling", "error"):
            detail = reason or state
            return Verdict("stuck", "%s: %s" % (state, detail) if reason else state, S2,
                           [_ev(ev_path, "%s (%s)" % (what, detail))], [])
        return Verdict("gone", state or "ended", "", [_ev(ev_path, what)], [])

    if state in ("running", "busy", "starting"):
        if last_at is not None and now - last_at > cfg["quiet"] and s.get("process") is None:
            return Verdict("stuck", "quiet since %s (%s)" % (hhmm(last_at), age(now, last_at)), S2,
                           [_ev(ev_path, "%s quiet since %s (%s)" % (what, hhmm(last_at), age(now, last_at)))], [])
        ref = s.get("started") or last_at
        why = "%s %s" % (what, age(now, ref)) if ref is not None else what
        return Verdict("busy", why, "", [_ev(ev_path, "%s (%s)" % (what, state))], [])
    if state in ("failed", "wall", "timeout", "leak", "ceiling", "error"):
        if ended is None or now - ended <= cfg["horizon"]:
            why = "failed (%s)" % reason if reason else "failed (%s)" % state
            return Verdict("stuck", why, S2, [_ev(ev_path, "%s: %s" % (what, why))], [])
        return Verdict("gone", "failed %s" % hhmm(ended), "", [_ev(ev_path, "%s failed" % what)], [])
    if s.get("schema") == "agentik.harness.run/1":
        exit_code = s.get("exit_code")
        if exit_code not in (None, 0):
            if ended is None or now - ended <= cfg["horizon"]:
                why = "failed (exit %s)" % exit_code
                return Verdict("stuck", why, S2, [_ev(ev_path, "%s: %s" % (what, why))], [])
            return Verdict("gone", "failed %s" % hhmm(ended), "", [_ev(ev_path, "%s failed" % what)], [])
        if state in ("ok", "done", "completed", "ended") and s.get("process") is None:
            return Verdict("gone", "exec run completed", "", [_ev(ev_path, "%s completed" % what)], [])
    if state in ("ok", "done", "completed", "ended"):
        if ended is not None and now - ended <= cfg["quiet"]:
            return Verdict("idle", "completed %s" % age(now, ended), "",
                           [_ev(ev_path, "%s completed at %s" % (what, hhmm(ended)))], [])
        return Verdict("gone", "completed %s" % (hhmm(ended) if ended else ""), "",
                       [_ev(ev_path, "%s completed" % what)], [])
    return Verdict("gone", state or "ended", "", [_ev(ev_path, what)], [])


def rule_gone(s, now, cfg):
    every = stamps(s)
    top = newest(every)
    rows = s.get("ledger_rows") or []
    process = s.get("process")
    if rows:
        ended = max(rows)
        restarted = process and process.get("elapsed") is not None and now - process["elapsed"] > ended
        if (top is None or ended > top[1]) and not restarted:
            return Verdict("gone", "the ledger ended it at %s" % hhmm(ended), "",
                           [_ev(s.get("ledger_path"), "a row for %s ended %s (%s)"
                                % (s["sid"], hhmm(ended), age(now, ended)))], [])
    meter = s.get("meter") or {}
    unvisited_interactive_stub = (
        _is_unattached_respawn_successor(s)
        and (meter.get("session_mode") or "interactive") == "interactive"
        and not s.get("successor_visited")
    )
    if (is_agy(s) and process is None and s.get("parent_cid") is None
            and not _agy_has_open_attention(s)
            and not _agy_live_worker_any_child(s, now, cfg)):
        if meter.get("handover_kind") == "done":
            return Verdict("gone", "completed", "",
                           [_ev(_path(s, "meter.json"), "handover_kind done")], [])
        tx = s.get("agy_transcript") or {}
        ended_at = tx.get("turn_ended_at") or tx.get("canceled_at")
        agent_state = (meter.get("agent_state") or "").lower()
        ts_at = meter.get("ts_at")
        actively_working = (
            agent_state in AGY_BUSY_STATES
            and ts_at is not None
            and now - ts_at <= cfg["quiet"]
            and (ended_at is None or ts_at >= ended_at)
        )
        if not unvisited_interactive_stub and not actively_working and ended_at is not None:
            return Verdict("gone", "finished at %s" % hhmm(ended_at), "",
                           [_ev(tx.get("path") or _path(s, "meter.json"),
                                "finished at %s (%s), no terminal attached" % (hhmm(ended_at), age(now, ended_at)))],
                           [])
    keep_headless = (
        top is not None
        and now - top[1] <= cfg["horizon"]
        and (unvisited_interactive_stub
             or _agy_has_open_attention(s)
             or _agy_live_worker(s)
             or _agy_live_worker_any_child(s, now, cfg))
    )
    if (process is None and not keep_headless
            and (top is None or now - top[1] > cfg["quiet"]) and starting(s, now, cfg) is None):
        # Unjoined: no process carries the sid. Within the quiet window it may be one
        # of the claudes without a sid, so the rules read it; past it, it is gone.
        if top:
            ev = [_ev(_stamp_path(s, top[0]), "no process carries the sid; last stamp at %s (%s)"
                      % (hhmm(top[1]), age(now, top[1])))]
        else:
            ev = [_ev(s.get("dir"), "no process carries the sid; no stamp")]
        return Verdict("gone", "no process carries the sid and no stamp within %d min"
                       % (cfg["quiet"] // 60), "", ev, [])
    if top is not None and now - top[1] > cfg["horizon"]:
        return Verdict("gone", "no stamp within %d h" % (cfg["horizon"] // 3600), "",
                       [_stamp_ev(s, top, now)], [])
    return None


# An Antigravity session that respawned into a fresh conversation (design/46 section 4): its
# meter.json names the `successor_cid`; the predecessor's own state is no longer the owner's to resume.
HANDED = "handed over"
UNSPAWNED = "handover written, no successor spawned"


def handed_over(s):
    """The successor dict (`sources._link_successors`) of an Antigravity session whose meter names a
    `successor_cid`; None otherwise."""
    return (s.get("successor") or None) if is_agy(s) else None


def _handed_phrase(s, succ):
    """`handed over at RESPAWN (91%) to a1b2c3d4`: the zone and the context share when the meter has them."""
    meter = s.get("meter") or {}
    pct = meter.get("pct_context")
    mark = zone(s)
    where = ""
    if mark and mark != "OK":
        where = " at %s" % mark
    if pct is not None:
        where += " (%.0f%%)" % pct if where else " (%.0f%% context)" % pct
    return "%s%s to %s" % (HANDED, where, succ["cid"][:8])


def rule_superseded(s, now, cfg):
    """A predecessor whose successor is active (a live process carries it, or it has stamps of its own
    past the handover) is gone: the successor is the session now (design/46 section 4.2 row 4)."""
    succ = handed_over(s)
    if not succ or not succ["active"]:
        return None
    how = ("a live agy process carries it" if succ["attached"]
           else "its own stamp at %s" % hhmm(succ["at"])
           if (succ["mode"] == "unattended" or (succ["turns"] < 2 and succ["at"] is not None))
           else "%d user turns of its own" % succ["turns"]
           if succ["turns"] >= 2 else "visited by owner")
    return Verdict("gone", "superseded by %s" % succ["cid"][:8], "",
                   [_ev(_path(s, "meter.json"), "successor_cid %s, %s" % (succ["cid"], how))], [])


def _kept_using(s):
    """Whether the owner went on in the predecessor itself after the handover: a USER_INPUT more than
    SUCCESSOR_SETTLE past it (the handover turn's own tail is inside that), or a tool approval pending.
    Only the owner's input counts: the transcript's newest record may be a system wakeup (a leftover
    schedule timer, a task notification, a board message), and the meter's stamp is rewritten by an open
    tab's statusline; neither is use. Such a session reads by the other rules, so a selector or an
    approval on it is not hidden behind the handover."""
    meter = s.get("meter") or {}
    if meter.get("tool_confirmation_pending"):
        return True
    since = meter.get("handed_over_at") or meter.get("handover_requested_at")
    at = (s.get("agy_transcript") or {}).get("last_user_at")
    return since is not None and at is not None and at > since + SUCCESSOR_SETTLE


def rule_handed_over(s, now, cfg):
    """A predecessor whose successor is not yet attached waits on you to attach it. It reads so past the
    quiet window and with no process of its own, where `rule_gone` would drop it, so the owner still
    finds the successor; the horizon bounds it. A handover written but never spawned reads the same, with
    the launch line for the written file."""
    if not is_agy(s):
        return None
    meter = s.get("meter") or {}
    state = meter.get("handover_state")
    succ = handed_over(s)
    if _kept_using(s):
        return None
    if succ is not None:
        why, what = _handed_phrase(s, succ), "successor_cid %s, not attached" % succ["cid"]
    elif state == "written_unspawned" and meter.get("handover_path"):
        why, what = UNSPAWNED, "handover_state written_unspawned, handover %s" % meter["handover_path"]
    else:
        return None
    act = _agy_activity_at(s)
    basis = [t for t in (meter.get("handed_over_at"), act[1] if act else None) if t is not None]
    if basis and now - max(basis) > cfg["horizon"]:
        return None
    return Verdict("waiting on you", why, S2, [_ev(_path(s, "meter.json"), what)], [])


def no_window(band):
    """Whether the session's login has no five-hour window: its limits read against the week."""
    return bool(band) and band.get("window") == NO_WINDOW


def week_ev(band, now):
    """A `none` band's evidence against the week: the reset and the seven-day figure."""
    parts = []
    if band.get("resets_at"):
        parts.append("week resets %s" % hhmm(band["resets_at"]))
    if band.get("p7") is not None:
        parts.append("7d %.0f%%" % band["p7"])
    return [_ev(band["path"], ", ".join(parts))] if parts else []


def _agy_limited(s, now):
    """Antigravity quota/rate-limit verdict, or None."""
    meter = s.get("meter") or {}
    tx = s.get("agy_transcript") or {}
    band = s.get("band") or {}
    agent_state = (meter.get("agent_state") or "").lower()
    used_5h, used_7d = band.get("used_5h"), band.get("used_7d")
    reset_5h, reset_7d = band.get("reset_5h"), band.get("reset_7d")
    active_5h = used_5h is not None and (reset_5h is None or reset_5h > now)
    active_7d = used_7d is not None and (reset_7d is None or reset_7d > now)
    err = tx.get("error")
    tx_limited = bool(err and err.get("rate_limit"))
    state_limited = agent_state in AGY_LIMITED_STATES
    hard_exhausted = (active_5h and used_5h >= 1.0) or (active_7d and used_7d >= 1.0)
    reserve_parked = (band.get("band") == "reserve" and agent_state not in AGY_BUSY_STATES
                      and ((active_5h and used_5h >= 0.92) or (active_7d and used_7d >= 0.95)))
    if not (tx_limited or state_limited or hard_exhausted or reserve_parked):
        return None
    why = "rate_limit" if (tx_limited or agent_state == "rate_limited") else NIGHT_LIMIT
    ev = []
    if tx_limited:
        ev.append(_ev(tx["path"], "rate limit error at %s (%s)" % (hhmm(err["at"]), age(now, err["at"]))))
    if state_limited:
        ev.append(_ev(_path(s, "meter.json"), "agent_state %s at %s (%s)"
                      % (meter.get("agent_state"), hhmm(meter.get("ts_at")), age(now, meter.get("ts_at")))))
    parts = []
    if used_5h is not None:
        parts.append("5h %.0f%%" % (used_5h * 100.0))
    if used_7d is not None:
        parts.append("7d %.0f%%" % (used_7d * 100.0))
    if band.get("resets_at"):
        parts.append("resets %s" % hhmm(band["resets_at"]))
    if parts and band.get("path"):
        ev.append(_ev(band["path"], ", ".join(parts)))
    if not ev:
        ev.append(_ev(_path(s, "meter.json"), "quota limit"))
    return Verdict("limited", why, S2, ev, [])


def rule_limited(s, now, cfg):
    if is_agy(s):
        got = _agy_limited(s, now)
        if got is not None:
            return got
    limited = s.get("limited")
    band = s.get("band")
    if limited and all(limited["at"] > at for _n, at in stamps(s)):
        error = limited.get("error") or "limit"
        ev = [_ev(_path(s, "limited.json"), "%s at %s (%s)" % (error, hhmm(limited["at"]), age(now, limited["at"])))]
        if no_window(band):
            ev.extend(week_ev(band, now))
        elif band and band.get("resets_at"):
            ev.append(_ev(band["path"], "resetsAt %s" % hhmm(band["resets_at"])))
        return Verdict("limited", error, S2, ev, [])
    night = _night_stopped(s)
    if night and night["reason"] == NIGHT_LIMIT:
        ev = [_night_ev(night, now)]
        if no_window(band):
            ev.extend(week_ev(band, now))
        return Verdict("limited", NIGHT_LIMIT, S2, ev, [])
    return None


def rule_stuck_a(s, now, cfg):
    """A RESPAWN mark past floor + settle + 600 s, alive, no restart from it, no STOP."""
    respawn = s.get("respawn")
    if not respawn or s.get("process") is None:
        return None
    conf = s.get("respawn_config") or {}
    floor = conf.get("floor") if isinstance(conf.get("floor"), (int, float)) else RESPAWN_FLOOR
    settle = conf.get("settle") if isinstance(conf.get("settle"), (int, float)) else RESPAWN_SETTLE
    written = respawn["written"]
    if now - written <= floor + settle + RESPAWN_SLACK:
        return None
    for line in s.get("chain_lines") or []:
        if line["kind"] == "restart" and line.get("from_session") == s["sid"] and (line["at"] or 0) >= written:
            return None
    if holding_stop(s):
        return None
    why = "(a) RESPAWN written %s (%s), no restart of chain %s" % (hhmm(written), age(now, written), s.get("chain"))
    return Verdict("stuck", why, S2, [_ev(_path(s, "respawn.json"), "written %s (%s), chain %s"
                                          % (hhmm(written), age(now, written), s.get("chain")))], [])


def rule_stuck_b(s, now, cfg):
    """A PreToolUse newer than the meter by more than 1 s, no turn end since, past the quiet window;
    or within a second of the meter with the transcript showing no result for the call (nice-1 ruling
    4: `sources.call_returned` False). An Agent or Task call yields to a fresh helper sign (waiting on
    a helper). For Antigravity: an open command past quiet, a working state past quiet, or an error state."""
    if is_agy(s):
        tx = s.get("agy_transcript") or {}
        meter = s.get("meter") or {}
        open_cmd = tx.get("open_command")
        if open_cmd and open_cmd.get("at") is not None and now - open_cmd["at"] > cfg["quiet"]:
            tool = open_cmd.get("tool") or "run_command"
            at = open_cmd["at"]
            why = "(b) %s %s call open since %s (%s)" % (article(tool), tool, hhmm(at), age(now, at))
            return Verdict("stuck", why, S2, [_ev(tx["path"], "%s open since %s (%s)"
                                                  % (tool, hhmm(at), age(now, at)))], [])
        state = (meter.get("agent_state") or "").lower()
        if state in AGY_BUSY_STATES:
            act = _agy_activity_at(s)
            if act is not None and now - act[1] > cfg["quiet"]:
                why = "(b) %s with no progress since %s (%s)" % (meter.get("agent_state"), hhmm(act[1]), age(now, act[1]))
                return Verdict("stuck", why, S2, [_stamp_ev(s, act, now)], [])
        err = tx.get("error")
        if state == "error" or (err and not err.get("rate_limit")):
            at = (err or {}).get("at") or meter.get("ts_at")
            why = "(b) error state since %s (%s)" % (hhmm(at), age(now, at)) if at is not None else "(b) error state"
            ev = []
            if err:
                ev.append(_ev(tx["path"], "error at %s (%s)" % (hhmm(err["at"]), age(now, err["at"]))))
            if state == "error":
                ev.append(_ev(_path(s, "meter.json"), "agent_state error at %s (%s)"
                              % (hhmm(meter.get("ts_at")), age(now, meter.get("ts_at")))))
            return Verdict("stuck", why, S2, ev, [])
        return None
    activity = s.get("activity")
    ts = (s.get("meter") or {}).get("ts_at")
    if not activity or activity.get("event") != "PreToolUse" or ts is None:
        return None
    at = activity["at"]
    ended = _at(s.get("turn_ended"))
    in_band = abs(at - ts) <= CALL_BAND and s.get("call_returned") is False
    if (at > ts + CALL_BAND or in_band) and (ended is None or ended < at) and now - at > cfg["quiet"]:
        tool = activity.get("tool", "?")
        if tool == ASK_TOOL and selector_open(s) is not None:
            return None
        if tool in HELPER_TOOLS:
            calls, fresh = helper_signs(s, now, cfg)
            if calls or fresh or s.get("working_children_count"):
                return None
        why = "(b) %s %s call open since %s (%s)" % (article(tool), tool, hhmm(at), age(now, at))
        ev = [_stamp_ev(s, ("activity.json", at), now), _ev(_path(s, "meter.json"), "ts %s" % hhmm(ts))]
        if at <= ts + CALL_BAND:
            ev.append(_ev(_transcript_path(s), "no result for the %s call in the transcript" % tool))
        return Verdict("stuck", why, S2, ev, [])
    return None


def rule_stuck_c(s, now, cfg):
    """The meter at notice or beyond and no stamp within the quiet window."""
    if zone(s) not in NOTICE:
        return None
    top = _agy_activity_at(s) if is_agy(s) else newest(stamps(s))
    if top is not None and now - top[1] <= cfg["quiet"]:
        return None
    meter = s.get("meter") or {}
    why = "(c) %s at %s%% and quiet %s" % (zone(s), meter.get("pct_context"), age(now, top[1]) if top else "")
    ev_path = s.get("source_path") or _path(s, "meter.json")
    ev = [_ev(ev_path, "zone %s, pct_context %s" % (zone(s), meter.get("pct_context")))]
    if top:
        ev.append(_stamp_ev(s, top, now))
    return Verdict("stuck", why.strip(), S2, ev, [])


def rule_stuck_d(s, now, cfg):
    """ScheduleWakeup, the turn ended, no main stamp past the wake ceiling; or a wake an earlier turn
    armed, past its due and the grace with no main stamp since (nice-1 ruling 5)."""
    pending = wake_pending(s, now)
    if pending is not None:
        late = pending["due"] + WAKE_GRACE
        top = newest(main_stamps(s))
        if now <= late or (top is not None and top[1] > late):
            return None
        why = "(d) the wake did not come: asleep since %s (%s)" % (hhmm(pending["at"]), age(now, pending["at"]))
        return Verdict("stuck", why, S2, [_ev(pending["path"], "ScheduleWakeup at %s, due %s" % (
            hhmm(pending["at"]), hhmm(pending["due"])))] + ([_stamp_ev(s, top, now)] if top else []), [])
    if not asleep(s):
        return None
    top = newest(main_stamps(s))
    if top is None or now - top[1] <= cfg["wake_ceiling"]:
        return None
    why = "(d) the wake did not come: asleep since %s (%s)" % (hhmm(top[1]), age(now, top[1]))
    return Verdict("stuck", why, S2, [_stamp_ev(s, top, now)], [])


def rule_stuck_e(s, now, cfg):
    """The repo's newest night stopped after the sitting's start, on a reason not a normal end."""
    night = _night_stopped(s)
    if not night or night["reason"] in NIGHT_DONE or night["reason"] == NIGHT_LIMIT:
        return None
    why = "(e) night %s %s at %s" % (night["night"], night["state"], hhmm(night["mtime"]))
    return Verdict("stuck", why, S2, [_night_ev(night, now)], [])


def rule_stuck_f(s, now, cfg):
    """The repo's newest night running while its pid is absent from the listing."""
    night = s.get("night")
    if not night or night.get("state") != "running" or s.get("night_pid_alive") is not False:
        return None
    why = "(f) night %s running, its pid %s gone" % (night["night"], night.get("pid"))
    return Verdict("stuck", why, S2, [_ev(night["path"], "state running, pid %s absent from ps" % night.get("pid"))], [])


WAITING = re.compile(r"^WAITING (\d+)")


def selector_open(s):
    """The open `AskUserQuestion` call's time when it is the main session's newest stamp and no turn end
    follows it; else None. A helper's later activity does not hide it: the question still waits on you."""
    activity = s.get("activity") or {}
    top = newest(main_stamps(s))
    if activity.get("event") != "PreToolUse" or activity.get("tool") != ASK_TOOL or top is None:
        return None
    at, ended = activity.get("at"), _at(s.get("turn_ended"))
    if top != ("activity.json", at) or (ended is not None and ended >= at):
        return None
    return at


def rule_selector(s, now, cfg):
    """An open `AskUserQuestion` call (or Antigravity `ask_question` / pending tool approval) waits on
    you at once, ahead of the stuck rules: a question is in the selector whatever the quiet window, the
    meter's zone or the RESPAWN mark say (slice 4 ruling 1b)."""
    if is_agy(s):
        tx = s.get("agy_transcript") or {}
        meter = s.get("meter") or {}
        asked = tx.get("open_ask_question")
        if asked is not None:
            return Verdict("waiting on you", "%s (%s)" % (SELECTOR, age(now, asked)), S2,
                           [_ev(tx["path"], "ask_question at %s (%s)" % (hhmm(asked), age(now, asked)))], [])
        pending = tx.get("pending_approval")
        if meter.get("tool_confirmation_pending") or pending:
            at = (pending or {}).get("at") or meter.get("ts_at")
            why = "tool approval pending (%s)" % age(now, at) if at is not None else "tool approval pending"
            ev = []
            if meter.get("tool_confirmation_pending"):
                ev.append(_ev(_path(s, "meter.json"), "tool_confirmation_pending at %s (%s)"
                              % (hhmm(meter.get("ts_at")), age(now, meter.get("ts_at")))))
            if pending:
                tool = pending.get("tool")
                ev.append(_ev(tx["path"], "approval pending%s at %s (%s)"
                              % ((" for " + tool) if tool else "", hhmm(pending["at"]), age(now, pending["at"]))))
            return Verdict("waiting on you", why, S2, ev, [])
        return None
    if is_auggie(s):
        meter = s.get("meter") or {}
        if meter.get("tool_confirmation_pending"):
            ts = meter.get("ts_at")
            ev_path = s.get("source_path") or _path(s, "meter.json")
            why = "tool approval pending (%s)" % age(now, ts) if ts is not None else "tool approval pending"
            return Verdict("waiting on you", why, S2,
                           [_ev(ev_path, "tool_confirmation_pending at %s (%s)" % (hhmm(ts), age(now, ts)))], [])
        return None
    asked = selector_open(s)
    if asked is None:
        return None
    return Verdict("waiting on you", "%s (%s)" % (SELECTOR, age(now, asked)), S2,
                   [_stamp_ev(s, ("activity.json", asked), now)], [])


def rule_waiting_on_you(s, now, cfg):
    charter = s.get("charter") or {}
    next_act = charter.get("next_act") or ""
    path = charter.get("path")
    match = WAITING.match(next_act)
    if match and int(match.group(1)) >= cfg["waiting_count"]:
        return Verdict("waiting on you", cut(next_act, WHY_CUT), S2, [_ev(path, next_act)], [])
    if next_act.startswith("RESPAWN:"):
        stop = holding_stop(s)
        if stop:
            return Verdict("waiting on you", "RESPAWN under a STOP file set %s" % hhmm(stop["mtime"]), S2,
                           [_ev(path, next_act), _ev(stop["path"], "STOP set %s" % hhmm(stop["mtime"]))], [])
        lines = sorted(s.get("chain_lines") or [], key=lambda c: c["at"] or 0)
        if lines and lines[-1]["kind"] == "stop":
            return Verdict("waiting on you", "RESPAWN, chain %s stopped %s" % (s.get("chain"), hhmm(lines[-1]["at"])),
                           S2, [_ev(path, next_act), _ev(s.get("ledger_path"), "line %d: stop" % lines[-1]["line"])], [])
    if next_act.startswith("STOPPED"):
        return Verdict("waiting on you", cut(next_act, WHY_CUT), S2, [_ev(path, next_act)], [])
    if is_agy(s):
        if s.get("parent_cid") is not None:
            return None
        meter = s.get("meter") or {}
        tx = s.get("agy_transcript") or {}
        state = (meter.get("agent_state") or "").lower()
        turn_at = tx.get("turn_ended_at") or tx.get("canceled_at")
        if turn_at is None and state == "idle":
            act = _agy_activity_at(s)
            turn_at = act[1] if act else None
        busy_children = bool(
            tx.get("swarm_waiting") is not None
            or (meter.get("running_subagents") or 0)
            or tx.get("open_subagents")
            or meter.get("swarm_active")
            or s.get("has_active_children")
        )
        if turn_at is not None and not busy_children:
            ev_path = tx["path"] if tx.get("at") is not None else _path(s, "meter.json")
            if now - turn_at > cfg["quiet"]:
                return Verdict("waiting on you", "idle at prompt since %s" % hhmm(turn_at), S2,
                               [_ev(ev_path, "idle since %s (%s)" % (hhmm(turn_at), age(now, turn_at)))], [])
        return None
    if is_auggie(s):
        meter = s.get("meter") or {}
        ts = meter.get("ts_at")
        ev_path = s.get("source_path") or _path(s, "meter.json")
        if ts is not None and now - ts > cfg["quiet"]:
            return Verdict("waiting on you", "idle at prompt since %s" % hhmm(ts), S2,
                           [_ev(ev_path, "idle since %s (%s)" % (hhmm(ts), age(now, ts)))], [])
        return None
    ended = quiet_after_turn(s, now, cfg)
    if ended is not None and not wake_pending(s, now) and not (s.get("working_children_count") or 0):
        return Verdict("waiting on you", "no loop armed since %s" % hhmm(ended), S2,
                       [_stamp_ev(s, ("turn-ended.json", ended), now, "turn ended"),
                        _stamp_ev(s, ("activity.json", _at(s.get("activity"))), now)
                        if s.get("activity") else _ev(_path(s, "activity.json"), "absent")], [])
    return None


def quiet_after_turn(s, now, cfg):
    """The turn's end when it ended after the activity, the newest tool was not an armed wake, no
    limit came after it, and every stamp and open call is past the quiet window; else None. A loop
    is not armed by the newest tool, so it waits on you unless an earlier turn's wake is pending."""
    if not turn_ended_after_activity(s) or (last_tool(s) == WAKE_TOOL and not wake_stopped(s)):
        return None
    ended = _at(s.get("turn_ended"))
    limited = s.get("limited")
    if limited and limited["at"] >= ended:
        return None
    recent = [at for _n, at in stamps(s)] + [c["at"] for c in s.get("calls") or [] if c.get("at")]
    if all(now - at > cfg["quiet"] for at in recent):
        return ended
    return None


def wake_due(s, now, cfg):
    """`(asleep since, due by)` of a sitting asleep on a wake still due, else None: the newest tool an
    armed wake, the turn ended after it, and its newest main stamp within the wake ceiling (due by that
    stamp and the ceiling); or a wake an earlier turn armed, still pending (due by its time and delay)."""
    pending = wake_pending(s, now)
    if pending is not None:
        return (pending["at"], pending["due"]) if now <= pending["due"] + WAKE_GRACE else None
    if not asleep(s):
        return None
    top = newest(main_stamps(s))
    if top is None or now - top[1] > cfg["wake_ceiling"]:
        return None
    return top[1], top[1] + cfg["wake_ceiling"]


def rule_idle(s, now, cfg):
    """ScheduleWakeup, the turn ended after it, and the wake still due; or a wake an earlier turn
    armed, still due by its time, delay and the grace, from the turn's end on (nice-1 ruling 5).
    For Antigravity: sleeping on swarm_wait/schedule, or ready at prompt within the quiet window."""
    if is_agy(s):
        meter = s.get("meter") or {}
        tx = s.get("agy_transcript") or {}
        state = (meter.get("agent_state") or "").lower()
        if tx.get("swarm_waiting") is not None:
            at = tx["swarm_waiting"]
            return Verdict("idle", "asleep on board since %s" % hhmm(at), "",
                           [_ev(tx["path"], "swarm_wait at %s (%s)" % (hhmm(at), age(now, at)))], [])
        if state == "idle" and not tx.get("open_command"):
            act = _agy_activity_at(s)
            at = act[1] if act else meter.get("ts_at")
            if at is not None and now - at <= cfg["quiet"]:
                ev = [_ev(_path(s, "meter.json"), "agent_state idle at %s (%s)"
                          % (hhmm(meter.get("ts_at")), age(now, meter.get("ts_at"))))]
                if tx.get("at") is not None:
                    ev.append(_ev(tx["path"], "last step at %s (%s)" % (hhmm(tx["at"]), age(now, tx["at"]))))
                return Verdict("idle", "ready at prompt %s" % age(now, at), "", ev, [])
        prompt_at = tx.get("turn_ended_at") or tx.get("canceled_at")
        if not state and prompt_at is not None and now - prompt_at <= cfg["quiet"]:
            return Verdict("idle", "ready at prompt %s" % age(now, prompt_at), "",
                           [_ev(tx["path"], "turn ended at %s (%s)" % (hhmm(prompt_at), age(now, prompt_at)))], [])
        return None
    if is_auggie(s):
        meter = s.get("meter") or {}
        state = (meter.get("agent_state") or "").lower()
        ts = meter.get("ts_at")
        ev_path = s.get("source_path") or _path(s, "meter.json")
        if state == "idle" and ts is not None and now - ts <= cfg["quiet"]:
            return Verdict("idle", "ready at prompt %s" % age(now, ts), "",
                           [_ev(ev_path, "agent_state idle at %s (%s)" % (hhmm(ts), age(now, ts)))], [])
        if ts is None and s.get("process") is not None:
            started = s.get("started")
            why = "open in terminal %s" % age(now, started) if started is not None else "open in terminal"
            return Verdict("idle", why, "", [_ev(ev_path, "auggie process live")], [])
        return None
    pending = wake_pending(s, now)
    if pending is not None:
        ended = _at(s.get("turn_ended"))
        if wake_due(s, now, cfg) is None or ended is None:
            return None
        wake = "ScheduleWakeup at %s (%s), due %s" % (hhmm(pending["at"]), age(now, pending["at"]),
                                                       hhmm(pending["due"]))
        return Verdict("idle", "asleep since %s, wake due by %s" % (hhmm(pending["at"]), hhmm(pending["due"])), "",
                       [_ev(pending["path"], wake), _stamp_ev(s, ("turn-ended.json", ended), now, "turn ended")], [])
    if not asleep(s):
        return None
    top = newest(main_stamps(s))
    if top is None or now - top[1] > cfg["wake_ceiling"]:
        return None
    due = top[1] + cfg["wake_ceiling"]
    return Verdict("idle", "asleep since %s, wake due by %s" % (hhmm(top[1]), hhmm(due)), "",
                   [_stamp_ev(s, ("activity.json", _at(s["activity"])), now)], [])


def helper_name(call):
    """A helper by its agent type or the description from its call, else `a helper`; never the call's
    `toolu_` file name (slice 4 ruling 2f)."""
    return call.get("agent") or call.get("description") or "a helper"


def rule_waiting_on_helper(s, now, cfg):
    if is_agy(s):
        meter = s.get("meter") or {}
        tx = s.get("agy_transcript") or {}
        n_meter = meter.get("running_subagents") or 0
        open_sub = tx.get("open_subagents")
        fresh_meter = meter.get("ts_at") is not None and now - meter["ts_at"] <= cfg["quiet"]
        fresh_sub = open_sub is not None and open_sub.get("at") is not None and now - open_sub["at"] <= cfg["quiet"]
        if (n_meter > 0 and fresh_meter) or fresh_sub:
            n = max(n_meter if fresh_meter else 0, open_sub["count"] if fresh_sub else 0)
            ev = []
            if n_meter > 0 and fresh_meter:
                ev.append(_ev(_path(s, "meter.json"), "%d running subagent%s at %s (%s)"
                              % (n_meter, "" if n_meter == 1 else "s",
                                 hhmm(meter["ts_at"]), age(now, meter["ts_at"]))))
            if fresh_sub:
                ev.append(_ev(tx["path"], "invoke_subagent open since %s (%s)"
                              % (hhmm(open_sub["at"]), age(now, open_sub["at"]))))
            return Verdict("waiting on a helper", "%d running subagent%s" % (n, "" if n == 1 else "s"), "", ev, [])
        n_children = s.get("working_children_count") or 0
        if n_children > 0 and tx.get("swarm_waiting") is None:
            ev_path = (s.get("swarm") or {}).get("path") or _path(s, "meter.json")
            return Verdict("waiting on a helper", "%d working child%s"
                           % (n_children, "" if n_children == 1 else "ren"), "",
                           [_ev(ev_path, "%d active worker%s" % (n_children, "" if n_children == 1 else "s"))], [])
        return None
    calls, fresh_helper = helper_signs(s, now, cfg)
    n_children = s.get("working_children_count") or 0
    if not calls and not fresh_helper and not n_children:
        return None
    if not calls and not fresh_helper and n_children > 0:
        ev_path = _path(s, "meter.json") if s.get("exists") else (s.get("dir") or "")
        return Verdict("waiting on a helper", "%d working child%s" % (n_children, "" if n_children == 1 else "ren"),
                       "", [_ev(ev_path, "%d active helper%s" % (n_children, "" if n_children == 1 else "s"))], [])
    helper = _at(s.get("helper_activity"))
    ev = [_ev(c["path"], "%s: an open call since %s (%s)" % (helper_name(c), hhmm(c["at"]), age(now, c["at"])))
          for c in calls]
    if helper is not None:
        stamp = s.get("helper_activity") or {}
        # A batch event (`PostToolBatch`) writes `"tool": null`: the event names it then.
        ev.append(_stamp_ev(s, ("helper-activity.json", helper), now,
                            "helper %s" % (stamp.get("tool") or stamp.get("event") or "?")))
    n = len(s.get("calls") or [])
    why = "%d open call%s" % (n, "" if n == 1 else "s") if n else "helper activity %s" % age(now, helper)
    # A sitting asleep on its wake while a helper works waits on the helper (nice-1 ruling 3); the
    # wake rides in the why.
    wake = wake_due(s, now, cfg)
    if wake is not None:
        why = "%s; wake due by %s" % (why, hhmm(wake[1]))
    return Verdict("waiting on a helper", why, "", ev, [])


def rule_busy(s, now, cfg):
    top = newest(main_stamps(s))
    young = starting(s, now, cfg)
    if young is not None:
        return Verdict("busy", "starting, no stamp yet (%d s)" % young, "",
                       [_ev(s.get("dir"), "no stamp yet; the directory %d s old" % young)], [])
    if is_agy(s):
        meter = s.get("meter") or {}
        tx = s.get("agy_transcript") or {}
        open_cmd = tx.get("open_command")
        if open_cmd and open_cmd.get("at") is not None and now - open_cmd["at"] <= cfg["quiet"]:
            tool = open_cmd.get("tool") or "run_command"
            at = open_cmd["at"]
            return Verdict("busy", "running %s %s" % (tool, age(now, at)), "",
                           [_ev(tx["path"], "%s open since %s (%s)" % (tool, hhmm(at), age(now, at)))], [])
        state = (meter.get("agent_state") or "").lower()
        act = _agy_activity_at(s)
        if state in AGY_BUSY_STATES and act is not None and now - act[1] <= cfg["quiet"]:
            return Verdict("busy", "%s %s" % (state, age(now, act[1])), "", [_stamp_ev(s, act, now)], [])
    if is_auggie(s):
        meter = s.get("meter") or {}
        state = (meter.get("agent_state") or "").lower()
        ts = meter.get("ts_at")
        ev_path = s.get("source_path") or _path(s, "meter.json")
        if state == "idle":
            return None
        if ts is not None and now - ts <= cfg["quiet"]:
            return Verdict("busy", "%s %s" % (state or "meter", age(now, ts)), "",
                           [_ev(ev_path, "%s at %s (%s)" % (state or "meter updated", hhmm(ts), age(now, ts)))], [])
        return None
    if top is not None and now - top[1] <= cfg["quiet"]:
        return Verdict("busy", "%s %s" % (top[0].replace(".jsonl", "").replace(".json", ""), age(now, top[1])), "",
                       [_stamp_ev(s, top, now)], [])
    night = s.get("night")
    if night and night.get("state") == "running" and s.get("night_pid_alive"):
        running = [r.get("id") for r in night["rows"] if r.get("state") == "running"]
        if running:
            return Verdict("busy", "night %s running row %s" % (night["night"], ", ".join(map(str, running))), "",
                           [_ev(night["path"], "running, pid %s alive" % night.get("pid"))], [])
    return None


def rule_unknown(s, now, cfg):
    errors = s.get("errors") or []
    if errors:
        first = errors[0]
        return Verdict("unknown", "%s %s" % (os.path.basename(first["path"]), first["what"]), "",
                       [_ev(e["path"], e["what"]) for e in errors], [])
    top = newest(stamps(s))
    ev = [_stamp_ev(s, top, now)] if top else [_ev(s.get("dir"), "no stamp")]
    return Verdict("unknown", "no rule fired", "", ev, [])


RULES = (rule_superseded, rule_worker_done, rule_helper_or_run, rule_handed_over, rule_gone, rule_limited,
         rule_selector, rule_stuck_a, rule_stuck_b, rule_stuck_c, rule_stuck_d, rule_stuck_e, rule_stuck_f,
         rule_waiting_on_you, rule_waiting_on_helper, rule_idle, rule_busy)


def attributes(s, now, cfg):
    out = []
    top = _agy_activity_at(s) if is_agy(s) else newest(stamps(s))
    if zone(s) in NOTICE and top is not None and now - top[1] <= cfg["quiet"]:
        out.append("past 80%")
    if s.get("dirty"):
        out.append("dirty")
    return out


def decide(session, now, cfg=None):
    """The session's Verdict: the first rule that fires, its evidence and its attributes.

    A misshapen or unreadable file reads as absent (`sources` notes it in `errors`,
    which the record's tool line names): the rules run on the readable fields, and
    `unknown` is left for an unreadable state directory or a session no rule fires
    for, when it names the noted files.
    """
    cfg = cfg or config()
    if session.get("exists") and not session.get("readable"):
        errors = session.get("errors") or [{"path": session.get("dir"), "what": "unreadable"}]
        return Verdict("unknown", "the state directory is unreadable", "",
                       [_ev(e["path"], e["what"]) for e in errors], attributes(session, now, cfg))
    for rule in RULES:
        verdict = rule(session, now, cfg)
        if verdict is not None:
            return verdict._replace(attributes=attributes(session, now, cfg))
    return rule_unknown(session, now, cfg)._replace(attributes=attributes(session, now, cfg))


# ---- the owner's moves -----------------------------------------------------

RANK = {"stuck": 0, "limited": 1, "waiting on you": 2, "question": 3}


def loop_line(session):
    """The session's `/loop` line, read from ps: its own, else its launcher's."""
    process = session.get("process") or {}
    return process.get("loop")


def _reenter(session):
    loop = loop_line(session)
    return "re-enter its loop in its terminal: %s" % cut(loop) if loop else "re-enter its loop in its terminal"


NOT_ON_DISK = "its start line is not on disk: add the /loop line"
NO_PATH = "its repo path is unknown"
SID_OPTIONS = ("--session-id", "--resume", "-r")


def last_restart(session):
    """The chain's newest `restart` line in the ledger, or None."""
    lines = [c for c in session.get("chain_lines") or [] if c["kind"] == "restart"]
    return max(lines, key=lambda c: (c["at"] or 0, c["line"])) if lines else None


CAP_WINDOW = 24 * 3600


def cap_reached(session, now):
    """`(restarts_24h, cap)` when the chain's newest `restart` line has reached its cap, else None.

    The line counts only when its `to_session` is this session and it is under 24 h old
    at `now` (slice 4 ruling 1c): an older line, or one that started another session,
    says nothing of this stall.
    """
    row = last_restart(session) or {}
    at = row.get("at")
    if row.get("to_session") != session.get("sid") or not isinstance(at, (int, float)) or now - at >= CAP_WINDOW:
        return None
    n, cap = row.get("restarts_24h"), row.get("cap")
    if isinstance(n, int) and isinstance(cap, int) and not isinstance(n, bool) and n >= cap:
        return n, cap
    return None


def _own_args(process):
    """The session's own claude line after its program word, its sid options dropped; None when none remain.

    The word after `--resume`, `-r` or `--session-id` goes with it only when it has the
    sid's shape; any other word stays (slice 4 ruling 1e).
    """
    words = (process.get("command") or "").split()[1:]
    out, i = [], 0
    while i < len(words):
        word = words[i]
        if word in SID_OPTIONS:
            i += 2 if i + 1 < len(words) and SID.match(words[i + 1]) else 1
            continue
        if word.split("=", 1)[0] in SID_OPTIONS and "=" in word:
            i += 1
            continue
        out.append(word)
        i += 1
    return " ".join(out) or None


def repo_path(session):
    """The path the restart line's `cd` takes: the session's repo, else its process cwd, each only when
    path-shaped (starts with `/`); None else. The ledger's `repo` is a name, never a path (slice 4 ruling 1d)."""
    for path in (session.get("repo"), session.get("cwd")):
        if isinstance(path, str) and path.startswith("/"):
            return path
    return None


def _no_path(session):
    """`; its repo path is unknown` for a chain whose restart line has no path to `cd` to, else empty."""
    return "; %s" % NO_PATH if session.get("chain") and repo_path(session) is None else ""


def _restart(session):
    """`(line, source)` for a chain stalled at RESPAWN (ruling 3), source 1 to 3; `(None, None)` without a chain
    or without a repo path."""
    chain = session.get("chain")
    row = last_restart(session) or {}
    repo = repo_path(session)
    if not chain or not repo:
        return None, None
    process = session.get("process") or {}
    args, source = ((process.get("launcher") or {}).get("args"), 1)
    if not args:
        args, source = _own_args(process), 2
    if not args:
        model = row.get("start_model")
        args, source = ("--model %s" % model if isinstance(model, str) and model else ""), 3
    line = "cd %s && agentik session run --chain %s --" % (shlex.quote(repo), shlex.quote(chain))
    words = " ".join(shlex.quote(w) for w in _claude_words(args))
    return (line + " " + words if words else line), source


def _claude_words(args):
    """A claude line's words for a shell: each option word its own, the prompt (from its first
    non-option word on) one word; `ps` keeps no quoting, so the prompt's words are joined by one space."""
    words = (args or "").split()
    i = 0
    while i < len(words):
        word = words[i]
        if not word.startswith("-") or word == "-":
            break
        valued = word in CLAUDE_VALUED and i + 1 < len(words)
        if valued and word in ("--resume", "-r") and not SID.match(words[i + 1]):
            valued = False
        i += 2 if valued else 1
    prompt = " ".join(words[i:])
    return words[:i] + ([prompt] if prompt else [])


def restart_line(session):
    """The line that restarts a chain stalled at RESPAWN, in the session's terminal; None without a chain."""
    return _restart(session)[0]


def agy_resume_line(session):
    """Paste-ready `cd <repo> && agy -r <cid>` for an Antigravity session, or `agy -r <cid>` without a path."""
    cid = session.get("sid")
    if not cid:
        return None
    repo = repo_path(session)
    if repo:
        return "cd %s && agy -r %s" % (shlex.quote(repo), shlex.quote(cid))
    return "agy -r %s" % shlex.quote(cid)


def unspawned_line(session):
    """`cd <repo> && agy -i "Read <handover> and continue"` for a handover written but never spawned; None
    without the written file."""
    path = (session.get("meter") or {}).get("handover_path")
    if not path:
        return None
    prompt = shlex.quote("Read %s and continue" % path)
    repo = repo_path(session)
    return "cd %s && agy -i %s" % (shlex.quote(repo), prompt) if repo else "agy -i %s" % prompt


def _move(rank, sid, repo, text, paste=None):
    return {"rank": rank, "sid": sid, "repo": repo, "text": text, "paste": paste}


def _lineage_tag(session):
    lin = session.get("lineage")
    if not lin or not lin.get("label"):
        return ""
    hname = lin.get("handover_name")
    return " (%s%s)" % (lin["label"], (", " + hname) if hname else "")


def _agy_tab_action(proc):
    """Action hint for a live Antigravity session without emitting `agy -r`."""
    if proc.get("tty"):
        return "switch to open terminal tab (%s)" % proc["tty"]
    if proc.get("pid") is not None:
        return "resume in its open terminal tab (pid %s)" % proc["pid"]
    return "resume in its open terminal tab"


def _agy_moves(session, verdict, name):
    v, why = verdict.name, verdict.why
    proc = session.get("process")
    detached_resume = agy_resume_line(session) if proc is None else None
    tab_note = _agy_tab_action(proc) if proc is not None else None
    text, paste = None, None
    succ = handed_over(session)
    if v == "waiting on you" and succ and why.startswith(HANDED):
        # The predecessor is spent: point the owner at the unattached successor, never back at it.
        pct = (session.get("meter") or {}).get("pct_context")
        pct_part = " (%.0f%%)" % pct if pct is not None else ""
        text = "%s  reached context limit%s - open successor session" % (name, pct_part)
        paste = agy_resume_line(dict(session, sid=succ["cid"]))
    elif v == "waiting on you" and why == UNSPAWNED:
        text = "%s: %s; launch it from the written file" % (name, why)
        paste = unspawned_line(session)
    elif v == "stuck":
        letter = why[1] if why.startswith("(") else ""
        if letter == "c" and zone(session) == "RESPAWN":
            pct = (session.get("meter") or {}).get("pct_context")
            if (session.get("meter") or {}).get("handover_state") == "requested":
                action = "%s and run agentik harness respawn" % (tab_note or "resume")
                text = "%s stalled at RESPAWN (%s%%): handover requested, no successor; %s" % (name, pct, action)
            else:
                action = "%s and hand over via charter" % (tab_note or "resume")
                text = "%s stalled at RESPAWN (%s%%); %s" % (name, pct, action)
            paste = detached_resume
        elif letter == "c":
            action = "%s and update its charter" % (tab_note or "resume")
            text = "%s is past its checkpoint and quiet; %s" % (name, action)
            paste = detached_resume
        elif letter == "b":
            detail = why[4:] if why.startswith("(b) ") else why
            text = "%s: %s; %s" % (name, detail, tab_note or "inspect or resume in its terminal")
            paste = detached_resume
        elif letter == "e":
            night = session.get("night") or {}
            res = night.get("resume") or []
            text = "%s: night %s %s; %s" % (name, night.get("night"), night.get("state"),
                                             "; ".join(res) or "the relay's status names its door")
            paste = res[0] if res else detached_resume
        else:
            text = "%s: %s" % (name, why)
            if tab_note:
                text += "; %s" % tab_note
            paste = detached_resume
    elif v == "limited":
        band = session.get("band") or {}
        reset = " (resets %s)" % hhmm(band["resets_at"]) if band.get("resets_at") else ""
        text = "%s hit %s; it waits on the reset%s or a model switch" % (name, why, reset)
    elif v == "waiting on you":
        if why.startswith(SELECTOR):
            text = "%s: %s; %s" % (name, why, tab_note or "answer it in its terminal")
        elif why.startswith("tool approval"):
            action = "%s to approve or deny" % tab_note if tab_note else "approve or deny in its terminal"
            text = "%s: %s; %s" % (name, why, action)
        else:
            text = "%s: %s; %s" % (name, why, tab_note or "resume in its terminal")
        paste = detached_resume
    if text is None:
        return []
    return [_move(RANK[v], session["sid"], session.get("repo_name"), text, paste)]


def _auggie_moves(session, verdict, name):
    v, why = verdict.name, verdict.why
    if v not in RANK:
        return []
    proc = session.get("process")
    if proc and proc.get("tty"):
        tab_note = "switch to terminal tab %s" % proc["tty"]
    elif proc and proc.get("pid") is not None:
        tab_note = "switch to terminal tab (pid %s)" % proc["pid"]
    else:
        tab_note = None
    if v == "stuck":
        letter = why[1] if why.startswith("(") else ""
        if letter == "c":
            pct = (session.get("meter") or {}).get("pct_context")
            pct_str = (" (%s%%)" % pct) if pct is not None else ""
            if zone(session) == "RESPAWN":
                text = "%s stalled at RESPAWN%s%s" % (name, pct_str, ("; " + tab_note) if tab_note else "")
            else:
                text = "%s is past its checkpoint and quiet%s" % (name, ("; " + tab_note) if tab_note else "")
        else:
            text = "%s: %s%s" % (name, why, ("; " + tab_note) if tab_note else "")
    elif v == "limited":
        text = "%s hit %s%s" % (name, why, ("; " + tab_note) if tab_note else "")
    else:
        text = "%s: %s%s" % (name, why, ("; " + tab_note) if tab_note else "")
    return [_move(RANK[v], session["sid"], session.get("repo_name"), text, None)]


def moves(session, verdict, name=None, now=None):
    """The owner's moves for one session: `[{rank, sid, repo, text, paste}]`; empty when none is the owner's.

    `paste` is the exact line to feed in, whole, or None (slice 3 ruling 2). `now` is the
    look's time, which the cap's 24 h window reads (slice 4 ruling 1c); the clock without it.
    """
    now = time.time() if now is None else now
    name = name or session.get("repo_name") or session["sid"][:8]
    if is_agy(session):
        return _agy_moves(session, verdict, name)
    if is_auggie(session):
        return _auggie_moves(session, verdict, name)
    if (session.get("host") in ("api", "local") or session.get("is_script")
            or str(session.get("sid") or "").startswith("pid-")):
        if verdict.name in RANK:
            return [_move(RANK[verdict.name], session["sid"], session.get("repo_name"),
                          "%s: %s" % (name, verdict.why))]
        return []
    v, why = verdict.name, verdict.why
    text, paste = None, None
    if v == "stuck":
        letter = why[1] if why.startswith("(") else ""
        if letter == "a":
            written = (session.get("respawn") or {}).get("written")
            paste, source = _restart(session)
            capped = cap_reached(session, now)
            if capped:
                text = "%s stalled at RESPAWN since %s: its launcher reached its cap of %d restarts in 24 h; " \
                       "restart it in its terminal" % (name, hhmm(written), capped[1])
            else:
                text = "%s stalled at RESPAWN since %s: no restart of chain %s; look at its launcher's terminal" % (
                    name, hhmm(written), session.get("chain"))
            if source == 3:
                text += "; %s" % NOT_ON_DISK
            text += _no_path(session)
        elif letter == "b":
            activity = session.get("activity") or {}
            tool = activity.get("tool", "?")
            text = "%s has %s %s call open since %s; answer its prompt or end the command in its terminal" % (
                name, article(tool), tool, hhmm(_at(activity)))
        elif letter == "c":
            text = "%s is past its checkpoint and quiet; bring its charter current and let it exit" % name
        elif letter == "d":
            text = "%s: its wake did not come; %s" % (name, _reenter(session))
            paste = loop_line(session)
        elif letter == "e":
            night = session.get("night") or {}
            resume = night.get("resume") or []
            text = "%s: night %s %s; %s" % (name, night.get("night"), night.get("state"),
                                             "; ".join(resume) or "the relay's status names its door")
            paste = resume[0] if resume else None
        else:
            text = "%s: %s" % (name, why)
    elif v == "limited":
        band = session.get("band") or {}
        if not no_window(band):
            reset = " (resets %s)" % hhmm(band["resets_at"]) if band.get("resets_at") else ""
            text = "%s hit %s; it waits on the reset%s or a model switch" % (name, why, reset)
        elif why not in METER_WHY:
            text = "%s hit %s, no usage limit; %s" % (name, why, _reenter(session))
            paste = loop_line(session)
        else:
            reset = "the reset (week resets %s)" % hhmm(band["resets_at"]) if band.get("resets_at") else "the week's reset"
            text = "%s hit %s; it waits on %s or a model switch" % (name, why, reset)
    elif v == "waiting on you":
        if why.startswith(SELECTOR):
            text = "%s: %s; answer it in its terminal" % (name, why)
        elif why.startswith("WAITING"):
            ended = _at(session.get("turn_ended"))
            text = "%s stopped at its %s (%s); %s" % (name, why.split(":")[0], hhmm(ended), _reenter(session))
            paste = loop_line(session)
        elif why.startswith("RESPAWN under "):
            stop = holding_stop(session) or {}
            text = "%s holds at RESPAWN under the STOP file %s" % (name, stop.get("path"))
            paste = stop.get("path")
        elif why.startswith("RESPAWN"):
            text = "%s at RESPAWN and its chain stopped; restart its launcher in its terminal%s" % (
                name, _no_path(session))
            paste = restart_line(session)
        elif why.startswith("STOPPED"):
            text = "%s says %s" % (name, cut(why, 80))
        else:
            text = "%s: %s; %s" % (name, why, _reenter(session))
            paste = loop_line(session)
    if text is None:
        return []
    return [_move(RANK[v], session["sid"], session.get("repo_name"), text, paste)]


def question_moves(sessions, copy_safe=False):
    """One move per repo with open questions, among the sessions given."""
    out, seen = [], set()
    for s in sessions:
        repo = s.get("repo")
        if not repo or repo in seen or not s.get("open_questions"):
            continue
        seen.add(repo)
        qs = s["open_questions"]
        rname = s.get("repo_name") or os.path.basename(repo)
        if copy_safe:
            m = re.match(r"^(\d+)\.\s*(.*)$", str(qs[0]).strip())
            more = " (+%d more)" % (len(qs) - 1) if len(qs) > 1 else ""
            rpath = repo_path(s)
            if m:
                num, title = m.group(1), m.group(2)
                text = "%s  open decision #%s: %s%s" % (rname, num, title, more)
                cmd = "agentik decisions ask %s" % num
            else:
                text = "%s  open decision: %s%s" % (rname, str(qs[0]).strip(), more)
                cmd = "agentik decisions ask"
            paste = ("cd %s && %s" % (shlex.quote(rpath), cmd)) if rpath else cmd
            out.append(_move(RANK["question"], None, rname, text, paste))
        else:
            more = " and %d more" % (len(qs) - 1) if len(qs) > 1 else ""
            out.append(_move(RANK["question"], None, rname,
                             "%s has open question %s%s; %s in %s" % (rname, qs[0], more, ASK, rname), ASK))
    return out


SPEC_MOVES = 6


class SpecMove(dict):
    """A move of `spec_moves`: a plain move to every reader and in its JSON, and one the band's
    line and the glyph count as an open question (packet ob8-spec-moves R5a)."""


def is_spec_move(move):
    """True for a move of `spec_moves`."""
    return isinstance(move, SpecMove)


def _plural(n, word, words):
    return "%d %s" % (n, word if n == 1 else words)


def _spec_number(value):
    """A revision as the tool wrote it, a whole float without its `.0`."""
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def spec_moves(reads):
    """The spec tool's answers as moves, rank `question`, no sid (packet ob8-spec-moves R3, R4).

    `reads` is `sources.spec_reads`'s list. Per checkout: each waiting revision, each key's held
    ids and open proposals, then its unreadable files. A move whose kind, key, revision and counts
    equal an earlier one's is left out; past 6, one move counts the rest. A key is shown through
    `term.clean`, which removes a whole escape sequence and the line, direction and zero-width
    characters, and cut (R4, R9); a key or path that `term.clean` would change is never pasted.
    """
    found, seen = [], set()

    def shown(key):
        return cut(term.clean(key).strip())

    def pure(text):
        return term.clean(text) == text

    def add(ident, name, text, paste):
        if ident not in seen:
            seen.add(ident)
            found.append(SpecMove(_move(RANK["question"], None, name, text, paste)))

    for read in reads or ():
        top, name = read["top"], read["repo"]
        cd = "cd %s && " % shlex.quote(top)
        safe = cd + "agentik spec status --check"
        check = read.get("check") or {}
        status = read.get("status") or {}
        for w in check.get("waiting", ()):
            key, path = w["key"], w["path"]
            add(("waiting", key, w["revision"]), name,
                "%s  requirements %s revision %s waits for its intake" % (
                    name, shown(key), _spec_number(w["revision"])),
                "agentik spec intake %s" % shlex.quote(path) if pure(key) and pure(path) else safe)
        for k in status.get("keys", ()):
            key = k["key"]
            label = shown(key)
            paste = cd + "agentik spec status %s" % shlex.quote(key) if pure(key) else safe
            held = k["counts"].get("held")
            if isinstance(held, int) and not isinstance(held, bool) and held > 0:
                add(("held", key, k.get("revision"), held), name,
                    "%s  requirements %s: %d held by an open question" % (name, label, held), paste)
            props = k["proposals"]
            if props:
                stale = sum(1 for p in props if isinstance(p, dict) and p.get("stale") is True)
                add(("proposals", key, k.get("revision"), len(props), stale), name,
                    "%s  requirements %s: %s%s" % (name, label, _plural(len(props), "open proposal", "open proposals"),
                                                   " (%d stale)" % stale if stale else ""), paste)
        unreadable = check.get("unreadable") or []
        if unreadable:
            add(("unreadable", len(unreadable)), name,
                "%s  %s cannot be read" % (name, _plural(len(unreadable), "requirements file", "requirements files")),
                safe)
    if len(found) > SPEC_MOVES:
        rest = len(found) - SPEC_MOVES
        found = found[:SPEC_MOVES] + [SpecMove(_move(RANK["question"], None, "requirements",
                                                     "requirements  %s" % _plural(rest, "more move", "more moves"),
                                                     "agentik spec status"))]
    return found


def is_live(verdict):
    return verdict.name != "gone"

