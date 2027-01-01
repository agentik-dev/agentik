"""Audit 1, section 8: over random orders of what can happen to a Codex wake, with no STOP, each
line that waits while a marker stands is shown in a turn within BOUND, and no idle turn starts two.

The supervisor's `Offers`, the prompt and Stop hooks, the record's reader and the box of lines are
the real ones, on a made-up clock; only Codex's queue and its record are made here. Each order is
drawn from a fixed seed, ends its faults, and is then given BOUND to show what still waits.

BOUND counts from the last fault, on a marker that may still take an offer: an hour for the four
wakes an hour to come free, ten minutes for the second offer after a lost one, and five for the
wait of a line, the judgement of a lost offer and the turns. It holds for up to four lines; a turn
shows one, and an hour has four wakes. Where the marker may take no more, both its offers lost or
its turn let through with no Stop hook after it, the owner's next prompt begins the count.

One thing is the host's alone and is left out: two copies of one wake that two failed hooks let
through. No hook has then run for either."""
import contextlib
import json
import random
from types import SimpleNamespace

import pytest

from claude_session import codex_chain, codex_hooks, codex_record, codex_wake, lines
from test_codex_chain import _iso, box as _box, meta_line, user_message
from test_codex_wake import NAME, SID, Writer, blocked, shown, switched_on  # noqa: F401

box = _box
BOUND = 3600 + 600 + 300
TICK = 45.0
SEEDS = (*range(1, 10), 88)         # 88: a failed hook and no Stop hook between two offers
# What may go wrong: one line and every fault is F1's ground, many lines and none is F2's.
WORLDS = {"one line, every fault": (1, True), "many lines, no fault": (4, False),
          "many lines, every fault": (4, True)}
SENDS = ("prompt", "late", "never", "failed", "failed but late")
HOOKS = ("works", "works", "busy lock", "fails", "dies after its acceptance")


class World:
    """One idle Codex session, its supervisor and its host, from one seed."""

    def __init__(self, writer, seed, most, faults):
        self.w, self.rng, self.most, self.faults = writer, random.Random(seed), most, faults
        self.now = self.t0 = json.loads(writer.launch.read_text())["started"] + 10
        self.turns = 0
        self.copies = []                # the wakes that will reach the thread: (when, text)
        self.sends = []                 # each offer made: (when, its idle turn, its text)
        self.began = {}                 # the turns each wake's text began
        self.waiting, self.seen, self.accepted, self.said = [], [], 0, []
        self.ran = False                # a turn ran since the marker that stands was written
        path = codex_record.sessions(writer.env) / f"2027/01/01/rollout-x-{SID}.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(meta_line(SID, writer.cwd, self.now)) + "\n")
        self.path, self.record = path, codex_record.Reader(path)
        self.offers = codex_wake.Offers(writer.env[codex_wake.LAUNCH_VAR])
        self.chain = SimpleNamespace(
            state=writer.state, name=NAME, gen=1, cwd=writer.cwd, env=writer.env, home=writer.home,
            _capped=lambda now: False,
            fx=SimpleNamespace(queue=self.queue, input_idle=lambda: float("inf")))

    def event(self, kind, turn):
        self.write({"timestamp": _iso(self.now), "type": "event_msg",
                    "payload": {"type": kind, "turn_id": turn}})

    def write(self, line):
        with self.path.open("a") as f:
            f.write(json.dumps(line) + "\n")

    def tick(self):
        """One look of the supervisor's watch."""
        self.now += TICK
        self.record.skip = lambda: self.offers.skipped(self.w.home)
        self.record.read()
        if self.record.turn_open:
            self.offers.busy()
        elif said := self.offers.poll(self.chain, self.record, self.now):
            self.said.append(said)

    def queue(self, thread, text):
        how = self.rng.choice(SENDS) if self.faults else "prompt"
        self.sends.append((self.now, self.marker(), text))
        if "late" in how or how == "prompt":
            self.copies.append((self.now + (self.rng.uniform(150, 2500) if "late" in how else 1), text))
        return ("unknown" if "failed" in how else "queued"), None

    def marker(self):
        found = codex_wake.idle_turn(self.w.home)
        return found and found["turn"]

    def line(self):
        self.waiting.append(lines.send_text(str(self.w.state), self.w.cwd, "do it", now=self.now))

    def prompt(self, text, hook="works"):
        """One prompt reaches the thread, from its hook to the turn's end."""
        self.turns += 1
        turn, wake = f"turn-{self.turns}", text != "the owner's words"
        named = self.w.home / "wake-offer.json"
        named = json.loads(named.read_text())["ids"][:1] if wake and named.exists() else []
        before = list(self.waiting)
        self.event("task_started", turn)
        if hook != "fails" or self.rng.random() < 0.5:      # F6: the record may not show it
            self.write(user_message(self.now, text))
        out = {}
        if hook == "dies after its acceptance":
            if reason := codex_wake.submitted(self.w.env, {
                    "prompt": text, "session_id": SID, "cwd": self.w.cwd, "turn_id": turn}):
                out = {"decision": "block", "reason": reason}
        elif hook != "fails":
            held = codex_chain.transition(self.w.home) if hook == "busy lock" else contextlib.nullcontext()
            with held:
                out = self.w.submit(text, turn)
        if blocked(out):
            self.event("task_complete", turn)               # no model call, and no Stop hook
            return
        got = shown(out)
        for lid in got:
            self.waiting.remove(lid)
            self.seen.append(lid)
        if wake:
            self.began[text] = self.began.get(text, 0) + 1
            assert self.began[text] == 1, "one idle turn started two"
            self.accepted += hook != "fails"
            if hook == "works" and named[0] in before:
                assert got == named, "the woken turn showed another line than its own"
        self.ran = True
        for _ in range(self.rng.randint(1, 3)):
            self.tick()
        if self.faults and self.rng.random() < 0.3:
            self.event("turn_aborted", turn)                # an interrupt: no Stop hook
        else:
            self.stop(turn)

    def stop(self, turn):
        self.w.end(turn)
        self.event("task_complete", turn)
        self.ran = False

    def deliver(self):
        """Codex takes the next queued prompt, where one has arrived and no turn is open."""
        for copy in sorted(self.copies):
            if copy[0] <= self.now:
                self.copies.remove(copy)
                hook = self.rng.choice(HOOKS) if self.faults else "works"
                if hook == "fails" and self.began.get(copy[1]):
                    hook = "works"                          # the docstring's last paragraph
                self.prompt(copy[1], hook)

    def pass_time(self, seconds):
        end = self.now + seconds
        while self.now < end:
            self.tick()
            self.deliver()

    def owner(self):
        self.prompt("the owner's words")

    def run(self):
        self.stop("turn-0")
        for _ in range(12):
            act = self.rng.choice(("line", "line", "time", "time", "time", "owner"))
            if act == "line" and len(self.waiting) < self.most:
                self.line()
            elif act == "owner" and self.faults:
                self.owner()
            else:
                self.pass_time(self.rng.choice((60, 200, 700, 1500)))
        self.faults = False             # what was sent before may still arrive, and now works
        turn = self.marker()
        if turn is None or self.ran or sum(t == turn for _, t, _ in self.sends) > 1:
            self.owner()
        since = self.now
        while self.waiting and self.now - since < BOUND:
            self.pass_time(TICK)
        assert not self.waiting, f"still waiting after {BOUND} s; {self.said}"
        self.pass_time(2600)            # every late copy is in
        at = [t for t, _, _ in self.sends]
        assert all(sum(t - 3600 < u <= t for u in at) <= 4 for t in at), "over four an hour"
        assert sum("accepted" in s for s in self.said) == self.accepted, self.said


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("world", WORLDS)
def test_a_waiting_line_is_shown_and_no_idle_turn_starts_two(box, monkeypatch, world, seed):
    writer = Writer(box)
    for k, v in writer.env.items():     # the hook's handlers read the process's environment
        monkeypatch.setenv(k, v)
    for k in ("CLAUDE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_SESSION_HELPER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(writer.cwd)
    monkeypatch.setattr(codex_record, "project", lambda cwd: "crate")   # the footer's name, by git
    World(writer, seed, *WORLDS[world]).run()
