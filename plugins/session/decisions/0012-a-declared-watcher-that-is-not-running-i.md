---
adr: 12
title: A declared watcher that is not running is said at session start
status: accepted
area: The session's start
date: 2026-11-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 12: A declared watcher that is not running is said at session start

## Context
(2026-11-17; the owner's answer to decision 12, the owner's answer to hq's decision 55 on 2026-11-17)

A watcher that is declared but not running fails silently, so a session is told at its start, while a band mark would cost every prompt. The plugin does not read the declarations itself: it asks the suite's launcher, `~/.local/bin/agentik-suite status --check`, which exits 1 with one line per missing watcher; a helper's start is told nothing. Evidence: `WATCH_WALL`, `WATCH_ARGS`, `WATCH_MORE`, `_watch_run`, `watcher_share`, `_with_watcher` and `_start_said` in `plugin/lib/claude_session/hooks.py`.

## Decision
Where a watcher the user file declares is not running, a session says so when it starts: one line, printed only while something declared is missing, on the person's screen and to the session itself, which can act on it. When every declared watcher runs, nothing is printed. The prompt band carries no mark for it.

## Consequences
A contributor keeps the watcher's line out of the prompt band and out of every hook but SessionStart, and keeps the plugin's start bounded by `WATCH_WALL` whatever the launcher does.
