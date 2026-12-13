---
spec: 7
title: Notices keep quiet hours
status: accepted
area: The orchestrator row
date: 2026-09-29
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 7
---
# Spec record 7: Notices keep quiet hours

## Statements
- 7.1 `agentik relay run --orchestrate` MUST refuse to start when the config lacks `ntfy.url` or `ntfy.topic`, unless `--no-notify` is given (`orchestrateRefusalFor`).
- 7.2 With `--no-notify`, `agentik relay run` MUST send every notice only to the run's log through `effects.LogNotify`.

## Coverage
- context: Notices keep quiet hours, not nights: the config names a quiet window (the owner's is 21:00 to 07:00, America/Los_Angeles), and a notice raised inside it goes to the log only.
- context: When the window ends and the run is still going, one catch-up notice gives the count of those held, never their text; outside the window, an unattended run notifies as it goes, whatever the hour it started.
- 7.1 to 7.2: An orchestrated run refuses to start with no ntfy topic unless it is started with `--no-notify`, which keeps every notice of that run in its log.
