---
spec: 2
title: Consult proves an external checkout clean
status: accepted
area: Surface
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 2: Consult proves an external checkout clean

## Statements
- 2.1 `check` MUST verify, in an external-mode repository, by a live uncached `git status --porcelain`, that no tracked or untracked suite or Augment file is in it.
