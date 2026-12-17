---
spec: 17
title: The Python relay's status reads the checkout leases for a deployment runner
status: accepted
area: Status for callers
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 17: The Python relay's status reads the checkout leases for a deployment runner

## Statements
- 17.1 `agentik relay status --json` MUST read the legacy night status and the checkout leases of `state.db` with no write transaction.
- 17.2 `agentik relay status --json` MUST find the checkout of its working directory whether it runs at the checkout's root, in a subdirectory, or in a parent tree whose one-level child symbolic links name the checkout.
- 17.3 `agentik relay status --json` MUST exit 0 with the state `running` and the probed checkout's root, as a lexical same-place check reads it, when another holder's lease on that checkout is active.
- 17.4 `agentik relay status --json` MUST exit 0 with empty `night`, `state` and `root` strings when no lease on the checkout is active or the active one carries the caller's lease token.
- 17.5 `agentik relay status --json` MUST exit 3 with relay-run JSON whose status is `unknown` and whose reason is a busy database, and write 0 bytes to stderr, when its 1500-millisecond busy timeout expires.
