---
spec: 22
title: The findings CLI keeps a spec-bound finding out of S3 and S4
status: accepted
area: Operational state
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 22: The findings CLI keeps a spec-bound finding out of S3 and S4

## Statements
- 22.1 `agentik findings level` MUST refuse, with exit 2, an S3 or S4 level for a finding that `is_spec_bound` marks.
