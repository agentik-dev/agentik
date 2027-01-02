"""What wakes a session started with `run --wake-work`: design/71 section 5, stages 2 and 3.

Stage 2. The charter's Next act registers it: a line that opens WAITING and names exactly one ID, of a
line this checkout sent or of a gate job. The reply that closes that line as `done` or
`declined`, or that job's result, wakes the session once.

Stage 3. A Next act marked READY: as ready work, with the session idle for IDLE_FOR since its
last turn ended, wakes it once for each idle turn.

The limits, kept in the chain's folder in COUNT before each send, so that a supervisor started
again goes on counting: with a wake for ready work among them, four wakes an hour over all stages;
none for ready work after NO_PROGRESS accepted ones in a row without progress, until the owner
types; and at most MOST_IDLE in a launch without owner input. A `run` the owner typed is their
input. The successor of a handoff is another launch. Progress is a changed Next act that is ready,
or a commit by the chain's own checkpoint, which leaves COMMITTED; a handoff is one. The prompt hook
leaves TYPED for the owner's input. What cannot be read, or cannot be kept, is no wake.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import stat
import time
from contextlib import suppress
from pathlib import Path

from . import charter, codex_chain, codex_record, codex_wake, gate, lines, store, waiter

ANSWERS = ("done", "declined")      # `waits` closes a request and answers nothing
IDLE_FOR = 1800.0                   # s since the last turn ended before ready work wakes it
NO_PROGRESS = 2
MOST_IDLE = 8
COUNT, TYPED, COMMITTED = "wake-work.json", "wake-typed.json", "wake-commit.json"
UNREAD = "wake-work.unread.json"    # a COUNT that could not be read, set aside (review 12, F2)
_START = re.compile(r"\[agentik chain [A-Za-z0-9._-]+ [0-9a-f]{16}\]\Z")    # codex_chain.tag
# Ready work is marked so (fix brief 5, item 1): the word READY in capitals and a colon, at the
# line's opening after its markup and a leading RESPAWN mark. Anything else is no ready work.
_READY = re.compile(r"READY:")
_MARKUP = re.compile(r"(?:[\s>*_`~+:.-]|\d+[.)]\s)*")
_RESPAWN = re.compile(r"RESPAWN\b", re.IGNORECASE)
_JOB = re.compile(r"(?<![\w-])\d{8}-\d{6}-[1-9]\d{0,11}(?![\w-])")          # as gate.ID
_ROW = re.compile(r" {0,3}\|")
_NAMED = re.compile(r" {0,3}\|[ \t]*chain[ \t]*\|")
_CHAIN = re.compile(r" {0,3}\|[ \t]*chain[ \t]*\|[ \t]*([0-9a-f]{12}) ([0-9a-f]{16}) ([0-9a-f]{8})"
                    r"[ \t]*\|\s*\Z")
_LINE = re.compile(r"(?<![\w-])[0-9a-f]{12}(?![\w-])")                      # as lines.ID


class Texts:
    """Charters as they stand: each is read again only where its size or its times changed, since
    the supervisor looks every two seconds."""

    def __init__(self):
        self.held = {}

    def __call__(self, path) -> str | None:
        """None for a link, no regular file in bounds, or no UTF-8."""
        try:
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode):
                return None
            was = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            if self.held.get(path, (None,))[0] != was:
                self.held[path] = was, charter._read_regular(path)[0]
            return self.held[path][1].decode("utf-8")
        except (OSError, ValueError):
            return None


def own(home, launch, thread, read=None) -> str | None:
    """The charter this chain's session, in `thread`, reads as its own (fix brief 7, item 1): the
    last by date and number, of those right in the launch's folder, that holds this launch's and
    this thread's good mark; only while no later one stands but those with another chain's good
    mark, since a later one with no mark may be this session's own, its row lost. Else None, as
    for two with one date and number, and for one that is gone.

    A mark is good only in the file whose name its check holds, so a copied row is none. A
    charter dated more than a day before the launch's first day is not read: a day of margin,
    for a child whose zone is not the supervisor's (item 5). `act` holds the guards on what is
    found."""
    read = read or Texts()
    try:
        chain, issued = _mark(home, launch, thread)
        cwd, directory = launch["cwd"], launch["charter_dir"]
        if not charter.codex_directory(cwd, directory):
            return None
        folder = Path(cwd).resolve() / directory
        day = str(datetime.date.fromtimestamp(launch["started"]) - datetime.timedelta(days=1))
        at = {n: (m[1], int(m[2])) for n in os.listdir(folder) if (m := charter.NAME.match(n))}
    except (KeyError, OSError, OverflowError, TypeError, ValueError):
        return None
    marks = {n: _good(read(folder / n), n) for n in at if at[n][0] >= day}
    mine = [n for n in marks if marks[n] == (chain, issued)]
    if not mine:
        return None
    found = max(mine, key=at.get)
    for n in marks:
        if n != found and at[n] >= at[found] and (marks[n] or (chain,))[0] == chain:
            return None
    return str(folder / found)


def _sha(*parts) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _mark(home, launch, thread) -> tuple:
    """(chain, own), the first two values of a charter's `chain` row (fix brief 6, items 1 and
    6; fix brief 7, item 4): digests, so the row gives back no name, path or host. `chain` is of
    the chain's random value, the same at each launch; `own` stands for this launch and this
    thread alone. ValueError where the launch holds no value of its form."""
    key = launch.get(codex_chain.CHAIN_KEY)
    if type(key) is not str or not codex_chain.KEY_FORM.match(key):
        raise ValueError("no chain key")
    return _sha(key)[:12], _sha(codex_wake.launch_id(home.name, launch), thread)[:16]


def value(mark, name) -> str:
    """The `chain` row's value in the charter named `name`, for `mark` ("<chain> <own>"): the
    two, and a check of them and the name, so the row counts in that file alone."""
    return f"{mark} {_sha(*mark.split(), name)[:8]}"


def mark(env, directory) -> str | None:
    """"<chain> <own>" for a charter that `charter open` writes in `directory`, or None; `value`
    makes the row's value of it for the file's name.
    Only from the chain's own Codex thread, the one whose record begins with the chain's tag, of
    the launch that stands, where that launch opted in to stages 2 and 3 and `wake.codex` is on;
    and only for that launch's charter folder, so never for an open in a worktree. Anything
    else, and what cannot be read, is None."""
    issued, thread = env.get(codex_wake.LAUNCH_VAR), env.get("CODEX_THREAD_ID")
    if (not issued or not thread or env.get("CLAUDE_CODE_SESSION_ID")
            or env.get("CLAUDE_SESSION_HELPER") == "1"):
        return None
    try:
        name, home, gen = codex_wake.where(env)
        launch = codex_chain.chain._json(home / "launch.json") or {}
        if (launch.get("gen") != gen or launch.get("wake_work") is not True
                or codex_wake.launch_id(name, launch) != issued):
            return None
        cwd, rel = launch["cwd"], launch["charter_dir"]
        if (not charter.codex_directory(cwd, rel)
                or Path(os.path.realpath(directory)) != Path(cwd).resolve() / rel):
            return None
        record = codex_record.by_thread(codex_record.sessions(env), thread)
        if not record or codex_record.tagged(record, f"[agentik chain {name} ") is not True:
            return None
        return " ".join(_mark(home, launch, thread)) if codex_wake.enabled(env, cwd, thread) else None
    except (KeyError, OSError, TypeError, ValueError, RecursionError):
        return None


def _table(text) -> tuple:
    """(the lines of `text`, the numbers of the rows of the table right under its title). No
    rows where the first line that is not blank is no charter's title, or the next one begins no
    table; so none from prose, a fence or a second table."""
    lines = (text or "").split("\n")
    at = [i for i, line in enumerate(lines) if line.strip()][:2]
    if len(at) < 2 or not charter.TITLE_RE.match(lines[at[0]].rstrip()):
        return lines, range(0)
    end = at[1]
    while end < len(lines) and _ROW.match(lines[end]):
        end += 1
    rule = lines[at[1] + 1] if end - at[1] > 1 else ""
    if "-" not in rule or set(rule.strip()) - set("| :-"):
        return lines, range(0)
    return lines, range(at[1] + 2, end)


def _named(text) -> list:
    """The `chain` rows of that table, whatever they hold."""
    lines, rows = _table(text)
    return [lines[i] for i in rows if _NAMED.match(lines[i])]


def _good(text, name) -> tuple | None:
    """(chain, own) of the one `chain` row in that table, where its check fits `name`; else
    None, as for two rows or none."""
    rows = _named(text)
    m = _CHAIN.match(rows[0]) if len(rows) == 1 else None
    if m and value(f"{m[1]} {m[2]}", name) == " ".join(m.groups()):
        return m[1], m[2]
    return None


def adopt(path, mark) -> bool:
    """`charter open --continue` takes up the charter at `path` only where it holds the good mark
    `mark` of this launch and this thread, that is, where this start opened it (fix brief 8,
    item 1). Nothing is written; False in every other case: open a new charter."""
    return _good(Texts()(path), Path(path).name) == tuple(mark.split())


def act(cwd, directory, path, read=None) -> str | None:
    """The first Next act line of the charter at `path` (absolute, or under `cwd`), or the line
    after it where it is the RESPAWN mark alone. None where there is no path, the file is not
    a charter's name right inside the launch's `directory`, is a link, is not a regular file in
    bounds, is closed, or cannot be read."""
    if not path or not charter.codex_directory(cwd, directory):
        return None
    folder = Path(cwd).resolve() / directory
    try:
        f = Path(os.path.abspath(Path(cwd) / path))
        if (not charter.NAME.match(f.name) or f.is_symlink()
                or Path(os.path.realpath(f.parent)) != folder):
            return None
    except (OSError, ValueError):
        return None
    text = (read or Texts())(f)
    if text is None or any(x.startswith(charter.EXIT_MARK) for x in text.splitlines()):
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
    """The act a Next act line marks as ready work, after its list mark, emphasis, a leading
    RESPAWN and the READY: mark; None where the line does not open with the mark, or the mark
    is all there is."""
    text = " ".join((line or "").split())
    text = text[_MARKUP.match(text).end():]
    if m := _RESPAWN.match(text):
        text = text[m.end():]
        text = text[_MARKUP.match(text).end():]
    if not (m := _READY.match(text)):
        return None
    text = text[m.end():]
    return text[_MARKUP.match(text).end():] or None


def arrived(state, checkout, name) -> bool:
    """Whether what `name` stands for is here: the job's whole result, whatever its exit, or a
    reply still in the inbox that closes a line `checkout` sent, as one of ANSWERS."""
    if gate.ID.match(name):
        found = gate._load(gate.result_path(state, name))
        return isinstance(found, dict) and found.get("id") == name and "exit" in found
    return reply(state, checkout, name) is not None


def reply(state, checkout, name) -> str | None:
    """The ID of the reply still in `checkout`'s inbox that closes the line `name` it sent, as one
    of ANSWERS, or None. One a woken turn was shown in vain waits again (`lines.unshow`)."""
    for p in lines._waiting(lines.box(state, checkout)):
        ptr = lines._load(p)
        if (isinstance(ptr, dict) and ptr.get("closes") == name
                and waiter._takable([(p, ptr)], checkout) and _answered(state, checkout, ptr)):
            return p.stem
    return None


def here(chain, launch, checkout, thread, read) -> bool:
    """Whether the Next act waits for an event of stage 2 that is here and not woken for."""
    line = act(chain.cwd, launch.get("charter_dir"), own(chain.home, launch, thread, read), read)
    name = named(line)
    return bool(name) and name not in waiter.used(chain.state, checkout, thread) \
        and arrived(chain.state, checkout, name)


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


def _left(path):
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
        self.commit = _left(home / COMMITTED)
        held = _read(home)
        self.doc = d = _whole(held) if held is not None else _fresh(issued)
        before = json.dumps(d)
        self._settle(launch, _left(home / TYPED))
        if held is not None and json.dumps(d) != before:
            self.write()

    def _settle(self, launch, typed):
        d, out, settled = self.doc, self.doc["out"], False
        new = d["launch"] != self.issued
        handed = new and launch.get("incoming") is True
        if handed:
            d["wakes"] = 0
        d["launch"] = self.issued
        # Fix brief 5, item 5: a `run` the owner typed at a terminal, attended and with no
        # handoff coming in, counts as their typing. The hour's count goes on.
        by_hand = (new and launch.get("by_hand") is True and launch.get("incoming") is False
                   and launch.get("unattended") is not True)
        if typed != d["typed"] or by_hand:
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
        _stamp(d, stage, now)
        if stage == 3:
            d["wakes"] += 1
            d["out"] = {"thread": self.idle_turn["thread"], "turn": self.idle_turn["turn"],
                        "launch": self.issued, "act": self.act, "commit": self.commit,
                        "started": False}
        self.write()

    def write(self):
        store.write_private(self.home / COUNT, json.dumps(self.doc))


def _fresh(issued):
    return {"launch": issued, "typed": None, "at": [], "wakes": 0, "idle": 0, "out": None,
            "base": None}


def _stamp(d, stage, now):
    d["at"] = [[at, s] for at, s in d["at"] if abs(now - at) < waiter.HOUR][-15:] + [[now, stage]]


def spent(home, at, now) -> bool:
    """n880: whether the chain had its four wakes of the last hour. COUNT in the chain's folder
    keeps them for every launch, opted in to --wake-work or not, so a respawn and a supervisor
    started again go on counting. `at` is the thread's own record in `wakes/`, a part of the
    same count, read so that the wakes kept before COUNT held them count too. Raises where
    COUNT cannot be read."""
    held = _read(home)
    kept = [v for v, _ in _whole(held)["at"]] if held is not None else []
    return waiter._spent(kept + [v for v in at if v not in kept], now)


def stamp(home, issued, now):
    """A wake of a launch that did not opt in: kept in COUNT as a launch that did keeps it, a
    wake of stage 1. Raises OSError or ValueError where it cannot be."""
    held = _read(home)
    d = _whole(held) if held is not None else _fresh(issued)
    _stamp(d, 1, now)
    store.write_private(home / COUNT, json.dumps(d))


def _read(home):
    """COUNT as it is held, None where there is none; a ValueError that names it where it cannot
    be read."""
    try:
        held = codex_wake.read_json(home / COUNT)
        return held if held is None else _whole(held)
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"{COUNT} cannot be read ({type(exc).__name__})") from None


def aside(home) -> bool:
    """A launch without --wake-work: COUNT, which cannot be read, under UNREAD, once, so that the
    hour is counted from the thread's record and COUNT begins again (review 12, F2)."""
    try:
        os.replace(home / COUNT, home / UNREAD)
    except OSError:
        return False
    return True


def unstamp(home, now):
    """The wake kept at `now` by `spend` or `stamp` was not recorded in full and not sent: it
    costs nothing in the hour, nor of stage 3's eight (review 12, F3)."""
    with suppress(OSError, ValueError, RecursionError):
        d = _read(home)
        gone = [s for at, s in (d or {}).get("at", []) if at == now]
        if gone:
            d["at"] = [[at, s] for at, s in d["at"] if at != now]
            if 3 in gone and d["out"] is not None:
                d.update(out=None, wakes=max(0, d["wakes"] - 1))
            store.write_private(home / COUNT, json.dumps(d))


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
    counts as an accepted one, else one that never began a turn, refused or never queued: that
    one is no wake for `wakes` and `idle`, and stays one of the hour's."""
    with suppress(OSError, ValueError, RecursionError):
        doc = codex_wake.read_json(home / COUNT)
        if doc and _whole(doc)["out"]:
            if started:
                doc["out"] = dict(doc["out"], started=True)
            else:
                doc.update(out=None, wakes=max(0, doc["wakes"] - 1))
            store.write_private(home / COUNT, json.dumps(doc))


class Work:
    """One look at the work of a launch that opted in, under the checkout's lock."""

    def __init__(self, chain, launch, checkout, thread, issued, read=None):
        self.cwd, self.directory = chain.cwd, launch.get("charter_dir")
        self.state, self.checkout, self.thread = chain.state, checkout, thread
        read = read or Texts()
        self.look = lambda: act(self.cwd, self.directory, own(chain.home, launch, thread, read),
                                read)
        self.line = self.look()
        self.idle = codex_wake.idle_turn(chain.home)
        self.count = Count(chain.home, launch, issued, self.idle, self.line)
        self.held = None            # the limit that held ready work back at this look

    def event(self, now, ended_at, asked):
        """(stage, the IDs it spends) of the event that wakes the session now, or None.
        `ended_at` is the last turn's end, refused turns left out, and `asked` the idle turn
        ready work was offered for last."""
        idle = self.idle
        # The hour of an attended chain holds every offer before this look (`Offers._held`, by
        # `codex_wake.bounded`); an unattended one's is `Count.why_not`'s alone.
        name = named(self.line)
        if name and name not in waiter.used(self.state, self.checkout, self.thread):
            # A reply's own ID goes with it: the wake given back puts that pointer back too.
            if gate.ID.match(name):
                if arrived(self.state, self.checkout, name):
                    return 2, [name]
            elif back := reply(self.state, self.checkout, name):
                return 2, [back, name]          # the hook shows the first (review 12, F5)
        if (ready(self.line) and idle is not None and idle["turn"] != asked
                and ended_at is not None and now - ended_at >= IDLE_FOR):
            self.held = self.count.why_not(3, now)
            return None if self.held else (3, [])
        return None

    def stands(self) -> bool:
        """Read again just before the wake is recorded and sent."""
        return self.look() == self.line
