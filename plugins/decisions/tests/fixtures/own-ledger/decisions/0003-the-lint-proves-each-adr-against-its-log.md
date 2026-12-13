---
adr: 3
title: The lint proves each ADR against its logged digest
status: superseded
area: Lint
date: 2026-12-08
source: 2026-12-08, the owner's acceptance of the first batch
---
# ADR 3: The lint proves each ADR against its logged digest

## Context
An accepted ADR is frozen: `decisions/log.jsonl` holds the SHA-256 of its file at acceptance, taken without the `status:` line (`design/d44-decision-records.md`, section 4, invariants I1 and I2). Without a check, an ADR edited, moved or deleted after acceptance would change what is in force with no logged event.

## Decision
- 3.1 `render --check` MUST exit 1 when an ADR named in `decisions/log.jsonl` is missing or its SHA-256 differs from the logged one.

## Consequences
`make check` runs `render --check`, so such an edit fails the repo's check. The lint does not see an edit that changes an ADR and its own log line together; git keeps what that removes.
