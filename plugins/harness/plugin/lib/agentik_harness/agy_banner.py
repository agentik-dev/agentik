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
  process and reads no environment or clock (`now` is always an argument).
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
    if type(value) is int:
        return value >= 0
    if type(value) is float:
        return math.isfinite(value) and value >= 0
    return False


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
        raise BlockerError("now: not a finite int or float at least 0")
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


def next_move(sessions, here=None):
    raise NotImplementedError


def resume_command(repo, cid):
    raise NotImplementedError


def detail_lines(move):
    raise NotImplementedError
