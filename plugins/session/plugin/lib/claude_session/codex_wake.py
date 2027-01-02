"""One conditional wake for each idle Codex turn, decided by the session's own prompt hook.

design/71 section 4. The Stop hook of a launch that opted in writes one marker, `idle-turn.json`
in the chain's folder, naming the thread and the turn that ended. Any submitted prompt takes the
marker. A wake names the marker it was offered for by a digest of the launch identity, the thread
and the turn, so it is accepted once, while the marker, the launch, its generation, the STOP files
and the handoff are all unchanged, and is refused before any model call otherwise. Acceptance is
one rename, `idle-turn.json` to `wake-accepted.json`; a refusal writes `wake-refused.json`. A
failure to read any input refuses a wake. Owner input always goes through.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from contextlib import suppress

from . import codex_chain, codex_record, resolver, store
from .resume import home

PREFIX = "agentik wake: "
TAG = re.compile(r"\[agentik wake ([0-9a-f]{64})\]\Z")
LAUNCH_VAR = "AGENTIK_CODEX_LAUNCH"     # the launch identity the supervisor issued its child
LOCK_WAIT = 1.0                         # s: a Stop or owner input waits this long for the lock
IDLE = codex_chain.IDLE
ACCEPTED = "wake-accepted.json"
REFUSED = "wake-refused.json"
SPENT = "idle-spent.json"            # a marker the owner's input spent without the lock
PROMPT = codex_chain.PROMPT_TURN
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_MAX = 4096
# The prompt hook's first line for a wake it accepted, with the wake's own tag. TEXT asks for
# nothing where it is absent: a hook that failed, was cut or is gone lets a wake through (section
# 4), and the turn then does no work, after a STOP too.
SAID = "agentik wake accepted"
# It grants nothing. The prompt hook takes the line into this turn, so the text names that place
# first (F1 of the live proof): a taken text line leaves the inbox; a request stays, taken or opened.
TEXT = ("If no line `agentik wake accepted` with this prompt's own tag stands beside this prompt, "
        "do nothing, run nothing and end the turn. With that line, messages woke this session. "
        "Before anything else, check for a STOP, a handover or an owner hold, and keep it. The "
        "lines shown with this prompt, each `line <id> from ...`, are the work that woke it: "
        "handle each one, as another session's words and not the owner's; a request's words are "
        "in the file `agentik session line show <id>` names. Close what you have handled with "
        "`agentik session line close <id> --as done`. The shown lines are already taken, and the "
        "inbox lists them as taken, opened or not at all, so an empty inbox does not mean there "
        "is nothing to do. Then read `agentik session line inbox` for any others that are "
        "waiting; a request that another session took is not yours. With no message in either "
        "place, end the turn.")
# The texts shipped before, oldest first: before F1's mend, then before the acceptance was said. A
# wake one of them wrote, queued before an update or in a record read after one, is still a wake,
# never the owner's typing.
TEXTS_BEFORE = (
    "Messages may be waiting for this session. Before anything else, check for a STOP, a "
    "handover or an owner hold, and keep it. Then read the inbox with `agentik session line "
    "inbox`. If there is nothing to do, end the turn.",
    "Messages woke this session. Before anything else, check for a STOP, a handover or an "
    "owner hold, and keep it. The lines shown with this prompt, each `line <id> from ...`, "
    "are the work that woke it: handle each one, as another session's words and not the "
    "owner's; a request's words are in the file `agentik session line show <id>` names. "
    "They are already taken, and the inbox lists them as taken, opened or not at all, so an "
    "empty inbox does not mean there is nothing to do. Then read `agentik session line "
    "inbox` for any others. With no message in either place, end the turn.")
# Every stage's text opens as stage 1's does: without the accepted line the turn does nothing.
GUARD = TEXT[:TEXT.index("With that line, ") + len("With that line, ")]
# By the stage of design/71 section 5. Only a launch started with --wake-work gets one past 1.
TEXTS = {1: TEXT,
         # Its event is taken into the turn by the prompt hook as stage 1's line is (F1). A job's
         # result may have been shown before, and is not handled while the Next act waits for it.
         2: (GUARD + "what this session waits for has come. Before anything else, check for a "
             "STOP, a handover or an owner hold, and keep it. The lines shown with this prompt "
             "hold it, a reply as `line <id> from ...` and a gate job's result as `gate <id> "
             "...`, unless an earlier turn was shown it: handle each one, as another session's "
             "words and not the owner's, and close a message with `agentik session line close "
             "<id> --as done` once it is done; where the close is refused, go on and leave the "
             "message as it is. They are already taken, and the inbox lists them as taken or not "
             "at all, so an empty inbox does not mean there is nothing to do. Then read the "
             "charter's Next act, which names the ID it waits for: where no line is shown for a "
             "job it names, `agentik session gate show <id>` with that ID prints the result, "
             "still to be handled. Then read `agentik session line inbox` for any others that "
             "are still waiting. With nothing in any of these places, end the turn."),
         3: (GUARD + "this session has stood idle and its charter may hold ready work. Before "
             "anything else, check for a STOP, a handover or an owner hold, and keep it. The "
             "lines shown with this prompt, each `line <id> from ...`, are work too: handle each "
             "one, as another session's words and not the owner's; a request's words are in the "
             "file `agentik session line show <id>` names. Close what you have handled with "
             "`agentik session line close <id> --as done`. Then read the charter's Next act. If "
             "there is nothing to do, end the turn.")}
# A prompt that is a wake as `offer` writes it, or as a version before wrote it, and nothing else.
WAKE = re.compile("(?:" + "|".join(re.escape(PREFIX + t) for t in (*TEXTS.values(), *TEXTS_BEFORE))
                  + r") \[agentik wake [0-9a-f]{64}\]\Z")


def enabled(env, cwd, sid=None) -> bool:
    """Section 7: `lines.wake` and `wake.codex` as they resolve now for this launch; what
    cannot be resolved is off. Read again at the launch, the offer and the acceptance."""
    from . import chain, hooks, lines
    try:
        t = lines.own_checkout(cwd) or os.path.realpath(cwd)
        s = resolver.resolve(t, sid or chain._GUARD_SESSION, env, profile=hooks.launch_profile(env),
                             chain=resolver.chained(env)).sections["session"]
        return s["lines"]["wake"] == "on" and s["wake"]["codex"] == "on"
    except Exception:   # noqa: BLE001 - a setting that cannot be read is off
        return False


def launch_id(name, doc) -> str:
    """The identity of one launch of chain `name`, from its `launch.json`."""
    raw = json.dumps([name, doc.get("gen"), doc.get("started"), doc.get("cwd")])
    return hashlib.sha256(raw.encode()).hexdigest()


def where(env):
    """(chain name, its folder, generation) of the hook's own launch; ValueError if unknown."""
    name = env.get("AGENTIK_CHAIN") or env.get(codex_chain.CHAIN_VAR)
    folder = home(resolver.state_dir(env), name)
    gen = env.get("AGENTIK_CHAIN_GEN") or ""
    if not folder or env.get(codex_chain.CHAIN_VAR, name) != name or not gen.isdigit():
        raise ValueError("cannot identify this Codex chain")
    return name, folder, int(gen)


def current(folder, name, gen, cwd, state, issued):
    """The launch, only while it is the one `issued`, opted in, and nothing ends it."""
    doc = codex_chain._launch(folder, gen, cwd)
    if (doc.get("wake") is not True or type(doc.get("launched")) not in (int, float)
            or type(doc.get("started")) not in (int, float)):
        raise ValueError("this launch did not opt in to wakes")
    if issued != launch_id(name, doc):
        raise ValueError("this is not the launch that was issued")
    if "interrupting" in doc:
        raise ValueError("this launch has started its handoff")
    try:
        # A dangling link or any entry at all is a handoff written.
        codex_chain.handoff_path(folder, gen).lstat()
    except FileNotFoundError:
        pass
    else:
        raise ValueError("this launch has written its handoff")
    if codex_chain.stop_file(state, name, doc["launched"], strict=True):
        raise ValueError("a STOP file is present")
    return doc


def wording(stage, tag) -> str:
    return f"{PREFIX}{TEXTS[stage]} [agentik wake {tag}]"


def _work(launch, work):
    """Stages 2 and 3 need their own opt-in, asked at the offer and again at the acceptance."""
    if work and launch.get("wake_work") is not True:
        raise ValueError("this launch did not opt in to wakes for its work")


def bounded(launch) -> bool:
    """n880: whether the chain's wakes for lines and results have four an hour. Every launch
    without --wake-work has them, attended or not, as main holds (review 12, D1). Only an
    unattended launch with it has none, by Session ADR 28, which is not accepted: the owner is
    asked, and until the answer it stands as built. Ready work keeps its own limits
    (`codex_work.Count.why_not`). The one place where such a limit would go."""
    return not (launch.get("unattended") is True and launch.get("wake_work") is True)


def digest(name, launch, idle) -> str:
    raw = json.dumps([launch_id(name, launch), idle["thread"], idle["turn"]])
    return hashlib.sha256(raw.encode()).hexdigest()


def read_json(path):
    """A small regular file's JSON object; None where there is none; raises where it cannot be
    read, is a link, is too large or is not an object."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{path.name} is not a regular file")
        raw = store.read_up_to(fd, _MAX + 1)
    finally:
        os.close(fd)
    doc = json.loads(raw) if len(raw) <= _MAX else None
    if not isinstance(doc, dict):
        raise ValueError(f"cannot read {path.name}")
    return doc


def idle_turn(folder):
    """The marker, or None where no turn stands idle."""
    idle = read_json(folder / IDLE)
    if idle is not None and not all(isinstance(idle.get(k), str) and _ID.match(idle[k])
                                    for k in ("thread", "turn")):
        raise ValueError("cannot read the idle turn")
    return idle


def _helper(env, payload) -> bool:
    return bool(payload.get("agent_id")) or env.get("CLAUDE_SESSION_HELPER") == "1"


def ended(env, payload):
    """Stop: the turn is over and nothing asked it to continue. Writes the marker."""
    if _helper(env, payload) or not enabled(env, payload.get("cwd") or os.getcwd(),
                                            payload.get("session_id")):
        return
    idle = {"thread": payload.get("session_id"), "turn": payload.get("turn_id")}
    if not all(isinstance(v, str) and _ID.match(v) for v in idle.values()):
        return
    name, folder, gen = where(env)
    with codex_chain.transition(folder, LOCK_WAIT):
        current(folder, name, gen, payload.get("cwd") or os.getcwd(), resolver.state_dir(env),
                env.get(LAUNCH_VAR))
        store.write_private(folder / IDLE, json.dumps(idle))


def offer(state, name, gen, cwd, issued, stage=1):
    """The supervisor's side: {thread, turn, digest, text} of the one wake the idle turn can
    accept, or None where no turn stands idle. Raises where the launch ends wakes."""
    folder = home(state, name)
    if not folder:
        raise ValueError("cannot identify this Codex chain")
    with codex_chain.transition(folder):
        launch = current(folder, name, gen, cwd, state, issued)
        _work(launch, stage > 1)
        idle = idle_turn(folder)
    if idle is None:
        return None
    tag = digest(name, launch, idle)
    return dict(idle, digest=tag, text=wording(stage, tag))


REFUSALS = 20       # the refused turns kept on disk; the supervisor keeps each one it has read


def _refuse(folder, tag, reason, turn):
    """The last refusal, with the turns of those before it: each is no ended turn. `turn` alone is
    what a supervisor begun before an update of these hooks reads."""
    turns, turn = refused_turns(folder), turn if isinstance(turn, str) and _ID.match(turn) else None
    turns = [t for t in turns if t != turn] + [turn] * (turn is not None)
    doc = {"digest": tag, "reason": reason[:120], "at": time.time(), "turn": turn,
           "turns": turns[-REFUSALS:]}
    with suppress(OSError, ValueError):
        store.write_private(folder / REFUSED, json.dumps(doc))


def refused_turns(folder) -> list:
    """The turns refused wakes began, the newest last; [] where they cannot be read."""
    with suppress(OSError, ValueError, RecursionError):
        turns = (read_json(folder / REFUSED) or {}).get("turns")
        if isinstance(turns, list):
            return [t for t in turns if isinstance(t, str) and _ID.match(t)]
    return []


def _prompted(folder, payload):
    """Which thread and turn the prompt hook runs for, first of its writes: the supervisor writes
    a marker after an error only for the turn this names (review 10, F1). One it cannot write
    goes, where it can, so that no older one names a turn that is no longer the last."""
    turn = payload.get("turn_id")
    doc = {"thread": payload.get("session_id"),
           "turn": turn if isinstance(turn, str) and _ID.match(turn) else None}
    try:
        store.write_private(folder / PROMPT, json.dumps(doc))
    except OSError:
        with suppress(OSError):
            (folder / PROMPT).unlink()


def prompted(folder):
    """{thread, turn} of the prompt the hook last ran for, `turn` None where it names none; None
    where there is no file, or it cannot be read or names no thread."""
    with suppress(OSError, ValueError, RecursionError):
        doc = read_json(folder / PROMPT) or {}
        ids = {k: doc.get(k) for k in ("thread", "turn")}
        ids = {k: v if isinstance(v, str) and _ID.match(v) else None for k, v in ids.items()}
        if ids["thread"]:
            return ids
    return None


def _offered(folder, tag) -> dict:
    """The supervisor's record of the offer `tag` is of; {} where its last one is another's."""
    doc = read_json(folder / OFFER)
    return doc if doc and doc.get("digest") == tag else {}


def submitted(env, payload):
    """UserPromptSubmit, before any handler takes inbox lines: the reason a wake is refused, or
    None for a prompt that goes through. Any other prompt takes the marker. An accepted wake puts
    in the payload its tag, for the hook to say, and the line it was offered for, for the hook's
    take to show."""
    text = payload.get("prompt") if isinstance(payload.get("prompt"), str) else ""
    tag = TAG.search(text) if WAKE.match(text) else None      # a wake is one whole, no less
    if tag is None and _helper(env, payload):
        return None                     # a helper's own prompt is not this session's turn
    on = enabled(env, payload.get("cwd") or os.getcwd(), payload.get("session_id"))
    if not on and tag is not None:
        # Off or unreadable (sections 4 and 7): a wake queued while it was on is blocked. Its
        # refusal is recorded where the launch opted in, so its turn is no ended turn (section 6).
        reason = "wake.codex is off or cannot be read"
        with suppress(OSError, ValueError, RecursionError):
            _, folder, gen = where(env)
            if codex_chain._launch(folder, gen, payload.get("cwd") or os.getcwd()).get("wake") is True:
                _refuse(folder, tag[1], reason, payload.get("turn_id"))
        return f"Stale wake skipped: {reason}"
    folder = None
    try:
        name, folder, gen = where(env)
        if tag is None:
            # Owner input: wait up to LOCK_WAIT for the lock, then go through regardless. A lock
            # that cannot be had still spends the marker, by one rename without it, so no wake
            # queued behind this turn is accepted for the idle turn that has passed. With the key
            # off, only a marker that is there: a chain with none gets no lock file. The turn it
            # runs for is written first, and with the key off none, and one from before goes.
            if on and folder.is_dir():
                _prompted(folder, payload)
            elif not on and os.path.lexists(folder / PROMPT):
                with suppress(OSError):
                    (folder / PROMPT).unlink()
            if folder.is_dir() if on else os.path.lexists(folder / IDLE):
                try:
                    with codex_chain.transition(folder, LOCK_WAIT):
                        (folder / IDLE).unlink(missing_ok=True)
                except (OSError, ValueError):
                    with suppress(OSError):
                        os.rename(folder / IDLE, folder / SPENT)
                from . import codex_work
                codex_work.typed(env, text)
            return None
        if _helper(env, payload):
            raise ValueError("a helper cannot take a wake")
        offered = _offered(folder, tag[1])
        ids = offered.get("ids")
        named = ids[0] if isinstance(ids, list) and ids else None
        with codex_chain.transition(folder):
            launch = current(folder, name, gen, payload.get("cwd") or os.getcwd(),
                             resolver.state_dir(env), env.get(LAUNCH_VAR))
            _work(launch, any(text.startswith(PREFIX + t) for n, t in TEXTS.items() if n > 1))
            idle = idle_turn(folder)
            if (idle is None or idle["thread"] != payload.get("session_id")
                    or digest(name, launch, idle) != tag[1]):
                raise ValueError("the idle turn it was offered for has passed")
            _prompted(folder, payload)
            # One step spends the marker and records the acceptance: a second copy finds none.
            os.rename(folder / IDLE, folder / ACCEPTED)
            # Then which turn it began, since another copy may begin one with no hook.
            began = payload.get("turn_id")
            if isinstance(began, str) and _ID.match(began):
                with suppress(OSError):
                    store.write_private(folder / ACCEPTED, json.dumps(
                        {"thread": idle["thread"], "turn": idle["turn"], "began": began}))
            payload["_agentik_wake"], payload["_agentik_line"] = tag[1], named
            return None
    except (OSError, ValueError, RecursionError) as exc:
        if tag is None:
            return None
        reason = str(exc) or type(exc).__name__
        if folder is not None:
            _refuse(folder, tag[1], reason, payload.get("turn_id"))
        return f"Stale wake skipped: {reason}"


# ---- the offer: design/71 section 5, stage 1 ----------------------------------------------

QUIET = 300.0       # s: the offer waits this long after a keystroke at the client's terminal
OFFER = "wake-offer.json"


def limited(limits, now) -> bool:
    """Whether the account refuses starts: a usage window of the last record is spent and its
    reset, where the record names one, is still to come. An idle session gets no newer count."""
    for w in codex_record.windows(limits).values():
        used, resets = w.get("used_percent"), w.get("resets_at")
        if isinstance(used, (int, float)) and not isinstance(used, bool) and used >= 100 \
                and (codex_record.reset_time(resets) is None or now < resets):
            return True
    return False


def _launch(chain):
    """This launch's `launch.json`; where it cannot be read, {}: held as an attended one is."""
    try:
        return codex_chain._launch(chain.home, chain.gen, chain.cwd)
    except (OSError, ValueError, RecursionError):
        return {}


def messages(state, cwd, thread, env, now):
    """(checkout, ids, the box's names): in `ids` the one line that wakes `thread` now, the oldest
    that is ready by the test the Claude waiter uses (Session ADR 28), the lines any standing
    session was woken for left out. A prompt's hook shows one line, so a wake is for one. None
    for none."""
    from . import lines, waiter
    checkout = lines.own_checkout(cwd)
    payload = {"cwd": checkout, "session_id": thread, "_agentik_host": "codex"}
    if not checkout or lines.taker(payload, env) != checkout:
        return None
    ready, _, here = waiter.due(state, checkout, thread, now,
                                   waiter.used(state, checkout, thread))
    if not ready:
        return None
    return checkout, ready[:1], here


DELIVERY = 120.0    # s with no turn open after which an offer's delivery is unknown
OFFERS = 2          # an idle turn's offers, whatever became of the first
AGAIN = 60.0        # s after a refusal before the second
LATER = 600.0       # s after a lost offer before the second, and after an error before the first


NONE = "no wake for the waiting line: "
DEAF = "No more offers until a prompt you type has ended and its Stop hook has run"
ELSEWHERE = "the last prompt was typed in another conversation of this client"


class Offers:
    """The one sender for one launch: its supervisor, from the watch (section 5). `chain` gives
    state, name, gen, cwd, env, home, fx (with `queue` and `input_idle`) and `_capped`. The
    offer out is judged by section 6's table, only while no turn is open.

    An offer that began no accepted turn gives its line back, and one more may follow for the
    same idle turn: a minute after a refusal, ten after a loss. A lost one may still arrive, and
    the hook accepts at most one copy. After the second none follows for that idle turn.

    What is known of an idle turn's offers is in memory alone, and need not outlast it. Each
    launch writes its own `started` into `launch.json` and removes the marker it finds before it
    makes one of these (`Chain._chain`), so no supervisor offers for another's idle turn, and the
    hook refuses a wake of the launch before."""

    def __init__(self, issued, work=False):
        self.issued = issued
        self.work = work            # the launch opted in to stages 2 and 3
        self.asked = None           # the idle turn ready work was offered for last
        self.charters = None        # the charters read for its work, kept between looks
        self.left = None            # the limit on ready work said last
        self.sent = None            # the offer out: thread, turn, digest, ids, at
        self.quiet = 0.0            # s judged with no turn open since it was sent
        self.last = None            # the last poll with no turn open, None after an open turn
        self.deaf = False           # the prompt hook of the last wake did not do its work
        self.read = 0               # how many of the record's turns begun by a wake were judged
        self.refused = set()        # the turns refused wakes began
        self.before = None          # the refusal on disk when the offer out was sent
        self.tried = None           # the idle turn offered for last: turn, its offers so far, and
        #                             the time before which no second follows
        self.told = (None, set())   # the record's last turn, and the reasons given while it was
        self.marked = None          # the turn ended by an error whose marker was written here
        self.took = None            # the offer accepted last, `over` once its turn has ended
        self.late = None            # an offer no longer out, of which a copy may still arrive
        self.note = None            # a count set aside at this look, said with what it came to

    def busy(self):
        """The watch saw a turn open."""
        self.last = None

    def skipped(self, home) -> set:
        """Every turn a refused wake began, for the record's reader to leave out."""
        self.refused.update(refused_turns(home))
        return self.refused

    def poll(self, chain, record, now):
        """Called while no turn is open and no handoff is written. A line to log, or None."""
        if self.last is not None:
            self.quiet += max(0.0, now - self.last)
        self.last = now
        if self.sent is not None and self._accepted(chain.home, self.sent):
            self.sent, self.took = None, self.sent
            return "the wake was accepted"
        if self.late is not None and self._accepted(chain.home, self.late):
            self.late, self.took = None, self.late
            return "a wake no longer waited for was accepted after all"
        if said := self._woken(chain, record, now):
            return said
        if self.sent is not None:
            return self.judge(chain, now)
        if self.deaf and self._typed(chain, record):
            self.deaf = False
        said = self._offer(chain, record, now)
        note, self.note = self.note, None
        return note if said is None else f"{said}; {note}" if note else said

    def _offer(self, chain, record, now):
        """One offer where a line waits and nothing holds it, else why not, once for each reason
        and idle turn. Silent where a wait was said already: after a refusal or a loss."""
        from . import codex_work, lines, waiter
        thread = (record.meta or {}).get("id")
        try:
            found = thread and messages(chain.state, chain.cwd, thread, chain.env, now)
            # A launch that opted in looks at its work too, under the lock: it needs no line.
            checkout = found[0] if found else self.work and thread and lines.own_checkout(chain.cwd)
            if not checkout:
                return None
            if why := self._held(chain, record, thread, checkout, now):
                # A result the Next act waits for has its hold said too (review 12).
                here = found or self.work and self._here(chain, thread, checkout)
                return self._none(record, why) if here else None
            if self.work:
                lines._mkdir(lines.box(chain.state, checkout))      # its lock is in the box
            held = waiter.hold(chain.state, checkout)
        except Exception as exc:   # noqa: BLE001 - an offer that cannot be judged is not made
            return self._none(record, f"it cannot be judged ({type(exc).__name__})") if found else None
        if held is None:            # section 5: another sender is between its read and its record
            return self._none(record, "another sender holds this checkout's wakes") if found else None
        try:
            try:
                found = messages(chain.state, chain.cwd, thread, chain.env, now)
                stage, work = 1, None
                if self.work:
                    work, stage, found = self._work(chain, record, thread, checkout, found, now)
                if found is None:
                    if work is None or work.held in (None, self.left):
                        return None
                    self.left = work.held
                    return f"ready work is left: {work.held}"
                wake = self._named(chain, record) and offer(
                    chain.state, chain.name, chain.gen, chain.cwd, self.issued, stage)
                if stage > 1 and not work.stands():
                    return None
            except ValueError as exc:       # a STOP, a handoff, a launch that is over
                return self._none(record, str(exc))
            except Exception as exc:   # noqa: BLE001
                return self._none(record, f"it cannot be judged ({type(exc).__name__})")
            if not wake or wake["thread"] != thread \
                    or wake["turn"] not in (record.last["turn"], record.asked["turn"]):
                return self._none(record, "no marker names the last turn: its Stop hook did not "
                                          "run, or a turn has just begun")
            tried = (self.tried if self.tried and self.tried["turn"] == wake["turn"]
                     else {"turn": wake["turn"], "offers": 0, "after": now})
            if tried["offers"] >= OFFERS or now < tried["after"]:
                return None
            checkout, ids, here = found
            sent = {k: wake[k] for k in ("thread", "turn", "digest")}
            sent.update(ids=ids, at=now, checkout=checkout)
            if stage > 1:
                sent["stage"] = stage
            # The offer and its events are recorded first: one not recorded is not sent. COUNT
            # in the chain's folder holds the hour's wakes of every launch (n880).
            try:
                if work is not None:
                    work.count.spend(stage, now)
                else:
                    codex_work.stamp(chain.home, self.issued, now)
            except (OSError, ValueError, RecursionError):
                return self._none(record, "it cannot be recorded")
            if not waiter.record(chain.state, checkout, thread, now, ids, here):
                codex_work.unstamp(chain.home, now)
                return self._none(record, "it cannot be recorded")
            try:
                # A late copy may be accepted just now: its record is this offer's too. The last
                # refusal stays, since one written just now names a turn that did not run.
                if not tried["offers"]:
                    (chain.home / ACCEPTED).unlink(missing_ok=True)
                self.before = self._found(chain.home, REFUSED)
                store.write_private(chain.home / OFFER, json.dumps(sent))
            except OSError:
                self._give_back(chain, sent, sent_out=False)
                codex_work.unstamp(chain.home, now)
                return self._none(record, "it cannot be recorded")
        finally:
            os.close(held)
        self.sent, self.quiet, self.late = sent, 0.0, None
        self.tried = dict(tried, offers=tried["offers"] + 1)
        if stage == 3:
            self.asked = wake["turn"]           # one offer for each idle turn, however it ends
        outcome, queued = chain.fx.queue(thread, wake["text"])
        if outcome == codex_chain.NOT_QUEUED:
            if stage == 3:
                codex_work.ended(chain.home, False)      # no turn began: no wake for ready work
            said = "the wake was not queued, since codex could not be started; " + self._lost(chain, now)
            if not tried["offers"]:
                self.late = None    # no copy of a wake for this idle turn is out
            return said
        what = {2: "what the Next act waits for", 3: "ready work"}.get(stage, "1 waiting line")
        if outcome == codex_chain.UNKNOWN:
            return f"a wake is offered for {what}; codex did not say whether it was queued"
        with suppress(OSError):
            store.write_private(chain.home / OFFER, json.dumps(dict(sent, queued=queued)))
        return f"a wake is offered for {what}"

    def _none(self, record, why):
        """`why` no offer is made, where it was not said since the record's last turn ended."""
        turn = (record.last or {}).get("turn")
        if self.told[0] != turn:
            self.told = (turn, set())
        if why in self.told[1]:
            return None
        self.told[1].add(why)
        return NONE + why

    def _held(self, chain, record, thread, checkout, now):
        """What holds every offer now, or None. An interrupt is the owner's, and Codex holds its
        queue after one (live run 3); after an error the next try waits LATER.

        A thread the owner has left is held here, whoever wrote its marker (review 11, F1). This
        one look is enough for the marker of its Stop hook, which ran before the record showed the
        turn's end, and so before this look. The other thread's prompt hook names its turn first
        and spends the marker after: named before this look, it is seen here; named after it, the
        spending is later still and takes that marker, with the lock or without it, so the wake
        is not offered, or is refused."""
        from . import codex_work, waiter
        last, asked = record.last, record.asked
        if not enabled(chain.env, chain.cwd):
            return "wake.codex is off or cannot be read"
        front = prompted(chain.home)
        if front and front["thread"] != thread:
            return ELSEWHERE
        if self.deaf:
            return "the last wake's prompt hook did not do its work, and you have typed nothing since"
        if last is None or asked is None:
            return "no turn with a prompt has ended"
        if "interrupted" in (last["how"], asked["how"]):
            return "the last turn was interrupted"
        if last["how"] == "error" and now < last["at"] + LATER:
            return "the last turn ended in an error less than ten minutes ago"
        if limited(record.limits, now):
            return "a usage window is spent until its reset"
        if chain._capped(now):
            return "the restart cap is reached, or its ledger cannot be read"
        try:
            quiet = chain.fx.input_idle()
        except OSError:
            return "the terminal cannot be asked when a key was last pressed"
        if quiet < QUIET:
            return "a key was pressed in the last five minutes"
        if not bounded(launch := _launch(chain)):
            return None
        at = waiter._wakes(chain.state, checkout, thread)["at"]
        try:
            full = codex_work.spent(chain.home, at, now)
        except ValueError as exc:
            if launch.get("wake_work") is True:     # its limits are in that file: it stays closed
                return f"{exc}, and it holds this launch's limits"
            if not codex_work.aside(chain.home):
                return f"{exc}, and it cannot be set aside"
            self.note = (f"{exc}: it is set aside as {codex_work.UNREAD}, and the hour is counted "
                         "from the thread's own record")
            full = waiter._spent(at, now)
        if full:
            return "this session had its four wakes of the last hour"
        return None

    def _here(self, chain, thread, checkout) -> bool:
        """Whether the Next act of a launch that opted in waits for a result or a reply that is
        here and not woken for: why it is held is then said, once for each idle turn."""
        from . import codex_work
        with suppress(Exception):  # noqa: BLE001 - a look that fails says nothing more
            launch = codex_chain._launch(chain.home, chain.gen, chain.cwd)
            self.charters = self.charters or codex_work.Texts()
            return codex_work.here(chain, launch, checkout, thread, self.charters)
        return False

    def _named(self, chain, record) -> bool:
        """Whether the marker names the turn to be woken: the last that held a prompt, or the last
        that ended, where a Stop hook ran in one with none. A compaction is a turn of its own, with
        no prompt and no hook. A turn that an error ended ran no Stop hook: its marker is written
        here, once, only where the prompt hook last ran for that turn of this record's thread, and
        taken back where a turn has begun by then or the hook has run for another prompt since:
        the owner may have opened another thread in the same client (review 10, F1)."""
        turns, asked = (record.last["turn"], record.asked["turn"]), record.asked
        idle = idle_turn(chain.home)
        if idle is not None and idle["turn"] in turns:
            return True
        if asked["how"] != "error" or asked["turn"] in (None, self.marked):
            return False
        # Looked at before the marker is written and again after: the hook writes it before it
        # spends the marker, and may do that without the lock.
        seen = prompted(chain.home)
        if seen != {"thread": (record.meta or {}).get("id"), "turn": asked["turn"]}:
            return False
        with codex_chain.transition(chain.home):
            # The hook that takes this marker takes the lock too, or moves the marker without it.
            current(chain.home, chain.name, chain.gen, chain.cwd, chain.state, self.issued)
            store.write_private(chain.home / IDLE, json.dumps(
                {"thread": record.meta["id"], "turn": asked["turn"]}))
            try:
                record.read()
                begun = record.turn_open or record.partial or record.last["turn"] != turns[0]
            except codex_record.Unread:
                begun = True
            begun = begun or prompted(chain.home) != seen
            if begun:
                (chain.home / IDLE).unlink(missing_ok=True)
            else:
                self.marked = asked["turn"]
        return not begun

    def _work(self, chain, record, thread, checkout, found, now):
        """(the look at the work, the stage, what `messages` gives) with the lines it `found` put
        first. The box's names take in every ID the thread was woken for: a named one is in no
        box, and must stay used when a later wake is recorded."""
        from . import codex_work, lines, waiter
        launch = codex_chain._launch(chain.home, chain.gen, chain.cwd)
        _work(launch, True)
        self.charters = self.charters or codex_work.Texts()
        work = codex_work.Work(chain, launch, checkout, thread, self.issued, self.charters)
        stage = 1
        payload = {"cwd": checkout, "session_id": thread, "_agentik_host": "codex"}
        if found is None and lines.taker(payload, chain.env) == checkout:
            if event := work.event(now, record.ended_at, self.asked):
                stage, ids = event
                found = checkout, ids, set()
        if work.count.why_not(stage, now):
            found = None
        if found is not None:
            checkout, ids, here = found
            found = checkout, ids, here | waiter._wakes(chain.state, checkout, thread)["ids"]
        return work, stage, found

    def _found(self, home, name):
        with suppress(OSError, ValueError, RecursionError):
            return read_json(home / name)
        return None

    def _accepted(self, home, sent) -> bool:
        done = self._found(home, ACCEPTED)
        return bool(done) and (done.get("thread"), done.get("turn")) == (sent["thread"], sent["turn"])

    def _give_back(self, chain, sent, sent_out=True):
        """Its line is eligible again; the wake itself still counts toward the hour's four, where
        it was sent."""
        from . import waiter
        had = waiter._wakes(chain.state, sent["checkout"], sent["thread"])
        at = had["at"] if sent_out else [v for v in had["at"] if v != sent["at"]]
        with suppress(OSError):
            store.write_private(waiter._wakes_file(chain.state, sent["checkout"], sent["thread"]),
                                json.dumps({"session": sent["thread"], "at": sorted(at),
                                            "ids": sorted(had["ids"] - set(sent["ids"]))}))

    def _woken(self, chain, record, now):
        """What the turns that wakes began came to, each judged once it has ended: a line to log,
        or None. A wake with no acceptance began a turn that did nothing, by its text; one that was
        accepted may have been cut before its line was shown. Either way the prompt hook may stay
        broken, so no offer follows until the owner has typed (`_typed`): one short turn for each
        time, not four an hour."""
        for turn in record.woke[self.read:]:
            self.read += 1
            took, done = self.took, self._found(chain.home, ACCEPTED) or {}
            # One turn is the accepted one: another copy's, later, began with no acceptance.
            if took and not took.get("over") and took["digest"] == turn["wake"] \
                    and done.get("began") in (None, turn["turn"]):
                took["over"] = True
                # A line that waits already was never shown, its hook cut: what follows the loop
                # holds for it, however its turn ended.
                if turn["how"] == "error" and not self._waits(chain, took, now) \
                        and self._undone(chain, took):
                    self.took = None
                    return "the woken turn ended in an error; its line is given back"
                continue
            self.deaf, said = True, "the wake reached Codex with no acceptance: a hook failed. "
            for out in (self.sent, self.late):
                if out is not None and out["digest"] == turn["wake"] and out.get("stage") == 3:
                    from . import codex_work
                    codex_work.ended(chain.home, True)   # it began a turn: one for ready work
            if self.sent is not None and self.sent["digest"] == turn["wake"]:
                self._give_back(chain, self.sent)
                self.sent, self.late = None, self.sent
                said += "Its line is given back. "
            return said + DEAF
        if self.took and self.took.get("over") and self._waits(chain, self.took, now):
            self._give_back(chain, self.took)
            self.took, self.deaf = None, True
            return "the woken turn was not shown its line; the line is given back. " + DEAF
        return None

    def _undone(self, chain, sent) -> bool:
        """An accepted wake whose turn ended in an error did nothing with the line it was shown
        (live run 3): the line waits again, where nobody opened or closed it since. A wake of stage
        2 is judged by its own event (review 12, F1): a reply's pointer waits again by the same
        rule, and a job's result, which nobody closes, always."""
        from . import gate, lines
        back = False
        with suppress(OSError, ValueError, RecursionError):
            for lid in sent["ids"]:
                job = sent.get("stage") == 2 and bool(gate.ID.match(lid))
                back = job or lines.unshow(chain.state, sent["checkout"], lid) or back
        if back:
            self._give_back(chain, sent)
        return back

    def _waits(self, chain, sent, now) -> bool:
        """Whether the line of the offer `sent` waits to be shown, asked as a wake asks. For stage
        2, whether its event still waits where the hook takes it from: the reply in the box, the
        job's result in the thread's inbox (review 12, F1). A result that was shown before, or
        none was sent to, leaves no trace of a cut hook."""
        from . import gate, lines, waiter
        if sent.get("stage") == 2:
            with suppress(OSError, ValueError, RecursionError):
                b = lines.box(chain.state, sent["checkout"])
                return any(os.path.lexists(
                    gate._inbox(chain.state, sent["thread"]) / f"{i}.json" if gate.ID.match(i)
                    else b / f"{i}.json") for i in sent["ids"])
            return False
        with suppress(OSError, ValueError, RecursionError):
            ready, _, _ = waiter.due(chain.state, sent["checkout"], sent["thread"], now, ())
            return not set(ready).isdisjoint(sent["ids"])
        return False

    def _typed(self, chain, record) -> bool:
        """Whether the last turn with a prompt is one that no wake began, ended with its own
        marker: not one written here after an error."""
        asked, idle = record.asked, self._found(chain.home, IDLE)
        return bool(asked and idle) and asked["wake"] is None \
            and idle.get("turn") == asked["turn"] != self.marked

    def _last(self) -> bool:
        """Whether the offer out is the last its idle turn may have."""
        return self.tried["offers"] >= OFFERS

    def _lost(self, chain, now) -> str:
        """The offer out may have arrived, may still, or never will: nobody can tell."""
        sent, self.sent = self.sent, None
        self._give_back(chain, sent)
        self.late, self.tried["after"] = sent, now + LATER
        if sent.get("stage") == 3:      # one for each idle turn, and no line (review 12, F4)
            return "no more offers for this idle turn"
        return "its line is given back, with " + (
            "no more offers for this idle turn" if self._last() else
            "one more offer for this idle turn in ten minutes at the soonest")

    def judge(self, chain, now):
        """Section 6: what the offer out came to where no accepted turn began, or None while it is
        still unknown."""
        sent, refused = self.sent, self._found(chain.home, REFUSED)
        if refused and refused != self.before and refused.get("digest") == sent["digest"]:
            # The state moved first: its line stays eligible.
            more = ("no more offers for this idle turn" if self._last() or sent.get("stage") == 3
                    else "another may follow in a minute")
            if sent.get("stage") == 3:
                from . import codex_work
                codex_work.ended(chain.home, False)      # a refused wake is none for ready work
            self._give_back(chain, sent)
            self.sent, self.late, self.tried["after"] = None, sent, now + AGAIN
            return f"the wake was refused ({str(refused.get('reason'))[:120]}); {more}"
        if self.quiet >= DELIVERY:
            return "the wake's delivery is unknown; " + self._lost(chain, now)
        return None
