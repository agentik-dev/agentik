---
spec: 23
title: The state database runs in WAL mode
status: proposed
area: Operational state
date: 2026-12-16
---
# Spec record 23: The state database runs in WAL mode

## Statements
- 23.1 `state_db.open` MUST set `journal_mode` to WAL on a writable connection and raise `Unavailable` where SQLite answers another mode.
