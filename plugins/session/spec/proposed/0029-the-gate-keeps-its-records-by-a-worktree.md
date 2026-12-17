---
spec: 29
title: The gate keeps its records by a worktree floor, and gate run --no-queue probes contention
status: proposed
area: The gate
date: 2026-12-16
---
# Spec record 29: The gate keeps its records by a worktree floor, and gate run --no-queue probes contention

## Statements
- 29.1 `gate._prune` MUST keep a gate result for 14 days.
- 29.2 `gate._prune` MUST NOT prune the gate results below the greater of 64 records or twice the count of live worktrees.
- 29.3 The consumer `pre-push` hook MUST keep a ring of check records at least the greater of 64 or twice the count of live worktrees, in place of a fixed ring of 32.
- 29.4 The consumer `pre-push` hook MUST evict the records of merged or deleted branches, least recently used first, before any record of an active unmerged worktree.
- 29.5 `agentik session gate` MUST offer no subcommand other than `wait` that takes a job's id to wait on.
- 29.6 `agentik session gate run` MUST exit 0 once it queues a job, when neither `--no-queue` nor `--within` is given.
- 29.7 `agentik session gate run --within` MUST exit 75 when its wait ends before the job does.
- 29.8 `agentik session gate run --no-queue` MUST NOT read a stored result.
- 29.9 `agentik session gate run --no-queue` MUST exit 2, whether or not the slot is busy, on a usage error, `--within` with it among them, a configuration error, a `.claude/edit-gates` missing where the posture requires one or not tracked by git, a target that resolves to no one checkout, or a build or hook recipe change with no approval for its tree.
- 29.10 `agentik session gate run --no-queue` MUST exit 1 on a red check, a refused merge proof or a settle refusal of work it ran with the slot free.
- 29.11 `agentik session gate run --no-queue` MUST exit 3 before any work runs when the slot is busy, queue nothing, and under `--json` print one object with the position the job would take.
- 29.12 `agentik session gate run --no-queue` MUST exit 0 on a green check it ran.
- 29.13 `agentik session gate` MUST print each copy-safe `gate` command of a refusal on a line of its own indented by four spaces.
- 29.14 `agentik session gate` MUST NOT offer a flag that reverses a merge or skips the check of the tree being landed.
