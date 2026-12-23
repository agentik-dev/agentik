---
spec: 32
title: The gate keeps its records by a worktree floor, and gate run --no-queue probes contention
status: proposed
area: The gate
date: 2026-12-16
---
# Spec record 32: The gate keeps its records by a worktree floor, and gate run --no-queue probes contention

## Statements
- 32.1 The consumer `pre-push` hook MUST keep a ring of check records at least the greater of 64 or twice the count of live worktrees, in place of a fixed ring of 32.
- 32.2 The consumer `pre-push` hook MUST evict the records of merged or deleted branches, least recently used first, before any record of an active unmerged worktree.
