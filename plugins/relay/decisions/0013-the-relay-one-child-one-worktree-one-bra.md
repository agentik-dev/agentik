---
adr: 13
title: The relay: one child, one worktree, one branch
status: superseded
area: The night
date: 2026-09-22
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 13: The relay: one child, one worktree, one branch

## Context
(2026-09-22; portfolio entry 21 from 2026-09-29 until 2026-10-17, moved under agentik-hq entry 4; amended 2026-10-13, the owner's word at 14:15, agentik-r1)

Each row gets a tree and a branch of its own so that a child's work never mixes with another's or with main, and the owner merges the result; a child that cannot push leaves every publish to the owner. Evidence: `night.Run` sets `NightOptions.Parallel` to 1 when it is under 1 and to 1 for an orchestrated run, and `agentik relay run` refuses `--parallel` above the machine's cores and, with `--orchestrate`, above 1; `BuildPlan` in `internal/night/plan.go` names each row's branch by its id, its worktree `.claude/worktrees/<id>` and its base `main` unless the row names one; `stageRefusal` and `Stage` (`internal/night/stage.go`) refuse a row whose worktree or branch exists, whose lock `takeLock` cannot take, or in whose tree `LiveClaude` finds a live claude, then call `WorktreeAdd` and `InstallPrePush`; `Queue.Validate` checks ids against `idShape`; the live view is `Open` in `internal/night/windows.go` and `RowStatus.Acts` in `internal/night/status.go`. `Builders` in `internal/night/run.go` reads the usage fields of the child's `subagents/*.jsonl` transcripts. The `pre-push` hook of a relay worktree is ADR 4's statement 4.2.

## Decision
The relay runs unattended, headless Claude Code sittings from a program of rows, one child at a time. Each row runs in its own worktree on a branch named for the row, cut from main, or from an earlier row's branch when rows form a chain the owner merges in order. A row id is one word. The child never pushes (entry 4); the driver reads its ledger line, never its transcript. The driver must show a live view: the rows, the acts as commits land, the live line. The Go relay of this repo, run as `agentik relay`, is the only driver.

## Consequences
A contributor keeps every row's writes inside its own worktree and branch, and a change that lets two children share a tree or lets a child push changes `Stage` or `InstallPrePush` under a new ADR.
