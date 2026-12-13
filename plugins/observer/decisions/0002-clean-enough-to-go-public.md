---
adr: 2
title: Clean enough to go public
status: superseded
area: The shape
date: 2026-10-16
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 2: Clean enough to go public

## Context
(2026-10-16, the owner's word)
The repo is public today (`plugin/.claude-plugin/plugin.json` names its public homepage), so "starts private" is history. What keeps private data out is the repo's check, not the observer: `make check` runs the `hygiene` target (`Makefile`, lines 18 and 42 to 45), which runs `scripts/hygiene` against `.hygiene-allow` and a private list read from outside the repo (`tests/test_hygiene.py`). The entry states no behaviour of the product a test could prove, so this draft holds no statement; whether the ADR keeps one is the coordinator's ruling.

## Decision

## Consequences
A contributor commits no hostname, address, email, person's name or private path, and a change reaches main only after `make check`, whose `hygiene` target scans it.

## Coverage
- context: The repo starts private and may go public, so nothing private is ever committed.
