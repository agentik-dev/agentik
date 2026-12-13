---
spec: 11
title: The digest lint after the move
status: accepted
area: Lint
date: 2026-12-11
source: 2026-12-11, the owner's yes to hq's F1 fix
adr: 11
---
# Spec record 11: The digest lint after the move

## Statements
- 11.1 `render --check` MUST exit 1 when an ADR named in `decisions/log.jsonl` is missing or its SHA-256 differs from its digest in force: its `release` line's digest where it has one, else its `convert` line's after an import, else its `accept`, `reject` or `import` line's. (rewords 7.1)
