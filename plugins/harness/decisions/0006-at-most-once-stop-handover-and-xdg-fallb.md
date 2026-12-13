---
adr: 6
title: At-most-once Stop handover and XDG fallback for interactive tabs
status: accepted
area: Architecture
date: 2026-12-06
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 6: At-most-once Stop handover and XDG fallback for interactive tabs

## Context
(2026-12-06; the owner's answer to decision 6, owner answer in sitting 2026-12-05-3 (design/46 choice 1))

A conversation at `RESPAWN` must hand over once without the owner's hand, and a model that skips the handover must not loop. Evidence: `_handle_stop` in `hooks.py` applies `evaluate_stop_handover`, takes the exclusive `handover.latch` file and sets `handover_state` to `requested` inside the meter lock before it returns `continue`; `build_handover_instruction` names the charter from `resolve_handover_target` or the out-of-tree `handover.md` in `session_dir` (`$XDG_STATE_HOME/agentik-harness/sessions/<cid>/`, with `~/.local/state` when `XDG_STATE_HOME` is unset); `build_handover_prompt` in `conversations_client.py` writes the two successor prompts. The hook writes no handover itself: the handover turn does. `context.auto_handover_interactive` and `context.auto_handover_unattended` set to false opt out.

## Decision
When a non-swarm Antigravity turn ends idle at RESPAWN (315,000 tokens), Stop triggers at most one latched handover turn that updates the sitting charter when present or writes an out-of-tree handover file under XDG_STATE_HOME, spawning an orient-and-park successor for interactive tabs and an autonomous Next-act successor for unattended loops.

## Consequences
A contributor keeps the latch taken before `continue` is returned, so a crash or a skipped `respawn` never yields a second handover turn in one conversation.
