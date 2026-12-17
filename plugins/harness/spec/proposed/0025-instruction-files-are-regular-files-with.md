---
spec: 25
title: Instruction files are regular files, with one link a content repository may keep
status: proposed
area: Instruction files
date: 2026-12-16
---
# Spec record 25: Instruction files are regular files, with one link a content repository may keep

## Statements
- 25.1 `validate_instruction_files` MUST refuse an `AGENTS.md` that is a symbolic link unless the repository's role is `content`, its folder holds neither `DECISIONS.md` nor `decisions/` compared without regard to case, `os.readlink` returns exactly `CLAUDE.md`, and `CLAUDE.md` is an entry of `os.listdir()` in that exact case and a regular file by `lstat`.
- 25.2 `sync_agents_md` MUST leave in place, unwritten, an `AGENTS.md` link that `validate_instruction_files` admits.
