---
spec: 3
title: Two repos at once
status: accepted
area: The orchestrator row
date: 2026-09-29
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 3
---
# Spec record 3: Two repos at once

## Statements
- 3.1 `queue.Validate` MUST report a problem for a second orchestrator row in one queue (`orchestratorQueueProblems`).
- 3.2 `night.PidFile` MUST refuse with `NestedError` while another process holds the account's lock port (`LockPort`: `LockPortBase` 20000 plus the uid modulo `LockPortSpan` 10000).

## Coverage
- 3.1: One orchestrated night serves one repo.
- 3.2: The account's lock allows one relay at a time, so while one repo's orchestrator runs as a night, any other repo's orchestrator stays attended.
