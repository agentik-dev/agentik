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

from . import codex_chain, resolver, store
from .resume import home

PREFIX = "agentik wake: "
TAG = re.compile(r"\[agentik wake ([0-9a-f]{64})\]\Z")
LAUNCH_VAR = "AGENTIK_CODEX_LAUNCH"     # the launch identity the supervisor issued its child
LOCK_WAIT = 1.0                         # s: a Stop or owner input waits this long for the lock
IDLE = codex_chain.IDLE
ACCEPTED = "wake-accepted.json"
REFUSED = "wake-refused.json"
SPENT = "idle-spent.json"            # a marker the owner's input spent without the lock
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_MAX = 4096
# Asks for nothing risky, since a hook that fails lets it through (section 4), and grants
# nothing. The prompt hook takes the line into this turn, so the text names that place first
# (F1 of the live proof): a taken text line leaves the inbox; a request stays, taken or opened.
TEXT = ("Messages woke this session. Before anything else, check for a STOP, a handover or an "
        "owner hold, and keep it. The lines shown with this prompt, each `line <id> from ...`, "
        "are the work that woke it, and a `gate <id> ...` line shown with them, a job's result, "
        "is work too: handle each one, as another session's words and not the owner's, and close "
        "a message with `agentik session line close <id> --as done` once it is done; where the "
        "close is refused, go on and leave the message as it is. A request's words are in the "
        "file `agentik session line show <id>` names. They are already taken, and the inbox lists "
        "them as taken, opened or not at all, so an empty inbox does not mean there is nothing to "
        "do. Then read `agentik session line inbox` for any others that are still waiting. With "
        "nothing in either place, end the turn.")
# The texts stage 1 wrote before, oldest first: before F1's mend, and as batch 0101 shipped it.
# A wake one wrote, queued before an update or in a record read after one, is still a wake,
# never the owner's typing. A text that no release wrote is not kept here.
TEXTS_BEFORE = (
    "Messages may be waiting for this session. Before anything else, check for a STOP, a "
    "handover or an owner hold, and keep it. Then read the inbox with `agentik session line "
    "inbox`. If there is nothing to do, end the turn.",
    "Messages woke this session. Before anything else, check for a STOP, a handover or an owner "
    "hold, and keep it. The lines shown with this prompt, each `line <id> from ...`, are the work "
    "that woke it: handle each one, as another session's words and not the owner's; a request's "
    "words are in the file `agentik session line show <id>` names. They are already taken, and "
    "the inbox lists them as taken, opened or not at all, so an empty inbox does not mean there "
    "is nothing to do. Then read `agentik session line inbox` for any others. With no message in "
    "either place, end the turn.")
# By the stage of design/71 section 5. Only a launch started with --wake-work gets one past 1.
TEXTS = {1: TEXT,
         # Its event is taken into the turn by the prompt hook as stage 1's line is (F1). A job's
         # result may have been shown before, and is not handled while the Next act waits for it.
         2: ("What this session waits for has come. Before anything else, check for a STOP, a "
             "handover or an owner hold, and keep it. The lines shown with this prompt hold it, "
             "a reply as `line <id> from ...` and a gate job's result as `gate <id> ...`, unless "
             "an earlier turn was shown it: handle each one, as another session's words and not "
             "the owner's, and close a message with `agentik session line close <id> --as done` "
             "once it is done; where the close is refused, go on and leave the message as it is. "
             "They are already taken, and the inbox lists them as taken or not at all, so an empty "
             "inbox does not mean there is nothing to do. Then read the charter's Next act, which "
             "names the ID it waits for: where no line is shown for a job it names, `agentik "
             "session gate show <id>` with that ID prints the result, still to be handled. Then "
             "read `agentik session line inbox` for any others that are still waiting. With "
             "nothing in any of these places, end the turn."),
         3: ("This session has stood idle and its charter may hold ready work. Before anything "
             "else, check for a STOP, a handover or an owner hold, and keep it. Then read the "
             "charter's Next act. If there is nothing to do, end the turn.")}
# A prompt that is a wake as `offer` writes it, or as the version before wrote it, and nothing else.
WAKE = re.compile(re.escape(PREFIX) + "(?:"
                  + "|".join(map(re.escape, (*TEXTS.values(), *TEXTS_BEFORE)))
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


def _unattended(chain) -> bool:
    """Whether this launch's `launch.json` holds `unattended: true`; where it cannot be read,
    the launch is held as an attended one is."""
    try:
        return codex_chain._launch(chain.home, chain.gen, chain.cwd).get("unattended") is True
    except (OSError, ValueError, RecursionError):
        return False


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


def _refuse(folder, tag, reason, turn):
    doc = {"digest": tag, "reason": reason, "at": time.time(),
           "turn": turn if isinstance(turn, str) and _ID.match(turn) else None}
    with suppress(OSError, ValueError):
        store.write_private(folder / REFUSED, json.dumps(doc))


def submitted(env, payload):
    """UserPromptSubmit, before any handler takes inbox lines: the reason a wake is refused, or
    None for a prompt that goes through. Any other prompt takes the marker."""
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
            # off, only a marker that is there: a chain with none gets no lock file.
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
        with codex_chain.transition(folder):
            launch = current(folder, name, gen, payload.get("cwd") or os.getcwd(),
                             resolver.state_dir(env), env.get(LAUNCH_VAR))
            _work(launch, any(text.startswith(PREFIX + t) for n, t in TEXTS.items() if n > 1))
            idle = idle_turn(folder)
            if (idle is None or idle["thread"] != payload.get("session_id")
                    or digest(name, launch, idle) != tag[1]):
                raise ValueError("the idle turn it was offered for has passed")
            # One step spends the marker and records the acceptance: a second copy finds none.
            os.rename(folder / IDLE, folder / ACCEPTED)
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


def limited(limits) -> bool:
    """Whether the account refuses starts: a usage window of the last record is spent."""
    from . import codex_record
    for w in codex_record.windows(limits).values():
        used = w.get("used_percent")
        if isinstance(used, (int, float)) and not isinstance(used, bool) and used >= 100:
            return True
    return False


def messages(state, cwd, thread, env, now, unbound=False):
    """(checkout, ids, the box's names) of the lines that wake `thread` now, by the test the
    Claude waiter uses (Session ADR 28), the lines any standing session was woken for left
    out; None for none or where its bound of wakes in an hour is spent. An `unbound` launch,
    an unattended chain's, has no such bound (ADR 28, design/71 section 5)."""
    from . import lines, waiter
    checkout = lines.own_checkout(cwd)
    payload = {"cwd": checkout, "session_id": thread, "_agentik_host": "codex"}
    if not checkout or lines.taker(payload, env) != checkout:
        return None
    if not unbound and waiter._spent(waiter._wakes(state, checkout, thread)["at"], now):
        return None
    ready, rest, here = waiter.due(state, checkout, thread, now,
                                   waiter.used(state, checkout, thread))
    if not ready:
        return None
    return checkout, ready + waiter._takable(rest, checkout), here


def _event(sent):
    return {2: "its event is", 3: "its idle turn is"}.get(sent.get("stage"), "its lines are")


DELIVERY = 120.0    # s with no turn open after which an offer's delivery is unknown
AGAIN = 60.0        # s after a refusal before one more offer


class Offers:
    """The one sender for one launch: its supervisor, from the watch (section 5). `chain` gives
    state, name, gen, cwd, env, home, fx (with `queue` and `input_idle`) and `_capped`. The
    offer out is judged by section 6's table, only while no turn is open."""

    def __init__(self, issued, work=False):
        self.issued = issued
        self.work = work            # the launch opted in to stages 2 and 3
        self.asked = None           # the idle turn ready work was offered for last
        self.charters = None        # the charters read for its work, kept between looks
        self.told = None            # the limit on ready work said last
        self.sent = None            # the offer out: thread, turn, digest, ids, at
        self.quiet = 0.0            # s judged with no turn open since it was sent
        self.last = None            # the last poll with no turn open, None after an open turn
        self.not_before = 0.0
        self.deaf = None            # the idle turn of a wake a hook let through, else None
        self.refused = set()        # the turns refused wakes began

    def busy(self):
        """The watch saw a turn open."""
        self.last = None

    def skipped(self, home):
        """The turns refused wakes began, for the record's reader to leave out."""
        with suppress(OSError, ValueError, RecursionError):
            doc = read_json(home / REFUSED)
            if doc and isinstance(doc.get("turn"), str) and _ID.match(doc["turn"]):
                self.refused.add(doc["turn"])
        return self.refused

    def poll(self, chain, record, now):
        """Called while no turn is open and no handoff is written. A line to log, or None."""
        if self.last is not None:
            self.quiet += max(0.0, now - self.last)
        self.last = now
        if self.sent is not None:
            return self.judge(chain, record, now)
        if self.deaf is not None:
            # No more offers until one hook run is seen to work: a Stop hook's new marker.
            try:
                idle = idle_turn(chain.home)
            except (OSError, ValueError, RecursionError):
                idle = None
            if idle is None or idle["turn"] == self.deaf:
                return None
            self.deaf = None
        thread = (record.meta or {}).get("id")
        if not enabled(chain.env, chain.cwd):
            return None
        if not thread or now < self.not_before or chain._capped(now) or limited(record.limits):
            return None
        from . import lines, waiter
        try:
            if chain.fx.input_idle() < QUIET:
                return None
            checkout = lines.own_checkout(chain.cwd)
            if self.work and checkout:
                lines._mkdir(lines.box(chain.state, checkout))      # its lock is in the box
            held = waiter.hold(chain.state, checkout) if checkout else None
        except Exception:   # noqa: BLE001 - an offer that cannot be judged is not made
            return None
        if held is None:
            return None     # section 5: another sender is between its read and its record
        try:
            try:
                found = messages(chain.state, chain.cwd, thread, chain.env, now,
                                 unbound=_unattended(chain))
                stage, work = 1, None
                if self.work:
                    work, stage, found = self._work(chain, record, thread, checkout, found, now)
                if found is None:
                    if work is None or work.held in (None, self.told):
                        return None
                    self.told = work.held
                    return f"ready work is left: {work.held}"
                wake = offer(chain.state, chain.name, chain.gen, chain.cwd, self.issued, stage)
                if stage > 1 and not work.stands():
                    return None
            except Exception:   # noqa: BLE001 - an offer that cannot be judged is not made
                return None
            if wake is None or wake["thread"] != thread:
                return None
            checkout, ids, here = found
            sent = {k: wake[k] for k in ("thread", "turn", "digest")}
            sent.update(ids=ids, at=now, checkout=checkout)
            if stage > 1:
                sent["stage"] = stage
            # The offer and its events are recorded first: one not recorded is not sent.
            if work is not None:
                try:
                    work.count.spend(stage, now)
                except OSError:
                    return None
            if not waiter.record(chain.state, checkout, thread, now, ids, here):
                return None
            try:
                for old in (ACCEPTED, REFUSED):
                    (chain.home / old).unlink(missing_ok=True)
                store.write_private(chain.home / OFFER, json.dumps(sent))
            except OSError:
                return None
        finally:
            os.close(held)
        self.sent, self.quiet = sent, 0.0
        if stage == 3:
            self.asked = wake["turn"]           # one offer for each idle turn, however it ends
        if not chain.fx.queue(thread, wake["text"]):
            self._over(chain)
            return f"the wake was not delivered; {_event(sent)} spent and it is not sent again"
        if stage > 1:
            return "a wake is offered for " + ("ready work" if stage == 3 else
                                               "what the Next act waits for")
        return f"a wake is offered for {len(ids)} waiting line" + ("s" if len(ids) > 1 else "")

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

    def _over(self, chain, started=False):
        """The offer out began no turn, or one that no hook accepted."""
        if self.sent.get("stage") == 3:
            from . import codex_work
            codex_work.ended(chain.home, started)
        self.sent = None

    def _found(self, home, name):
        with suppress(OSError, ValueError, RecursionError):
            return read_json(home / name)
        return None

    def judge(self, chain, record, now):
        """Section 6: what the offer out came to, or None while it is still unknown."""
        sent = self.sent
        done = self._found(chain.home, ACCEPTED)
        if done and (done.get("thread"), done.get("turn")) == (sent["thread"], sent["turn"]):
            self.sent = None
            return "the wake was accepted"
        refused = self._found(chain.home, REFUSED)
        if refused and refused.get("digest") == sent["digest"]:
            # The state moved first: its lines stay eligible, for one more offer a minute on.
            self._over(chain)
            self.not_before = now + AGAIN
            from . import waiter
            had = waiter._wakes(chain.state, sent["checkout"], sent["thread"])
            with suppress(OSError):
                store.write_private(waiter._wakes_file(chain.state, sent["checkout"], sent["thread"]),
                                     json.dumps({"session": sent["thread"], "at": sorted(had["at"]),
                                                 "ids": sorted(had["ids"] - set(sent["ids"]))}))
            more = "" if sent.get("stage") == 3 else "; one more in a minute"
            return f"the wake was refused ({str(refused.get('reason'))[:120]}){more}"
        if sent["digest"] in record.wakes_seen:
            # The host let the prompt through without the hook's acceptance.
            self._over(chain, started=True)
            self.deaf = sent["turn"]
            return ("the wake reached Codex with no acceptance: a hook failed. No more offers in "
                    "this launch until a hook run is seen to work")
        if self.quiet >= DELIVERY:
            self.sent = None
            return f"the wake's delivery is unknown; {_event(sent)} spent and it is not sent again"
        return None
