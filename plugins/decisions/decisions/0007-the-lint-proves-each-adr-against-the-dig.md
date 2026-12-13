---
adr: 7
title: The lint proves each ADR against the digest in force
status: superseded
area: Lint
date: 2026-12-10
source: 2026-12-09, the owner's yes to n263's rewording
---
# ADR 7: The lint proves each ADR against the digest in force

## Context
3.1 holds an ADR's file to "the logged one" of its digests. Since `convert N --source S`, a converted ADR has two logged digests: the import's and the `convert` line's, which rewrites the file. The lint already compares the file with the newest; this rewording states that, so 3.1 cannot be read as the import's digest (row n263, d67b's review 1, N6).

## Decision
`render --check` fails when an ADR named in `decisions/log.jsonl` is missing or its file's SHA-256 differs from the digest of the newest log line that wrote the file: its `accept` or `reject` line, its `convert` line after an import, or its one `release` line.

## Consequences
No code changes: the lint behaves as before. A citation of 3.1 resolves to 7.1, and ADR 3 is superseded once 7.1 is in force.
