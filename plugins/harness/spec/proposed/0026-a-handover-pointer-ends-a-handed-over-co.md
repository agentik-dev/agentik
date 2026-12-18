---
spec: 26
title: A handover pointer ends a handed-over conversation's wakeups while its successor lives
status: proposed
area: Architecture
date: 2026-12-16
---
# Spec record 26: A handover pointer ends a handed-over conversation's wakeups while its successor lives

## Statements
- 26.1 `_handle_session_or_pre_invocation` MUST end a scheduled or system wakeup at `invocationNum` 0 of a handed-over conversation while the successor's recorded process is alive, even before a successor turn attaches, a swarm board message and a system message created before the handover excepted.
