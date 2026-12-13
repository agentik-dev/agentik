---
spec: 6
title: Writes to other repos
status: accepted
area: The orchestrator row
date: 2026-09-29
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 6
---
# Spec record 6: Writes to other repos

## Statements
- 6.1 `gate.orchestratorInside` MUST admit into an orchestrator row's bounds a path, such as an intake file under `history/sessions/`, that lies outside `gate.pinnedPaths` and the row's harness.
- 6.2 In a row whose project directory is a relay worktree, the `hooks.RootWrite` guard MUST deny a git command that may run inside the root checkout and outside that worktree.

## Coverage
- 6.2: An orchestrator row writes only its own repo.
- 6.1: It reads a sibling repo as plain files and files a cross-repo ask as an intake file in its own `history/sessions/`.
- preference: Work that writes several repos, such as example-ops's cross-repo moves, stays in an attended sitting.
