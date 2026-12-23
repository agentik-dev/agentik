---
spec: 11
title: A lease row excludes two writers from one main checkout
status: accepted
area: Checkout leases
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 11: A lease row excludes two writers from one main checkout

## Statements
- 11.1 `state_db` MUST key a `checkout_leases` row by the realpath of the git common checkout of the path it is given.
- 11.2 `state_db` MUST open `state.db` with a busy timeout of 1500 milliseconds.
- 11.3 A hook of the suite MUST NOT open `state.db`.
- 11.4 `agentik lease run` MUST wrap each commit, gate landing, gate publish and service run that writes a main checkout, holding the checkout's lease while it writes.
- 11.5 `agentik lease` MUST offer the verbs `run` and `status` alone, with no verb that takes or releases a lease by itself.
- 11.6 `agentik lease run` MUST NOT print a worktree remediation line when it refuses a busy checkout.
- 11.7 `agentik lease run` MUST export its lease token into the environment of the child it runs.
- 11.8 `agentik lease run` MUST renew its row's heartbeat and expiry every third of the lease's time-to-live while its child runs.
- 11.9 `agentik lease run` MUST delete on exit only the row whose checkout realpath and token digest match its own.
- 11.10 `state_db` MUST reclaim a stale lease row only inside a writer that takes a lease, and only when the row has expired or its process is missing under the same boot identifier, the Linux kernel boot id or the macOS boot session id.
- 11.11 `state_db` MUST treat a lease holder whose process probe fails with a permission error as live.
