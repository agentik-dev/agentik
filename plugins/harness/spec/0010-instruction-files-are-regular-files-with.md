---
spec: 10
title: Instruction files are regular files, with one link a content repository may keep
status: accepted
area: Instruction files
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 10: Instruction files are regular files, with one link a content repository may keep

## Statements
- 10.1 `validate_instruction_files` MUST refuse a `CLAUDE.md` that is a symbolic link.
- 10.3 `sync_agents_md` MUST refuse to write through a `CLAUDE.md` or an `AGENTS.md` that is a symbolic link `validate_instruction_files` refuses.
