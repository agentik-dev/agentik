---
spec: 8
title: The observer's describe and doctor contracts
status: accepted
area: The shape
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 8: The observer's describe and doctor contracts

## Statements
- 8.1 `agentik-observer describe --json` and `agentik-observer doctor --json` MUST run on the Python standard library alone.
- 8.2 `agentik-observer doctor --json` MUST keep the root fact keys it printed before the describe contract.
- 8.3 `agentik-observer describe --json` MUST NOT print the table-only `spec` key.
- 8.4 `agentik-observer doctor` MUST grade an absent state folder whose nearest existing ancestor is writable `note`, outside the passed count.
