---
spec: 24
title: Whether a line wakes an idle session
status: accepted
area: The lines
date: 2026-12-02
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 24
---
# Spec record 24: Whether a line wakes an idle session

## Statements
- 24.1 `waiter.wait` MUST return `WAKE` (90), which the shim turns into the engine's exit 2, once a line of its checkout's box that the take would print has waited `WAITED` (60) seconds while the session's turn is not running.
- 24.2 `waiter._hold` MUST let one waiter at a time hold a box, by an flock on its `waiter.lock`.
- 24.3 `waiter._wake` MUST NOT wake a session again for a line whose id its `wakes/<session>.json` records.
- 24.4 `waiter._wake` MUST count as one wake every takable line found at the poll that finds one due.
- 24.5 `waiter._wake` MUST NOT wake a session that has had `MOST` (4) wakes within `HOUR` (3600 seconds) of now.
- 24.6 `waiter._wake` MUST NOT wake for a close-back (`closes`), a line marked `tool`, or a line whose `by` is the session itself.
- 24.7 `waiter.on` MUST read `lines.wake` as it resolves at each poll and treat anything but `on`, a value that cannot be resolved included, as off.
- 24.8 `resolver.resolve` MUST refuse a `lines.wake` other than `on` or `off`.
- 24.9 `resolver.resolve` MUST keep a repo file's `lines.wake` above a named launch profile's.
- 24.10 `profiles.yaml` MUST set `lines.wake` to `on` under `defaults`.

## Coverage
- 24.1 to 24.5: A request or a text line that has waited a minute at a checkout wakes one idle session there, with no one typing: each line wakes a session once, lines that came together are one wake, and a session is woken at most four times in an hour.
- 24.6: A close-back, the tool's own report and a line the session sent wake nobody.
- 24.7 to 24.10: `lines.wake`, `on` or `off` in a repo's file or the user's, turns it off; the shipped profiles hold `off` until the wake is seen to work installed.
