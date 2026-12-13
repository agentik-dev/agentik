---
spec: 9
title: The guard's zsh test table
status: accepted
area: The guards
date: 2026-10-10
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 9
---
# Spec record 9: The guard's zsh test table

## Statements
- 9.1 `hooks.segments` MUST NOT reach `handSegments`, the reader kept from before the tree reader.

## Coverage
- preference: The owner writes the table of about twenty zsh-only spellings, each shown read or denied, in one test file and at a time of the owner's choosing; no helper writes it, because Claude Code's safety check stops a helper that composes those lines.
- 9.1: The tree reader (AR46, merged at 98f488c) stays live meanwhile, and the table stays an open risk in design/guard-parser-r1.md.
- context: Packet 3, which deletes the hand-written reader, waits for the table.
