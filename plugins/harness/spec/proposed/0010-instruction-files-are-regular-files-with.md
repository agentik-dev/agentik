---
spec: 10
title: Instruction files are regular files, with one link a content repository may keep
status: proposed
area: Instruction files
date: 2026-12-16
---
# Spec record 10: Instruction files are regular files, with one link a content repository may keep

## Statements
- 10.1 `validate_instruction_files` MUST refuse a `CLAUDE.md` that is a symbolic link.
- 10.2 `validate_instruction_files` MUST refuse an `AGENTS.md` that is a symbolic link unless the repository's role is `content`, its folder holds neither `DECISIONS.md` nor `decisions/` compared without regard to case, `os.readlink` returns exactly `CLAUDE.md`, and `CLAUDE.md` is an entry of `os.listdir()` in that exact case and a regular file by `lstat`.
- 10.3 `sync_agents_md` MUST refuse to write through a `CLAUDE.md` or an `AGENTS.md` that is a symbolic link `validate_instruction_files` refuses.
- 10.4 `sync_agents_md` MUST leave in place, unwritten, an `AGENTS.md` link that `validate_instruction_files` admits.
