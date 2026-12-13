---
spec: 6
title: A band above every session's prompt
status: accepted
area: The shape
date: 2026-10-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 6
---
# Spec record 6: A band above every session's prompt

## Statements
- 6.1 `band.tsx` MUST draw the `line` of `headline.json`, after `Observer`, above the prompt of an interactive session when `AGENTIK_LEGACY_ABOVE_PROMPT` is `1` and the file is no older than its `fresh_s`.
- 6.2 `report.band_line` MUST return the session count, then the counts of sessions stuck, limited or waiting on you and of open questions, or `N sessions; nothing waits on you` when none holds.
- 6.3 `band.tsx` MUST NOT run a program, write a file or hook a gating event.
- 6.4 `plugin/hooks/hooks.json` MUST load `band.tsx` as its only module.

## Coverage
- 6.1 to 6.2: The observer plugin carries one line above each open session's prompt, the watch's headline in short ("3 sessions; 1 waits on you"), so the owner sees from any session what waits on them.
- 6.3: It takes no model turn and never acts on a session.
- 6.4: This amends entry 4's "nothing installed in a session" for the band alone and takes the band out of r2; a scheduled job stays an r2 candidate.
