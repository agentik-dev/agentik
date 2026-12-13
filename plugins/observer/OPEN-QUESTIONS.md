---
status: current
updated: 2026-10-16
---
# Decisions for the owner (agentik-observer, at most 5)

No decision is open. `agentik decisions new` adds one, each with its recommended answer; `agentik decisions ask` puts them to the owner in one batch.

## Decided without asking

These were reversible, so the sitting that met each one decided it and logged it. You may reverse any of them.

- 2026-10-16, sitting 1: the observer reads the siblings' state files rather than running their verbs, except `agentik agents status --json` as an optional provider, because the relay binary is never run and a file read costs nothing (observer-r1 §9.1).
- 2026-10-16, sitting 1: a tool defect the observer sees goes to a findings file in its own state directory, which agentik-hq reads; the observer writes in no repo (observer-r1 §3.6, §9.3).
- 2026-10-16, sitting 1: the quiet window is 30 minutes and the wake ceiling 65 minutes, both from measured practice and both configurable (observer-r1 §3.3, §9.4).
- 2026-10-16, sitting 1: the tool is stdlib Python like session, decisions and respeak, since it reads JSON and text files and Go would buy nothing (observer-r1 §9.6).
- 2026-10-16, sitting 1: when one stopped night marks several sessions of a repo stuck, their identical You moves fold into one line, since the owner's move is one (the slice-1 builder's fork, decided on its recommendation).
- 2026-10-16, sitting 3: `watch` records a session when its verdict changes, not when an age in its reason moves: for busy, idle and waiting on a helper it compares the verdict name alone, and for stuck, limited, waiting on you and unknown the name and the reason with the ages masked (the slice-2 builder's fork and the refuter's F2, observer-r1 §3.7 "when any verdict changes").
- 2026-10-16, sitting 3: `watch` keys a tool sighting on the tool, the what and its evidence paths, so two sessions' identical sightings are both recorded, §3.6's one line per sighting (the slice-2 refuter's F4).
- 2026-10-17, sitting 6: a `report` keeps the `fresh_s` on disk while that file is fresh, whoever wrote it (slice-5 review F2), so reports closer together than a watch's period keep the band fresh after the watch stops; each report is itself a fresh read, so the line is never stale.
- 2026-10-18, sitting 11, on the owner's word to fix the nice-to-have lines (packet nice-1): a stampless session younger than the quiet window reads `busy: starting`, not a new verdict
- 2026-10-18, sitting 11: `waiting on a helper` comes before `idle`, so a sleeping sitting whose helper works reads as waiting on it
- 2026-10-18, sitting 11: a main-thread call open past the quiet window reads `stuck` (b) whatever the meter's distance, as a permission prompt must never read `busy`
- 2026-10-18, sitting 11: a turn that ended on an earlier, still-due wake reads `idle` until that wake is due
- 2026-10-31, sitting 13: a session whose login entry holds no `resetsAt` shows no reset rather than the top level's, which is another login's
- 2026-10-31, sitting 13: a session `band.json` does not map reads the top level, as the session plugin's own `session_band` reads it
- 2026-10-31, sitting 13: on a login with no five-hour window a `server_error` is no meter wait, so its move says re-enter and names no reset
- 2026-10-31, sitting 13: a charter's own `WAITING` line that names a five-hour wait is reported as written, since the session plugin's charter check refuses that line and the observer does not rewrite what a sitting said

## Answered
