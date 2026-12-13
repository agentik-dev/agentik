---
spec: 14
title: A packet is a slice that fits one sitting
status: accepted
area: Packets
date: 2026-09-24
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 14
---
# Spec record 14: A packet is a slice that fits one sitting

## Statements
- 14.1 `packet.Parse` MUST refuse a packet of `Ceiling` (9216) bytes or more.
- 14.2 `packet.Parse` MUST refuse a packet whose header table lacks one of the rows of `Rows`, holds one out of order, or leaves one empty.
- 14.3 `packet.Parse` MUST refuse a packet whose `acceptance` row holds no item.
- 14.4 `LoadConfig` MUST refuse a `queue` path that leaves the repo.
- 14.5 `packetDiffers` MUST read a row's committed packet at `PacketDir` (`design/packets`), `<id>.md`, in the row's own tree.

## Coverage
- 14.1 to 14.3: A packet is a small, finishable slice with an acceptance table; about four acts fit one builder.
- 14.4 to 14.5: Each target repo is the home of its own queue and its own packets, as the Go relay is designed.
- context: The builder's copy-in at its first act, the skipped copy-in a row may declare, and the one packet-writer sitting left, for a packet that needs the target repo's toolchain first, are entries 2 and 1.
