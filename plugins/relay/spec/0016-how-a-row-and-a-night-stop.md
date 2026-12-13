---
spec: 16
title: How a row and a night stop
status: accepted
area: The night
date: 2026-09-23
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 16
---
# Spec record 16: How a row and a night stop

## Statements
- 16.1 `RunRow` MUST write the soft request at `hooks.SoftPath` and a `soft` line once the child's context reaches `SoftLine` (0.9) of the row's context ceiling.
- 16.2 `RunRow` MUST kill the child with the reason `CeilingKill` once its context reaches `HardCap` (1.2) of the row's context ceiling.
- 16.3 `RunRow` MUST send SIGTERM when it kills a child and SIGKILL only if the child has not exited `KillGrace` (30 seconds) later.
- 16.4 `RunRow` MUST write in each `exit` line a `tune` record holding `soft_turn`, `commit_turn`, `context_exit` and `killed`.
- 16.5 `night.Run` MUST write a `stop` line holding the run's `reason` and `detail` to the run's ledger when the run ends without an internal error.
- 16.6 `agentik relay run` MUST send notices to `ntfy` only when the config names both `ntfy.url` and `ntfy.topic` and `--no-notify` is absent.

## Coverage
- preference: A classifier refusal is final for the run.
- preference: When the auto-mode classifier refuses an act, such as a merge, the orchestrator never retries or routes around it.
- preference: The act becomes the owner's, and dependent rows chain from the refused row's branch as their base.
- context: The ceiling kill is for runaway tasks.
- 16.1: A relay child is asked to stop at 90% of its row's context ceiling, so it lands the act in flight.
- 16.2 to 16.3: The hard kill comes at 120% of the ceiling or later.
- 16.4: Each exit records what would tune the kill; it is tuned from those records, never made more rigid.
- 16.5: A night's stops and questions go to its log, and the owner reads them in the morning.
- 16.6: An ntfy topic is optional, and the owner is not notified overnight (entry 7).
