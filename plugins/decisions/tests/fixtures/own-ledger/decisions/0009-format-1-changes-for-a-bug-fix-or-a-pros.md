---
adr: 9
title: Format 1 changes for a bug fix or a prose import
status: accepted
area: Ledger format
date: 2026-12-10
source: 2026-12-10, the owner's yes to the draft
---
# ADR 9: Format 1 changes for a bug fix or a prose import

## Context
8.1 bars new behaviour on a ledger without `format: 2`, so `migrate --import`, which reads a format-1 ledger, must keep writing each entry as ADR N with statement `N.0`. hq design/56 moves statements to agentik-spec; its stage A makes an ADR's `## Decision` prose, and an import that writes `N.0` would write statements the move takes out again. The suite's remaining imports wait for stage A for that reason (design/56 section 6). Options considered: keep 8.1, so imports keep writing `N.0`; let `migrate` write prose ADRs as the one new behaviour on format 1 (chosen, hq line d17ad2135c28, from the owner's answers to hq questions 119 and 120). Other new behaviour on format 1 stays barred.

## Decision
- 9.1 `agentik decisions` MUST NOT change any verb's behaviour on a ledger without `format: 2`, except to fix a bug that a test reproduces on the code before the fix, or so that `migrate` imports each entry as an ADR in prose. (rewords 8.1)

## Consequences
A citation of 8.1 resolves to 9.1, and ADR 8 leaves force with its one statement. Stage A's packet for `migrate` may change what `--plan` and `--import` print and write on a format-1 ledger.
