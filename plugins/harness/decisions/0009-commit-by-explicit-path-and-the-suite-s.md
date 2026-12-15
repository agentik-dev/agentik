---
adr: 9
title: Commit by explicit path, and the suite's rule for a push
status: accepted
area: Every session
date: 2026-12-15
supersedes: 1
source: Owner rulings on update 7 (ANSWER-2026-12-15-update-7-rulings), item 3
---
# ADR 9: Commit by explicit path, and the suite's rule for a push

## Context
Harness ADR 1 says to stage and commit named files only, "and never push without the owner's word". A push is repository-wide. Since Step 1 of the suite's consolidation (hq ADR 135) the harness is one component of a repository whose `main` eight other ledgers share (the root ledger and seven other components' ledgers), so a push publishes `main` for all of them. The product ledger's push rule lets its coordinating session or the unattended scheduler push `main` after a green check, the required review and a clean hygiene scan, without asking the owner first (hq ADR 5); from Step 2 hq ADR 136 carries that rule to any session a person drives. Both rules cannot hold for one `main`. The first push of this repository honoured harness ADR 1 as written: the product's coordinating session made it on the owner's word. The commit clause holds as written; nothing under `plugin/` or `scripts/` enforces it.

Which rule governs a push of this repository's `main`?

- **The suite's push rule: hq ADR 5 until Step 2, hq ADR 136 from then on (Recommended).** One `main` has one rule, and every push keeps a green check, the required review and a clean hygiene scan.
- **The owner's word for every push.** The product ledger's push rule then binds no push of this repository, which needs a product ledger ADR.

## Decision
Stage and commit named files only: never `git add -A`, `git add -u`, `git commit -a` or `--amend`. A push of this repository's `main` follows the suite's push rule, hq ADR 5 until the landing of Step 2 and hq ADR 136 from then on: it follows a green check, the required review and a clean hygiene scan, and a worker never pushes.

## Consequences
- A contributor stages each changed file by its path with `git add <path>` and makes a new commit for each fix.
- A push no longer waits for the owner's word each time; the owner's acceptance of this ADR is that word for the rule.
- The push clause states no rule of its own: the rule is the product ledger's (hq ADR 5, hq ADR 136), and this ADR names it because harness ADR 1 governed pushes.
