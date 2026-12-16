"""The transition engine's property suite (row s4-prep-night-transitions, R11).

An exhaustive breadth-first search from each configuration below, over every event kind with the
parameters written below, checks the invariants at every reachable state and seven properties on
every edge, the pause and the wake among them; coverage, progress (Night.tla:799) and a seeded
walk over three items follow, and one hand-built state per invariant shows each one can be broken.
One process, standard library only; the clock is read only for the wall-time line it prints.

The search is bounded to keep the space finite, by filters on the alphabet, never on the engine:
- reviews stop at REVIEW_CAP (4): the fourth review finds no regression (the row's Settled R5);
- one commit per build, and one late commit at approved; a packet written only where the item
  has neither one nor the fast path;
- another writer moves a checkout's main once, from 0, while an item of it is in flight;
- a pause count of `max_pauses` 2 for the one-item configuration, so a hit while paused moves the
  wake (LIMITS holds a smaller reset than its first), and 1 for the others (the engine's default is
  12; the unit table and the walk cover it);
- time moves to each next deadline (a wake, a lease's expiry), and by one second where nothing is
  due; another session takes a lease, for LEASE_FOR seconds, while an item of its checkout is
  approved and nothing else is due;
- each configuration draws baselines, build exits, check results, reviews and limits from its own
  sets: one item takes every parameter, two items narrower ones; a 50-line check is tried on a
  fast-path item alone (on any other it is the 1-line check's state);
- states are compared by `reduced`: each terminal item reduced to its key, checkout, status and
  reason, since a terminal item never changes (an edge property below) and no guard reads more of
  it; and time taken relative to the clock, a past deadline as 0, since the engine reads time only
  by comparing the clock with a wake or a lease's expiry and every deadline the alphabet sets is
  relative to the clock. The invariants are checked at every new state and on every edge that
  ends an item.
"""

import collections
import os
import random
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "plugin", "lib"))

from agentik_relay import transitions as T  # noqa: E402

A, B, C = "a", "b", "c"
REPO, OTHER = "/x/repo-a", "/x/repo-b"
SESSION = "s-1"

# The alphabet's parameters; a configuration names its own baselines, exits and limits.
BASELINES = ("green", "red", "unrun")
EXITS = ("exit", "stalled", "wall", "orphans")
CHECKS = (("pass", 1, ()), ("pass", 50, ()), ("fail", 1, ()), ("unrun", 1, ()), ("dirty", 1, ()))
REVIEWS = (((), False), (("b-1",), False), (("b-1",), True))
# reset: clock + n; the second window's reset is the smaller one a hit while paused may bring
LIMITS = (("window", None), ("window", 60), ("window", 30), ("weekly", None), ("auth", None))
IN_FLIGHT = ("building", "built", "checking", "checked", "reviewing", "approved")
LEASE_FOR = 5            # another session's lease: clock + 5
REVIEW_CAP = 4
OUTSIDE_MOVES_FROM = 0   # MainMoved only while the checkout's main is 0


def start(*admits, **kw):
    s = T.State(**kw)
    for e in admits:
        s = T.apply(s, e)
    return s


# name: (admissions at the start, the state's bounds, admissions left to the alphabet, checkouts,
# the parameter sets: baselines, build exits, check results, limits)
CONFIGS = {
    "one item, every parameter": (
        (), dict(max_pauses=2),
        (T.Admit(A, REPO, packet=False),),
        (REPO,),
        dict(baselines=BASELINES, exits=EXITS, checks=("pass", "fail", "unrun", "dirty"),
             reviews=REVIEWS, limits=LIMITS)),
    "one checkout, two items, one of them fast-path": (
        (T.Admit(A, REPO, packet=True),), dict(max_pauses=1),
        (T.Admit(B, REPO, fast_path=True),),
        (REPO,),
        dict(baselines=("green", "red"), exits=("exit",), checks=("pass", "fail"),
             reviews=REVIEWS[:2],
             limits=(("auth", None),))),
    "two checkouts, two items, two build slots": (
        (T.Admit(A, REPO, packet=True), T.Admit(C, OTHER, packet=False)),
        dict(max_building=2, max_pauses=1),
        (),
        (REPO, OTHER),
        dict(baselines=("green", "unrun"), exits=("exit", "wall", "orphans"),
             checks=("pass", "unrun"), reviews=REVIEWS[:1],
             limits=(("window", 60), ("weekly", None)))),
}
STATE_FLOOR = {  # at least this many states each: 99,631, 128,395 and 85,745 at the fix of review 2
    "one item, every parameter": 60000,
    "one checkout, two items, one of them fast-path": 120000,
    "two checkouts, two items, two build slots": 60000,
}
WALK_SEED = 20261215
WALK_TRACES = 2000
WALK_LENGTH = 300


def alphabet(s, admits, checkouts, params):
    """Every event the search tries at `s`, the filters of the module docstring applied."""
    out = list(admits)
    due = s.wake_at is not None or any(le.expires_at > s.clock for le in s.leases)
    for it in s.items:
        k = it.key
        if it.status in T.TERMINAL:
            continue
        if not (it.packet or it.fast_path):
            out.append(T.PacketWritten(k))
        out.extend(T.Baseline(k, r) for r in params["baselines"])
        out.append(T.Spawn(k))
        if (it.status == "building" and it.tip == it.cut) or (
                it.status == "approved" and it.tip == it.checked_tip):
            out.append(T.Commit(k))
        out.extend(T.BuildExit(k, h) for h in params["exits"])
        out.append(T.StartCheck(k))
        out.extend(T.CheckDone(k, r, n, a) for r, n, a in CHECKS
                   if r in params["checks"] and (n < T.FAST_PATH_LINES or it.fast_path))
        out.append(T.StartReview(k))
        for blocks, regression in params["reviews"]:
            if not (regression and it.reviews + 1 >= REVIEW_CAP):
                out.append(T.ReviewDone(k, blocks, regression))
        out.append(T.TruthTableRecorded(k))
        out.extend((T.Merge(k), T.MergeDone(k)))
        out.extend(T.MergeFailed(k, why) for why in ("merge-failed", "main-moved", "lease-lost"))
        out.extend(T.Hold(k, why) for why in T.HOLD_REASONS)
    for c in checkouts:
        status = {it.status for it in s.items if it.checkout == c}
        if s.main(c) == OUTSIDE_MOVES_FROM and status & set(IN_FLIGHT):
            out.append(T.MainMoved(c))
        if "approved" in status and not due:
            out.append(T.LeaseTaken(c, SESSION, s.clock + LEASE_FOR))
        out.append(T.LeaseReleased(c, SESSION))
    out.extend(T.RateLimit(kind, None if n is None else s.clock + n)
               for kind, n in params["limits"])
    out.extend((T.Wake(), T.OwnerStop(), T.Drain(), T.Halt(), T.Stop()))
    deadlines = {le.expires_at for le in s.leases if le.expires_at > s.clock}
    if s.wake_at is not None and s.wake_at > s.clock:
        deadlines.add(s.wake_at)
    out.extend(T.Tick(t) for t in sorted(deadlines))
    if not deadlines:
        out.append(T.Tick(s.clock + 1))
    return out


def reduced(s):
    """The state as the search compares it (the module docstring's last bound)."""
    def rel(t):
        return None if t is None else max(t - s.clock, 0)
    return s._replace(
        clock=0, wake_at=rel(s.wake_at),
        leases=tuple(le._replace(expires_at=rel(le.expires_at)) for le in s.leases),
        items=tuple((it.key, it.checkout, it.status, it.reason) if it.status in T.TERMINAL else it
                    for it in s.items))


def edge_faults(s, event, t):
    """The edge properties: a terminal item unchanged; a MergeDone only from the engine's live
    lease; another session's live lease kept unless its holder releases it; and the pause's
    (R6, R14, R17): a Wake only at its time; the wake never earlier while paused; no item enters a
    build or a review while paused or draining for an account stop, nor in any mode before a
    wake; an owner stop from a pause keeps its wake; an owner stop's Halt before the wake holds
    each checked item; a continuation's Spawn keeps its cut and base."""
    faults = []
    after = {it.key: it for it in t.items}
    for it in s.items:
        if it.status in T.TERMINAL and after.get(it.key) != it:
            faults.append("terminal item %s changed" % it.key)
    if isinstance(event, T.Wake) and (s.wake_at is None or s.clock < s.wake_at):
        faults.append("a Wake at %d before its time %r" % (s.clock, s.wake_at))
    if s.mode == "paused" and t.mode == "paused" and (t.wake_at is None or t.wake_at < s.wake_at):
        faults.append("the wake moved earlier while paused, %r to %r" % (s.wake_at, t.wake_at))
    if s.mode == "paused" or (s.mode == "draining" and s.reason in T.ACCOUNT_STOPS):
        for it in s.items:
            now = after[it.key].status
            if now != it.status and now in ("building", "reviewing"):
                faults.append("%s entered %s while %s %s" % (it.key, now, s.mode, s.reason))
    if s.wake_at is not None and s.clock < s.wake_at:  # R17: in any mode
        for it in s.items:
            now = after[it.key].status
            if now != it.status and now in ("building", "reviewing"):
                faults.append("%s entered %s at %d before the wake at %d" % (
                    it.key, now, s.clock, s.wake_at))
    if (isinstance(event, T.Halt) and s.mode == "draining" and s.reason == "owner-stop"
            and s.wake_at is not None and s.clock < s.wake_at):  # K1's R3: no review to come
        for it in s.items:
            if it.status == "checked" and (after[it.key].status, after[it.key].reason) != (
                    "held", "owner-stop"):
                faults.append("an owner stop's halt before the wake left %s %s" % (
                    it.key, after[it.key].status))
        if any(it.status == "checked" for it in t.items):
            faults.append("an owner stop's halt before the wake left an item checked")
    if isinstance(event, T.OwnerStop) and s.mode == "paused" and t.wake_at != s.wake_at:
        faults.append("an owner stop moved the wake, %r to %r" % (s.wake_at, t.wake_at))
    if isinstance(event, T.Spawn) and s.item(event.key).continuation:
        was, now = s.item(event.key), after[event.key]
        if (now.cut, now.base) != (was.cut, was.base):
            faults.append("a continuation of %s took a new cut or base" % event.key)
    if isinstance(event, T.MergeDone):
        le = s.lease(s.item(event.key).checkout)
        if le is None or le.session_id != T.ENGINE or le.expires_at <= s.clock:
            faults.append("MergeDone without the engine's live lease")
    for le in s.leases:
        live = le.session_id != T.ENGINE and le.expires_at > s.clock
        if live and t.lease(le.checkout_path) != le:
            if event != T.LeaseReleased(le.checkout_path, le.session_id) and not (
                    isinstance(event, T.LeaseTaken) and event.session_id == le.session_id):
                faults.append("%s's live lease lost to %r" % (le.session_id, event))
    return faults


class Search:
    """One breadth-first search: the states, a parent edge each, the distinct successors. It
    stops at the first fault, whose state's trace is then the shortest one."""

    def __init__(self, initial, admits, checkouts, params):
        self.states = [initial]
        self.index = {reduced(initial): 0}
        self.parent = [None]
        self.succ = []
        self.edges = 0
        self.faults = []
        self.applied = set()
        i = 0
        while i < len(self.states) and not self.faults:
            s = self.states[i]
            broken = T.invariants(s)
            if broken:
                self.faults.append((i, "invariants %s" % broken))
            nxt = set()
            for e in alphabet(s, admits, checkouts, params):
                try:
                    t = T.apply(s, e)
                except T.Refused:
                    continue
                self.edges += 1
                self.applied.add(type(e).__name__)
                for f in edge_faults(s, e, t):
                    self.faults.append((i, "%s, by %r" % (f, e)))
                key = reduced(t)
                j = self.index.get(key)
                if j is not None and any(it.status in T.TERMINAL and s.item(it.key) != it
                                         for it in t.items):
                    broken = T.invariants(t)
                    if broken:
                        self.faults.append((i, "invariants %s after %r" % (broken, e)))
                if j is None:
                    j = len(self.states)
                    self.index[key] = j
                    self.states.append(t)
                    self.parent.append((i, e))
                nxt.add(j)
            self.succ.append(tuple(nxt))
            i += 1

    def trace(self, i):
        """The shortest event trace from the initial state to state i."""
        events = []
        while self.parent[i] is not None:
            i, e = self.parent[i]
            events.append(e)
        return list(reversed(events))

    def stuck(self):
        """The states from which no state with every item terminal is reachable."""
        pred = [[] for _ in self.states]
        for i, js in enumerate(self.succ):
            for j in js:
                pred[j].append(i)
        good = [all(it.status in T.TERMINAL for it in s.items) for s in self.states]
        queue = collections.deque(i for i, g in enumerate(good) if g)
        while queue:
            j = queue.popleft()
            for i in pred[j]:
                if not good[i]:
                    good[i] = True
                    queue.append(i)
        return [i for i, g in enumerate(good) if not g]


_SEARCHES = {}
_TIMES = {}


def search(name):
    if name not in _SEARCHES:
        began = time.perf_counter()
        first, bounds, admits, checkouts, params = CONFIGS[name]
        _SEARCHES[name] = Search(start(*first, **bounds), admits, checkouts, params)
        _TIMES[name] = time.perf_counter() - began
    return _SEARCHES[name]


# The walk's weight for each of random_event's 25 kinds: the work's own events often, another
# writer's moves, limits and the owner's stop seldom, so that traces reach a landing.
WALK_WEIGHTS = (2, 2, 4, 12, 2, 2, 1, 4, 6, 4, 1, 6, 6, 0.5, 1, 0.5, 0.3, 1, 1, 1, 2, 0.02, 1, 1, 1)


def random_event(rng, s, keys, checkouts):
    """One event of any kind, its parameters drawn at random; the key mostly a live item's."""
    live = [it.key for it in s.items if it.status not in T.TERMINAL]
    k = rng.choice(live if live and rng.random() < 0.8 else keys)
    kind = rng.choices(range(25), WALK_WEIGHTS)[0]
    if kind == 0:
        return T.Admit(k, rng.choice(checkouts), fast_path=rng.random() < 0.3,
                       packet=rng.random() < 0.8)
    simple = (None, T.PacketWritten, T.Spawn, T.Commit, T.StartCheck, T.StartReview,
              T.TruthTableRecorded, T.Merge, T.MergeDone)
    if kind < len(simple):
        return simple[kind](k)
    if kind == 9:
        return T.Baseline(k, rng.choice(BASELINES))
    if kind == 10:
        return T.BuildExit(k, rng.choice(EXITS + ("exit",) * 30))
    if kind == 11:
        r = rng.choice(("pass",) * 12 + ("fail", "unrun", "dirty"))
        return T.CheckDone(k, r, rng.choice((1, 49, 50, 120)), rng.choice(((),) * 5 + (("verb",),)))
    if kind == 12:
        blocks, regression = rng.choice(REVIEWS)
        return T.ReviewDone(k, blocks, regression)
    if kind == 13:
        return T.MergeFailed(k, rng.choice(("merge-failed", "main-moved", "lease-lost")))
    if kind == 14:
        return T.Hold(k, rng.choice(T.HOLD_REASONS))
    if kind == 15:
        return T.MainMoved(rng.choice(checkouts))
    if kind == 16:
        limit, n = rng.choice(LIMITS[:3] * 8 + LIMITS[3:])
        return T.RateLimit(limit, None if n is None else s.clock + n)
    if kind == 17:
        return T.Tick(s.clock + rng.choice((1, 60, 600, 1800)))
    if kind == 18:
        return T.LeaseTaken(rng.choice(checkouts), rng.choice((SESSION, "s-2")),
                            s.clock + rng.choice((5, 700)))
    if kind == 19:
        return T.LeaseReleased(rng.choice(checkouts), rng.choice((SESSION, "s-2")))
    return (T.Wake(), T.OwnerStop(), T.Drain(), T.Halt(), T.Stop())[kind - 20]


class Exhaustive(unittest.TestCase):

    def test_invariants_and_edges_hold_at_every_reachable_state(self):
        for name in CONFIGS:
            found = search(name)
            if found.faults:
                i, what = found.faults[0]
                self.fail("%s: %s at the state after %r" % (name, what, found.trace(i)))

    def test_coverage(self):
        statuses, modes, applied = set(), set(), set()
        stopped_in_a_pause = False  # R17: an owner stop's drain waiting on a window's wake
        halted_checked = False  # K1's R3: such a drain's Halt with an item checked
        for name in CONFIGS:
            found = search(name)
            applied |= found.applied
            for s in found.states:
                modes.add(s.mode)
                stopped_in_a_pause |= (s.mode == "draining" and s.reason == "owner-stop"
                                       and s.wake_at is not None and s.clock < s.wake_at)
                statuses.update(it.status for it in s.items)
                if (not halted_checked and s.mode == "draining" and s.reason == "owner-stop"
                        and s.wake_at is not None and s.clock < s.wake_at
                        and any(it.status == "checked" for it in s.items)):
                    try:
                        T.apply(s, T.Halt())
                        halted_checked = True
                    except T.Refused:
                        pass
            self.assertGreaterEqual(len(found.states), STATE_FLOOR[name], name)
            print("\n%s: %d states, %d distinct edges, %d edges applied, %.1f s" % (
                name, len(found.states), sum(len(x) for x in found.succ), found.edges,
                _TIMES[name]), file=sys.stderr)
        self.assertEqual(statuses, set(T.STATUSES))
        self.assertEqual(modes, set(T.MODES))
        self.assertEqual(applied, {cls.__name__ for cls in T.EVENTS})
        self.assertTrue(stopped_in_a_pause, "no owner stop waits on a wake")
        self.assertTrue(halted_checked, "no owner stop's halt before the wake meets a checked item")

    def test_progress_every_item_can_end(self):  # Night.tla:799
        for name in CONFIGS:
            found = search(name)
            stuck = found.stuck()
            if stuck:
                self.fail("%s: %d states reach no end, the first after %r: %r" % (
                    name, len(stuck), found.trace(stuck[0]), found.states[stuck[0]]))


class Walk(unittest.TestCase):

    def test_a_seeded_walk_over_three_items(self):
        rng = random.Random(WALK_SEED)
        keys, checkouts = (A, B, C), (REPO, OTHER)
        steps = landed = 0
        began = time.perf_counter()
        for n in range(WALK_TRACES):
            s = start(max_building=2)
            trace = []
            attempts = 0
            while (len(trace) < WALK_LENGTH and attempts < 4 * WALK_LENGTH
                   and s.mode != "stopped"):
                attempts += 1
                e = T.step(s) if rng.random() < 0.5 else None
                if e is None:
                    e = random_event(rng, s, keys, checkouts)
                try:
                    t = T.apply(s, e)
                except T.Refused:
                    continue
                trace.append(e)
                broken = T.invariants(t)
                faults = edge_faults(s, e, t)
                if broken or faults:
                    self.fail("trace %d: %s %s after %r" % (n, broken, faults, trace))
                s = t
            steps += len(trace)
            landed += sum(1 for it in s.items if it.status == "landed")
        print("\nwalk: seed %d, %d traces, %d events, %d items landed, %.1f s" % (
            WALK_SEED, WALK_TRACES, steps, landed, time.perf_counter() - began), file=sys.stderr)
        self.assertGreater(landed, 0)


def broken_state(**item):
    base = dict(key=A, checkout=REPO, packet=True, status="checked", baseline="green", tip=1,
                cut=0, base=0, check="green", checked_tip=1, checked_main=0, checked_lines=1)
    base.update(item)
    return T.State(items=(T.Item(**base),), mains=((REPO, 0),))


class EachInvariantCanBreak(unittest.TestCase):

    def test_each_invariant_names_a_state_that_breaks_it(self):
        landed = dict(status="landed", merged_tip=1, merged_onto=0)
        cases = {
            "UnrunNeverPasses": broken_state(check="unrun"),
            "SameAsMainOnlyAgainstRed": broken_state(status="red", check="same-as-main"),
            "BranchTipMovedBeforeLanded": broken_state(**dict(landed, tip=0, checked_tip=0,
                                                                merged_tip=0)),
            "MergedShaIsGated": broken_state(**dict(landed, merged_tip=2, tip=2)),
            "NoMergeAfterMainMoved": broken_state(**dict(landed, merged_onto=1)),
            "NoBuildAfterAccountStop": broken_state(status="building")._replace(mode="paused"),
            "OneMerger": broken_state(status="merging"),
            "RoundCap": broken_state(reviews=3, review_log=(False, False, False)),
            "BuildSlots": broken_state(status="building")._replace(max_building=0),
            "FastPathBounded": broken_state(fast_path=True, checked_lines=50, **landed),
        }
        self.assertEqual(set(cases), {name for name, _ in T.INVARIANTS})
        for name, state in cases.items():
            with self.subTest(name=name):
                self.assertEqual(T.invariants(state), [name])
        self.assertEqual(T.invariants(broken_state()), [])

    def test_no_merge_after_main_moved_reads_the_base(self):  # R16: Night.tla:756, the base
        landed = broken_state(status="landed", checked_main=1, merged_tip=1, merged_onto=1)
        self.assertEqual(T.invariants(landed), ["NoMergeAfterMainMoved"])

    def test_no_build_after_account_stop_reads_a_review(self):  # R14: Night.tla:806
        for mode, why in (("paused", "usage-limit"), ("draining", "usage-limit"),
                          ("draining", "auth")):
            with self.subTest(mode=mode, why=why):
                state = broken_state(status="reviewing")._replace(mode=mode, reason=why)
                self.assertEqual(T.invariants(state), ["NoBuildAfterAccountStop"])


if __name__ == "__main__":
    unittest.main()
