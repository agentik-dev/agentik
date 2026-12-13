---
spec: 1
title: A lightweight watcher over open sessions
status: accepted
area: Every session
date: 2026-10-16
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 1
---
# Spec record 1: A lightweight watcher over open sessions

## Statements
- 1.1 `agentik-observer status` MUST print one row per live session with its verdict and evidence.
- 1.2 The `guard` module's `write`, `append` and `make_dir` MUST refuse a path outside the observer's own state root.
- 1.3 `guard.run` MUST refuse to start any program outside `guard.PROGRAMS`.

## Coverage
- 1.1 to 1.2: agentik-observer keeps track of the owner's open Claude Code sessions and makes sure they are making progress: what each did, what it waits on, and whether it is stuck.
- 1.3: It is lightweight.
- context: Once it works, it is the owner's observer over their long-running sessions.
