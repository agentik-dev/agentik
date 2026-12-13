---
spec: 15
title: The gate, and what a red row does
status: accepted
area: The gate
date: 2026-09-22
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 15
---
# Spec record 15: The gate, and what a red row does

## Statements
- 15.1 `relay.Decide` MUST return `FailedResult` with `StreamError` for a gathered gate with no `Unrun` cause when the child's result was missing or its `is_error` was true.
- 15.2 `relay.Decide` MUST return `GreenResult` only when the child made a commit, its tree is clean, and the verify check's status is one that `passes` accepts.
- 15.3 `verifyLine` MUST resolve the queue's `verify: auto` to `make check` when `make -n check` exits 0 in the repo root.
- 15.4 `verify` in `internal/gate/gate.go` MUST mark a verify line cut at its limit `CheckRed`, whatever the line's exit on main.
- 15.5 `verify` in `internal/gate/gate.go` MUST mark a failing verify line `CheckSameAsMain` when its exit and last line equal its baseline's on main.
- 15.6 `passes` MUST accept `CheckSameAsMain` as a pass.
- 15.7 `relay.Decide` MUST return `Unrun`, never `GreenResult`, when the gate did not gather its facts.
- 15.8 `relay.Step` MUST move a row from `Exited` to `Red` on `GateUnrun`.
- 15.9 `relay.NightStep` MUST keep a `NightRunning` run running on `OnSittingRed`.
- 15.10 `relay.NightStep` MUST stop a running run with the reason on `OnSittingFailed` when the reason is in `SittingFailures`.
- 15.11 `night.Run` MUST kill every running row with `Auth` when one row fails with `Auth`.
- 15.12 `OSGit.WorktreeRemove` MUST NOT force a worktree's removal, so a child's uncommitted files stay in its tree.
- 15.13 `pauseFor` MUST return a pause, not a stop, for a `stream.KindWindow` limit that names a reset later than any reset the run last woke from, while the run is not draining, has taken fewer than `MaxPauses` (12) pauses, and the wake lies before `--until` or, with no `--until`, within `PauseReach` (6 hours).
- 15.14 `pauseFor` MUST set the wake of a limit that names no reset to the hit plus `FallbackWait` (30 minutes).
- 15.15 `relay.NightStep` MUST move a `NightPaused` run to `NightRunning` on `OnWake`.
- 15.16 `ResumeBlock` MUST list the commits since the cut and the uncommitted paths and end with `resumeSentence`, which tells the child to continue from the first act its commits do not cover.

## Coverage
- 15.1: A child whose result is an error is red.
- 15.2: Otherwise the row is green only when three checks hold: the child made a commit, its tree is clean, and the verify line is green or exits as its baseline on main did.
- 15.3 to 15.4: The verify line is the repo's own `make check` by default, cut at entry 10's limit.
- 15.5 to 15.6: A line already red on main is compared, never failed on its own.
- 15.7 to 15.8: A gate that could not run is unrun, and unrun is red: unknown is never a pass.
- context: A red row is parked with its reason, never retried the same day; a new attempt is a new row with a new id.
- 15.9 to 15.10: A gate red moves the night on; a sitting failure stops it.
- 15.11 to 15.12: An expired login stops the whole run, not one row: the child's uncommitted files stay in its tree, and the next attempt is free.
- 15.13 to 15.16: A usage limit pauses the run and no longer stops it: the turn it ended stands as it is, the child's uncommitted files stay in its tree, a wake armed across the plan's reset re-enters the loop, and the sitting reads its charter's act in flight before it starts anything, so no act is duplicated; agentik-session's launcher, `agentik session run`, restarts a sitting the same way.
- context: One model's own limit pauses only that model's rows (entry 12).
