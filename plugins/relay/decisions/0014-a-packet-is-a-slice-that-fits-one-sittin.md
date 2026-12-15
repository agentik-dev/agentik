---
adr: 14
title: A packet is a slice that fits one sitting
status: superseded
area: Packets
date: 2026-09-24
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 14: A packet is a slice that fits one sitting

## Context
(2026-09-24; portfolio entry 22 from 2026-09-29 until 2026-10-17, its relay share moved under agentik-hq entry 4, its helpers clause merged into a private ledger's entry 9)

A packet is sized so that one builder finishes it in one session and a reader can check it by its acceptance table. The code bounds its bytes and its shape but counts no acts: `Parse` in `internal/packet/packet.go` refuses a packet at or over `Ceiling` bytes, a header table without the rows of `Rows` in order or with one empty, and an `acceptance` row with no item; `LoadConfig` in `internal/effects/config.go` keeps the queue's path (`DefaultQueue`, `relay/queue.yaml`) under the repo; `packetDiffers` in `internal/gate/gate.go` reads a row's packet at `PacketDir`/<id>.md in the row's own tree.

## Decision
A packet is a small, finishable slice with an acceptance table; about four acts fit one builder. Each target repo is the home of its own queue and its own packets, as the Go relay is designed. The builder's copy-in at its first act, the skipped copy-in a row may declare, and the one packet-writer sitting left, for a packet that needs the target repo's toolchain first, are entries 2 and 1.

## Consequences
A contributor writes each packet under `Ceiling` bytes with its full header table, in the target repo, and splits a larger slice into rows; how many acts a packet holds is the author's judgment, since no code counts them.
