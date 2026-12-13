---
spec: 8
title: The guard's shell reader
status: accepted
area: The guards
date: 2026-09-30
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 8
---
# Spec record 8: The guard's shell reader

## Statements
- 8.1 `hooks.segments` MUST read each Bash command through `treeSegments`, which parses it with `mvdan.cc/sh/v3/syntax` under each grammar of `dialects` (`syntax.LangBash` and `syntax.LangZsh`).
- 8.2 In a row (`RELAY_ROW` set), the `hooks.Unreadable` guard MUST deny a command the reader marks `unreadMark`, as it marks a line that either grammar of `dialects` fails to parse.
- 8.3 The module in `go.mod` MAY require `mvdan.cc/sh/v3` as an outside dependency.

## Coverage
- 8.1: Inside a relay row, the guard parses each Bash command with the mvdan.cc/sh Go library and judges every command in the syntax tree.
- 8.2: A line the parser rejects is denied inside a row, and so is a zsh-only spelling the parser does not know.
- 8.3: agentik-relay takes mvdan.cc/sh as its first outside dependency.
- context: The hand-written reader in internal/hooks/guards.go is replaced by packets that follow a design record with one refuter round; until they land, the reader stays as AR44 left it and takes no further patch.
