---
adr: 1
title: Commit by explicit path
status: superseded
area: Every session
date: 2026-12-05
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 1: Commit by explicit path

## Context
(2026-12-05; sitting 2026-12-05-1)

Several sessions and helpers write in one checkout, so a sweeping stage commits another's files, and an amend or an unasked push rewrites or publishes work the owner has not seen. Nothing under `plugin/` or `scripts/` enforces this rule; it binds the session, not the product.

## Decision
Stage and commit named files only, never `git add -A`, `git add -u`, `git commit -a`, or `--amend`, and never push without the owner's word.

## Consequences
A contributor stages each changed file by its path with `git add <path>`, makes a new commit for each fix, and asks the owner before a push.
