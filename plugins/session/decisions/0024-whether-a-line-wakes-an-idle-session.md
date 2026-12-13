---
adr: 24
title: Whether a line wakes an idle session
status: superseded
area: The lines
date: 2026-12-02
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 24: Whether a line wakes an idle session

## Context
(2026-12-02; the owner's answer to decision 24, sitting 2026-12-02-3 of agentik-hq; hq question 98, 2026-12-01)

A line left for an idle session waits until someone types there, so the waiter wakes the session for it, bounded so that a burst of lines cannot keep a session busy. Evidence: `wait`, `on`, `_hold`, `_wake`, `_spent` and `_takable` in `waiter.py`, with the constants `WAKE`, `WAITED`, `MOST`, `HOUR` and `LOCK`; `LINES_WAKES` and the launch layer's `lines` exception in `resolver.py`; `lines` under `defaults` in `profiles.yaml`. The entry's clause that the shipped profiles hold `off` until the wake is seen to work installed was met by commit `32fd7f4a` (lr5-on), which ships `on`.

## Decision
A request or a text line that has waited a minute at a checkout wakes one idle session there, with no one typing: each line wakes a session once, lines that came together are one wake, and a session is woken at most four times in an hour. A close-back, the tool's own report and a line the session sent wake nobody. `lines.wake`, `on` or `off` in a repo's file or the user's, turns it off; the shipped profiles hold `off` until the wake is seen to work installed.

## Consequences
A contributor who adds a kind of line decides whether it wakes a session and, where it must not, adds it to the skips of `_wake` in the same change.
