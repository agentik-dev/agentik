---
spec: 12
title: A declared watcher that is not running is said at session start
status: accepted
area: The session's start
date: 2026-11-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 12
---
# Spec record 12: A declared watcher that is not running is said at session start

## Statements
- 12.1 `watcher_share` MUST run `~/.local/bin/agentik-suite` with `WATCH_ARGS`, `status --check`, under a wall of `WATCH_WALL`, 2.0 seconds, and return its first non-blank stdout line, with `WATCH_MORE` naming how many lines follow, only when it exits 1.
- 12.2 `_with_watcher` MUST put that line first in both the SessionStart hook's `systemMessage`, on the person's screen, and its `additionalContext`, to the session.
- 12.3 `watcher_share` MUST return nothing when the launcher exits with any code but 1, prints no text, or runs past `WATCH_WALL`.
- 12.4 `watcher_share` MUST be called by the SessionStart hook's `_start_said` alone, never by the prompt band's code.

## Coverage
- 12.1 to 12.2: Where a watcher the user file declares is not running, a session says so when it starts: one line, printed only while something declared is missing, on the person's screen and to the session itself, which can act on it.
- 12.3: When every declared watcher runs, nothing is printed.
- 12.4: The prompt band carries no mark for it.
