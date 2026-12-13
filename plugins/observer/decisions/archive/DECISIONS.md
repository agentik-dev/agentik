---
status: current
updated: 2026-10-17
---
# agentik-observer: what is settled

This file holds the decisions about agentik-observer. The suite's shared conventions are in agentik-commons' `GUIDE.md`. An entry is closed unless new information breaks it.

## In force

### Every session

1. **A lightweight watcher over open sessions.** agentik-observer keeps track of the owner's open Claude Code sessions and makes sure they are making progress: what each did, what it waits on, and whether it is stuck. It is lightweight. Once it works, it is the owner's observer over their long-running sessions. (2026-10-16, the owner's word)

### The shape

2. **Clean enough to go public.** The repo starts private and may go public, so nothing private is ever committed. (2026-10-16, the owner's word)

3. **A Fable designer with Opus helpers.** The first sitting runs on Fable 5.1 and designs the tool; Opus helpers build what the design names. (2026-10-16, the owner's word)

4. **What the observer is at rest.** Between the owner's looks the observer runs as `agentik observer watch`, a foreground process in a terminal or tmux window of the owner's: it redraws `status` every N seconds and appends to the record when a verdict changes, and a report is on demand through `/observer:report`. No model turn, no daemon, nothing installed in a session. A band above every session's prompt and a scheduled job stay r2 candidates in NICE_TO_HAVE.md; a Claude loop session is ruled out. (2026-10-16; the owner's answer to decision 4, the owner's word, given in the observer session on 2026-10-16 at 20:04 through the selector and recorded in history/sittings/2026-10-16-3-observer.md; amended 2026-10-17, the owner's word, by entry 5: the screen replaces the `status` table; amended 2026-10-17, the owner's word, by entry 6: the band above the prompt)

5. **The watch window is a live screen.** `agentik observer watch` draws a screen and redraws it every 60 seconds: a headline, then YOU, each move with the exact line to paste printed whole on its own line (the restart line for a chain stalled at RESPAWN, the `/loop` line for a stopped loop, a STOP file's path, the relay's resume line for a stopped night, `/decisions:ask` for an open question), SESSIONS with the stuck first, CHANGES with this run's verdict changes, and TOOLS. It stays read-only with no model turn; the record stays the log and `report` the twelve-line read, which gains the paste line under each You line. This amends entry 4's "redraws `status`": the screen replaces the table. (2026-10-17; the owner's word, given in the observer session on 2026-10-17 at 04:12, "can we make the output more live so it doesn't just look like a log. It should carry information I should be aware of like stalled sessions, lines to feed in, ways to restart", and at 04:15 through the selector, the dashboard chosen over the report redrawn and the status table with a moves block; recorded in history/sittings/2026-10-16-6-observer.md and design/packets/slice-3.md)

6. **A band above every session's prompt.** The observer plugin carries one line above each open session's prompt, the watch's headline in short ("3 sessions; 1 waits on you"), so the owner sees from any session what waits on them. It takes no model turn and never acts on a session. This amends entry 4's "nothing installed in a session" for the band alone and takes the band out of r2; a scheduled job stays an r2 candidate. (2026-10-17; the owner's word, given in the observer session on 2026-10-17 at 09:10, "Do the two nice to haves you called out", the band being one of the two; recorded in history/sittings/2026-10-17-5-observer.md)

## Proposed

## Superseded
