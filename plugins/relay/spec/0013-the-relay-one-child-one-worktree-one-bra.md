---
spec: 13
title: The relay: one child, one worktree, one branch
status: accepted
area: The night
date: 2026-09-22
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 13
---
# Spec record 13: The relay: one child, one worktree, one branch

## Statements
- 13.1 `night.Run` MUST run at most one child at a time when `NightOptions.Parallel` is unset or under 1.
- 13.2 `agentik relay run --orchestrate` MUST refuse a `--parallel` value above 1.
- 13.3 `BuildPlan` MUST name each row's branch by the row's id and its worktree `.claude/worktrees/<id>` under the repo root.
- 13.4 `BuildPlan` MUST cut a row's branch from the row's `base` when it names one and from `main` otherwise.
- 13.5 `Stage` MUST refuse to stage a row whose worktree path or branch already exists.
- 13.6 `Stage` MUST refuse to stage a row whose worktree lock `takeLock` cannot take or in whose worktree `LiveClaude` finds a live claude.
- 13.7 `Queue.Validate` MUST report a problem for a row id that does not match `idShape`, `^[A-Za-z0-9][A-Za-z0-9._-]*$`.
- 13.8 `Open` MUST start the tmux session `relay-<night>` whose first window watches the run's status when the tmux mode is `auto` or `required` and tmux is present.
- 13.9 `RowStatus` MUST carry the row's acts in `Acts` as their commits land.

## Coverage
- 13.1 to 13.2: The relay runs unattended, headless Claude Code sittings from a program of rows, one child at a time.
- 13.3 to 13.6: Each row runs in its own worktree on a branch named for the row, cut from main, or from an earlier row's branch when rows form a chain the owner merges in order.
- 13.7: A row id is one word.
- context: The child never pushes (entry 4); the driver reads its ledger line, never its transcript.
- 13.8 to 13.9: The driver must show a live view: the rows, the acts as commits land, the live line.
- context: The Go relay of this repo, run as `agentik relay`, is the only driver.
