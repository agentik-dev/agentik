---
adr: 10
title: At-most-once Stop handover with an interactive successor that executes its Next act
status: proposed
area: Architecture
date: 2026-12-16
supersedes: 6
---
# ADR 10: At-most-once Stop handover with an interactive successor that executes its Next act

## Context
ADR 6 gave an interactive tab an orient-and-park successor, whose first turn prints a readiness summary and waits for the owner with zero file edits. On 2026-12-16 a live `agy --auto-rotate` handover rotated in seconds and its successor printed its three-line summary and stopped, awaiting an instruction. Under rotation that park stops the very work the rotation exists to continue, so the interactive successor now executes the handover's `Next act` as the unattended one does, and keeps its summary and a pause on an owner's decision. ADR 6's evidence stands: `_handle_stop` in `hooks.py` takes the exclusive `handover.latch` file and sets `handover_state` to `requested` inside the meter lock before it returns `continue`, the hook writes no handover itself, and `context.auto_handover_interactive` and `context.auto_handover_unattended` set to false opt out.

## Decision
When a non-swarm Antigravity turn ends idle at RESPAWN (315,000 tokens), Stop triggers at most one latched handover turn that updates the sitting charter when present or writes an out-of-tree handover file under XDG_STATE_HOME, spawning for interactive tabs a successor that reads the handover, replies with a readiness summary and executes its Next act without waiting, pausing only where the handover names an owner's decision that blocks it, and an autonomous Next-act successor for unattended loops.

## Consequences
A contributor keeps the latch taken before `continue` is returned, so a crash or a skipped `respawn` never yields a second handover turn in one conversation.
An installed older version of the plugin keeps the orient-and-park prompt until the plugin is installed again.
