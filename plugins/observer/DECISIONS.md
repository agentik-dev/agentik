---
status: current
updated: 2026-10-17
format: 2
---
# Decisions

<!-- Generated from decisions/ by `agentik decisions render`; never edit this file. -->
This ledger was released at `decisions/log.jsonl:14`; its statements are in agentik-spec, and `agentik spec statements` prints them.

## In force

### Every session

#### ADR 1: A lightweight watcher over open sessions

agentik-observer keeps track of the owner's open Claude Code sessions and makes sure they are making progress: what each did, what it waits on, and whether it is stuck. It is lightweight. Once it works, it is the owner's observer over their long-running sessions.

### The shape

#### ADR 4: What the observer is at rest

Between the owner's looks the observer runs as `agentik observer watch`, a foreground process in a terminal or tmux window of the owner's: it redraws `status` every N seconds and appends to the record when a verdict changes, and a report is on demand through `/observer:report`. No model turn, no daemon, nothing installed in a session. A band above every session's prompt and a scheduled job stay r2 candidates in NICE_TO_HAVE.md; a Claude loop session is ruled out.

#### ADR 5: The watch window is a live screen

`agentik observer watch` draws a screen and redraws it every 60 seconds: a headline, then YOU, each move with the exact line to paste printed whole on its own line (the restart line for a chain stalled at RESPAWN, the `/loop` line for a stopped loop, a STOP file's path, the relay's resume line for a stopped night, `/decisions:ask` for an open question), SESSIONS with the stuck first, CHANGES with this run's verdict changes, and TOOLS. It stays read-only with no model turn; the record stays the log and `report` the twelve-line read, which gains the paste line under each You line. This amends entry 4's "redraws `status`": the screen replaces the table.

#### ADR 6: A band above every session's prompt

The observer plugin carries one line above each open session's prompt, the watch's headline in short ("3 sessions; 1 waits on you"), so the owner sees from any session what waits on them. It takes no model turn and never acts on a session. This amends entry 4's "nothing installed in a session" for the band alone and takes the band out of r2; a scheduled job stays an r2 candidate.
