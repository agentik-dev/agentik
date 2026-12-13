---
spec: 12
title: Format 1 changes for fixes, imports and removals
status: accepted
area: Ledger format
date: 2026-12-11
source: 2026-12-11, the owner's yes to hq's F1 fix
adr: 12
---
# Spec record 12: Format 1 changes for fixes, imports and removals

## Statements
- 12.1 `agentik decisions` MUST NOT change any verb's behaviour on a ledger without `format: 2`, except to fix a bug that a test reproduces on the code before the fix, so that `migrate` imports each entry as an ADR in prose, or because the verb or flag leaves the tool for every ledger. (rewords 9.1)
