---
adr: 5
title: The watch window is a live screen
status: accepted
area: The shape
date: 2026-10-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 5: The watch window is a live screen

## Context
(2026-10-17; the owner's word, given in the observer session on 2026-10-17 at 04:12, "can we make the output more live so it doesn't just look like a log. It should carry information I should be aware of like stalled sessions, lines to feed in, ways to restart", and at 04:15 through the selector, the dashboard chosen over the report redrawn and the status table with a moves block; recorded in history/sittings/2026-10-16-6-observer.md and design/packets/slice-3.md)
The owner wanted a screen that carries what needs attention and the lines to feed in, rather than a growing log. Evidence: `observer/watch.py` (`screen`, `BLOCKS`, `ORDER`, the read loop calling `cli._moves` with `copy_safe=True`), `observer/verdict.py` (`moves`, `question_moves`, `loop_line`, `ASK`), `observer/report.py` (`lines`, `you_lines`, `CAP`). The `/loop` line is the session's own start prompt read from `ps` when it begins `/loop` (`observer/sources.py`, the `loop` key). `/decisions:ask` is the decisions plugin's `ask` skill, which `report` still pastes, while the screen pastes the copy-safe `agentik decisions ask N`. "Read-only" means toward the watched sessions (statements 1.2 and 1.3): `watch` writes its record and `headline.json` in its own state root. The screen may also show USAGE / QUOTA and RESOURCES blocks above YOU and a DONE block below TOOLS.

## Decision
`agentik observer watch` draws a screen and redraws it every 60 seconds: a headline, then YOU, each move with the exact line to paste printed whole on its own line (the restart line for a chain stalled at RESPAWN, the `/loop` line for a stopped loop, a STOP file's path, the relay's resume line for a stopped night, `/decisions:ask` for an open question), SESSIONS with the stuck first, CHANGES with this run's verdict changes, and TOOLS. It stays read-only with no model turn; the record stays the log and `report` the twelve-line read, which gains the paste line under each You line. This amends entry 4's "redraws `status`": the screen replaces the table.

## Consequences
A new kind of move gives its `paste` as the exact line to feed in, whole, so the screen and `report` both print it; a new block keeps the order of 5.2 among the four.
