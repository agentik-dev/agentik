---
adr: 11
title: The digest lint after the move
status: accepted
area: Lint
date: 2026-12-11
supersedes: 7
source: the owner's word, given in agentik-hq session 2026-12-11-5 and recorded in agentik-hq decisions/answered.md, questions 126 to 128
---
# ADR 11: The digest lint after the move

## Context
ADR 7 names the log lines whose digest counts: an `accept` or `reject` line, a `convert` line after an import, or the one `release` line. After stage C of hq design/56 no verb writes a `convert` or `release` line, but the seven ledgers moved at stage B hold them, and three converted ADRs (agentik-relay 11, agentik-observer 2 and 3) were never released, so their digest in force is still their `convert` line. ADR 7 stays true; this ADR says which lines a verb still writes. Options considered: keep ADR 7 as it is; reword it to name which digests only a moved ledger holds (chosen).

## Decision
`render --check` fails when an ADR named in `decisions/log.jsonl` is missing or its file's SHA-256 differs from its digest in force. The digest in force is the one from its `release` line where it has one. Otherwise it is the one from its `convert` line after an import, and otherwise the one from its `accept`, `reject` or `import` line. Only a ledger moved at stage B holds `convert` and `release` lines, and no verb writes either one now. A release line's carried status is still checked against the status before it.

## Consequences
The lint keeps reading `release` and `convert` lines, and those lines' digests still pass on every moved ledger. A citation of 7.1 resolves to this ADR.
