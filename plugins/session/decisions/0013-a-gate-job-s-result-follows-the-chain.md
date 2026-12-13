---
adr: 13
title: A gate job's result follows the chain
status: accepted
area: The gate
date: 2026-11-22
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 13: A gate job's result follows the chain

## Context
(2026-11-22; amended 2026-11-26, the owner's answer to decision 19, the owner's answer to hq question 83, given in hq sitting 2026-11-25-1's one batch)

A session that closes while its check runs would lose the result, so the result goes to the chain and the chain's next session reads it; a respawn that waited for a job would hold the chain for the length of a check. The addressing is the gate's alone: the vendored runner core under `plugin/lib/agentik_runner/` holds none of it, and the function that picks the session a result line reaches is `gate.chain_taker`. Evidence: `chain_for`, `sitting_of`, `chain_inbox`, `chain_taker`, `sitting_closed`, `enqueue`, `_finish`, `inbox_write` and `inbox_take` in `plugin/lib/claude_session/gate.py`; `Chain._ready`, `Chain._until`, `Chain._past_ceiling` and `HOLD_MAX` in `plugin/lib/claude_session/chain.py`; `respawn.hold_max` in the shipped `profiles.yaml` defaults.

## Decision
A job queued by a chain's sitting or by its helper, through any verb, is addressed to the chain. Its line is taken by a sitting of that chain that has not closed, so a result that lands at or after a close reaches the successor. A job queued outside a chain is addressed to the session that queued it. A respawn never waits for a gate job. A helper's own wait on one holds a restart no longer than the ceiling.

## Consequences
A contributor who adds a verb that queues a gate job queues it through `gate.enqueue`, and keeps every gate wait out of the launcher's respawn path.
