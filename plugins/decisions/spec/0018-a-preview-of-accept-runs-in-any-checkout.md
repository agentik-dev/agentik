---
spec: 18
title: A preview of accept runs in any checkout
status: accepted
area: Ledger format
date: 2026-12-17
source: the owner's ruling of 2026-12-17 on the W4.1 proofs (Q2): a preview writes nothing, so it runs in any checkout
---
# Spec record 18: A preview of accept runs in any checkout

## Statements
- 18.1 `agentik decisions accept` without `--preview` MUST refuse to run outside the main checkout. (rewords 14.2)
- 18.2 `agentik decisions accept --preview` MUST run in any checkout and write nothing there.
