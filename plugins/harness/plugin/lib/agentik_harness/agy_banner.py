"""The Antigravity Studio Next Move: a blocker record and the one move rendered from it.

Pure functions over plain data. A blocker record says why a conversation stopped on the
person and what to send it next: its state, and for a blocker its kind, a one-line summary,
the exact suggested prompt and the repository. `step` moves a record on one of four events
by a closed table, `load_record` validates a record read back, and `next_move` picks one
move from a set of conversations, with its status-bar segment, its paste line and its prompt.

Limits:
- A record is what hooks and the agent reported, not an observation of the conversation.
- The module does not know whether a terminal holds a conversation. It suggests `agy -r`
  only on a conversation whose record says it stopped on a person and whose meter shows
  nothing running since: no busy state newer than the record, no subagent, no `/swarm`
  wave or worker, no tool approval pending and no handover.
- It authenticates nothing: a record or a meter is trusted as far as its shape is valid.
- Where the record lives is its caller's: this module reads and writes no file, starts no
  process and reads no environment or clock (`now` is always an argument,
  an int from 0 to 2**53).
- A text is accepted or refused whole, never cleaned, so the prompt shown is the prompt
  written. No function changes a mapping it is given.
"""

import collections
import math
import re
import shlex
import unicodedata

__all__ = [
    "SCHEMA", "STATES", "EVENTS", "KINDS", "BlockerError", "NextMove", "load_record",
    "step", "next_move", "resume_command", "detail_lines",
]

SCHEMA = "agentik.agy-next/1"
STATES = ("unknown", "running", "stopped", "blocked", "handed")
EVENTS = ("start", "stop", "block", "hand")
KINDS = ("question", "approval", "decision")

_TIME_MAX = 2 ** 53
_CID_RE = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}\Z")
_TEXT_CAPS = {"summary": 120, "prompt": 500, "repo": 1024}
_BLOCK_FIELDS = ("kind", "summary", "prompt", "repo")
_REFUSED_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Zl", "Zp"))
_EVENT_STATE = {"start": "running", "stop": "stopped", "block": "blocked", "hand": "handed"}
_EVENT_TAKES = {
    "start": (),
    "stop": (),
    "block": _BLOCK_FIELDS,
    "hand": ("successor_cid",),
}


class BlockerError(ValueError):
    """A refused argument; the message names the argument and never holds its value."""


NextMove = collections.namedtuple(
    "NextMove", "kind conversation_id segment command prompt others")


def _valid_cid(value):
    return type(value) is str and bool(_CID_RE.match(value)) and ".." not in value


def _valid_time(value):
    """R14: an `int` from 0 to 2**53, so every record round-trips through JSON on any Python."""
    return type(value) is int and 0 <= value <= _TIME_MAX


def _valid_text(value, cap):
    if type(value) is not str or not value or len(value) > cap or value != value.strip():
        return False
    return not any(unicodedata.category(ch) in _REFUSED_CATEGORIES for ch in value)


def _valid_field(name, value):
    if name == "kind":
        return type(value) is str and value in KINDS
    if not _valid_text(value, _TEXT_CAPS[name]):
        return False
    return name != "repo" or value.startswith("/")


def _load(doc, cid):
    if not isinstance(doc, dict):
        return None
    schema = doc.get("schema")
    if type(schema) is not str or schema != SCHEMA:
        return None
    own = doc.get("conversation_id")
    if not _valid_cid(own):
        return None
    if cid is not None and (not _valid_cid(cid) or own != cid):
        return None
    state = doc.get("state")
    if type(state) is not str or state not in STATES or state == "unknown":
        return None
    since = doc.get("since")
    if not _valid_time(since):
        return None
    out = {"schema": SCHEMA, "conversation_id": own, "state": state, "since": since}
    if state == "blocked":
        for name in _BLOCK_FIELDS:
            value = doc.get(name)
            if not _valid_field(name, value):
                return None
            out[name] = value
    elif state == "handed":
        succ = doc.get("successor_cid")
        if not _valid_cid(succ) or succ == own:
            return None
        out["successor_cid"] = succ
    return out


def load_record(doc, cid=None):
    """A new dict of `doc`'s record keys where it is a valid record (of `cid`, where given), else None.

    Keys the record does not name are dropped. It never raises.
    """
    try:
        return _load(doc, cid)
    except Exception:
        return None


def step(record, event, cid, now, kind=None, summary=None, prompt=None, repo=None,
         successor_cid=None):
    """The record after `event` on conversation `cid` at time `now`, by the closed table.

    `record` is read by `load_record(record, cid)`; None there is state `unknown`. A
    `handed` record never changes. `since` is `now` where the state changes or a block is
    replaced, and the old `since` otherwise. A refused argument raises `BlockerError`.
    """
    if not _valid_cid(cid):
        raise BlockerError("cid: not a valid conversation id")
    if type(event) is not str or event not in EVENTS:
        raise BlockerError("event: not one of %s" % ", ".join(EVENTS))
    if not _valid_time(now):
        raise BlockerError("now: not an int from 0 to 2**53")
    given = {
        "kind": kind, "summary": summary, "prompt": prompt, "repo": repo,
        "successor_cid": successor_cid,
    }
    for name in ("kind", "summary", "prompt", "repo", "successor_cid"):
        if given[name] is not None and name not in _EVENT_TAKES[event]:
            raise BlockerError("%s: not taken by this event" % name)
    if event == "block":
        for name in _BLOCK_FIELDS:
            if not _valid_field(name, given[name]):
                raise BlockerError("%s: missing or refused" % name)
    if event == "hand" and (not _valid_cid(successor_cid) or successor_cid == cid):
        raise BlockerError("successor_cid: missing, not a valid conversation id, or the cid itself")

    prev = load_record(record, cid)
    state = prev["state"] if prev is not None else "unknown"
    if state == "handed":
        return prev
    new_state = _EVENT_STATE[event]
    if new_state != state or event == "block":
        since = now
    else:
        since = prev["since"]
    out = {"schema": SCHEMA, "conversation_id": cid, "state": new_state, "since": since}
    if event == "block":
        for name in _BLOCK_FIELDS:
            out[name] = given[name]
    elif event == "hand":
        out["successor_cid"] = successor_cid
    return out


_SEGMENT_MAX = 96
_REPO_NAME_MAX = 24
_ELLIPSIS = "..."
_NO_MOVE = NextMove("none", None, None, None, None, 0)
_EMPTY_FLAGS = (
    "swarm_active", "swarm_worker", "tool_confirmation_pending", "swarm_worker_names",
    "parent_cid", "successor_cid",
)


def _finite_number(value):
    if type(value) is int:
        return True
    return type(value) is float and math.isfinite(value)


def _nothing_runs(meter, record):
    """R6: the meter shows nothing running since the blocked record, or False."""
    if not isinstance(meter, dict) or meter.get("conversation_id") != record["conversation_id"]:
        return False
    return _meter_quiet(meter, record["since"])


def _meter_quiet(meter, since):
    """R6's meter conditions: nothing runs, or the busy state is older than `since`.

    With `since` None (no record of the meter's conversation to compare) a busy state counts.
    """
    if "handover_state" in meter and meter["handover_state"] != "none":
        return False
    for name in _EMPTY_FLAGS:
        if bool(meter.get(name)):
            return False
    if "running_subagents" in meter:
        subs = meter["running_subagents"]
        if type(subs) is not int or subs != 0:
            return False
    if "agent_state" not in meter:
        return True
    state = meter["agent_state"]
    if type(state) is str and state == "idle":
        return True
    if since is None:
        return False
    updated = meter.get("updated_at_epoch")
    return _finite_number(updated) and updated < since


def _busy_meter_cid(meter, record):
    """R15: the conversation whose meter reads busy, whatever the pair's record holds, or None."""
    try:
        cid = meter.get("conversation_id") if isinstance(meter, dict) else None
    except Exception:
        return None
    if not _valid_cid(cid):
        return None
    try:
        since = record["since"] if record is not None and record["conversation_id"] == cid else None
        quiet = _meter_quiet(meter, since) is True
    except Exception:
        quiet = False
    return None if quiet else cid


def _attachable(meter, record):
    try:
        return record["state"] == "blocked" and _nothing_runs(meter, record) is True
    except Exception:
        return False


def _record_key(record):
    """Of two attachable records of one conversation the newer wins, then the larger text, so input order never matters."""
    return (record["since"], record["kind"], record["summary"], record["prompt"], record["repo"])


def _here_key(record):
    """R16: the newest record of `here` decides; at one `since` the state, then the text."""
    return (record["since"], record["state"]) + tuple(
        record.get(name, "") for name in ("kind", "summary", "prompt", "repo", "successor_cid"))


def _pairs(sessions):
    out = []
    for item in sessions:
        if isinstance(item, (tuple, list)) and len(item) == 2:
            out.append((item[0], item[1]))
    return out


def _repo_name(repo):
    name = repo.rstrip("/").rsplit("/", 1)[-1] or "/"
    return name[:_REPO_NAME_MAX]


def _segment(head, summary, others):
    tail = " (+%d)" % others if others > 0 else ""
    room = _SEGMENT_MAX - len(head) - len(tail)
    if len(summary) > room:
        summary = summary[:max(room - len(_ELLIPSIS), 0)] + _ELLIPSIS
    return head + summary + tail


def _meter_handed(meter, here):
    """R4: the meter is `here`'s and shows a handover (`handover_state` != 'none' or truthy `successor_cid`)."""
    try:
        cid = meter.get("conversation_id") if isinstance(meter, dict) else None
    except Exception:
        return False
    if not _valid_cid(cid) or cid != here:
        return False
    try:
        if "handover_state" in meter and meter["handover_state"] != "none":
            return True
        return bool(meter.get("successor_cid"))
    except Exception:
        return True


def _next_move(sessions, here):
    here_ok = _valid_cid(here)
    here_records = []
    here_handed = False
    candidates = {}
    excluded = set()
    for meter, doc in _pairs(sessions):
        record = load_record(doc)
        busy = _busy_meter_cid(meter, record)
        if busy is not None:
            # R15: a meter that reads busy excludes its conversation before any other branch.
            excluded.add(busy)
        if here_ok and _meter_handed(meter, here):
            # R4: a meter of `here` showing a handover gives no `here` move.
            here_handed = True
        if record is None:
            continue
        cid = record["conversation_id"]
        if here_ok and cid == here:
            if record["state"] == "handed":
                here_handed = True
            here_records.append(record)
            continue
        if not _attachable(meter, record):
            # R13: one pair of a conversation that is not attachable excludes it, in any order.
            excluded.add(cid)
        elif cid not in candidates or _record_key(record) > _record_key(candidates[cid]):
            candidates[cid] = record
    for cid in excluded:
        candidates.pop(cid, None)
    here_record = None if here_handed else (max(here_records, key=_here_key) if here_records else None)
    if here_record is not None and here_record["state"] != "blocked":
        # R16: a newer running, stopped or handed record of `here` gives no `here` move.
        here_record = None
    if here_record is not None:
        others = len(candidates)
        segment = _segment("NEXT here: ", here_record["summary"], others)
        return NextMove("here", here, segment, None, here_record["prompt"], others)
    if not candidates:
        return _NO_MOVE
    record = min(candidates.values(), key=lambda r: (r["since"], r["conversation_id"]))
    cid = record["conversation_id"]
    others = len(candidates) - 1
    head = "NEXT %s %s %s: " % (record["kind"], _repo_name(record["repo"]), cid[:8])
    segment = _segment(head, record["summary"], others)
    command = resume_command(record["repo"], cid)
    return NextMove("attach", cid, segment, command, record["prompt"], others)


def next_move(sessions, here=None):
    """One Studio Next Move from `(meter, record)` pairs; `here` is the conversation shown.

    The newest record of `here`, where it is blocked and `here` has not handed over, gives kind
    `here` (no command); a busy meter of `here` with no handover still gives the `here` move.
    Where any pair holds a `handed` record of `here` (at any `since`) or a meter of `here` with
    `handover_state` present and not `"none"` or a truthy `successor_cid`, `here` gets no `here`
    move and the attach branch runs instead (`here` still never attaches).
    Otherwise the oldest blocked conversation whose meter shows nothing running since (R6),
    other than `here`, gives kind `attach` with its `agy -r` paste line; a conversation
    with any pair that is not attachable (a busy meter, a newer record) never attaches,
    whatever the order of the pairs, and a meter that reads busy excludes its own
    conversation whatever the record beside it holds. Otherwise kind
    `none`. `others` counts the remaining attachable conversations. It never raises.
    """
    try:
        return _next_move(sessions, here)
    except Exception:
        return _NO_MOVE


def resume_command(repo, cid):
    """The paste line `cd <quoted repo> && agy -r <cid>`, with no `-i`: the person sends the prompt."""
    if not _valid_field("repo", repo):
        raise BlockerError("repo: missing or refused")
    if not _valid_cid(cid):
        raise BlockerError("cid: not a valid conversation id")
    return "cd %s && agy -r %s" % (shlex.quote(repo), cid)


def detail_lines(move):
    """The lines under the segment: the paste line and the prompt to send, or the prompt alone."""
    if not isinstance(move, NextMove):
        return []
    if move.kind == "attach":
        return [move.command, "then send: " + move.prompt]
    if move.kind == "here":
        return ["send: " + move.prompt]
    return []
