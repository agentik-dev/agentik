---
adr: 6
title: A band above every session's prompt
status: accepted
area: The shape
date: 2026-10-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 6: A band above every session's prompt

## Context
(2026-10-17; the owner's word, given in the observer session on 2026-10-17 at 09:10, "Do the two nice to haves you called out", the band being one of the two; recorded in history/sittings/2026-10-17-5-observer.md)
The owner wanted to see from any session what waits on them without switching to the watch's terminal. Evidence: `plugin/hooks/band.tsx` (`bandOf`, `register`), `plugin/hooks/hooks.json`, `observer/headline.py`, `observer/report.py` (`band_line`, `PHRASE`). Since commit 3f706d8 the band draws only when `AGENTIK_LEGACY_ABOVE_PROMPT=1` (`plugin/hooks/band.tsx`, lines 90 and 91, and its test `retired by default`), so by default no session shows it. `headline.json` is written by `report` as well as `watch`. `NICE_TO_HAVE.md` names no scheduled job today.

## Decision
The observer plugin carries one line above each open session's prompt, the watch's headline in short ("3 sessions; 1 waits on you"), so the owner sees from any session what waits on them. It takes no model turn and never acts on a session. This amends entry 4's "nothing installed in a session" for the band alone and takes the band out of r2; a scheduled job stays an r2 candidate.

## Consequences
The band reads only `headline.json`, so a change to what it shows is made in `report.band_line` or `headline.facts`; a second hook module needs an ADR that amends 6.4.
