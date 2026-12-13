---
spec: 13
title: A gate job's result follows the chain
status: accepted
area: The gate
date: 2026-11-22
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 13
---
# Spec record 13: A gate job's result follows the chain

## Statements
- 13.1 `gate.enqueue` MUST write each entry's `chain` key from `gate.chain_for`, for every verb that queues a gate job.
- 13.2 `gate.chain_for` MUST return the chain that `CLAUDE_SESSION_CHAIN` names when the caller is that chain's main session or its helper and, where the chain's home holds `sitting.json`, is the session that file names.
- 13.3 `gate.inbox_write` MUST write the result line of an entry with a `chain` to the chain's inbox, `gate.chain_inbox`, and never to a session's.
- 13.4 `gate.chain_taker` MUST give a chain's inbox to the session its `sitting.json` names, or with no `sitting.json` to a main-thread session of the chain that is no helper and no `claude -p` or SDK child.
- 13.5 `gate.inbox_take` MUST leave each chain line in place for the chain's next session, after showing it once, when `gate.sitting_closed` holds for the session.
- 13.6 `gate.chain_for` MUST return None for a caller outside a chain or under `--session`, so `gate.inbox_write` writes the result line to the caller's own inbox.
- 13.7 `Chain._ready` MUST NOT wait for any gate job before a respawn starts.
- 13.8 `Chain._ready` MUST stop holding a restart for a helper once `Chain._past_ceiling` holds, at the first confirmed mark plus the `respawn.hold_max` guard, 1800 seconds in the shipped `profiles.yaml` defaults.

## Coverage
- 13.1 to 13.2: A job queued by a chain's sitting or by its helper, through any verb, is addressed to the chain.
- 13.3 to 13.5: Its line is taken by a sitting of that chain that has not closed, so a result that lands at or after a close reaches the successor.
- 13.6: A job queued outside a chain is addressed to the session that queued it.
- 13.7: A respawn never waits for a gate job.
- 13.8: A helper's own wait on one holds a restart no longer than the ceiling.
