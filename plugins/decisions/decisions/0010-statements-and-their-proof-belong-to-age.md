---
adr: 10
title: Statements and their proof belong to agentik-spec
status: accepted
area: Ledger format
date: 2026-12-11
supersedes: 2, 4
source: the owner's word, given in agentik-hq session 2026-12-11-5 and recorded in agentik-hq decisions/answered.md, questions 126 to 128
---
# ADR 10: Statements and their proof belong to agentik-spec

## Context
Stage B of hq design/56 moved every format-2 ledger's behaviour statements into agentik-spec's store and released each ledger, so every ADR's decision is prose and no ledger holds a statement in force (hq line db2c1bb608bc, 2026-12-11). Stage C removes from this tool what only statements used: the statement grammar, `convert`, `statements --export`, `release`, `trace`, `milestone` and their readers. ADR 2 describes what `accept` checks in a statement, and ADR 4 describes how `trace` reads acceptance tests; after stage C neither has anything left to describe. Options considered: keep the statement code for a ledger that has not moved (no such ledger exists); remove it and refuse a statement at the draft (chosen).

## Decision
This tool keeps choices in prose and nothing else. It writes no behaviour statement, reads no acceptance test and proves nothing. A draft whose decision holds a statement or an operation is refused by `accept`, `answer` and `reject`, and the refusal names `agentik spec propose`. The verbs `trace`, `milestone`, `convert`, `statements` and `release` and the flags `accept --except`, `new --statement`, `new --retires` and `log --milestone` are gone. The log of a ledger moved at stage B stays valid: its statement keys, `convert` lines and milestone lines are read past, never refused.

## Consequences
agentik-spec holds the statement grammar and the proof alone. A citation of 2.1, 2.2, 4.1 or 4.2 resolves to this ADR. The packets of stage C name each caller of a removed verb outside this repo.
