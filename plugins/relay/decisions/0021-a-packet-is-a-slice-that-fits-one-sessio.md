---
adr: 21
title: A packet is a slice that fits one session
status: accepted
area: Packets
date: 2026-12-15
supersedes: 14
source: Owner rulings on update 7 (ANSWER-2026-12-15-update-7-rulings), item 3
---
# ADR 21: A packet is a slice that fits one session

## Context
Relay ADR 14 says: "Each target repo is the home of its own queue and its own packets, as the Go relay is designed." Since Step 1 of the suite's consolidation (hq ADR 135) twelve components share this repository. The relay reads the queue at `relay/queue.yaml` under the repository's top (`DefaultQueue` in `internal/effects/config.go`) and a row's packet at `PacketDir/<id>.md` in the row's own tree (`packetDiffers` in `internal/gate/gate.go`), so one queue and one packet folder at the top serve every component. Neither exists at the import. The root's scoped check (`scripts/check-affected`) selects every component's check for a change to a root path outside its inert list (`README.md`, `LICENSE`, `.gitignore`). The sizing rule holds as built: `Parse` in `internal/packet/packet.go` refuses a packet at or over `Ceiling` bytes or with an incomplete header table, and no code counts acts.

Where do the queue and the packets of a component of this repository live?

- **One queue and one packet folder at the repository's top (Recommended).** It matches the code, and Step 1 changes no behaviour (hq ADR 135).
- **One queue and one packet folder per component.** It needs a change to `LoadConfig` and the gate's packet path, a behaviour change that Step 1 does not permit.

## Decision
A packet is a small, finishable slice with an acceptance table; about four acts fit one builder. A target repository keeps one queue and one packet folder at its top; in this repository they serve every component, and a commit to either selects every component's check. The builder's copy-in at its first act, the skipped copy-in a row may declare, and the one packet-writer session left, for a packet that needs the target repository's toolchain first, are relay ADRs 2 and 1.

## Consequences
- A contributor writes each packet under `Ceiling` bytes with its full header table, at the target repository's top, and splits a larger slice into rows; how many acts a packet holds is the author's judgment.
- A packet or queue commit in this repository runs every component's check.
- This ADR holds while either driver reads packets (hq ADR 14); the batch of Step 4, whose pilot's sign-off comes before either driver is deleted (hq ADR 137), rules it again.
