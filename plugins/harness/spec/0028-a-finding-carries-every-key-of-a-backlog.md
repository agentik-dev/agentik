---
spec: 28
title: A finding carries every key of a backlog item
status: accepted
area: Operational state
date: 2026-12-17
source: the owner's ruling of 2026-12-17 on update 20 Q3 and Q4 (history/sessions/ANSWER-2026-12-17-update-21-rulings.md item 4): the doctor's groups follow the installed plugins, and a finding's keys include a backlog item's
---
# Spec record 28: A finding carries every key of a backlog item

## Statements
- 28.1 `agentik findings list --json` MUST print each finding with every key that `agentik decisions backlog --json` prints for an item, and may print more. (rewords 17.15)
