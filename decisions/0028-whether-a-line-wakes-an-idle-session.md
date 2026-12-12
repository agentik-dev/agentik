---
adr: 28
title: Whether a line wakes an idle session
status: accepted
area: The lines
date: 2026-12-12
supersedes: 24
source: the owner's answer to question 29, in the hq session 2026-12-12-5: accept
---
# ADR 28: Whether a line wakes an idle session

## Context
ADR 24 bounds the wake at four in an hour, so that a burst of lines cannot keep busy a session a person is working in. Two things changed. Its last clause, that the shipped profiles hold `off` until the wake is seen to work installed, was met by commit `32fd7f4a` (lr5-on), which ships `on`, so the entry's text no longer matches the code. And the suite's design for one runner core and detached sessions (design 53 of the suite's hq) adds the service session: a headless session a supervisor holds, with no person at it, whose work is the lines it receives; the supervisor writes each as a message when the session is idle. A cap of four an hour would leave such a session's lines waiting. That design lists this entry among those amended when the service session is built, and the owner confirmed the list as written on 2026-12-09.

## Decision
A request or a text line that has waited a minute at a checkout wakes one idle session there, with no one typing: each line wakes a session once, lines that came together are one wake, and a session with a person at it is woken at most four times in an hour. A service session, which a supervisor holds with no person at it, has no such limit: every line that waits for it is delivered when it is idle, lines that came together as one message. A close-back, the tool's own report and a line the session sent wake nobody. `lines.wake`, `on` or `off` in a repo's file or the user's, turns the wake off; the shipped profiles hold `on`.

## Consequences
A contributor who adds a kind of line decides whether it wakes a session and, where it must not, adds it to the skips of `_wake` in the same change. The waiter's constants and its cap are unchanged, since a service session's lines are delivered by its supervisor and not by the waiter.
