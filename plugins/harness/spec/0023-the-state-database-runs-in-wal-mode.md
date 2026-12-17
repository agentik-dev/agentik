---
spec: 23
title: The state database runs in WAL mode
status: accepted
area: Operational state
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 23: The state database runs in WAL mode

## Statements
- 23.1 `state_db.open` MUST set `journal_mode` to WAL on a writable connection and raise `Unavailable` where SQLite answers another mode.
