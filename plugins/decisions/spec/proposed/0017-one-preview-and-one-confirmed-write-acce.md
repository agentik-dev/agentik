---
spec: 17
title: One preview and one confirmed write accept a batch across ledgers
status: proposed
area: Batch acceptance
date: 2026-12-16
---
# Spec record 17: One preview and one confirmed write accept a batch across ledgers

## Statements
- 17.1 `agentik decisions accept --preview` MUST refuse a batch after which a loaded instruction file passes its scope's ceiling in `tree.CEILINGS`: 4096 bytes for an hq's file, 3072 for a repo's, 6144 for the global file and 2048 for a tree's file.
