---
spec: 14
title: A handover pointer ends a handed-over conversation's wakeups while its successor lives
status: proposed
area: Architecture
date: 2026-12-16
---
# Spec record 14: A handover pointer ends a handed-over conversation's wakeups while its successor lives

## Statements
- 14.1 `_handle_session_or_pre_invocation` MUST end a scheduled or system wakeup at `invocationNum` 0 of a handed-over conversation while the successor's recorded process is alive, even before a successor turn attaches, a swarm board message and a system message created before the handover excepted.
- 14.2 `_handle_session_or_pre_invocation` MUST NOT end a wakeup of a handed-over conversation whose successor's recorded process is gone, as `_successor_gone` reads it.
- 14.3 `_handle_session_or_pre_invocation` MUST NOT end a turn whose `invocationNum` is above 0.
- 14.4 `_recorded_pid` MUST take a successor process id only where `type(pid) is int and 1 < pid < 2**31` holds.
- 14.5 `_successor_gone` MUST catch `OverflowError` and `OSError` from its process probe, so that the hook never exits 1 on them.
- 14.6 `_handle_session_or_pre_invocation` MUST show a notice naming the successor on a turn a person starts in a handed-over conversation.
- 14.7 `agentik-harness` MUST NOT let a timer turn the scheduled wakeups of a handed-over conversation back on while its pointer stands.
- 14.8 `agentik-harness respawn` MUST write a UTC `created_at` on the handover pointer it records.
- 14.9 The handover pointer's `created_at` MUST be read only to show the notice that its successor has been unattached for more than 15 minutes.
- 14.10 `statusline` MUST show a notice when a handover pointer's successor has been unattached for more than 15 minutes after its `created_at`.
- 14.11 `agentik harness handover clear` MUST remove an abandoned handover pointer.
- 14.12 `handle_hook_event` MUST NOT remove or change a handover pointer on any hook event.
- 14.13 `band` MUST pace a login to the 7-day ceiling with no weekly reserve floor such as `reserve_7d`.
- 14.14 `band` MUST take a login's pacing window from that login's window mode, `five_hour` or `none`.
- 14.15 The swarm worker records of `_record_swarm_call` MUST expire once a worker's process is gone and its heartbeat is older than its time-to-live.
- 14.16 `agy_banner` MUST suppress a busy resume only for the conversation whose turn is running.
