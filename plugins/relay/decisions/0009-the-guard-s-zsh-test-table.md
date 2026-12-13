---
adr: 9
title: The guard's zsh test table
status: accepted
area: The guards
date: 2026-10-10
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 9: The guard's zsh test table

## Context
(2026-10-10; the owner's answer to decision 9, the owner's word in the observer session, 2026-10-10 15:37)

The tree reader stays live while the owner's zsh table is unwritten, since a helper that composes those lines is stopped by Claude Code's safety check; the hand-written reader is deleted only once the table exists. No such table file exists in `internal/hooks/` today, and the zsh precommand modifiers the design record lists as holes (`noglob`, `nocorrect`, `repeat`) are named nowhere in `internal/hooks/guards.go` or `internal/hooks/treereader.go`. Evidence: `segments` and `handSegments` in `internal/hooks/guards.go`.

## Decision
The owner writes the table of about twenty zsh-only spellings, each shown read or denied, in one test file and at a time of the owner's choosing; no helper writes it, because Claude Code's safety check stops a helper that composes those lines. The tree reader (AR46, merged at 98f488c) stays live meanwhile, and the table stays an open risk in design/guard-parser-r1.md. Packet 3, which deletes the hand-written reader, waits for the table.

## Consequences
A contributor leaves `handSegments` in place, unreached, until the zsh table lands, and adds no patch to it.
