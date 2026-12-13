---
spec: 4
title: What the observer is at rest
status: accepted
area: The shape
date: 2026-10-16
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 4
---
# Spec record 4: What the observer is at rest

## Statements
- 4.1 `agentik-observer watch` MUST run in the foreground, reading and redrawing every `--every` seconds until Ctrl-C ends it with exit 0.
- 4.2 `agentik-observer watch` MUST append a session line to the record for each live session whose verdict changed since its previous read.
- 4.3 The plugin command `/observer:report` MUST run `agentik-observer report` and relay its output verbatim.
- 4.4 `guard.run` MUST refuse to start `claude`.
- 4.5 `agentik-observer` MUST NOT start a process that outlives the command that started it, such as a launchd job or a cron entry.
- 4.6 `plugin/skills/observer/SKILL.md` MUST tell a session never to run the report on a loop of its own.

## Coverage
- 4.1 to 4.3: Between the owner's looks the observer runs as `agentik observer watch`, a foreground process in a terminal or tmux window of the owner's: it redraws `status` every N seconds and appends to the record when a verdict changes, and a report is on demand through `/observer:report`.
- 4.4 to 4.5: No model turn, no daemon, nothing installed in a session.
- 4.6: A band above every session's prompt and a scheduled job stay r2 candidates in NICE_TO_HAVE.md; a Claude loop session is ruled out.
