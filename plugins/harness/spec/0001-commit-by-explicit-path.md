---
spec: 1
title: Commit by explicit path
status: accepted
area: Every session
date: 2026-12-05
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 1
---
# Spec record 1: Commit by explicit path

## Statements
- 1.1 A session MUST stage only named paths, never with `git add -A`, `git add -u` or `git commit -a`.
- 1.2 A session MUST NOT run `git commit --amend`.
- 1.3 A session MUST NOT run `git push` without the owner's word.

## Coverage
- 1.1 to 1.3: Stage and commit named files only, never `git add -A`, `git add -u`, `git commit -a`, or `--amend`, and never push without the owner's word.
