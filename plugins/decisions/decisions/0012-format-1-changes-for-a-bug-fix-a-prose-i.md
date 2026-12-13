---
adr: 12
title: Format 1 changes for fixes, imports and removals
status: accepted
area: Ledger format
date: 2026-12-11
supersedes: 9
source: the owner's word, given in agentik-hq session 2026-12-11-5 and recorded in agentik-hq decisions/answered.md, questions 126 to 128
---
# ADR 12: Format 1 changes for fixes, imports and removals

## Context
ADR 9 allows a format-1 change only for a bug that a test reproduces, or for `migrate`'s import of each entry as an ADR in prose. Stage C of hq design/56 removes `trace`, `milestone`, `convert`, `statements` and the flags `new --statement`, `new --retires` and `new --area` from the tool. On a ledger without `format: 2` each of these only refused, with a sentence naming format 2. Once they leave the parser, the parser refuses them instead, with the same exit code 2 and different words. Under ADR 9 that change in wording is barred. Options considered: keep each refusal sentence for format 1 alone; let a verb or flag removed from the tool leave format 1 too (chosen).

## Decision
A verb's behaviour on a ledger without `format: 2` changes only to fix a bug that a test reproduces on the code before the fix, so that `migrate` imports each entry as an ADR in prose, or because the verb or flag leaves the tool for every ledger. Other new behaviour on format 1 stays barred.

## Consequences
A format-1 ledger loses only the refusal sentences of the removed verbs and flags; each is still refused with exit 2. A citation of 9.1 resolves to this ADR.
