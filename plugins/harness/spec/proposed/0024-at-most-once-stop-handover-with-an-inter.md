---
spec: 24
title: At-most-once Stop handover with an interactive successor that executes its Next act
status: proposed
area: Architecture
date: 2026-12-16
adr: 10
---
# Spec record 24: At-most-once Stop handover with an interactive successor that executes its Next act

## Statements
- 24.1 `build_handover_prompt` MUST give an `interactive` successor a prompt that reads the handover, replies with a readiness summary and executes its `Next act` without waiting, pausing only where the handover names an owner's decision that blocks it. (rewords 6.5)
