---
spec: 19
title: A direct accept or repair takes all three terminal checks
status: accepted
area: Batch acceptance
date: 2026-12-17
source: the owner's ruling of 2026-12-17 on update 20 Q1 (history/sessions/ANSWER-2026-12-17-update-21-rulings.md item 4): a direct run takes eg5's check 3, so a multiplexer, screen or an editor's terminal panel is refused
---
# Spec record 19: A direct accept or repair takes all three terminal checks

## Statements
- 19.1 `agentik decisions accept` and `agentik decisions render --repair` MUST refuse, before they prompt, a terminal that is not a person's terminal session, a terminal multiplexer, `screen` or an editor's terminal panel among them, even when no agent process is attached to it. (replaces 15.12)
