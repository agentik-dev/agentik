---
spec: 2
title: Packets are written before their rows and copied in at act 0
status: accepted
area: Packets
date: 2026-09-24
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 2
---
# Spec record 2: Packets are written before their rows and copied in at act 0

## Statements
- 2.1 `queue.Validate` MUST report a problem for a build row whose `packet` key is empty or names a file that is missing from the repository.
- 2.2 `queue.Load` MUST refuse to read a row's `packet` path that is absolute or climbs out of the repository, with the problem `packet path leaves the repo`.
- 2.3 `queue.Validate` MUST report a problem for a row whose `id` is not the file stem of its `packet` path.
- 2.4 `internal/prompt/rules.txt` MUST tell the session, as act 0 before any other act, to copy a packet that lies outside the repository verbatim into `design/packets/<row>.md` and commit that file alone.
- 2.5 `internal/prompt/rules.txt` MUST tell the session that it is headless (`claude -p`) and that it ends when its turn ends.
- 2.6 The CONTEXT line (`contextFormat` in `internal/prompt/template.go`) MUST name the row's packet after `your packet:`.
- 2.7 `packet.Parse` MUST refuse a packet whose six numbered sections, titled as `packet.SectionTitles` lists, are missing, extra or out of order.
- 2.8 `packet.Parse` MUST refuse, for a packet id outside `legacy` and `spent`, an acceptance line that `packet.Unbounded` reports, such as one whose verb is off the acceptance `allowlist`.

## Coverage
- 2.1: A packet is written before its row runs, by the sitting that cuts it or by a helper agent that sitting spawns; no row gets a packet-writer sitting, since those sittings took 58 of run 13's 183 sittings and $261 of its $653.
- 2.2 to 2.3: The Go queue's `packet` lies inside the repository (relay-r1 §3), so the cutting sitting commits the packet at `design/packets/<row>.md` on main, with its queue row, before the night.
- 2.4: Act 0 comes before any other act: a packet that lies outside the repository is copied verbatim into `design/packets/<row>.md` and committed alone, so the history shows what each row was asked.
- 2.5 to 2.6: `internal/prompt/rules.txt` carries act 0 and the headless sentences, and the CONTEXT line names the packet.
- preference: A packet that needs the target repository's toolchain before it can be written keeps its packet-writer sitting.
- 2.7 to 2.8: Every packet follows relay-r1 §2, its writer's appended notes included: under 9,216 bytes, six sections, and acceptance on the allowlist.
