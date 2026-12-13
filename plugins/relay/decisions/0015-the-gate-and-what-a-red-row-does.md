---
adr: 15
title: The gate, and what a red row does
status: accepted
area: The gate
date: 2026-09-22
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 15: The gate, and what a red row does

## Context
(2026-09-22 and 2026-09-23, two entries merged 2026-09-29; portfolio entry 23 until 2026-10-17, moved under agentik-hq entry 4; amended 2026-10-11, the owner's word of 2026-10-10 21:06: a usage limit pauses the run; amended 2026-10-12 by entry 12)

The gate decides a row by facts it gathers itself, never by the child's own word, and an unknown fact never passes; a red row's work stays for the owner, and a limit of the account pauses the run where a failure of the child would stop it. Evidence: `relay.Decide` in `internal/relay/gate.go` judges the gathered facts in order and `passes` names the pass statuses; `verifyLine` in `internal/night/plan.go` resolves `auto`; `verify` and `Verify.limit` in `internal/gate/gate.go` run the line under `verify_seconds` or `effects.Timeout` and compare it with its baseline; `relay.Step` (`internal/relay/machine.go`) and `relay.NightStep` (`internal/relay/night.go`) are the row and run state machines, with `SittingFailures` and `AccountStop` in `internal/relay/types.go`; `stageRefusal` (`internal/night/plan.go`) refuses a row whose worktree or branch exists; `pauseFor` (`internal/night/pause.go`) decides a pause; `ResumeBlock` (`internal/prompt/resume.go`) is what a continued child reads. A child whose result is an error, or that made no commit or left its tree dirty, is a failure of the child (`FailedResult`), which stops the run. The refusal of a row whose worktree or branch already exists is ADR 13's statement 13.5.

## Decision
A child whose result is an error is red. Otherwise the row is green only when three checks hold: the child made a commit, its tree is clean, and the verify line is green or exits as its baseline on main did. The verify line is the repo's own `make check` by default, cut at entry 10's limit. A line already red on main is compared, never failed on its own. A gate that could not run is unrun, and unrun is red: unknown is never a pass. A red row is parked with its reason, never retried the same day; a new attempt is a new row with a new id. A gate red moves the night on; a sitting failure stops it. An expired login stops the whole run, not one row: the child's uncommitted files stay in its tree, and the next attempt is free. A usage limit pauses the run and no longer stops it: the turn it ended stands as it is, the child's uncommitted files stay in its tree, a wake armed across the plan's reset re-enters the loop, and the sitting reads its charter's act in flight before it starts anything, so no act is duplicated; agentik-session's launcher, `agentik session run`, restarts a sitting the same way. One model's own limit pauses only that model's rows (entry 12).

## Consequences
A contributor who adds a gate fact adds it to `relay.Decide` in its place in the order, with an unknown value read as `Unrun`; a new stop reason joins `SittingFailures` only when it is the child's failure, never a red of the packet.
