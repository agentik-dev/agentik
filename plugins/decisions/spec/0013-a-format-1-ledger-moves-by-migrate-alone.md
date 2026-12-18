---
spec: 13
title: A format-1 ledger moves by migrate alone
status: accepted
area: Ledger format
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 13: A format-1 ledger moves by migrate alone

## Statements
- 13.1 `agentik decisions migrate` MUST move a format-1 ledger by its own `--plan` and `--import` steps, starting no other program to do it.
