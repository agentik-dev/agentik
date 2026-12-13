---
spec: 5
title: The watch window is a live screen
status: accepted
area: The shape
date: 2026-10-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 5
---
# Spec record 5: The watch window is a live screen

## Statements
- 5.1 `agentik-observer watch` MUST redraw every 60 seconds when `--every` is not given.
- 5.2 `watch.screen` MUST draw the blocks `YOU`, `SESSIONS`, `CHANGES` and `TOOLS` in that order below its header.
- 5.3 `watch.screen` MUST print each YOU move's `paste` whole on its own line under the move.
- 5.4 `verdict.moves` MUST set a move's `paste`, where it has one, to the restart line of a chain stalled at RESPAWN, the session's own `/loop` line for a stopped loop, the holding STOP file's path, or the relay's first resume line for a stopped night.
- 5.5 `verdict.question_moves` MUST, with `copy_safe` as `watch` calls it, set an open question's `paste` to `agentik decisions ask` with the question's number, after `cd <repo> &&` when the repo's path is known.
- 5.6 `watch.screen` MUST list SESSIONS in the order of `watch.ORDER`, `stuck` first, when the sessions form no project groups.
- 5.7 `agentik-observer watch` MUST NOT write the last-look cursor.
- 5.8 `report.lines` MUST print, under each You line whose move has a `paste`, that line whole after two spaces, counting the pair as one of its `CAP` (12) lines.

## Coverage
- 5.1 to 5.6: `agentik observer watch` draws a screen and redraws it every 60 seconds: a headline, then YOU, each move with the exact line to paste printed whole on its own line (the restart line for a chain stalled at RESPAWN, the `/loop` line for a stopped loop, a STOP file's path, the relay's resume line for a stopped night, `/decisions:ask` for an open question), SESSIONS with the stuck first, CHANGES with this run's verdict changes, and TOOLS.
- 5.7 to 5.8: It stays read-only with no model turn; the record stays the log and `report` the twelve-line read, which gains the paste line under each You line.
- context: This amends entry 4's "redraws `status`": the screen replaces the table.
