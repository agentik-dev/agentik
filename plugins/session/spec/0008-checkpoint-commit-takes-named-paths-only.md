---
spec: 8
title: checkpoint --commit takes named paths only
status: accepted
area: The verbs that write
date: 2026-11-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 8
---
# Spec record 8: checkpoint --commit takes named paths only

## Statements
- 8.1 `agentik session checkpoint --commit <paths...>` MUST commit only the paths named on its line, through `git commit --only -- <paths>`.
- 8.2 `agentik session checkpoint --commit` with no path MUST exit 2 and print the form `CHECKPOINT_FORM`.
- 8.3 `agentik session checkpoint` MUST NOT take a flag that commits every tracked file.

## Coverage
- 8.1: `agentik session checkpoint --commit` commits the paths named on its line and nothing else.
- 8.2: With no path it refuses with exit 2 and names the form.
- 8.3: No flag brings back the sweep of every tracked file, because several sittings write in one checkout and a sweep commits another's files.
