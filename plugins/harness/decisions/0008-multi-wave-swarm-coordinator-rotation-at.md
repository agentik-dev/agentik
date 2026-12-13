---
adr: 8
title: Multi-wave /swarm coordinator rotation at wave boundaries
status: accepted
area: Architecture
date: 2026-12-06
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 8: Multi-wave /swarm coordinator rotation at wave boundaries

## Context
(2026-12-06; the owner's answer to decision 8, owner answer in sitting 2026-12-05-3 (design/46 choice 3))

A `/swarm` coordinator that hands over while its workers run would orphan them, so it rotates at a wave boundary, and a hard drain cap bounds how long live workers can hold it. Evidence: `_ctx_thresholds` in `hooks.py` reads `context.swarm_wave_cutoff_pct` (default 0.70, 245,000 tokens of the 350000 ceiling) and `context.swarm_drain_ceiling_tokens` (default 450000); `evaluate_stop_handover` returns `swarm-active`, `wave-boundary` or `drain-cap`; `_guard_swarm_call` denies a `swarm` `add` past either mark unless `AGENTIK_ALLOW_SWARM_WAVE=1`; `_swarm_notices` tells the coordinator to land the active wave; `build_handover_instruction` asks for `wave-state.json` and `respawn --state`.

## Decision
While /swarm workers are active, Stop suppresses handover under a 450,000-token drain cap so live workers are never orphaned; past 245,000 tokens (70%), the coordinator finishes landing and closing the active wave, records wave state and charter, and spawns a fresh coordinator conversation for the next wave without compacting.

## Consequences
A contributor who changes the swarm flow keeps the guard, the notices and the Stop predicates on the same two marks, so a coordinator is never told to rotate where Stop would refuse it.
