---
adr: 16
title: A sitting is told its room at each launch
status: accepted
area: The helpers
date: 2026-11-22
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 16: A sitting is told its room at each launch

## Context
(2026-11-22; the owner's answer to decision 16, the owner's word, given in the coordinating sitting's ask of 2026-11-22)

A main session that starts a helper without counting what the helpers already out will cost at their hand-backs passes its checkpoint before it can bring its charter current, so each launch is told its room first. The share counted as used is the larger of the meter's context and turn shares, not the context share alone. Evidence: `told_parts`, `_reading`, `room`, `verdict` and `HELD` in `room.py`; `_told`, `_held` and `pre_tool_use` in `hooks.py`; `launch` under `defaults` in `profiles.yaml`.

## Decision
In a session whose profile asks the sitting discipline, before a helper starts, the plugin says how many points of context are left to the checkpoint once every helper out has handed back, and whether the new helper fits. It refuses only under the posture `deny`.

## Consequences
A contributor who changes how a helper's run or hand-back is counted changes `room.py` and the `launch` keys together, and a launch is refused for room only under `deny`; every other posture is told and passes.
