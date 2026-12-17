---
spec: 33
title: A check runs in a gate-owned detached worktree with a scrubbed git environment, and the edit-gate list is read by posture
status: proposed
area: The gate
date: 2026-12-16
---
# Spec record 33: A check runs in a gate-owned detached worktree with a scrubbed git environment, and the edit-gate list is read by posture

## Statements
- 33.1 A consumer `pre-push` hook MUST NOT export the candidate with `git archive` to check it.
