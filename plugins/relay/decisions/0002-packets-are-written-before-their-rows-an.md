---
adr: 2
title: Packets are written before their rows and copied in at act 0
status: accepted
area: Packets
date: 2026-09-24
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 2: Packets are written before their rows and copied in at act 0

## Context
(2026-09-24, run 13, the owner's option A on the orchestrator's cost read; rows standin-13 and ar26-packet-rule, whose act 0 found the verbatim copy did not parse; folded 2026-09-28 from record 0001, which left with the `decisions/` directory; amended 2026-09-28, the example-mac stand-in's retirement, example-mac DECISIONS.md entry 5 as amended by the owner's answer 5 of 2026-09-28: the helper's batches into example-mac `relay/prompts/` and the byte-for-byte parity with the stand-in's RULES lapse, charter example-mac 2026-09-28-6)

A separate session that only writes a packet cost almost a third of one run, and a packet outside the repository left no record of what a row was asked, so the packet is written first and lives in the repository. Evidence: `internal/queue/queue.go` (`Load`, `Validate`), `internal/prompt/rules.txt`, `internal/prompt/template.go` (`contextFormat`) and `internal/packet/packet.go` (`Parse`, `Ceiling`, `SectionTitles`, `Unbounded`, `allowlist`).

## Decision
A packet is written before its row runs, by the sitting that cuts it or by a helper agent that sitting spawns; no row gets a packet-writer sitting, since those sittings took 58 of run 13's 183 sittings and $261 of its $653. The Go queue's `packet` lies inside the repository (relay-r1 §3), so the cutting sitting commits the packet at `design/packets/<row>.md` on main, with its queue row, before the night. Act 0 comes before any other act: a packet that lies outside the repository is copied verbatim into `design/packets/<row>.md` and committed alone, so the history shows what each row was asked. `internal/prompt/rules.txt` carries act 0 and the headless sentences, and the CONTEXT line names the packet. A packet that needs the target repository's toolchain before it can be written keeps its packet-writer sitting. Every packet follows relay-r1 §2, its writer's appended notes included: under 9,216 bytes, six sections, and acceptance on the allowlist.

## Consequences
A contributor cuts each row's packet and commits it at `design/packets/<row>.md` with its queue row before a run, inside the byte ceiling and the six sections, with acceptance lines on the allowlist.
