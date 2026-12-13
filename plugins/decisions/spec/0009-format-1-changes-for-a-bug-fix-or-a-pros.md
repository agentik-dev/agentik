---
spec: 9
title: Format 1 changes for a bug fix or a prose import
status: superseded
area: Ledger format
date: 2026-12-10
source: 2026-12-10, the owner's yes to the draft
adr: 9
---
# Spec record 9: Format 1 changes for a bug fix or a prose import

## Statements
- 9.1 `agentik decisions` MUST NOT change any verb's behaviour on a ledger without `format: 2`, except to fix a bug that a test reproduces on the code before the fix, or so that `migrate` imports each entry as an ADR in prose. (rewords 8.1)
