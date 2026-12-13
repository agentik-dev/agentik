---
spec: 7
title: The lint proves each ADR against the digest in force
status: superseded
area: Lint
date: 2026-12-10
source: 2026-12-09, the owner's yes to n263's rewording
adr: 7
---
# Spec record 7: The lint proves each ADR against the digest in force

## Statements
- 7.1 `render --check` MUST exit 1 when an ADR named in `decisions/log.jsonl` is missing or its SHA-256 differs from the digest of the newest log line that wrote its file. (rewords 3.1)
