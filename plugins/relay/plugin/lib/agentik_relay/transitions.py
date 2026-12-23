"""The transition engine of Step 4's coordinator: work items, the engine's mode, the rate-limit
pause and wake, the review rounds, checkout leases and the fast path, as one pure function of a
state and an event. It is derived from the relay's `design/tla/Night.tla` (the row and night
machines), from `design/relay-r1.md` section 1 and `internal/night/pause.go` (the pause), and from
hq ADRs 137 and 138 (rounds, the fast path, leases); `DERIVED_FROM` names each event's source.

The module reads no file, clock or environment and starts nothing: time is `State.clock`, integer
seconds, moved only by `Tick`. `apply(state, event)` returns a new state or raises `Refused`;
`step(state)` is the engine's own next move. Nothing calls it yet: the store adapter and the
service process are Step 4's.

`step` tries the engine's events in this order and returns the first one `apply` accepts, items
by key within each kind:

1. `Wake`, 2. `Drain`, 3. `Halt`, 4. `Stop`,
5. `MergeFailed(key, "lease-lost")`, 6. `MergeFailed(key, "main-moved")`, 7. `Hold(key, why)`,
8. `Merge(key)`, 9. `StartReview(key)`, 10. `StartCheck(key)`, 11. `Spawn(key)`.

The mode's moves come first, then the work closest to landing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, NamedTuple, Optional, Tuple

WAKE_SLACK = 120          # pause.go WakeSlack: a wake lies 2 min past the reset
FALLBACK_WAIT = 1800      # pause.go FallbackWait: a limit with no reset waits 30 min
MAX_PAUSES = 12           # pause.go MaxPauses: a hit after the twelfth pause stops
FAST_PATH_LINES = 50      # hq ADR 137: a change under 50 changed lines
ADDITIONS = frozenset({"verb", "flag", "file-format", "ledger-entry"})
LEASE_SECONDS = 600       # the engine's own lease on a checkout while it merges
ENGINE = "engine"         # the session id of the engine's lease rows
ACCOUNT_STOPS = frozenset({"usage-limit", "auth"})  # Night.tla:58 AccountStops

MODES = ("running", "paused", "draining", "stopped")
LIVE = ("ready", "planned", "building", "built", "checking", "checked", "reviewing", "approved",
        "merging")
TERMINAL = ("landed", "red", "failed", "skipped", "held")
STATUSES = LIVE + TERMINAL
PAST_CHECK = frozenset({"checked", "reviewing", "approved", "merging", "landed"})
HOLD_REASONS = ("same-as-main", "moved", "main-moved")


class Refused(Exception):
    """An event whose guard fails; the state is unchanged."""


class Lease(NamedTuple):
    """One row of the store's `checkout_leases`, by its column names."""
    checkout_path: str
    session_id: str
    expires_at: int


class Item(NamedTuple):
    """One work item. `cut` and `base` are the tip and the checkout's main at a build's first
    spawn; `checked_*` what its check saw; `review_log` one regression flag per completed review."""
    key: str
    checkout: str
    fast_path: bool = False
    packet: bool = False
    status: str = "ready"
    reason: str = ""
    baseline: str = "none"
    tip: int = 0
    cut: Optional[int] = None
    base: Optional[int] = None
    continuation: bool = False
    check: str = "none"
    checked_tip: Optional[int] = None
    checked_main: Optional[int] = None
    checked_lines: Optional[int] = None
    checked_adds: FrozenSet[str] = frozenset()
    reviews: int = 0
    review_log: Tuple[bool, ...] = ()
    parked: Tuple[str, ...] = ()
    hardening: bool = False
    truth_table: bool = False
    merged_tip: Optional[int] = None
    merged_onto: Optional[int] = None


class State(NamedTuple):
    """The engine's whole state. `items` sorted by key, `mains` (checkout, main) sorted by
    checkout, `leases` sorted by checkout; a main is a counter each merge or outside move moves
    by one."""
    mode: str = "running"
    reason: str = ""
    clock: int = 0
    items: Tuple[Item, ...] = ()
    mains: Tuple[Tuple[str, int], ...] = ()
    leases: Tuple[Lease, ...] = ()
    pauses: int = 0
    wake_at: Optional[int] = None
    max_building: int = 1
    max_pauses: int = MAX_PAUSES

    def item(self, key):
        for it in self.items:
            if it.key == key:
                return it
        return None

    def main(self, checkout):
        for c, m in self.mains:
            if c == checkout:
                return m
        return None

    def lease(self, checkout):
        for le in self.leases:
            if le.checkout_path == checkout:
                return le
        return None


def fast_path(changed_lines, adds) -> bool:
    """hq ADR 137: true exactly when under FAST_PATH_LINES changed lines and nothing of ADDITIONS
    added. A negative or non-integer count, or a word outside ADDITIONS, raises ValueError."""
    if isinstance(changed_lines, bool) or not isinstance(changed_lines, int) or changed_lines < 0:
        raise ValueError("changed_lines is a count: %r" % (changed_lines,))
    if isinstance(adds, str):
        raise ValueError("adds is a set of words, not one string")
    unknown = frozenset(adds) - ADDITIONS
    if unknown:
        raise ValueError("unknown additions: %s" % ", ".join(sorted(unknown)))
    return changed_lines < FAST_PATH_LINES and not adds


def _one_of(value, allowed, what):
    if value not in allowed:
        raise ValueError("%s %r is not one of %s" % (what, value, ", ".join(allowed)))


# The events, one class per kind.

@dataclass(frozen=True)
class Admit:
    key: str
    checkout: str
    fast_path: bool = False
    packet: bool = False


@dataclass(frozen=True)
class PacketWritten:
    key: str


@dataclass(frozen=True)
class Baseline:
    key: str
    result: str

    def __post_init__(self):
        _one_of(self.result, ("green", "red", "unrun"), "baseline")


@dataclass(frozen=True)
class Spawn:
    key: str


@dataclass(frozen=True)
class Commit:
    key: str


@dataclass(frozen=True)
class BuildExit:
    key: str
    how: str

    def __post_init__(self):
        _one_of(self.how, ("exit", "stalled", "wall", "orphans"), "exit")


@dataclass(frozen=True)
class StartCheck:
    key: str


@dataclass(frozen=True)
class CheckDone:
    key: str
    result: str
    changed_lines: int = 0
    adds: FrozenSet[str] = frozenset()

    def __post_init__(self):
        _one_of(self.result, ("pass", "fail", "unrun", "dirty"), "check result")
        fast_path(self.changed_lines, self.adds)
        object.__setattr__(self, "adds", frozenset(self.adds))


@dataclass(frozen=True)
class StartReview:
    key: str


@dataclass(frozen=True)
class ReviewDone:
    key: str
    blocks: Tuple[str, ...] = ()
    regression: bool = False

    def __post_init__(self):
        object.__setattr__(self, "blocks", tuple(self.blocks))


@dataclass(frozen=True)
class TruthTableRecorded:
    key: str


@dataclass(frozen=True)
class Merge:
    key: str


@dataclass(frozen=True)
class MergeDone:
    key: str


@dataclass(frozen=True)
class MergeFailed:
    key: str
    why: str = "merge-failed"

    def __post_init__(self):
        _one_of(self.why, ("merge-failed", "main-moved", "lease-lost"), "merge failure")


@dataclass(frozen=True)
class Hold:
    key: str
    why: str

    def __post_init__(self):
        _one_of(self.why, HOLD_REASONS, "hold")


@dataclass(frozen=True)
class MainMoved:
    checkout: str


@dataclass(frozen=True)
class RateLimit:
    kind: str
    reset: Optional[int] = None

    def __post_init__(self):
        _one_of(self.kind, ("window", "weekly", "auth"), "limit")


@dataclass(frozen=True)
class Wake:
    pass


@dataclass(frozen=True)
class Tick:
    now: int


@dataclass(frozen=True)
class LeaseTaken:
    checkout: str
    session_id: str
    expires_at: int


@dataclass(frozen=True)
class LeaseReleased:
    checkout: str
    session_id: str


@dataclass(frozen=True)
class OwnerStop:
    pass


@dataclass(frozen=True)
class Drain:
    pass


@dataclass(frozen=True)
class Halt:
    pass


@dataclass(frozen=True)
class Stop:
    pass


EVENTS = (
    Admit, PacketWritten, Baseline, Spawn, Commit, BuildExit, StartCheck, CheckDone, StartReview,
    ReviewDone, Merge, MergeDone, MergeFailed, Hold, MainMoved, Tick, OwnerStop, Drain, Halt, Stop,
    TruthTableRecorded,
    RateLimit, Wake,
    LeaseTaken, LeaseReleased,
)
ENGINE_EVENTS = (
    Wake,
    Drain, Halt, Stop, MergeFailed, Hold, Merge, StartReview, StartCheck, Spawn)

DERIVED_FROM = {
    "Admit": "Night.tla:125 Init (a row enters ready)",
    "PacketWritten": "hq ADR 137 (a packet before a build, the fast path aside)",
    "Baseline": "Night.tla:181 MeasureDone",
    "Spawn": "Night.tla:236 Spawn; Night.tla:96 Busy; relay-r1.md section 1 (a continuation)",
    "Commit": "Night.tla:324 Progress; Night.tla:496 LateCommit",
    "BuildExit": "Night.tla:384 ChildExit; Night.tla:358 Stall; Night.tla:372 WallExpires; "
                 "Night.tla:413 Sweep",
    "StartCheck": "Night.tla:413 Sweep (swept, to the gate)",
    "CheckDone": "Night.tla:436 Gate; hq ADR 137 (the fast path's limit)",
    "StartReview": "hq ADR 137 (two review rounds)",
    "ReviewDone": "hq ADR 137 (two review rounds); the update 14 answer, part 1 item 6 (a "
                  "hardening round on a regression)",
    "TruthTableRecorded": "the update 14 answer, part 1 item 6 (a truth table before build 3)",
    "Merge": "Night.tla:468 Merge; hq ADR 138 (a lease row per main checkout)",
    "MergeDone": "Night.tla:468 Merge (main moves; others' expected main with it)",
    "MergeFailed": "hq ADR 138 (the lease lost); Night.tla:468 Merge (a refused merge, main "
                   "not at the checked main)",
    "Hold": "Night.tla:468 Merge (green alone, the checked tip, the checked main)",
    "MainMoved": "Night.tla:487 MoveMain",
    "RateLimit": "pause.go:92 pauseFor; relay-r1.md section 1 (paused:usage-limit); "
                 "Night.tla:396 AccountFails",
    "Wake": "relay-r1.md section 1 (wake -> running); pause.go:16 WakeSlack",
    "Tick": "Night.tla:346 Poll (time passes)",
    "LeaseTaken": "hq ADR 138 (checkout_leases)",
    "LeaseReleased": "hq ADR 138 (checkout_leases)",
    "OwnerStop": "Night.tla:561 OwnerStop",
    "Drain": "Night.tla:572 NightMove (a failure drains)",
    "Halt": "Night.tla:572 NightMove (draining halts ready and planned rows); Night.tla:806 "
            "NoSpawnAfterAccountStop (an account stop holds checked ones); update 15 Adv A3 "
            "(owner-stop before wake_at holds checked ones so draining stops immediately)",
    "Stop": "Night.tla:572 NightMove (every row terminal)",
}


# Helpers.

def _get(state, key):
    it = state.item(key)
    if it is None:
        raise Refused("no item %s" % key)
    if it.status in TERMINAL:
        raise Refused("%s is %s" % (key, it.status))
    return it


def _need(it, *statuses):
    if it.status not in statuses:
        raise Refused("%s is %s, not %s" % (it.key, it.status, " or ".join(statuses)))


def _put(state, item):
    items = tuple(item if it.key == item.key else it for it in state.items)
    return state._replace(items=items)


def _set_main(state, checkout, value):
    return state._replace(mains=tuple((c, value if c == checkout else m) for c, m in state.mains))


def _set_lease(state, lease):
    rest = tuple(le for le in state.leases if le.checkout_path != lease.checkout_path)
    return state._replace(leases=tuple(sorted(rest + (lease,))))


def _drop_lease(state, checkout):
    return state._replace(leases=tuple(le for le in state.leases if le.checkout_path != checkout))


def _live(state, lease):
    return lease is not None and lease.expires_at > state.clock


def _engine_holds(state, checkout):
    le = state.lease(checkout)
    return _live(state, le) and le.session_id == ENGINE


def _hold_reason(state, it):
    if it.status != "approved":
        return None
    if it.check == "same-as-main":
        return "same-as-main"
    if it.tip != it.checked_tip:
        return "moved"
    if state.main(it.checkout) != it.checked_main:
        return "main-moved"
    return None


# The handlers, one per event kind.

def _admit(s, e):
    if s.mode not in ("running", "paused"):
        raise Refused("the mode is %s" % s.mode)
    if s.item(e.key) is not None:
        raise Refused("%s is known" % e.key)
    it = Item(key=e.key, checkout=e.checkout, fast_path=bool(e.fast_path), packet=bool(e.packet))
    s = s._replace(items=tuple(sorted(s.items + (it,), key=lambda i: i.key)))
    if s.main(e.checkout) is None:
        s = s._replace(mains=tuple(sorted(s.mains + ((e.checkout, 0),))))
    return s


def _packet_written(s, e):
    it = _get(s, e.key)
    if it.packet:
        raise Refused("%s has its packet" % e.key)
    return _put(s, it._replace(packet=True))


def _baseline(s, e):
    it = _get(s, e.key)
    _need(it, "ready")
    return _put(s, it._replace(status="planned", baseline=e.result))


def _before_wake(s):
    """Refused while a window limit's wake is still ahead, in any mode (R17: an owner stop from a
    pause keeps the wake, and the account is inside its limit until then)."""
    if s.wake_at is not None and s.clock < s.wake_at:
        raise Refused("the wake is at %d" % s.wake_at)


def _spawn(s, e):
    it = _get(s, e.key)
    _need(it, "planned")
    if s.mode != "running":
        raise Refused("the mode is %s" % s.mode)
    _before_wake(s)
    if not (it.fast_path or it.packet):
        raise Refused("%s has no packet" % e.key)
    if it.hardening and not it.truth_table:
        raise Refused("%s needs its truth table before a hardening build" % e.key)
    if sum(1 for i in s.items if i.status == "building") >= s.max_building:
        raise Refused("every build slot is taken")
    if it.continuation:
        return _put(s, it._replace(status="building", continuation=False))
    return _put(s, it._replace(status="building", cut=it.tip, base=s.main(it.checkout),
                               check="none", checked_tip=None, checked_main=None,
                               checked_lines=None, checked_adds=frozenset()))


def _commit(s, e):
    it = _get(s, e.key)
    _need(it, "building", "checked", "reviewing", "approved")
    return _put(s, it._replace(tip=it.tip + 1))


_EXITS = {"exit": ("built", ""), "stalled": ("red", "stalled"), "wall": ("failed", "wall-clock"),
          "orphans": ("failed", "orphans")}


def _build_exit(s, e):
    it = _get(s, e.key)
    _need(it, "building")
    status, reason = _EXITS[e.how]
    return _put(s, it._replace(status=status, reason=reason))


def _start_check(s, e):
    it = _get(s, e.key)
    _need(it, "built")
    return _put(s, it._replace(status="checking"))


def _check_done(s, e):
    it = _get(s, e.key)
    _need(it, "checking")
    main = s.main(it.checkout)
    if it.tip == it.cut:
        return _put(s, it._replace(status="failed", reason="no-commit"))
    if main != it.base:
        return _put(s, it._replace(status="red", reason="main-moved", check="red"))
    if e.result == "pass":
        check = "green"
    elif e.result == "fail" and it.baseline == "red":
        check = "same-as-main"
    elif e.result == "fail":
        return _put(s, it._replace(status="red", reason="gate-red", check="red"))
    elif e.result == "unrun":
        return _put(s, it._replace(status="red", reason="gate-unrun", check="unrun"))
    else:
        return _put(s, it._replace(status="failed", reason="dirty-tree"))
    it = it._replace(status="checked", check=check, checked_tip=it.tip, checked_main=main,
                     checked_lines=e.changed_lines, checked_adds=e.adds)
    if it.fast_path and not fast_path(e.changed_lines, e.adds):
        it = it._replace(status="held", reason="fast-path-exceeded")
    return _put(s, it)


def _start_review(s, e):
    it = _get(s, e.key)
    _need(it, "checked")
    if s.mode not in ("running", "draining"):
        raise Refused("the mode is %s" % s.mode)
    if it.reviews >= 2 and not it.review_log[-1]:
        raise Refused("%s has had its two reviews" % e.key)
    if s.mode == "draining" and s.reason in ACCOUNT_STOPS:  # Night.tla:806
        raise Refused("the account stopped: %s" % s.reason)
    _before_wake(s)
    return _put(s, it._replace(status="reviewing"))


def _review_done(s, e):
    it = _get(s, e.key)
    _need(it, "reviewing")
    if e.regression and not e.blocks:
        raise Refused("a regression is a block")
    n = it.reviews + 1
    it = it._replace(reviews=n, review_log=it.review_log + (bool(e.regression),))
    if not e.blocks:
        return _put(s, it._replace(status="approved", hardening=False, truth_table=False))
    if n == 1:
        return _put(s, it._replace(status="planned"))
    if e.regression:
        return _put(s, it._replace(status="planned", hardening=True, truth_table=False))
    return _put(s, it._replace(status="approved", parked=e.blocks, hardening=False,
                               truth_table=False))


def _truth_table(s, e):
    it = _get(s, e.key)
    if not it.hardening or it.truth_table:
        raise Refused("%s owes no truth table" % e.key)
    return _put(s, it._replace(truth_table=True))


def _merge(s, e):
    it = _get(s, e.key)
    _need(it, "approved")
    if s.mode not in ("running", "paused", "draining"):
        raise Refused("the mode is %s" % s.mode)
    if it.check != "green":
        raise Refused("%s's check is %s" % (e.key, it.check))
    if it.tip != it.checked_tip:
        raise Refused("%s moved since its check" % e.key)
    if s.main(it.checkout) != it.checked_main:
        raise Refused("%s's main moved since its check" % e.key)
    le = s.lease(it.checkout)
    if _live(s, le) and le.session_id != ENGINE:
        raise Refused("%s holds %s" % (le.session_id, it.checkout))
    if any(i.status == "merging" and i.checkout == it.checkout for i in s.items):
        raise Refused("another item merges into %s" % it.checkout)
    s = _set_lease(s, Lease(it.checkout, ENGINE, s.clock + LEASE_SECONDS))
    return _put(s, it._replace(status="merging"))


def _merge_done(s, e):
    it = _get(s, e.key)
    _need(it, "merging")
    if not _engine_holds(s, it.checkout):
        raise Refused("the engine holds no live lease on %s" % it.checkout)
    old = s.main(it.checkout)
    if old != it.checked_main:
        raise Refused("%s's main moved during the merge" % e.key)
    s = _put(s, it._replace(status="landed", merged_tip=it.tip, merged_onto=old))
    moved = []
    for i in s.items:
        if i.checkout == it.checkout and i.status not in TERMINAL:
            i = i._replace(base=old + 1 if i.base == old else i.base,
                           checked_main=old + 1 if i.checked_main == old else i.checked_main)
        moved.append(i)
    s = s._replace(items=tuple(moved))
    s = _set_main(s, it.checkout, old + 1)
    s = _drop_lease(s, it.checkout)
    return s


def _merge_failed(s, e):
    it = _get(s, e.key)
    _need(it, "merging")
    if e.why == "main-moved" and s.main(it.checkout) == it.checked_main:
        raise Refused("%s's main is where its check saw it" % e.key)
    if e.why == "lease-lost" and _engine_holds(s, it.checkout):
        raise Refused("the engine's lease on %s is live" % it.checkout)
    le = s.lease(it.checkout)
    if le is not None and le.session_id == ENGINE:
        s = _drop_lease(s, it.checkout)
    return _put(s, it._replace(status="held", reason=e.why))


def _hold(s, e):
    it = _get(s, e.key)
    _need(it, "approved")
    why = _hold_reason(s, it)
    if why != e.why:
        raise Refused("%s is not held for %s" % (e.key, e.why))
    return _put(s, it._replace(status="held", reason=why))


def _main_moved(s, e):
    main = s.main(e.checkout)
    if main is None:
        raise Refused("no checkout %s" % e.checkout)
    return _set_main(s, e.checkout, main + 1)


def _rate_limit(s, e):
    if s.mode == "stopped":
        raise Refused("the mode is stopped")
    if s.mode == "draining" or e.kind in ("weekly", "auth") or s.pauses >= s.max_pauses:
        why = "auth" if e.kind == "auth" else "usage-limit"
        items = []
        for it in s.items:  # Night.tla:806: no build runs; a review returns to checked
            if it.status == "building":
                it = it._replace(status="failed", reason=why)
            elif it.status == "reviewing":
                it = it._replace(status="checked")
            items.append(it)
        return s._replace(mode="draining", reason=why, wake_at=None, items=tuple(items))
    wake = s.clock + FALLBACK_WAIT if e.reset is None else e.reset + WAKE_SLACK
    if s.mode == "paused":
        return s._replace(wake_at=max(s.wake_at, wake))
    items = []
    for it in s.items:
        if it.status == "building":
            it = it._replace(status="planned", continuation=True)
        elif it.status == "reviewing":
            it = it._replace(status="checked")
        items.append(it)
    return s._replace(mode="paused", reason="usage-limit", pauses=s.pauses + 1, wake_at=wake,
                      items=tuple(items))


def _wake(s, e):
    if s.mode != "paused":
        raise Refused("the mode is %s" % s.mode)
    if s.clock < s.wake_at:
        raise Refused("the wake is at %d" % s.wake_at)
    return s._replace(mode="running", reason="", wake_at=None)


def _tick(s, e):
    if e.now <= s.clock:
        raise Refused("time moves forward")
    return s._replace(clock=e.now)


def _lease_taken(s, e):
    if e.session_id == ENGINE:
        raise Refused("the engine's lease is written by Merge")
    if e.expires_at <= s.clock:
        raise Refused("a lease expires after now")
    le = s.lease(e.checkout)
    if _live(s, le) and le.session_id != e.session_id:
        raise Refused("%s holds %s" % (le.session_id, e.checkout))
    if any(i.status == "merging" and i.checkout == e.checkout for i in s.items):
        raise Refused("the engine merges into %s" % e.checkout)
    return _set_lease(s, Lease(e.checkout, e.session_id, e.expires_at))


def _lease_released(s, e):
    le = s.lease(e.checkout)
    if e.session_id == ENGINE or le is None or le.session_id != e.session_id:
        raise Refused("%s holds no lease on %s" % (e.session_id, e.checkout))
    return _drop_lease(s, e.checkout)


def _owner_stop(s, e):
    if s.mode not in ("running", "paused"):
        raise Refused("the mode is %s" % s.mode)
    return s._replace(mode="draining", reason="owner-stop")  # a pause's wake is kept (R17)


def _drain(s, e):
    if s.mode != "running":
        raise Refused("the mode is %s" % s.mode)
    failed = [it for it in s.items if it.status == "failed"]
    if not failed:
        raise Refused("nothing failed")
    return s._replace(mode="draining", reason=failed[0].reason)


def _halt(s, e):
    if s.mode != "draining":
        raise Refused("the mode is %s" % s.mode)
    ends = {"ready": "skipped", "planned": "skipped"}
    if s.reason in ACCOUNT_STOPS or (
            s.reason == "owner-stop" and s.wake_at is not None and s.clock < s.wake_at):
        # Night.tla:806 & update 15 Adv A3: no review starts; a checked item is held
        ends["checked"] = "held"
    if not any(it.status in ends for it in s.items):
        raise Refused("nothing waits")
    items = tuple(it._replace(status=ends[it.status], reason=s.reason)
                  if it.status in ends else it for it in s.items)
    return s._replace(items=items)


def _stop(s, e):
    if s.mode != "draining":
        raise Refused("the mode is %s" % s.mode)
    if any(it.status not in TERMINAL for it in s.items):
        raise Refused("work is in flight")
    return s._replace(mode="stopped")


_HANDLERS = {
    Admit: _admit, PacketWritten: _packet_written, Baseline: _baseline, Spawn: _spawn,
    Commit: _commit, BuildExit: _build_exit, StartCheck: _start_check, CheckDone: _check_done,
    StartReview: _start_review, ReviewDone: _review_done, Merge: _merge,
    MergeDone: _merge_done, MergeFailed: _merge_failed, Hold: _hold, MainMoved: _main_moved,
    Tick: _tick, OwnerStop: _owner_stop, Drain: _drain, Halt: _halt, Stop: _stop,
    TruthTableRecorded: _truth_table,
    RateLimit: _rate_limit, Wake: _wake,
    LeaseTaken: _lease_taken, LeaseReleased: _lease_released,
}


def apply(state, event):
    """The state after `event`, a new value; `Refused` where its guard fails."""
    handler = _HANDLERS.get(type(event))
    if handler is None:
        raise TypeError("not an event: %r" % (event,))
    return handler(state, event)


def _enabled(state, event):
    try:
        apply(state, event)
    except Refused:
        return False
    return True


def step(state):
    """The engine's next event in the module docstring's order, or None."""
    modes = (Drain(), Halt(), Stop())
    modes = (Wake(),) + modes
    for event in modes:
        if _enabled(state, event):
            return event
    keys = [it.key for it in state.items]
    makes = (lambda k: MergeFailed(k, "main-moved"), None, Merge, StartReview, StartCheck, Spawn)
    makes = (lambda k: MergeFailed(k, "lease-lost"),) + makes
    for make in makes:
        for k in keys:
            if make is None:
                why = _hold_reason(state, state.item(k))
                if why is None:
                    continue
                event = Hold(k, why)
            else:
                event = make(k)
            if _enabled(state, event):
                return event
    return None


# The invariants (R10), each mapped to Night.tla's.

def _unrun_never_passes(s):  # Night.tla:725 UnrunNeverPasses
    return all(it.check in ("green", "same-as-main") for it in s.items if it.status in PAST_CHECK)


def _same_as_main_only_against_red(s):  # Night.tla:729 NoSameAsMainAgainstLoaded; :436 Gate
    return all(it.baseline == "red" for it in s.items if it.check == "same-as-main")


def _branch_tip_moved_before_landed(s):  # Night.tla:741 BranchTipMovedBeforeLanded
    return all(it.cut is not None and it.tip != it.cut and it.merged_tip is not None
               for it in s.items if it.status == "landed")


def _merged_sha_is_gated(s):  # Night.tla:747 MergedShaIsGated
    return all(it.merged_tip == it.checked_tip and it.check == "green"
               for it in s.items if it.merged_tip is not None or it.status == "landed")


def _no_merge_after_main_moved(s):  # Night.tla:756 NoMergeAfterMainMoved
    # checks[r].main is the staged base, moved only by the engine's own merge (:479), as base is
    return all(it.merged_onto == it.base and it.merged_onto == it.checked_main
               for it in s.items if it.merged_tip is not None)


def _no_build_after_account_stop(s):  # Night.tla:806 NoSpawnAfterAccountStop
    stopped = s.mode == "paused" or (s.mode == "draining" and s.reason in ACCOUNT_STOPS)
    return not (stopped and any(it.status in ("building", "reviewing") for it in s.items))


def _one_merger(s):  # Night.tla:768 OneHolder; hq ADR 138
    seen = set()
    for it in s.items:
        if it.status == "merging":
            le = s.lease(it.checkout)
            if it.checkout in seen or le is None or le.session_id != ENGINE:
                return False
            seen.add(it.checkout)
    return True


def _round_cap(s):  # hq ADR 137; the update 14 answer (a hardening round on a regression)
    return all(it.reviews <= 2 or all(it.review_log[1:-1]) for it in s.items)


def _build_slots(s):  # Night.tla:96 Busy (--parallel)
    return sum(1 for it in s.items if it.status == "building") <= s.max_building


def _fast_path_bounded(s):  # hq ADR 137: a landed fast-path item's checked diff passed fast_path
    return all(it.checked_lines is not None and fast_path(it.checked_lines, it.checked_adds)
               for it in s.items if it.fast_path and it.status == "landed")


INVARIANTS = (
    ("UnrunNeverPasses", _unrun_never_passes),
    ("SameAsMainOnlyAgainstRed", _same_as_main_only_against_red),
    ("BranchTipMovedBeforeLanded", _branch_tip_moved_before_landed),
    ("MergedShaIsGated", _merged_sha_is_gated),
    ("NoMergeAfterMainMoved", _no_merge_after_main_moved),
    ("NoBuildAfterAccountStop", _no_build_after_account_stop),
    ("OneMerger", _one_merger),
    ("RoundCap", _round_cap),
    ("BuildSlots", _build_slots),
    ("FastPathBounded", _fast_path_bounded),
)


def invariants(state):
    """The names of the invariants `state` breaks, in INVARIANTS' order; empty when all hold."""
    return [name for name, holds in INVARIANTS if not holds(state)]
