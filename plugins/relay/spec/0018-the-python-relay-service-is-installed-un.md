---
spec: 18
title: The Python relay service is installed under the relay's share folder
status: accepted
area: Install
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 18: The Python relay service is installed under the relay's share folder

## Statements
- 18.1 The relay's `make install` MUST place `relay_serve` and its checksum-pinned vendored copy of `agentik_runner.service` under the relay's share folder, reached only through `agentik relay` subcommands.
- 18.2 The relay's `make install` MUST remove an `agentik-relay-serve` entry from `~/.local/bin`.
