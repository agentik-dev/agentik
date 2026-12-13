---
spec: 11
title: Should a night switch to a second model when one model's limit is hit
status: superseded
area: Usage limits
date: 2026-10-12
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 11
---
# Spec record 11: Should a night switch to a second model when one model's limit is hit

## Statements

## Coverage
- context: A repo's relay config may name `limit_fallback_model`; when it is unset, nothing changes.
- context: When it is set, a row stopped by its own model's limit continues at once on that model, in its own tree (packet 7).
- preference: Only a less critical repo sets it; example-app never does.
