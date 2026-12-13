---
adr: 16
title: How a row and a night stop
status: accepted
area: The night
date: 2026-09-23
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 16: How a row and a night stop

## Context
(2026-09-23, 2026-09-25 and 2026-09-28, three entries merged 2026-09-29; portfolio entry 24 until 2026-10-17, moved under agentik-hq entry 4; amended 2026-09-29, the owner's word in the selector, given with entry 7)

A row stops before it overruns its context so that it lands the act in flight, the hard kill only catches a runaway, and the owner learns of stops and questions from the run's ledger rather than by being woken. Evidence: `RunRow` in `internal/night/run.go` writes the soft request (`hooks.SoftPath`) and the `soft` line at `SoftLine`, kills with `CeilingKill` at `HardCap` (SIGTERM, then SIGKILL after `KillGrace`), and writes the `Tune` record in the `exit` line; `night.Run` writes the `stop` line as the run ends and a `question` line when `OPEN-QUESTIONS.md` (`OpenQuestionsFile`) gains an open question in an orchestrated run; `agentik relay run` in `cmd/agentik-relay/main.go` always sends notices to the log (`LogNotify`) and adds `Ntfy` only with both `ntfy.url` and `ntfy.topic`. No code reads an auto-mode classifier's refusal: the first three sentences of the entry bind the orchestrator's conduct, and the queue's `base` key is how a dependent row takes a refused row's branch.

## Decision
A classifier refusal is final for the run. When the auto-mode classifier refuses an act, such as a merge, the orchestrator never retries or routes around it. The act becomes the owner's, and dependent rows chain from the refused row's branch as their base. The ceiling kill is for runaway tasks. A relay child is asked to stop at 90% of its row's context ceiling, so it lands the act in flight. The hard kill comes at 120% of the ceiling or later. Each exit records what would tune the kill; it is tuned from those records, never made more rigid. A night's stops and questions go to its log, and the owner reads them in the morning. An ntfy topic is optional, and the owner is not notified overnight (entry 7).

## Consequences
A contributor who changes `SoftLine`, `HardCap` or `KillGrace` reads the `tune` records of past exits first and never lowers `HardCap`; a new stop reason is written to the `stop` line, never only to a notice.
