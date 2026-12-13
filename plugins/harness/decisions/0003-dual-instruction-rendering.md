---
adr: 3
title: Dual instruction rendering
status: accepted
area: Architecture
date: 2026-12-05
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 3: Dual instruction rendering

## Context
(2026-12-05; design/44 ruling 2)

Claude Code reads `CLAUDE.md` and Antigravity and Auggie read `AGENTS.md`, so both must carry the same rules and neither may be hand-edited. Evidence: `cmd_render` in `decisions_bridge.py` runs `agentik-decisions render`, which writes the `CLAUDE.md` block and adds `CLAUDE.md` to `.claude/edit-gates`, then `sync_agents_md`, which copies that block to `AGENTS.md`, replaces each em-dash with `: ` and adds `AGENTS.md` to `.claude/edit-gates` through `_ensure_edit_gate`. In this repo the Makefile's `decisions` target runs `render --check`, and its `check-unlocked` target fails on an em-dash in `DECISIONS.md`, `CLAUDE.md` or `AGENTS.md`; no check reads `.claude/edit-gates`.

## Decision
Repositories using Agentik decisions keep both `CLAUDE.md` and `AGENTS.md` synchronized from `DECISIONS.md` and listed on `.claude/edit-gates`, with zero em-dashes in generated blocks.

## Consequences
A contributor changes a rule through `agentik decisions` and `agentik-harness render`, never by editing either block, and keeps em-dashes out of `CLAUDE.md`'s block, since only `AGENTS.md` is cleaned.
