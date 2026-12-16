---
spec: 2
title: Consult proves an external checkout clean
status: proposed
area: Surface
date: 2026-12-16
---
# Spec record 2: Consult proves an external checkout clean

## Statements
- 2.1 `check` MUST verify, in an external-mode repository, by a live uncached `git status --porcelain`, that no tracked or untracked suite or Augment file is in it.
