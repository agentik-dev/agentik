---
adr: 1
title: A row may declare its packet copy-in skipped, and the gate then compares nothing
status: accepted
area: Packets
date: 2026-09-25
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 1: A row may declare its packet copy-in skipped, and the gate then compares nothing

## Context
(2026-09-25; the ar29-fixes-adv17 packet's §15 question, settled as a reversible choice by the portfolio's management sitting 2026-09-25-4 under the owner's fold-and-rewrite prompt, Part A, item 3)

The gate proves that the packet a row committed is the packet it was given, so a row cannot rewrite its own scope; a row whose packet must stay at its source (a review row whose prompt names a path the public hygiene scan refuses) needs a way out of that comparison. Evidence: `internal/gate/gate.go` (`Run`, the `packet-source` check, `PacketSource`, `packetDiffers`, `PacketDir`) and `cmd/agentik-relay/main.go`, where `agentik relay run` sets `Verify.CopyInSkipped` for an orchestrator row's session; no queue key sets it for a build row today.

## Decision
When a packets source is configured, the gate compares the packet committed under `design/packets/` against the source for every row, and a mismatch or a missing copy reads red. A row that leaves its packet at its source on purpose, as a review row does when its prompt names a path the public-hygiene scan refuses in this repository (the adv-16 precedent, dd8bd3f), declares the copy-in skipped in its queue row; for that row the gate runs no comparison and records the check as skipped. The field's name and its place in the queue schema are the builder's.

## Consequences
A contributor who adds a way for a build row to skip the comparison sets `Verify.CopyInSkipped` from it and keeps the `packet-source` check recorded as skipped, never as green.
