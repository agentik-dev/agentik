---
spec: 22
title: The pilot check authorizes retiring the legacy coordinators
status: accepted
area: Retirement
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 22: The pilot check authorizes retiring the legacy coordinators

## Statements
- 22.1 `agentik relay pilot status --check` MUST exit 3 while fewer than 10 packet-backed work items are complete.
- 22.2 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while the coordinator and triage share of model tokens is above 20%.
- 22.3 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while the review and retry share of model tokens is above 35%.
- 22.4 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while the first-review and holdout block rate is above 35%.
- 22.5 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while a statement in force of the Go relay's spec records 1 to 16 has no recorded disposition.
- 22.6 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while a process of the Go relay, `session unattended`, the runner's streamed service or the scribe agent is live.
- 22.7 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while a search of the active tree finds a caller of the Go relay, `session unattended`, the runner's streamed service or the scribe agent.
