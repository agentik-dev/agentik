---
spec: 22
title: The findings CLI keeps a spec-bound finding out of S3 and S4
status: proposed
area: Operational state
date: 2026-12-16
---
# Spec record 22: The findings CLI keeps a spec-bound finding out of S3 and S4

## Statements
- 22.1 `agentik findings level` MUST refuse, with exit 2, an S3 or S4 level for a finding that `is_spec_bound` marks.
