---
spec: 4
title: Who pushes after a night
status: accepted
area: The orchestrator row
date: 2026-09-29
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 4
---
# Spec record 4: Who pushes after a night

## Statements
- 4.1 In a row (`RELAY_ROW` set), the `hooks.Push` guard MUST deny `git push`, `git send-pack`, `git http-push` and `git subtree push`.
- 4.2 `effects.OSGit.InstallPrePush` MUST give each relay worktree its own pre-push hook, `effects.PrePushHook`, which refuses every push.

## Coverage
- context: After an orchestrated night's merges, the relay runs the repo's full check in a linked worktree of the root and, when the row says `push: main`, pushes main through the repo's pre-push gate.
- 4.1 to 4.2: A relay child still never pushes.
