---
spec: 16
title: The decisions doctor reads the repository's role
status: proposed
area: Health checks
date: 2026-12-16
---
# Spec record 16: The decisions doctor reads the repository's role

## Statements
- 16.1 `agentik decisions doctor` MUST read the repository's role from its block-YAML `.claude/agentik/config.yaml` with no import of the harness.
- 16.2 `agentik decisions doctor` MUST grade `fail`, and exit 1, a missing ledger in a repository whose role is `managed` or `product`.
- 16.3 `agentik decisions doctor` MUST grade a missing ledger `note`, and exit 0, in a repository whose role is `content`, a checkout with no role, or the user's home folder.
