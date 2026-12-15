---
adr: 20
title: The relay in one repository: one child, one worktree, one branch
status: accepted
area: The night
date: 2026-12-15
supersedes: 13
source: Owner rulings on update 7 (ANSWER-2026-12-15-update-7-rulings), item 3
---
# ADR 20: The relay in one repository: one child, one worktree, one branch

## Context
Relay ADR 13 ends: "The Go relay of this repo, run as `agentik relay`, is the only driver." Since Step 1 of the suite's consolidation (hq ADR 135) this repository holds every component, and the session component's `agentik session unattended` runs rows from the same `relay/queue.yaml`, as hq ADR 14 rules for its trial. Step 1 removed neither driver: hq ADR 135 keeps the Go relay and `session unattended` and removes no capability. "This repo" and "the only driver" no longer hold together. The rest of ADR 13 holds as built: one child at a time, one worktree and one branch a row, a child that never pushes, the ledger line read and never the transcript, and the live view (`night.Run`, `BuildPlan`, `Stage`, `Queue.Validate`, `internal/night/windows.go`).

How does the relay's ADR name its driver now that one repository holds both?

- **Name both drivers and the rule that governs them (Recommended).** The text matches the code at the import and cites the product ledger's rule.
- **Keep "the only driver" and read it as scoped to the relay component.** The sentence would still read as a claim about the whole repository.

## Decision
The relay runs unattended, headless Claude Code sessions from a queue of rows, one child at a time. Each row runs in its own worktree on a branch named for the row, cut from main, or from an earlier row's branch when rows form a chain the owner merges in order. A row id is one word. The child never pushes (relay ADR 4); the driver reads its ledger line, never its transcript, and must show a live view: the rows, the acts as commits land, and the live line. In this repository two drivers read that queue: the Go relay (`plugins/relay`, run as `agentik relay`) and `agentik session unattended` (`plugins/session`), as hq ADR 14 rules.

## Consequences
- A contributor keeps every row's writes inside its own worktree and branch; a change that lets two children share a tree or lets a child push changes `Stage` or `InstallPrePush` under a new ADR.
- Each driver retires as hq ADR 14's verdict rules, and neither is deleted before the owner's sign-off of the Step 4 pilot, when `agentik serve` coordinates alone (hq ADR 137); that step's batch retires this ADR.
- A citation written here names its ledger (agentik ADR 1).
