"""What wakes a session started with `run --wake-work`: design/71 section 5, stages 2 and 3.

Stage 2. The charter's Next act registers it: a line that opens WAITING and names exactly one ID, of a
line this checkout sent or of a gate job. The reply that closes that line as `done` or
`declined`, or that job's result, wakes the session once.

Stage 3. A Next act that is ready, with the session idle for IDLE_FOR since its last turn ended,
wakes it once for each idle turn. Everything here reads and nothing here writes; what cannot be
read is no wake.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import charter, gate, lines, waiter

ANSWERS = ("done", "declined")      # `waits` closes a request and answers nothing
IDLE_FOR = 1800.0                   # s since the last turn ended before ready work wakes it
# A Next act that opens so, in any case of letters, waits, is done, or is the owner's.
NOT_READY = ("waiting", "stalled", "wait", "none", "no pending work", "nothing pending", "hand:",
             "the owner", "owner")
_MARKUP = re.compile(r"(?:[\s>*_`~+:.-]|\d+[.)]\s)*")
_RESPAWN = re.compile(r"RESPAWN\b", re.IGNORECASE)
_JOB = re.compile(r"(?<![\w-])\d{8}-\d{6}-[1-9]\d{0,11}(?![\w-])")          # as gate.ID
_LINE = re.compile(r"(?<![\w-])[0-9a-f]{12}(?![\w-])")                      # as lines.ID


def act(cwd, directory) -> str | None:
    """The first Next act line of the newest charter in the launch's `directory`. None where
    there is none, two share the newest date and number, it is closed, or it cannot be read."""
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
    return charter.next_act_line(text)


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
    return None if not text or text.casefold().startswith(NOT_READY) else text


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


class Work:
    """One look at the work of a launch that opted in, under the checkout's lock."""

    def __init__(self, chain, launch, checkout, thread):
        self.cwd, self.directory = chain.cwd, launch.get("charter_dir")
        self.state, self.checkout, self.thread = chain.state, checkout, thread
        self.line = act(self.cwd, self.directory)

    def event(self, now, idle, ended_at, asked):
        """(stage, the IDs it spends) of the event that wakes the session now, or None. `idle` is
        the marker, `ended_at` the last turn's end, refused turns left out, and `asked` the idle
        turn ready work was offered for last."""
        if waiter._spent(waiter._wakes(self.state, self.checkout, self.thread)["at"], now):
            return None
        name = named(self.line)
        if (name and name not in waiter.used(self.state, self.checkout, self.thread)
                and arrived(self.state, self.checkout, name)):
            return 2, [name]
        if (ready(self.line) and idle is not None and idle["turn"] != asked
                and ended_at is not None and now - ended_at >= IDLE_FOR):
            return 3, []
        return None

    def stands(self) -> bool:
        """Read again just before the wake is recorded and sent."""
        return act(self.cwd, self.directory) == self.line
