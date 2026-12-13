---
adr: 4
title: Who pushes after a night
status: accepted
area: The orchestrator row
date: 2026-09-29
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 4: Who pushes after a night

## Context
(2026-09-29; the owner's answer to decision 4, given in the selector, example-mac sitting 2026-09-28-6; design/relay-orchestrator-r1.md)

A row's code runs unattended, so only the owner publishes it; the entry also planned a full check and a push of main by the relay after an orchestrated run's merges, which the binary does not do today: `internal/prompt/orchestrator.go` names that push as not yet built (`orchestratorFormat`, "less ar32c's push"), the queue has no `push` key (`internal/queue/queue.go`, the row keys), and every relay worktree refuses a push. Evidence: `internal/hooks/guards.go` (`Push`, added first in a row's guard set) and `internal/effects/git.go` (`InstallPrePush`, `PrePushHook`).

## Decision
After an orchestrated night's merges, the relay runs the repo's full check in a linked worktree of the root and, when the row says `push: main`, pushes main through the repo's pre-push gate. A relay child still never pushes.

## Consequences
A contributor publishes a run's merged work by hand after reading it; no row, and no code path of the relay, pushes.
