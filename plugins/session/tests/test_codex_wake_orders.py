"""Audit 1, section 8, and brief 12: over random orders of what can happen to a Codex wake, with
no STOP, three things hold. No idle turn starts two turns with an acceptance, and a turn with none
is no work. After a wake whose prompt hook did not do its work, none is offered until the owner has
typed and that turn's Stop hook has run. Each line that waits is shown in a turn within BOUND once
the hooks work again.

The supervisor's `Offers`, the prompt and Stop hooks, the record's reader and the box of lines are
the real ones, on a made-up clock; only Codex's queue and its record are made here. Each order is
drawn from a fixed seed, ends its faults, and is then given BOUND to show what still waits.

BOUND counts from the last fault, on an idle turn that may still take an offer: an hour for the
four wakes an hour to come free, ten minutes for the second offer after a lost one or the first
after an error, and five for the wait of a line, the judgement of a lost offer and the turns. It
holds for up to four lines; a turn shows one, and an hour has four wakes. Where the idle turn may
take no more (`World.may`), the owner's next prompt begins the count.

Brief 14 grows them by a second thread in the client, whose prompts the supervisor of the first
never reads, and by a compaction whose next turn runs its SessionStart hook before the prompt's, as
Codex does. What holds besides: no wake is queued to a thread once another thread of the client
has had a prompt, until the owner types in it again. Brief 15 lets that prompt come while a turn
of the first thread is open."""
import contextlib
import io
import json
import os
import random
import signal
import subprocess
import sys
from types import SimpleNamespace

import pytest

from claude_session import codex_chain, codex_hooks, codex_record, codex_wake, lines
from test_codex_chain import _iso, box as _box, meta_line, user_message
from test_codex_offer import message_line
from test_codex_wake import NAME, SID, Writer, blocked, shown, switched_on  # noqa: F401
from test_codex_wake_setting import on
from test_line_shown import HOOK, STEPS, args

box = _box
BOUND = 3600 + 600 + 300
TICK = 45.0
OWNER = "the owner's words"
OTHER = "01234567-89ab-cdef-0123-456789abcdee"     # a second thread of the same client
# Brief 14's seeds, red before its items 1 and 2 in turn, of 200 tried
SECOND = (27, 29, 37, 44, 53, 54, 93, 99, 108, 115)
BEFORE = (0, 6, 7, 11, 19, 23, 24, 25)
# Brief 15's, red before its item 1, of 200 tried
MEANWHILE = (15, 18, 45, 53, 64, 81, 162, 182, 196, 198)
ALL = {"sends", "hooks", "interrupt", "error", "compaction", "refusal", "hour", "new form"}
# What may go wrong, in how many lines, over which seeds. The first two are audit 1's F2 and F1;
# the five after them hold one fault of brief 12 each, over seeds that were red before it.
WORLDS = {"many lines, no fault": (4, set(), (1, 2, 3)),
          "the faults of audit 1": (1, {"sends", "hooks", "interrupt"}, (1, 2, 9, 88)),
          "turns ended by an error": (2, {"error"}, (4, 5, 6, 7)),
          "a compaction": (2, {"compaction", "each first offer is lost"}, (1, 2, 4)),
          "a refusal just before its turn's end": (1, {"refusal"}, (0, 1, 3)),
          "an hour with no prompt hook": (2, {"hour"}, (0, 1, 2)),
          "two copies, two failed hooks": (1, {"both copies fail"}, (0, 1, 3)),
          "every fault": (4, ALL, (*range(1, 13), 224)),
          # brief 14: items 1 and 2, over seeds that were red before them
          "a second thread": (2, {"thread", "error"}, SECOND),
          # brief 15, item 1: the second thread's prompt may come while a turn of the first is open
          "a second thread meanwhile": (2, {"thread", "thread meanwhile", "error"}, MEANWHILE),
          "a compaction before a wake": (2, {"compaction", "refusal", "hooks"}, BEFORE)}
SENDS = ("prompt", "late", "never", "failed", "failed but late")
HOOKS = ("works", "works", "busy lock", "fails", "dies after its acceptance")


class World:
    """One idle Codex session, its supervisor and its host, from one seed."""

    def __init__(self, writer, seed, most, faults):
        self.w, self.rng, self.most, self.faults = writer, random.Random(seed), most, set(faults)
        self.now = self.t0 = json.loads(writer.launch.read_text())["started"] + 10
        self.turns = self.ended = self.accepted = 0
        self.copies = []                # the wakes that will reach the thread: (when, text)
        self.sends = []                 # each offer made: (when, its idle turn, its text)
        self.worked = []                # the wakes' texts that began a turn which did their work
        self.waiting, self.said = [], []
        self.last = self.asked = ("turn-0", "clean")    # as the product's reader keeps them
        self.broken = False             # the last wake's prompt hook did not do its work
        self.front = SID                # the thread of the client's last prompt of the owner's
        self.compacted = False          # the next turn runs SessionStart before its prompt hook
        self.dead_until = 0             # no prompt hook runs before this time
        path = codex_record.sessions(writer.env) / f"2027/01/01/rollout-x-{SID}.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(meta_line(SID, writer.cwd, self.now)) + "\n")
        self.path, self.record = path, codex_record.Reader(path)
        self.offers = codex_wake.Offers(writer.env[codex_wake.LAUNCH_VAR])
        self.chain = SimpleNamespace(
            state=writer.state, name=NAME, gen=1, cwd=writer.cwd, env=writer.env, home=writer.home,
            _capped=lambda now: False,
            fx=SimpleNamespace(queue=self.queue, input_idle=lambda: float("inf")))

    def goes_wrong(self, fault, odds):
        return fault in self.faults and self.rng.random() < odds

    def event(self, kind, turn, **more):
        self.write({"timestamp": _iso(self.now), "type": "event_msg",
                    "payload": {"type": kind, "turn_id": turn, **more}})

    def write(self, line):
        with self.path.open("a") as f:
            f.write(json.dumps(line) + "\n")

    def tick(self, meanwhile=None):
        """One look of the supervisor's watch; `meanwhile` happens as it begins to read."""
        self.now += TICK
        self.record.skip = lambda: self.offers.skipped(self.w.home)
        if meanwhile:
            meanwhile()
        self.record.read()
        assert self.record.turns_ended == self.ended, "a refused turn was counted as ended"
        if self.record.turn_open:
            self.offers.busy()
        elif said := self.offers.poll(self.chain, self.record, self.now):
            self.said.append(said)

    def queue(self, thread, text):
        assert not self.broken, "offered with no prompt typed since a hook failed"
        assert thread == self.front == SID, "a wake queued to a thread the owner has left"
        first = all(turn != self.marker() for _, turn, _ in self.sends)
        how = ("late" if "both copies fail" in self.faults else
               "never" if "each first offer is lost" in self.faults and first else
               self.rng.choice(SENDS) if "sends" in self.faults else "prompt")
        self.sends.append((self.now, self.marker(), text))
        if "late" in how or how == "prompt":
            self.copies.append((self.now + (self.rng.uniform(150, 2500) if "late" in how else 1), text))
        return ("unknown" if "failed" in how else "queued"), None

    def marker(self):
        found = codex_wake.idle_turn(self.w.home)
        return found and found["turn"]

    def may(self):
        """Whether the idle turn that stands may still have an offer."""
        turn, how = self.asked
        return (not self.broken and self.front == SID and "interrupted" not in (how, self.last[1])
                and (self.marker() == turn or how == "error")
                and sum(t == turn for _, t, _ in self.sends) < codex_wake.OFFERS)

    def line(self):
        self.waiting.append(lines.send_text(str(self.w.state), self.w.cwd, "do it", now=self.now))

    def submit(self, text, turn, hook):
        """What the prompt hook gives Codex for one prompt: {} where it gives nothing."""
        if hook == "fails" or self.now < self.dead_until:
            return {}
        if hook == "dies after its acceptance":
            reason = codex_wake.submitted(self.w.env, {
                "prompt": text, "session_id": SID, "cwd": self.w.cwd, "turn_id": turn})
            return {"decision": "block", "reason": reason} if reason else {}
        with codex_chain.transition(self.w.home) if hook == "busy lock" else contextlib.nullcontext():
            return self.dispatch(text, turn)

    def dispatch(self, text, turn, event="UserPromptSubmit", thread=SID):
        """A hook of `thread` from its entry point, which takes off the mark of the line it shows."""
        payload = {"session_id": thread, "cwd": self.w.cwd, "hook_event_name": event,
                   "prompt": text, "turn_id": turn, "source": "compact" if thread == SID else "startup"}
        was, out, had = sys.stdin, io.StringIO(), os.environ["CODEX_THREAD_ID"]
        sys.stdin, os.environ["CODEX_THREAD_ID"] = io.StringIO(json.dumps(payload)), thread
        try:
            with contextlib.redirect_stdout(out):
                assert codex_hooks.dispatch(event) == 0
        finally:
            sys.stdin, os.environ["CODEX_THREAD_ID"] = was, had
        return json.loads(out.getvalue() or "{}")

    def opened(self):
        """The owner opens a second thread in the same client and gives it a task: its turn. Its
        hooks are the client's; its record is not the one the supervisor reads."""
        self.turns += 1
        turn, self.front = f"b-{self.turns}", OTHER
        got = shown(self.dispatch("", turn, "SessionStart", OTHER))
        got += shown(self.dispatch(OWNER, turn, thread=OTHER))
        self.waiting = [lid for lid in self.waiting if lid not in got]
        return turn

    def stopped(self, turn):
        """The second thread's turn ends clean: its Stop hook, in its own thread."""
        env = dict(self.w.env, CODEX_THREAD_ID=OTHER)
        codex_hooks.handle("Stop", {"session_id": OTHER, "cwd": self.w.cwd, "turn_id": turn,
                                    "stop_hook_active": False}, env)

    def other(self):
        turn = self.opened()
        for _ in range(self.rng.randint(1, 3)):
            self.tick()
        if not self.goes_wrong("error", 0.6):
            self.stopped(turn)

    def prompt(self, text, hook="works"):
        """One prompt reaches the thread, from its hook to the turn's end."""
        self.turns += 1
        turn, wake = f"turn-{self.turns}", text != OWNER
        named = self.w.home / "wake-offer.json"
        named = json.loads(named.read_text())["ids"][0] if wake and named.exists() else None
        before, stood = list(self.waiting), self.marker()
        if not wake:
            self.front = SID
        self.event("task_started", turn)
        self.write(message_line(self.now, text, turn) if "new form" in self.faults
                   else user_message(self.now, text))
        started = []
        if self.compacted:          # Codex: SessionStart first, in the turn after a compaction
            self.compacted, started = False, shown(self.dispatch("", turn, "SessionStart"))
        out = self.submit(text, turn, hook)
        if blocked(out):
            self.event("task_complete", turn)               # no model call, and no Stop hook
            return                  # a line SessionStart showed is done by nobody: it waits
        got = shown(out)
        # A line another thread's start showed a second time, then given back by the supervisor
        # of this one, is shown here again: a message may be shown twice.
        self.waiting = [lid for lid in self.waiting if lid not in got]
        if wake:
            self.woken(text, out, stood, named, before, got)
        if not wake or self.worked[-1:] == [text]:
            self.waiting = [lid for lid in self.waiting if lid not in started]
        for _ in range(self.rng.randint(1, 3)):
            self.tick()
        if self.goes_wrong("thread meanwhile", 0.4):
            self.other()
        how = ("error" if self.goes_wrong("error", 0.6) else
               "interrupted" if self.goes_wrong("interrupt", 0.3) else "clean")
        if how == "error" and wake and named in got:
            self.waiting.append(named)                      # nothing was done with it
        self.end(turn, how)
        if not wake and how == "clean":
            self.broken = False

    def woken(self, text, out, stood, named, before, got):
        """A wake began a turn: it does its work only where its hook said the acceptance, and a
        text that asks for none always does."""
        took = stood is not None and self.marker() is None
        self.accepted += took
        said = f"agentik wake accepted {codex_wake.TAG.search(text)[1]}"
        works = said in out.get("hookSpecificOutput", {}).get("additionalContext", "").splitlines()
        if works or "agentik wake accepted" not in text:
            assert text not in self.worked, "one idle turn started two"
            self.worked.append(text)
        if works and named in before:
            assert got == [named], "the woken turn showed another line than its own"
        self.broken = not took or named in self.waiting

    def end(self, turn, how="clean"):
        if how == "clean":
            self.w.end(turn)                                # its Stop hook, before the turn's end
        self.event("turn_aborted" if how == "interrupted" else "task_complete", turn,
                   **({"error": {"codex_error_info": "internal_server_error"}} if how == "error" else {}))
        self.ended, self.last = self.ended + 1, (turn, how)
        self.asked = self.last

    def compaction(self):
        """A turn of its own, with no prompt and no hook."""
        self.turns += 1
        turn = f"turn-{self.turns}"
        self.event("task_started", turn)
        self.event("task_complete", turn)
        self.ended, self.last = self.ended + 1, (turn, "clean")
        self.compacted = True

    def deliver(self):
        """Codex takes the next queued prompt, where one has arrived and no turn is open."""
        for copy in sorted(self.copies):
            if copy[0] > self.now:
                continue
            self.copies.remove(copy)
            if self.goes_wrong("refusal", 0.7):             # and Codex plays it a second time
                def both():
                    self.prompt(copy[1], "busy lock")
                    self.prompt(copy[1], "busy lock")
                self.tick(both)
            else:
                self.prompt(copy[1], "fails" if "both copies fail" in self.faults else
                            self.rng.choice(HOOKS) if "hooks" in self.faults else "works")

    def pass_time(self, seconds):
        end = self.now + seconds
        while self.now < end:
            self.tick()
            self.deliver()

    def run(self):
        self.write(user_message(self.now, "start"))
        self.end("turn-0")
        for _ in range(10):
            act = self.rng.choice(("line", "line", "time", "time", "time", "owner", "fault"))
            if act == "line" and len(self.waiting) < self.most:
                self.line()
            elif act == "owner" and self.faults:
                self.prompt(OWNER)
            elif act == "fault" and "thread" in self.faults:
                self.other()
            elif act == "fault" and "compaction" in self.faults:
                self.compaction()
            elif act == "fault" and "hour" in self.faults and self.now >= self.dead_until:
                self.dead_until = self.now + 3600
            else:
                self.pass_time(self.rng.choice((60, 200, 700, 1500)))
        if "compaction" in self.faults:
            self.compaction()
        self.faults, self.dead_until = self.faults & {"new form"}, 0    # late copies may still come
        if not self.may():
            self.prompt(OWNER)
        since = self.now
        while self.waiting and self.now - since < BOUND:
            self.pass_time(TICK)
        assert not self.waiting, f"still waiting after {BOUND} s; {self.said}"
        self.pass_time(2600)            # every late copy is in
        at = [t for t, _, _ in self.sends]
        assert all(sum(t - 3600 < u <= t for u in at) <= 4 for t in at), "over four an hour"
        assert sum("accepted" in s for s in self.said) == self.accepted, self.said
        turns = [t for _, t, _ in self.sends]
        assert all(turns.count(t) <= codex_wake.OFFERS for t in turns), "over two for an idle turn"


def hooked(box, monkeypatch):
    """A session whose hooks' handlers run in this process."""
    writer = Writer(box)
    for k, v in writer.env.items():     # the hook's handlers read the process's environment
        monkeypatch.setenv(k, v)
    for k in ("CLAUDE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_SESSION_HELPER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(writer.cwd)
    monkeypatch.setattr(codex_record, "project", lambda cwd: "crate")   # the footer's name, by git
    return writer


@pytest.mark.parametrize("world, seed", [(w, n) for w, (_, _, seeds) in WORLDS.items()
                                         for n in seeds])
def test_a_waiting_line_is_shown_and_no_idle_turn_starts_two(box, monkeypatch, world, seed):
    World(hooked(box, monkeypatch), seed, *WORLDS[world][:2]).run()


def begun(box, monkeypatch):
    """The owner's prompt has begun turn-1 of the supervisor's thread, and it is open."""
    world = World(hooked(box, monkeypatch), 1, 1, ())
    world.write(user_message(world.now, "start"))
    world.end("turn-0")
    world.turns = 1
    world.event("task_started", "turn-1")
    world.write(user_message(world.now, OWNER))
    world.dispatch(OWNER, "turn-1")
    world.tick()
    return world


LEFT = (codex_wake.NONE + "the last prompt was typed in another conversation of this client, and "
        "messages show there at the next prompt")


@pytest.mark.parametrize("other", ["open", "ended"])
@pytest.mark.parametrize("how", ["clean", "error"])
def test_a_turn_that_ends_after_the_owner_moved_on(box, monkeypatch, how, other):
    """Review 11, F1, and case 7 of live run 5: the owner gives a second thread its task while a
    turn of the first runs, which then ends, clean with its own Stop hook's marker. The first is
    not woken, which is said once in its own words, until the next prompt typed in it has ended."""
    world = begun(box, monkeypatch)
    turn = world.opened()
    world.tick()
    if other == "ended":
        world.stopped(turn)
    world.end("turn-1", how)
    assert world.marker() == ("turn-1" if how == "clean" else turn if other == "ended" else None)
    world.line()
    world.pass_time(3000)
    assert world.sends == [] and world.said == [LEFT]
    world.prompt(OWNER)                                 # back in the first, which shows the line
    assert world.waiting == []
    world.line()
    world.pass_time(300)
    assert len(world.sends) == len(world.worked) == 1 and world.waiting == []


@pytest.mark.parametrize("when", ["before both", "between them", "after both"])
def test_a_turn_that_ends_inside_the_other_threads_hook(box, monkeypatch, when):
    """The second thread's hook names its turn first and spends the marker after, here without the
    lock. Wherever the first thread's Stop hook writes its marker, with the supervisor's look right
    behind it, there is no wake."""
    world = begun(box, monkeypatch)
    world.line()
    world.now += 60                                     # it has waited long enough to wake
    naming, real, done = codex_wake._prompted, codex_chain.transition, []

    def ends(step):
        if step == when:
            world.end("turn-1")
            assert world.marker() == "turn-1"
            if step != "before both":       # a wake offered there is right, and the hook refuses it
                world.tick()

    def named(folder, payload):
        ends("before both")
        naming(folder, payload)
        done.append("named")

    def locked(folder, *wait):
        if done != ["named"]:
            return real(folder, *wait)
        done.append("locked")
        ends("between them")
        raise ValueError("another holder keeps it")
    monkeypatch.setattr(codex_wake, "_prompted", named)
    monkeypatch.setattr(codex_chain, "transition", locked)
    payload = {"session_id": OTHER, "cwd": world.w.cwd, "prompt": OWNER, "turn_id": "b-1"}
    assert codex_wake.submitted(dict(world.w.env, CODEX_THREAD_ID=OTHER), payload) is None
    world.front = OTHER
    ends("after both")
    assert done == ["named", "locked"]
    assert world.marker() == ("turn-1" if when == "after both" else None)
    world.pass_time(1500)
    assert world.sends == [] and world.said == [LEFT]


class Cut(World):
    """A session whose prompt hooks are processes of their own, each killed at a named step where
    the test says so, on a clock that ends near this one. Its turns end as the test says."""

    def __init__(self, writer):
        doc = json.loads(writer.launch.read_text())
        writer.issue(dict(doc, started=doc["started"] - 7200, launched=doc["launched"] - 7200))
        super().__init__(writer, 1, 1, ())
        self.how = "clean"

    def goes_wrong(self, fault, odds):
        return fault == self.how

    def submit(self, text, turn, hook):
        payload = {"session_id": SID, "cwd": self.w.cwd, "hook_event_name": "UserPromptSubmit",
                   "prompt": text, "turn_id": turn}
        r = subprocess.run([sys.executable, "-c", HOOK, hook, *args("codex", "UserPromptSubmit")],
                           input=json.dumps(payload), capture_output=True, text=True, timeout=60,
                           env=self.w.env, cwd=self.w.cwd)
        assert r.returncode == (-signal.SIGKILL if hook in STEPS else 0), r.stderr
        return json.loads(r.stdout or "{}") if r.returncode == 0 else {}    # as its host reads it

    def offered(self, seconds):
        """Time passes and the host starts nothing: the wakes offered meanwhile."""
        for _ in range(int(seconds / TICK)):
            self.tick()
        texts, self.copies = [text for _, text in self.copies], []
        return texts


@pytest.mark.parametrize("second", ["the owner's prompt", "the next wake"])
@pytest.mark.parametrize("how", ["clean", "error"])
@pytest.mark.parametrize("step", ["moved", "output"])
def test_a_line_cut_after_its_move_in_a_woken_turn(box, monkeypatch, step, how, second):
    """Both parts of it, from the offer to the second showing: the hook accepts the wake, moves its
    line and is cut, so the turn has no acceptance and does nothing, however it ends. The line waits
    again by its mark, no wake follows until the owner has typed, and one more hook shows it."""
    on(box)                             # the hooks' processes read the key from the files
    writer = Writer(box)
    monkeypatch.setattr(codex_record, "project", lambda cwd: "crate")
    world = Cut(writer)
    world.write(user_message(world.now, "start"))
    world.end("turn-0")
    world.line()
    lid, = world.waiting
    state, folder = str(writer.state), lines.box(writer.state, writer.cwd)
    wake, = world.offered(300)
    world.how = how
    world.prompt(wake, step)
    assert (folder / "taken" / f"{lid}.json").exists() and (folder / "showing" / f"{lid}.json").exists()
    assert world.waiting == [lid] and lines.show(state, lid)["state"] == "waiting"
    assert world.offered(1500) == [] and world.accepted == 1
    assert any("not shown its line" in s for s in world.said), world.said
    world.how = "clean"
    if second == "the next wake":       # the owner's own hook is cut too, and its Stop hook runs
        world.prompt(OWNER, step)
        assert world.waiting == [lid]
        wake, = world.offered(300)
        world.prompt(wake, "whole")
        assert world.worked == [wake] and world.accepted == 2
    else:
        world.prompt(OWNER, "whole")
    assert world.waiting == [] and not (folder / "showing" / f"{lid}.json").exists()
    assert lines.show(state, lid)["state"] == "printed"
    assert world.offered(1500) == []
    assert shown(world.submit(OWNER, "turn-9", "whole")) == []
