---
adr: 6
title: Writes to other repos
status: superseded
area: The orchestrator row
date: 2026-09-29
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 6: Writes to other repos

## Context
(2026-09-29; the owner's answer to decision 6, given in the selector, example-mac sitting 2026-09-28-6; design/relay-orchestrator-r1.md)

A run with no one watching must not change a repository other than the one it was started in. The binary enforces part of this: the `hooks.RootWrite` guard (`rootWrite` in `internal/hooks/guards.go`) denies a row's git command that may run in the root checkout outside the row's worktree, but no guard denies a write to a sibling repository. The gate admits an intake file anywhere its bounds allow: `gate.orchestratorInside` admits every path outside `gate.pinnedPaths` and the harness, and `gate.RulesPaths` holds `history/sessions/NEXT` (`internal/gate/gate.go`); in this repository's own clone, `history/` is kept outside (`agentik records`).

## Decision
An orchestrator row writes only its own repo. It reads a sibling repo as plain files and files a cross-repo ask as an intake file in its own `history/sessions/`. Work that writes several repos, such as example-ops's cross-repo moves, stays in an attended sitting.

## Consequences
A contributor who needs work in several repositories runs it in an attended session, and an orchestrator session files a cross-repo ask as a file in its own repository.
