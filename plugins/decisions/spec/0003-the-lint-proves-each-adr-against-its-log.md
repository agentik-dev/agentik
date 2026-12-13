---
spec: 3
title: The lint proves each ADR against its logged digest
status: superseded
area: Lint
date: 2026-12-08
source: 2026-12-08, the owner's acceptance of the first batch
adr: 3
---
# Spec record 3: The lint proves each ADR against its logged digest

## Statements
- 3.1 `render --check` MUST exit 1 when an ADR named in `decisions/log.jsonl` is missing or its SHA-256 differs from the logged one.
