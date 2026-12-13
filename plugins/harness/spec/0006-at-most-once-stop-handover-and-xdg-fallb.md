---
spec: 6
title: At-most-once Stop handover and XDG fallback for interactive tabs
status: accepted
area: Architecture
date: 2026-12-06
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 6
---
# Spec record 6: At-most-once Stop handover and XDG fallback for interactive tabs

## Statements
- 6.1 `_handle_stop` MUST return `continue` at most once per conversation, latched by the exclusive file `handover.latch` in its `session_dir`.
- 6.2 `evaluate_stop_handover` MUST NOT fire unless the turn ended with `terminationReason` `NO_TOOL_CALL`, no `error`, `fullyIdle` true and no running subagent.
- 6.3 For a conversation that is not a `/swarm` coordinator, `evaluate_stop_handover` MUST NOT fire below `context.respawn_pct` of the ceiling, 0.90 (315,000 tokens) when unset.
- 6.4 `build_handover_instruction` MUST tell the handover turn to update the charter that `resolve_handover_target` found, or with none to write `handover.md` in the conversation's `session_dir`.
- 6.5 `build_handover_prompt` MUST give an `interactive` successor the orient-and-park prompt, which replies with a readiness summary and waits for the owner with zero file edits.
- 6.6 `build_handover_prompt` MUST give an `unattended` successor a prompt that reads the handover and executes its `Next act`.

## Coverage
- 6.1 to 6.6: When a non-swarm Antigravity turn ends idle at RESPAWN (315,000 tokens), Stop triggers at most one latched handover turn that updates the sitting charter when present or writes an out-of-tree handover file under XDG_STATE_HOME, spawning an orient-and-park successor for interactive tabs and an autonomous Next-act successor for unattended loops.
