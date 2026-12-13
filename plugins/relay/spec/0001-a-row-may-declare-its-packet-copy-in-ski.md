---
spec: 1
title: A row may declare its packet copy-in skipped, and the gate then compares nothing
status: accepted
area: Packets
date: 2026-09-25
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 1
---
# Spec record 1: A row may declare its packet copy-in skipped, and the gate then compares nothing

## Statements
- 1.1 When the config key `packets` names a directory, `gate.Run` MUST read a build row red when its `design/packets/<id>.md` (`gate.PacketDir`) at the branch head is missing or differs byte for byte from the file `gate.PacketSource` finds for the row there.
- 1.2 `gate.Run` MUST record the `packet-source` check as skipped, and compare nothing, for a row whose `Verify.CopyInSkipped` is set or whose file the `packets` directory does not hold.
- 1.3 `agentik relay run` MUST set `Verify.CopyInSkipped` for the session of an orchestrator row (`queue.KindOrchestrator`).

## Coverage
- 1.1: When a packets source is configured, the gate compares the packet committed under `design/packets/` against the source for every row, and a mismatch or a missing copy reads red.
- 1.2 to 1.3: A row that leaves its packet at its source on purpose, as a review row does when its prompt names a path the public-hygiene scan refuses in this repository (the adv-16 precedent, dd8bd3f), declares the copy-in skipped in its queue row; for that row the gate runs no comparison and records the check as skipped.
- preference: The field's name and its place in the queue schema are the builder's.
