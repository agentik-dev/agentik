"""What wakes a session started with `run --wake-work`: design/71 section 5, stages 2 and 3.

Stage 2. The charter's Next act registers it: a line that opens WAITING and names exactly one ID, of a
line this checkout sent or of a gate job. The reply that closes that line as `done` or
`declined`, or that job's result, wakes the session once.

Stage 3. A Next act that is ready, with the session idle for IDLE_FOR since its last turn ended,
wakes it once for each idle turn.

The limits, kept in the chain's folder in COUNT before each send, so that a supervisor started
again goes on counting: with a wake for ready work among them, four wakes an hour over all stages;
none for ready work after NO_PROGRESS accepted ones in a row without progress, until the owner
types; and at most MOST_IDLE in a launch without owner input. The successor of a handoff is
another launch. Progress is a changed Next act that is ready, or a commit by the chain's own
checkpoint, which leaves COMMITTED; a handoff is one. The prompt hook leaves TYPED for the owner's
input. What cannot be read, or cannot be kept, is no wake.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from contextlib import suppress
from pathlib import Path

from . import charter, codex_chain, codex_wake, gate, lines, store, waiter

ANSWERS = ("done", "declined")      # `waits` closes a request and answers nothing
IDLE_FOR = 1800.0                   # s since the last turn ended before ready work wakes it
NO_PROGRESS = 2
MOST_IDLE = 8
COUNT, TYPED, COMMITTED = "wake-work.json", "wake-typed.json", "wake-commit.json"
_START = re.compile(r"\[agentik chain [A-Za-z0-9._-]+ [0-9a-f]{16}\]\Z")    # codex_chain.tag
# A Next act that opens so, in any case of letters, waits, is done, is held, or is the owner's.
# Each opening ends at a word's end, so `waiter.py: ...` and `ownership ...` are ready work.
NOT_READY = ("waiting", "waits", "stalled", "wait", "none", "no pending work", "nothing pending",
             "hand:", "the owner", "owner", "stop", "held", "hold", "on hold", "paused", "blocked",
             "nothing ready", "nothing is ready", "nothing in the build order is ready",
             "after owner", "after the owner", "when the owner", "ask the owner")
_NOT_READY = re.compile("(?:" + "|".join(re.escape(w) + (r"(?!\w)" if w[-1].isalnum() else "")
                                         for w in NOT_READY) + ")", re.IGNORECASE)
_MARKUP = re.compile(r"(?:[\s>*_`~+:.-]|\d+[.)]\s)*")
_RESPAWN = re.compile(r"RESPAWN\b", re.IGNORECASE)
_JOB = re.compile(r"(?<![\w-])\d{8}-\d{6}-[1-9]\d{0,11}(?![\w-])")          # as gate.ID
_LINE = re.compile(r"(?<![\w-])[0-9a-f]{12}(?![\w-])")                      # as lines.ID


def act(cwd, directory) -> str | None:
    """The first Next act line of the newest charter in the launch's `directory`, or the line
    after it where it is the RESPAWN mark alone. None where there is none, two share the newest
    date and number, it is closed, or it cannot be read."""
    if not charter.codex_directory(cwd, directory):
        return None
    folder = Path(cwd).resolve() / directory
    try:
        found = [(m[1], int(m[2]), p) for p in folder.iterdir()
                 if (m := charter.NAME.match(p.name))]
        top = max((f[:2] for f in found), default=None)
        newest = [p for *number, p in found if tuple(number) == top]
        if len(newest) != 1 or newest[0].is_symlink():
            return None
        text = charter._read_regular(newest[0])[0].decode("utf-8")
    except (OSError, ValueError):
        return None
    if any(line.startswith(charter.EXIT_MARK) for line in text.splitlines()):
        return None
    line = charter.next_act_line(text)
    return _after_mark(text) if line and _mark_alone(line) else line


def _mark_alone(line) -> bool:
    """Whether a Next act line is the RESPAWN mark and nothing else, its markup aside."""
    text = " ".join(line.split())
    text = text[_MARKUP.match(text).end():]
    if not (m := _RESPAWN.match(text)):
        return False
    rest = text[m.end():]
    return not rest[_MARKUP.match(rest).end():]


def _after_mark(text) -> str | None:
    """The Next act's second line that is not blank, by the rule of `charter.next_act_line`:
    only where the raw text and `continuity.prose` agree on it, so never from inside a fence."""
    from agentik_core import continuity

    def second(t):
        found = [line.rstrip() for line in charter._next_act_lines(t) if line.strip()]
        return found[1] if len(found) > 1 else None

    line = second(text)
    return line if line and line == second(continuity.prose(text)) else None


def named(line) -> str | None:
    """The one ID a Next act that opens WAITING names; None for none, and for two of any kind."""
    if not line or not charter.WAITING.match(line):
        return None
    ids = set(_JOB.findall(line)) | set(_LINE.findall(_JOB.sub(" ", line)))
    return ids.pop() if len(ids) == 1 else None


def ready(line) -> str | None:
    """The act a Next act line asks for, with its list mark, emphasis and leading RESPAWN cut;
    None where it is not ready."""
    text = " ".join((line or "").split())
    text = text[_MARKUP.match(text).end():]
    if m := _RESPAWN.match(text):
        text = text[m.end():]
        text = text[_MARKUP.match(text).end():]
    return None if not text or _NOT_READY.match(text) else text


def arrived(state, checkout, name) -> bool:
    """Whether what `name` stands for is here: the job's whole result, whatever its exit, or a
    reply still in the inbox that closes a line `checkout` sent, as one of ANSWERS."""
    if gate.ID.match(name):
        found = gate._load(gate.result_path(state, name))
        return isinstance(found, dict) and found.get("id") == name and "exit" in found
    for p in lines._oldest(lines.box(state, checkout)):
        ptr = lines._load(p)
        if (isinstance(ptr, dict) and ptr.get("closes") == name
                and waiter._takable([(p, ptr)], checkout) and _answered(state, checkout, ptr)):
            return True
    return False


def _answered(state, checkout, reply) -> bool:
    """By the closed line itself, in the box of the checkout that closed it, which sent `reply`."""
    lid = reply["closes"]
    sent = lines._load(lines.box(state, reply["from"]) / lines.CLOSED / f"{lid}.json")
    sent = lines.valid(sent, lid, None, from_checkout=False, waits=True, printed=True)
    return (sent is not None and lines.same(sent.get("from") or "", checkout)
            and (sent.get("closed") or {}).get("as") in ANSWERS)


# ---- what the hook and the checkpoint leave for the count ----

def _leave(env, name, **more):
    """One mark in the folder of the hook's own launch, only where it opted in to stages 2 and 3."""
    _, folder, gen = codex_wake.where(env)
    launch = codex_chain.chain._json(folder / "launch.json") or {}
    if launch.get("gen") == gen and launch.get("wake_work") is True:
        store.write_private(folder / name, json.dumps(dict(more, at=time.time_ns())))


def typed(env, text):
    """The prompt hook, for a prompt that is no wake and no helper's: owner input, unless it is
    the start prompt the chain gave Codex. A mark not left keeps the count as it was."""
    if not _START.search(text.rstrip()):
        with suppress(OSError, ValueError, RecursionError):
            _leave(env, TYPED)


def committed(env, sha):
    """A checkpoint of this chain that made a commit and no handoff."""
    if sha and env.get("CLAUDE_SESSION_HELPER") != "1":
        with suppress(OSError, ValueError, RecursionError):
            _leave(env, COMMITTED, sha=sha)


def _mark(path):
    """What tells one mark from the next; None for none left yet."""
    doc = codex_wake.read_json(path)
    if doc is not None and type(doc.get("at")) is not int:
        raise ValueError(f"cannot read {path.name}")
    return doc and doc["at"]


class Count:
    """The wakes of a chain whose launches opted in, as COUNT holds them:

    launch, typed    the launch and the owner's mark they are counted for
    at               [time, stage] of each in the last hour
    wakes, idle      stage 3's: since the owner typed or a handoff; accepted in a row, no progress
    out              the last one offered, until what it came to is known
    base             the act and the commit that the one after `idle` is judged against
    """

    def __init__(self, home, launch, issued, idle, line):
        """Read, and brought to now: `idle` is the marker and `line` the Next act."""
        self.home, self.issued, self.idle_turn = home, issued, idle
        self.act = _digest(ready(line))
        self.commit = _mark(home / COMMITTED)
        held = codex_wake.read_json(home / COUNT)
        self.doc = d = _whole(held) if held is not None else {
            "launch": issued, "typed": None, "at": [], "wakes": 0, "idle": 0, "out": None,
            "base": None}
        before = json.dumps(d)
        self._settle(launch, _mark(home / TYPED))
        if held is not None and json.dumps(d) != before:
            self.write()

    def _settle(self, launch, typed):
        d, out, settled = self.doc, self.doc["out"], False
        handed = d["launch"] != self.issued and launch.get("incoming") is True
        if handed:
            d["wakes"] = 0
        d["launch"] = self.issued
        if typed != d["typed"]:
            d.update(typed=typed, wakes=0, idle=0, out=None, base=None)
            return
        if out and (out["launch"] != self.issued
                    or self.idle_turn is not None and self.idle_turn["turn"] != out["turn"]):
            # Its turn is over. One the last supervisor never judged is taken as accepted.
            d["out"] = None
            if out["started"] or out["launch"] != self.issued or self._accepted(out):
                d["idle"], d["base"], settled = d["idle"] + 1, [out["act"], out["commit"]], True
        # Two without progress stand until the owner types, whatever changes later.
        if d["base"] and (settled or d["idle"] < NO_PROGRESS) and (
                handed or self.commit != d["base"][1]
                or self.act is not None and self.act != d["base"][0]):
            d.update(idle=0, base=None)

    def _accepted(self, out):
        done = codex_wake.read_json(self.home / codex_wake.ACCEPTED) or {}
        return (done.get("thread"), done.get("turn")) == (out["thread"], out["turn"])

    def why_not(self, stage, now):
        """None where one more wake of `stage` is within the limits, else the limit it meets."""
        stages = [s for at, s in self.doc["at"] if abs(now - at) < waiter.HOUR]
        if len(stages) >= waiter.MOST and 3 in (stage, *stages):
            return "four wakes in the last hour"
        if stage == 3 and self.doc["idle"] >= NO_PROGRESS:
            return "two wakes made no progress; no more for ready work until the owner types"
        if stage == 3 and self.doc["wakes"] >= MOST_IDLE:
            return "eight wakes for ready work; no more until the owner types"
        return None

    def spend(self, stage, now):
        """One more, kept before it is sent. Raises OSError where it cannot be."""
        d = self.doc
        d["at"] = [[at, s] for at, s in d["at"] if abs(now - at) < waiter.HOUR][-15:] + [[now, stage]]
        if stage == 3:
            d["wakes"] += 1
            d["out"] = {"thread": self.idle_turn["thread"], "turn": self.idle_turn["turn"],
                        "launch": self.issued, "act": self.act, "commit": self.commit,
                        "started": False}
        self.write()

    def write(self):
        store.write_private(self.home / COUNT, json.dumps(self.doc))


def _digest(act):
    return act and hashlib.sha256(act.encode("utf-8", "surrogatepass")).hexdigest()


def _whole(d):
    """The held count, only with every member of its kind."""
    out, base = d.get("out"), d.get("base")
    if not (isinstance(d.get("launch"), str) and type(d.get("typed")) in (int, type(None))
            and all(type(d.get(k)) is int and d[k] >= 0 for k in ("wakes", "idle"))
            and isinstance(d.get("at"), list)
            and all(isinstance(v, list) and len(v) == 2 and type(v[0]) in (int, float)
                    and v[1] in (1, 2, 3) for v in d["at"])
            and (out is None or isinstance(out, dict) and type(out.get("started")) is bool
                 and {"thread", "turn", "launch", "act", "commit"} <= set(out))
            and (base is None or isinstance(base, list) and len(base) == 2)):
        raise ValueError(f"cannot read {COUNT}")
    return d


def ended(home, started):
    """What the wake for ready work came to: `started` for one a failed hook let through, which
    counts as an accepted one, else one that never began a turn."""
    with suppress(OSError, ValueError, RecursionError):
        doc = codex_wake.read_json(home / COUNT)
        if doc and _whole(doc)["out"]:
            doc["out"] = dict(doc["out"], started=True) if started else None
            store.write_private(home / COUNT, json.dumps(doc))


class Work:
    """One look at the work of a launch that opted in, under the checkout's lock."""

    def __init__(self, chain, launch, checkout, thread, issued):
        self.cwd, self.directory = chain.cwd, launch.get("charter_dir")
        self.state, self.checkout, self.thread = chain.state, checkout, thread
        self.unbound = launch.get("unattended") is True
        self.line = act(self.cwd, self.directory)
        self.idle = codex_wake.idle_turn(chain.home)
        self.count = Count(chain.home, launch, issued, self.idle, self.line)
        self.held = None            # the limit that held ready work back at this look

    def event(self, now, ended_at, asked):
        """(stage, the IDs it spends) of the event that wakes the session now, or None.
        `ended_at` is the last turn's end, refused turns left out, and `asked` the idle turn
        ready work was offered for last."""
        idle = self.idle
        # An unattended chain's are held by the count alone: four an hour over all stages
        # where a wake for ready work is among them (Session ADR 28, design/71 section 5).
        if not self.unbound and waiter._spent(
                waiter._wakes(self.state, self.checkout, self.thread)["at"], now):
            return None
        name = named(self.line)
        if (name and name not in waiter.used(self.state, self.checkout, self.thread)
                and arrived(self.state, self.checkout, name)):
            return 2, [name]
        if (ready(self.line) and idle is not None and idle["turn"] != asked
                and ended_at is not None and now - ended_at >= IDLE_FOR):
            self.held = self.count.why_not(3, now)
            return None if self.held else (3, [])
        return None

    def stands(self) -> bool:
        """Read again just before the wake is recorded and sent."""
        return act(self.cwd, self.directory) == self.line
