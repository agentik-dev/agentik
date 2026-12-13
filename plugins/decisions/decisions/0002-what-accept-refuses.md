---
adr: 2
title: What accept refuses
status: superseded
area: Acceptance
date: 2026-12-08
source: 2026-12-08, the owner's acceptance of the first batch
---
# ADR 2: What accept refuses

## Context
A statement is the unit a session cites and an acceptance test proves (`design/d44-decision-records.md`, section 3). The log replays to the live view only if each removal names a statement in force (invariant I4, section 4), and a statement with no RFC 2119 keyword, or with two, cannot be read as one requirement. Options considered: warn and record; refuse (chosen), since an accepted ADR is frozen and a bad line could then be repaired only by another ADR.

## Decision
`accept` refuses an ADR that removes a statement not in force, and a statement that holds no RFC 2119 keyword or more than one. An accepted ADR is frozen, so a bad line refused at acceptance does not have to be repaired by another ADR.

## Consequences
A refused batch writes nothing; the draft is corrected in `decisions/proposed/` and accepted again. The check cannot decide that a sentence is precise: the owner's reading of the batch does that.
