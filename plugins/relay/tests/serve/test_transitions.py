"""The transition engine's unit table (row s4-prep-night-transitions, R12): one case for each
transition and each refusal of the work lifecycle, the check, the review rounds, the pause and wake,
the checkout leases, the fast path and the engine's mode, plus the module's import list (R1) and its
purity (R2). The engine is pure: no test starts a process, opens a socket, reads the home or
sleeps. Standard library only; Python 3.9.
"""

import ast
import os
import stat
import sys
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LIB = os.path.join(ROOT, "plugin", "lib")
sys.path.insert(0, LIB)

from agentik_relay import transitions as T  # noqa: E402

MODULE = os.path.join(LIB, "agentik_relay", "transitions.py")
A, B = "a", "b"
REPO, OTHER = "/x/repo-a", "/x/repo-b"


def run(state, *events):
    for e in events:
        state = T.apply(state, e)
    return state


def admitted(fast=False, packet=True, **kw):
    return run(T.State(**kw), T.Admit(A, REPO, fast_path=fast, packet=packet))


def planned(baseline="green", **kw):
    return run(admitted(**kw), T.Baseline(A, baseline))


def building(**kw):
    return run(planned(**kw), T.Spawn(A))


def built(**kw):
    return run(building(**kw), T.Commit(A), T.BuildExit(A, "exit"))


def checking(**kw):
    return run(built(**kw), T.StartCheck(A))


def checked(**kw):
    return run(checking(**kw), T.CheckDone(A, "pass", 10))


def reviewing(**kw):
    return run(checked(**kw), T.StartReview(A))


def approved(**kw):
    return run(reviewing(**kw), T.ReviewDone(A))


def merging(**kw):
    return run(approved(**kw), T.Merge(A))


def through_review(state, key=A):
    """A fix build's way back from planned to reviewing."""
    return run(state, T.Spawn(key), T.Commit(key), T.BuildExit(key, "exit"), T.StartCheck(key),
               T.CheckDone(key, "pass", 10), T.StartReview(key))


class PlaceAndPurity(unittest.TestCase):  # R1

    def test_r1_imports_only_the_standard_library_it_names(self):
        tree = ast.parse(Path(MODULE).read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "no relative import")
                names.add(node.module.split(".")[0])
        self.assertLessEqual(names, {"__future__", "dataclasses", "typing"})
        for banned in ("relay_serve", "_vendor", "agentik_core", "sqlite3", "os", "subprocess",
                       "time", "random", "socket", "threading"):
            self.assertNotIn(banned, names)

    def test_r1_no_main_guard_no_main_file_no_executable_bit(self):
        package = os.path.dirname(MODULE)
        self.assertFalse(os.path.exists(os.path.join(package, "__main__.py")))
        for name in ("__init__.py", "transitions.py"):
            path = os.path.join(package, name)
            self.assertNotIn("__main__", Path(path).read_text(encoding="utf-8"))
            self.assertFalse(os.stat(path).st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))


class Shape(unittest.TestCase):  # R2

    def test_r2_apply_leaves_its_input_unchanged(self):
        s = reviewing()
        before = tuple(s)
        after = T.apply(s, T.ReviewDone(A))
        self.assertEqual(tuple(s), before)
        self.assertEqual(s.item(A).status, "reviewing")
        self.assertEqual(after.item(A).status, "approved")

    def test_r2_a_refused_event_changes_nothing(self):
        s = planned()
        before = tuple(s)
        with self.assertRaises(T.Refused):
            T.apply(s, T.StartCheck(A))
        self.assertEqual(tuple(s), before)

    def test_r2_equal_inputs_give_equal_outputs(self):
        self.assertEqual(approved(), approved())
        self.assertEqual(T.apply(checked(), T.StartReview(A)), T.apply(checked(), T.StartReview(A)))

    def test_r2_state_and_items_are_hashable_and_immutable(self):
        s = merging()
        self.assertEqual(hash(s), hash(merging()))
        with self.assertRaises(AttributeError):
            s.clock = 5
        with self.assertRaises(AttributeError):
            s.item(A).status = "landed"
        for value in tuple(s) + tuple(s.item(A)):
            hash(value)

    def test_r2_every_event_kind_is_listed_and_derived(self):
        kinds = {cls.__name__ for cls in T.EVENTS}
        self.assertEqual(len(kinds), len(T.EVENTS))
        self.assertEqual(kinds, set(T.DERIVED_FROM))
        for kind, source in T.DERIVED_FROM.items():
            self.assertRegex(source, r"Night\.tla:\d+|relay-r1\.md|pause\.go|hq ADR|entry 20|"
                                     r"update 14", kind)
        self.assertLessEqual(set(T.ENGINE_EVENTS), set(T.EVENTS))

    def test_r2_tick_moves_the_clock_forward_only(self):
        s = T.apply(T.State(), T.Tick(5))
        self.assertEqual(s.clock, 5)
        for now in (5, 4):
            with self.assertRaises(T.Refused):
                T.apply(s, T.Tick(now))

    def test_r2_step_is_none_when_nothing_is_enabled(self):
        self.assertIsNone(T.step(T.State()))
        self.assertIsNone(T.step(admitted()))

    def test_r2_step_follows_the_docstring_order(self):
        s = run(building(), T.RateLimit("window", reset=100), T.Tick(220))
        self.assertEqual(T.step(s), T.Wake())
        s = T.apply(s, T.Wake())
        self.assertEqual(T.step(s), T.Spawn(A))
        two = run(approved(), T.Admit(B, REPO, packet=True), T.Baseline(B, "green"))
        self.assertEqual(T.step(two), T.Merge(A))

    def test_r2_an_unknown_event_is_a_type_error(self):
        with self.assertRaises(TypeError):
            T.apply(T.State(), object())


class Lifecycle(unittest.TestCase):  # R3

    def test_r3_admit_adds_ready(self):
        s = admitted()
        self.assertEqual(s.item(A).status, "ready")
        self.assertEqual(s.main(REPO), 0)

    def test_r3_admit_refused_for_a_known_key(self):
        with self.assertRaises(T.Refused):
            T.apply(admitted(), T.Admit(A, OTHER))

    def test_r3_admit_refused_while_draining(self):
        s = run(T.State(), T.OwnerStop())
        with self.assertRaises(T.Refused):
            T.apply(s, T.Admit(A, REPO))

    def test_r3_admit_refused_when_stopped(self):
        s = run(T.State(), T.OwnerStop(), T.Stop())
        self.assertEqual(s.mode, "stopped")
        with self.assertRaises(T.Refused):
            T.apply(s, T.Admit(A, REPO))

    def test_r3_admit_while_paused(self):
        s = run(T.State(), T.RateLimit("window"), T.Admit(A, REPO))
        self.assertEqual(s.item(A).status, "ready")

    def test_r3_packet_written_sets_packet(self):
        s = T.apply(admitted(packet=False), T.PacketWritten(A))
        self.assertTrue(s.item(A).packet)
        with self.assertRaises(T.Refused):
            T.apply(s, T.PacketWritten(A))

    def test_r3_baseline_moves_ready_to_planned_keeping_its_result(self):
        for result in ("green", "red", "unrun"):
            with self.subTest(result=result):
                it = planned(baseline=result).item(A)
                self.assertEqual((it.status, it.baseline), ("planned", result))

    def test_r3_baseline_refused_outside_ready(self):
        with self.assertRaises(T.Refused):
            T.apply(planned(), T.Baseline(A, "green"))

    def test_r3_spawn_records_cut_and_base(self):
        s = run(planned(), T.MainMoved(REPO))
        s = T.apply(s, T.Spawn(A))
        it = s.item(A)
        self.assertEqual((it.status, it.cut, it.base), ("building", 0, 1))

    def test_r3_spawn_refused_without_packet_or_fast_path(self):
        with self.assertRaises(T.Refused):
            T.apply(planned(packet=False), T.Spawn(A))

    def test_r3_spawn_refused_with_every_slot_taken(self):
        s = run(building(), T.Admit(B, REPO, packet=True), T.Baseline(B, "green"))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Spawn(B))

    def test_r3_spawn_two_with_two_slots(self):
        s = run(building(max_building=2), T.Admit(B, OTHER, packet=True), T.Baseline(B, "green"),
                T.Spawn(B))
        self.assertEqual([it.status for it in s.items], ["building", "building"])

    def test_r3_spawn_refused_while_draining(self):
        with self.assertRaises(T.Refused):
            T.apply(run(planned(), T.OwnerStop()), T.Spawn(A))

    def test_r3_spawn_refused_outside_planned(self):
        with self.assertRaises(T.Refused):
            T.apply(admitted(), T.Spawn(A))

    def test_r3_commit_moves_the_tip_while_building(self):
        self.assertEqual(T.apply(building(), T.Commit(A)).item(A).tip, 1)

    def test_r3_late_commit_in_checked_reviewing_and_approved(self):
        for state in (checked(), reviewing(), approved()):
            with self.subTest(status=state.item(A).status):
                self.assertEqual(T.apply(state, T.Commit(A)).item(A).tip, 2)

    def test_r3_commit_refused_in_built(self):
        with self.assertRaises(T.Refused):
            T.apply(built(), T.Commit(A))

    def test_r3_build_exit_exit_is_built(self):
        self.assertEqual(built().item(A).status, "built")

    def test_r3_build_exit_stalled_is_red(self):
        it = T.apply(building(), T.BuildExit(A, "stalled")).item(A)
        self.assertEqual((it.status, it.reason), ("red", "stalled"))

    def test_r3_build_exit_wall_fails(self):
        it = T.apply(building(), T.BuildExit(A, "wall")).item(A)
        self.assertEqual((it.status, it.reason), ("failed", "wall-clock"))

    def test_r3_build_exit_orphans_fails(self):
        it = T.apply(building(), T.BuildExit(A, "orphans")).item(A)
        self.assertEqual((it.status, it.reason), ("failed", "orphans"))

    def test_r3_build_exit_refused_outside_building(self):
        with self.assertRaises(T.Refused):
            T.apply(planned(), T.BuildExit(A, "exit"))

    def test_r3_start_check_moves_built_to_checking(self):
        self.assertEqual(checking().item(A).status, "checking")

    def test_r3_start_check_refused_outside_built(self):
        with self.assertRaises(T.Refused):
            T.apply(building(), T.StartCheck(A))

    def test_r3_a_terminal_item_never_changes(self):
        s = run(building(), T.BuildExit(A, "stalled"))
        for event in (T.Commit(A), T.PacketWritten(A), T.Spawn(A), T.Baseline(A, "green"),
                      T.MergeFailed(A)):
            with self.subTest(event=event), self.assertRaises(T.Refused):
                T.apply(s, event)

    def test_r3_an_unknown_key_is_refused(self):
        with self.assertRaises(T.Refused):
            T.apply(T.State(), T.Commit(A))

    def test_r3_a_bad_parameter_is_a_value_error(self):
        for make in (lambda: T.Baseline(A, "blue"), lambda: T.BuildExit(A, "gone"),
                     lambda: T.CheckDone(A, "maybe"), lambda: T.RateLimit("daily"),
                     lambda: T.Hold(A, "why"), lambda: T.MergeFailed(A, "other")):
            with self.assertRaises(ValueError):
                make()


class Check(unittest.TestCase):  # R4

    def test_r4_no_commit_fails(self):
        s = run(building(), T.BuildExit(A, "exit"), T.StartCheck(A), T.CheckDone(A, "pass"))
        it = s.item(A)
        self.assertEqual((it.status, it.reason), ("failed", "no-commit"))

    def test_r4_main_moved_is_red(self):
        it = run(checking(), T.MainMoved(REPO), T.CheckDone(A, "pass")).item(A)
        self.assertEqual((it.status, it.reason), ("red", "main-moved"))

    def test_r4_pass_is_checked_green_recording_tip_and_main(self):
        it = checked().item(A)
        self.assertEqual((it.status, it.check, it.checked_tip, it.checked_main),
                         ("checked", "green", 1, 0))

    def test_r4_fail_against_a_red_baseline_is_same_as_main(self):
        it = T.apply(checking(baseline="red"), T.CheckDone(A, "fail")).item(A)
        self.assertEqual((it.status, it.check), ("checked", "same-as-main"))

    def test_r4_fail_against_a_green_baseline_is_gate_red(self):
        it = T.apply(checking(), T.CheckDone(A, "fail")).item(A)
        self.assertEqual((it.status, it.reason), ("red", "gate-red"))

    def test_r4_an_unrun_baseline_never_makes_same_as_main(self):
        it = T.apply(checking(baseline="unrun"), T.CheckDone(A, "fail")).item(A)
        self.assertEqual((it.status, it.reason, it.check), ("red", "gate-red", "red"))

    def test_r4_unrun_is_red_gate_unrun(self):
        it = T.apply(checking(), T.CheckDone(A, "unrun")).item(A)
        self.assertEqual((it.status, it.reason), ("red", "gate-unrun"))

    def test_r4_dirty_fails(self):
        it = T.apply(checking(), T.CheckDone(A, "dirty")).item(A)
        self.assertEqual((it.status, it.reason), ("failed", "dirty-tree"))

    def test_r4_check_done_refused_outside_checking(self):
        with self.assertRaises(T.Refused):
            T.apply(built(), T.CheckDone(A, "pass"))

    def test_r4_step_holds_same_as_main(self):
        s = run(checking(baseline="red"), T.CheckDone(A, "fail"), T.StartReview(A),
                T.ReviewDone(A))
        self.assertEqual(T.step(s), T.Hold(A, "same-as-main"))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Merge(A))
        it = T.apply(s, T.step(s)).item(A)
        self.assertEqual((it.status, it.reason), ("held", "same-as-main"))

    def test_r4_step_holds_a_moved_tip(self):
        s = T.apply(approved(), T.Commit(A))
        self.assertEqual(T.step(s), T.Hold(A, "moved"))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Merge(A))

    def test_r4_step_holds_a_moved_main(self):
        s = T.apply(approved(), T.MainMoved(REPO))
        self.assertEqual(T.step(s), T.Hold(A, "main-moved"))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Merge(A))

    def test_r4_hold_refused_for_another_reason(self):
        with self.assertRaises(T.Refused):
            T.apply(approved(), T.Hold(A, "moved"))

    def test_r4_merge_done_moves_the_others_on_that_checkout(self):
        s = run(T.State(max_building=2), T.Admit(A, REPO, packet=True),
                T.Admit(B, REPO, packet=True), T.Admit("c", OTHER, packet=True))
        for k in (A, B, "c"):
            s = run(s, T.Baseline(k, "green"))
        s = run(s, T.Spawn(A), T.Spawn(B), T.Commit(A), T.Commit(B), T.BuildExit(A, "exit"),
                T.BuildExit(B, "exit"), T.StartCheck(A), T.StartCheck(B), T.CheckDone(A, "pass"),
                T.CheckDone(B, "pass"), T.StartReview(A), T.ReviewDone(A), T.Merge(A),
                T.MergeDone(A))
        self.assertEqual(s.main(REPO), 1)
        self.assertEqual((s.item(B).base, s.item(B).checked_main), (1, 1))
        self.assertEqual((s.item(A).merged_onto, s.item(A).merged_tip), (0, 1))
        self.assertIsNone(s.item("c").base)
        self.assertEqual(s.main(OTHER), 0)

    def test_r4_a_main_moved_during_a_merge_is_held_main_moved(self):
        s = T.apply(merging(), T.MainMoved(REPO))
        with self.assertRaises(T.Refused):
            T.apply(s, T.MergeDone(A))
        self.assertEqual(T.step(s), T.MergeFailed(A, "main-moved"))
        s = T.apply(s, T.step(s))
        self.assertEqual((s.item(A).status, s.item(A).reason, s.lease(REPO)),
                         ("held", "main-moved", None))

    def test_r4_main_moved_failure_refused_while_main_is_unmoved(self):
        with self.assertRaises(T.Refused):
            T.apply(merging(), T.MergeFailed(A, "main-moved"))

    def test_r4_main_moved_refused_for_an_unknown_checkout(self):
        with self.assertRaises(T.Refused):
            T.apply(T.State(), T.MainMoved(REPO))


class Rounds(unittest.TestCase):  # R5, as the row's Settled section amends it

    def test_r5_no_blocks_approves(self):
        it = approved().item(A)
        self.assertEqual((it.status, it.reviews), ("approved", 1))

    def test_r5_blocks_at_review_1_plan_a_fix_build_with_a_new_cut(self):
        s = T.apply(reviewing(), T.ReviewDone(A, ("b-1",)))
        self.assertEqual(s.item(A).status, "planned")
        s = T.apply(s, T.Spawn(A))
        self.assertEqual((s.item(A).cut, s.item(A).check), (1, "none"))

    def test_r5_blocks_at_review_2_without_a_regression_approve_and_park(self):
        s = through_review(T.apply(reviewing(), T.ReviewDone(A, ("b-1",))))
        it = T.apply(s, T.ReviewDone(A, ("b-2",))).item(A)
        self.assertEqual((it.status, it.reviews, it.parked), ("approved", 2, ("b-2",)))

    def test_r5_a_regression_at_review_2_plans_a_hardening_build(self):
        s = through_review(T.apply(reviewing(), T.ReviewDone(A, ("b-1",))))
        it = T.apply(s, T.ReviewDone(A, ("b-2",), regression=True)).item(A)
        self.assertEqual((it.status, it.hardening, it.truth_table), ("planned", True, False))

    def test_r5_a_hardening_build_waits_for_its_truth_table(self):
        s = through_review(T.apply(reviewing(), T.ReviewDone(A, ("b-1",))))
        s = T.apply(s, T.ReviewDone(A, ("b-2",), regression=True))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Spawn(A))
        self.assertIsNone(T.step(s))
        s = T.apply(s, T.TruthTableRecorded(A))
        self.assertEqual(T.apply(s, T.Spawn(A)).item(A).status, "building")

    def test_r5_truth_table_refused_without_a_hardening_round(self):
        with self.assertRaises(T.Refused):
            T.apply(planned(), T.TruthTableRecorded(A))

    def test_r5_the_hardening_build_gets_one_more_review_under_the_same_rule(self):
        s = through_review(T.apply(reviewing(), T.ReviewDone(A, ("b-1",))))
        s = run(s, T.ReviewDone(A, ("b-2",), regression=True), T.TruthTableRecorded(A))
        s = through_review(s)
        it = T.apply(s, T.ReviewDone(A, ("b-3",))).item(A)
        self.assertEqual((it.status, it.reviews, it.parked), ("approved", 3, ("b-3",)))
        self.assertEqual(T.invariants(T.apply(s, T.ReviewDone(A, ("b-3",)))), [])

    def test_r5_no_third_review_without_a_regression(self):
        s = checked()
        s = T._put(s, s.item(A)._replace(reviews=2, review_log=(False, False)))
        with self.assertRaises(T.Refused):
            T.apply(s, T.StartReview(A))

    def test_r5_a_regression_without_a_block_is_refused(self):
        with self.assertRaises(T.Refused):
            T.apply(reviewing(), T.ReviewDone(A, (), regression=True))

    def test_r5_review_done_refused_outside_reviewing(self):
        with self.assertRaises(T.Refused):
            T.apply(checked(), T.ReviewDone(A))

    def test_r5_a_pause_counts_no_round(self):
        s = run(reviewing(), T.RateLimit("window"))
        it = s.item(A)
        self.assertEqual((it.status, it.reviews), ("checked", 0))


class Pause(unittest.TestCase):  # R6

    def test_r6_a_window_limit_with_a_reset_pauses_to_reset_plus_slack(self):
        s = T.apply(building(), T.RateLimit("window", reset=500))
        self.assertEqual((s.mode, s.reason, s.pauses, s.wake_at), ("paused", "usage-limit", 1, 620))

    def test_r6_a_limit_with_no_reset_waits_the_fallback(self):
        s = run(building(), T.Tick(10), T.RateLimit("window"))
        self.assertEqual(s.wake_at, 10 + T.FALLBACK_WAIT)

    def test_r6_a_pause_returns_building_to_planned_and_reviewing_to_checked(self):
        s = run(building(max_building=2), T.Admit(B, OTHER, packet=True), T.Baseline(B, "green"),
                T.Spawn(B), T.Commit(B), T.BuildExit(B, "exit"), T.StartCheck(B),
                T.CheckDone(B, "pass"), T.StartReview(B), T.RateLimit("window"))
        self.assertEqual((s.item(A).status, s.item(A).continuation), ("planned", True))
        self.assertEqual(s.item(B).status, "checked")

    def test_r6_a_continuation_keeps_its_cut_and_base(self):
        s = run(building(), T.Commit(A), T.RateLimit("window", reset=0), T.Tick(120), T.Wake(),
                T.MainMoved(REPO), T.Spawn(A))
        it = s.item(A)
        self.assertEqual((it.status, it.cut, it.base, it.tip), ("building", 0, 0, 1))

    def test_r6_a_weekly_limit_drains_and_fails_every_build(self):
        s = T.apply(building(), T.RateLimit("weekly", reset=500))
        self.assertEqual((s.mode, s.reason), ("draining", "usage-limit"))
        self.assertEqual((s.item(A).status, s.item(A).reason), ("failed", "usage-limit"))

    def test_r6_an_auth_limit_drains_with_auth(self):
        s = T.apply(building(), T.RateLimit("auth"))
        self.assertEqual((s.mode, s.reason, s.item(A).reason), ("draining", "auth", "auth"))

    def test_r6_the_last_pause_drains(self):
        s = building(max_pauses=1)
        s = run(s, T.RateLimit("window"), T.Tick(T.FALLBACK_WAIT), T.Wake(), T.Spawn(A),
                T.RateLimit("window"))
        self.assertEqual((s.mode, s.reason, s.item(A).status), ("draining", "usage-limit",
                                                                 "failed"))
        self.assertEqual(T.MAX_PAUSES, 12)
        self.assertEqual(T.State().max_pauses, 12)

    def test_r6_a_hit_while_paused_moves_the_wake_only_later(self):
        s = T.apply(building(), T.RateLimit("window", reset=500))
        self.assertEqual(T.apply(s, T.RateLimit("window", reset=100)).wake_at, 620)
        later = T.apply(s, T.RateLimit("window", reset=900))
        self.assertEqual((later.wake_at, later.pauses), (1020, 1))

    def test_r6_a_hit_while_draining_fails_every_build(self):
        s = run(building(), T.OwnerStop(), T.RateLimit("window", reset=5))
        self.assertEqual((s.mode, s.reason, s.item(A).status), ("draining", "usage-limit",
                                                                 "failed"))

    def test_r6_nothing_spawns_while_paused(self):
        s = T.apply(planned(), T.RateLimit("window"))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Spawn(A))

    def test_r6_no_review_starts_while_paused(self):
        s = T.apply(checked(), T.RateLimit("window"))
        with self.assertRaises(T.Refused):
            T.apply(s, T.StartReview(A))

    def test_r6_checks_and_merges_go_on_while_paused(self):
        s = run(built(), T.RateLimit("window"), T.StartCheck(A), T.CheckDone(A, "pass"))
        self.assertEqual(s.item(A).status, "checked")
        s = run(approved(), T.RateLimit("window"), T.Merge(A), T.MergeDone(A))
        self.assertEqual(s.item(A).status, "landed")

    def test_r6_the_wake_one_second_before_is_refused(self):
        s = run(T.State(), T.RateLimit("window", reset=100), T.Tick(219))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Wake())
        self.assertIsNone(T.step(s))

    def test_r6_the_wake_at_its_time_runs(self):
        s = run(T.State(), T.RateLimit("window", reset=100), T.Tick(220), T.Wake())
        self.assertEqual((s.mode, s.wake_at), ("running", None))

    def test_r6_wake_refused_while_running(self):
        with self.assertRaises(T.Refused):
            T.apply(T.State(), T.Wake())

    def test_r6_a_limit_is_refused_once_stopped(self):
        with self.assertRaises(T.Refused):
            T.apply(run(T.State(), T.OwnerStop(), T.Stop()), T.RateLimit("window"))


class AccountStop(unittest.TestCase):  # R14: Night.tla:806, an account stop starts nothing

    def assert_held_to_the_stop(self, s, why):
        self.assertEqual((s.mode, s.reason, s.item(A).status), ("draining", why, "checked"))
        with self.assertRaises(T.Refused):
            T.apply(s, T.StartReview(A))
        self.assertEqual(T.step(s), T.Halt())
        s = T.apply(s, T.Halt())
        self.assertEqual((s.item(A).status, s.item(A).reason), ("held", why))
        self.assertEqual(T.invariants(s), [])
        self.assertEqual(T.step(s), T.Stop())
        self.assertEqual(T.apply(s, T.Stop()).mode, "stopped")

    def test_r14_no_review_starts_after_a_weekly_limit(self):
        self.assert_held_to_the_stop(T.apply(checked(), T.RateLimit("weekly")), "usage-limit")

    def test_r14_no_review_starts_after_an_auth_limit(self):
        self.assert_held_to_the_stop(T.apply(checked(), T.RateLimit("auth")), "auth")

    def test_r14_a_weekly_limit_returns_a_review_to_checked_not_counted(self):
        s = T.apply(reviewing(), T.RateLimit("weekly"))
        self.assertEqual(s.item(A).reviews, 0)
        self.assert_held_to_the_stop(s, "usage-limit")

    def test_r14_an_auth_limit_returns_a_review_to_checked_not_counted(self):
        s = T.apply(reviewing(), T.RateLimit("auth"))
        self.assertEqual(s.item(A).reviews, 0)
        self.assert_held_to_the_stop(s, "auth")

    def test_r14_a_limit_while_draining_returns_a_review_to_checked(self):
        s = run(reviewing(), T.OwnerStop(), T.RateLimit("window", reset=5))
        self.assert_held_to_the_stop(s, "usage-limit")

    def test_r14_a_check_finishing_after_the_stop_is_held(self):
        s = run(built(), T.RateLimit("weekly"))
        self.assertEqual(T.step(s), T.StartCheck(A))
        s = run(s, T.StartCheck(A), T.CheckDone(A, "pass"))
        self.assert_held_to_the_stop(s, "usage-limit")

    def test_r14_nothing_spawns_after_an_account_stop(self):
        s = T.apply(planned(), T.RateLimit("auth"))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Spawn(A))
        self.assertEqual(T.step(s), T.Halt())

    def test_r14_an_owner_stop_lets_a_checked_item_finish_its_review(self):
        s = T.apply(checked(), T.OwnerStop())
        self.assertEqual(T.step(s), T.StartReview(A))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Halt())

    def test_r14_the_invariant_names_a_review_after_an_account_stop(self):
        s = reviewing()._replace(mode="draining", reason="auth")
        self.assertEqual(T.invariants(s), ["NoBuildAfterAccountStop"])
        self.assertEqual(T.invariants(reviewing()._replace(mode="paused")),
                         ["NoBuildAfterAccountStop"])
        self.assertEqual(T.invariants(reviewing()._replace(mode="draining", reason="owner-stop")),
                         [])


class OwnerStopKeepsTheWake(unittest.TestCase):  # R17: R6's wake over R9's drain

    def stopped_in_a_pause(self):
        """Review 2's trace: a review in flight at a window hit (reset 60), then the owner stops."""
        return run(checked(), T.StartReview(A), T.RateLimit("window", reset=60), T.OwnerStop())

    def test_r17_an_owner_stop_from_a_pause_keeps_the_wake(self):
        s = self.stopped_in_a_pause()
        self.assertEqual((s.mode, s.reason, s.clock, s.wake_at, s.item(A).status),
                         ("draining", "owner-stop", 0, 180, "checked"))
        self.assertEqual(T.invariants(s), [])

    def test_r17_no_review_starts_before_the_wake(self):
        s = self.stopped_in_a_pause()
        with self.assertRaises(T.Refused):
            T.apply(s, T.StartReview(A))
        # Adv A3: owner-stop before wake_at halts checked work and stops immediately.
        self.assertEqual(T.step(s), T.Halt())
        halted = T.apply(s, T.Halt())
        self.assertEqual((halted.item(A).status, halted.item(A).reason), ("held", "owner-stop"))
        self.assertEqual(T.invariants(halted), [])
        self.assertEqual(T.step(halted), T.Stop())
        self.assertEqual(T.apply(halted, T.Stop()).mode, "stopped")
        s = T.apply(s, T.Tick(179))
        self.assertEqual(T.step(s), T.Halt())
        with self.assertRaises(T.Refused):
            T.apply(s, T.StartReview(A))

    def test_r17_at_the_wake_the_drain_goes_on(self):
        s = run(self.stopped_in_a_pause(), T.Tick(180))
        self.assertEqual(T.step(s), T.StartReview(A))
        s = run(s, T.StartReview(A), T.ReviewDone(A), T.Merge(A), T.MergeDone(A))
        self.assertEqual(T.step(s), T.Stop())
        self.assertEqual((T.apply(s, T.Stop()).mode, s.item(A).status), ("stopped", "landed"))

    def test_r17_the_drain_halts_waiting_work_before_the_wake(self):
        s = run(building(), T.Commit(A), T.RateLimit("window", reset=60), T.OwnerStop())
        self.assertEqual((s.item(A).status, s.wake_at), ("planned", 180))
        self.assertEqual(T.step(s), T.Halt())
        s = T.apply(s, T.Halt())
        self.assertEqual((s.item(A).status, s.item(A).reason), ("skipped", "owner-stop"))

    def test_r17_no_spawn_and_no_review_before_a_wake_in_any_mode(self):
        for mode, reason in (("running", ""), ("draining", "owner-stop"),
                             ("draining", "wall-clock")):
            p = planned()._replace(mode=mode, reason=reason, wake_at=5)
            c = checked()._replace(mode=mode, reason=reason, wake_at=5)
            with self.assertRaises(T.Refused):
                T.apply(p, T.Spawn(A))
            with self.assertRaises(T.Refused):
                T.apply(c, T.StartReview(A))
            self.assertNotIn(T.step(p), (T.Spawn(A),))
            self.assertNotIn(T.step(c), (T.StartReview(A),))
            if (mode, reason) == ("draining", "wall-clock"):
                self.assertIsNone(T.step(c))
            p, c = T.apply(p, T.Tick(5)), T.apply(c, T.Tick(5))
            if mode == "running":
                self.assertEqual(T.apply(p, T.Spawn(A)).item(A).status, "building")
            self.assertEqual(T.apply(c, T.StartReview(A)).item(A).status, "reviewing")


class BaseBinding(unittest.TestCase):  # R16: Night.tla:756 reads the staged base

    def test_r16_a_landing_onto_a_main_its_build_never_stood_on_is_named(self):
        it = T.Item(key=A, checkout=REPO, packet=True, status="landed", baseline="green", tip=1,
                    cut=0, base=0, check="green", checked_tip=1, checked_main=1, checked_lines=1,
                    reviews=1, review_log=(False,), merged_tip=1, merged_onto=1)
        s = T.State(items=(it,), mains=((REPO, 2),))
        self.assertEqual(T.invariants(s), ["NoMergeAfterMainMoved"])
        self.assertEqual(T.invariants(s._replace(items=(it._replace(base=1),))), [])

    def test_r16_a_landing_keeps_its_base_equal_to_where_it_landed(self):
        s = T.apply(merging(), T.MergeDone(A))
        it = s.item(A)
        self.assertEqual((it.base, it.merged_onto, s.main(REPO)), (0, 0, 1))
        self.assertEqual(T.invariants(s), [])


class Leases(unittest.TestCase):  # R7

    def test_r7_merge_writes_the_engines_lease(self):
        s = merging()
        self.assertEqual(s.lease(REPO), T.Lease(REPO, T.ENGINE, T.LEASE_SECONDS))
        self.assertEqual(s.item(A).status, "merging")

    def test_r7_merge_refused_under_another_sessions_live_lease(self):
        s = T.apply(approved(), T.LeaseTaken(REPO, "s-1", 50))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Merge(A))
        self.assertIsNone(T.step(s))

    def test_r7_merge_after_another_sessions_lease_expired(self):
        s = run(approved(), T.LeaseTaken(REPO, "s-1", 50), T.Tick(50), T.Merge(A))
        self.assertEqual(s.lease(REPO).session_id, T.ENGINE)

    def test_r7_lease_taken_refused_under_another_live_lease(self):
        s = T.apply(T.State(), T.LeaseTaken(REPO, "s-1", 50))
        with self.assertRaises(T.Refused):
            T.apply(s, T.LeaseTaken(REPO, "s-2", 60))

    def test_r7_lease_taken_again_by_its_holder_renews(self):
        s = run(T.State(), T.LeaseTaken(REPO, "s-1", 50), T.LeaseTaken(REPO, "s-1", 90))
        self.assertEqual(s.lease(REPO).expires_at, 90)

    def test_r7_lease_taken_refused_already_expired(self):
        with self.assertRaises(T.Refused):
            T.apply(T.apply(T.State(), T.Tick(10)), T.LeaseTaken(REPO, "s-1", 10))

    def test_r7_lease_released_only_by_its_holder(self):
        s = T.apply(T.State(), T.LeaseTaken(REPO, "s-1", 50))
        with self.assertRaises(T.Refused):
            T.apply(s, T.LeaseReleased(REPO, "s-2"))
        self.assertIsNone(T.apply(s, T.LeaseReleased(REPO, "s-1")).lease(REPO))

    def test_r7_merge_done_refused_without_the_engines_live_lease(self):
        s = T.apply(merging(), T.Tick(T.LEASE_SECONDS))
        with self.assertRaises(T.Refused):
            T.apply(s, T.MergeDone(A))

    def test_r7_merge_done_lands_and_releases(self):
        s = T.apply(merging(), T.MergeDone(A))
        self.assertEqual((s.item(A).status, s.main(REPO), s.lease(REPO)), ("landed", 1, None))

    def test_r7_a_lease_expiring_during_a_merge_holds_lease_lost(self):
        s = T.apply(merging(), T.Tick(T.LEASE_SECONDS))
        self.assertEqual(T.step(s), T.MergeFailed(A, "lease-lost"))
        s = T.apply(s, T.step(s))
        self.assertEqual((s.item(A).status, s.item(A).reason, s.lease(REPO)),
                         ("held", "lease-lost", None))

    def test_r7_lease_lost_refused_while_the_lease_is_live(self):
        with self.assertRaises(T.Refused):
            T.apply(merging(), T.MergeFailed(A, "lease-lost"))

    def test_r7_a_reported_merge_failure_holds_and_releases(self):
        s = T.apply(merging(), T.MergeFailed(A))
        self.assertEqual((s.item(A).status, s.item(A).reason, s.lease(REPO)),
                         ("held", "merge-failed", None))

    def test_r7_one_merger_per_checkout(self):
        s = run(T.State(max_building=2), T.Admit(A, REPO, packet=True),
                T.Admit(B, REPO, packet=True))
        for k in (A, B):
            s = run(s, T.Baseline(k, "green"), T.Spawn(k), T.Commit(k), T.BuildExit(k, "exit"),
                    T.StartCheck(k), T.CheckDone(k, "pass"), T.StartReview(k), T.ReviewDone(k))
        s = T.apply(s, T.Merge(A))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Merge(B))

    def test_r7_no_lease_is_taken_while_the_engine_merges(self):
        s = T.apply(merging(), T.Tick(T.LEASE_SECONDS))
        with self.assertRaises(T.Refused):
            T.apply(s, T.LeaseTaken(REPO, "s-1", T.LEASE_SECONDS + 50))

    def test_r7_the_engines_lease_is_not_an_outside_event(self):
        with self.assertRaises(T.Refused):
            T.apply(T.State(), T.LeaseTaken(REPO, T.ENGINE, 50))
        with self.assertRaises(T.Refused):
            T.apply(merging(), T.LeaseReleased(REPO, T.ENGINE))


class FastPath(unittest.TestCase):  # R8

    def test_r8_49_lines_is_the_fast_path(self):
        self.assertTrue(T.fast_path(49, frozenset()))

    def test_r8_50_lines_is_not(self):
        self.assertFalse(T.fast_path(50, frozenset()))
        self.assertEqual(T.FAST_PATH_LINES, 50)

    def test_r8_each_addition_leaves_the_fast_path(self):
        self.assertEqual(T.ADDITIONS, {"verb", "flag", "file-format", "ledger-entry"})
        for word in sorted(T.ADDITIONS):
            with self.subTest(word=word):
                self.assertFalse(T.fast_path(1, {word}))

    def test_r8_an_unknown_word_or_a_negative_count_is_a_value_error(self):
        for lines, adds in ((1, {"plugin"}), (-1, set()), (1, "verb"), (1.5, set())):
            with self.subTest(lines=lines, adds=adds), self.assertRaises(ValueError):
                T.fast_path(lines, adds)
        with self.assertRaises(ValueError):
            T.CheckDone(A, "pass", -1)

    def test_r8_a_fast_path_item_spawns_with_no_packet(self):
        s = run(T.State(), T.Admit(A, REPO, fast_path=True), T.Baseline(A, "green"), T.Spawn(A))
        self.assertEqual(s.item(A).status, "building")

    def test_r8_a_fast_path_item_over_the_limit_is_held_at_its_check(self):
        s = run(T.State(), T.Admit(A, REPO, fast_path=True), T.Baseline(A, "green"), T.Spawn(A),
                T.Commit(A), T.BuildExit(A, "exit"), T.StartCheck(A))
        for lines, adds in ((50, ()), (3, ("flag",))):
            with self.subTest(lines=lines, adds=adds):
                it = T.apply(s, T.CheckDone(A, "pass", lines, adds)).item(A)
                self.assertEqual((it.status, it.reason), ("held", "fast-path-exceeded"))
        self.assertEqual(T.apply(s, T.CheckDone(A, "pass", 49)).item(A).status, "checked")

    def test_r8_a_fast_path_item_keeps_its_review(self):
        s = run(T.State(), T.Admit(A, REPO, fast_path=True), T.Baseline(A, "green"), T.Spawn(A),
                T.Commit(A), T.BuildExit(A, "exit"), T.StartCheck(A), T.CheckDone(A, "pass", 3))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Merge(A))
        self.assertEqual(T.step(s), T.StartReview(A))

    def test_r8_a_packet_item_has_no_line_limit(self):
        self.assertEqual(T.apply(checking(), T.CheckDone(A, "pass", 900, ("verb",))).item(A).status,
                         "checked")


class Mode(unittest.TestCase):  # R9

    def test_r9_owner_stop_drains_a_running_engine(self):
        s = T.apply(T.State(), T.OwnerStop())
        self.assertEqual((s.mode, s.reason), ("draining", "owner-stop"))

    def test_r9_owner_stop_drains_a_paused_engine(self):
        s = run(T.State(), T.RateLimit("window"), T.OwnerStop())
        self.assertEqual((s.mode, s.reason, s.wake_at), ("draining", "owner-stop", 1800))

    def test_r9_owner_stop_refused_while_draining(self):
        with self.assertRaises(T.Refused):
            T.apply(T.apply(T.State(), T.OwnerStop()), T.OwnerStop())

    def test_r9_a_failed_item_drains_a_running_engine(self):
        s = T.apply(building(), T.BuildExit(A, "wall"))
        self.assertEqual(T.step(s), T.Drain())
        s = T.apply(s, T.Drain())
        self.assertEqual((s.mode, s.reason), ("draining", "wall-clock"))

    def test_r9_drain_refused_with_nothing_failed(self):
        with self.assertRaises(T.Refused):
            T.apply(building(), T.Drain())

    def test_r9_draining_halts_ready_and_planned(self):
        s = run(planned(), T.Admit(B, REPO), T.OwnerStop())
        self.assertEqual(T.step(s), T.Halt())
        s = T.apply(s, T.Halt())
        self.assertEqual([(it.status, it.reason) for it in s.items],
                         [("skipped", "owner-stop"), ("skipped", "owner-stop")])

    def test_r9_halt_refused_with_nothing_waiting(self):
        with self.assertRaises(T.Refused):
            T.apply(T.apply(building(), T.OwnerStop()), T.Halt())

    def test_r9_draining_stops_once_every_item_is_terminal(self):
        s = run(building(), T.OwnerStop())
        with self.assertRaises(T.Refused):
            T.apply(s, T.Stop())
        s = run(s, T.BuildExit(A, "stalled"))
        self.assertEqual(T.step(s), T.Stop())
        self.assertEqual(T.apply(s, T.Stop()).mode, "stopped")

    def test_r9_in_flight_work_finishes_while_draining(self):
        s = run(building(), T.OwnerStop(), T.Commit(A), T.BuildExit(A, "exit"), T.StartCheck(A),
                T.CheckDone(A, "pass"), T.StartReview(A), T.ReviewDone(A), T.Merge(A),
                T.MergeDone(A), T.Stop())
        self.assertEqual((s.item(A).status, s.mode), ("landed", "stopped"))

    def test_r9_a_running_engine_with_all_terminal_does_not_stop(self):
        s = T.apply(merging(), T.MergeDone(A))
        with self.assertRaises(T.Refused):
            T.apply(s, T.Stop())


if __name__ == "__main__":
    unittest.main()
