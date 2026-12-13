---
spec: 2
title: Stdlib Python 3.9 floor
status: accepted
area: Architecture
date: 2026-12-05
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 2
---
# Spec record 2: Stdlib Python 3.9 floor

## Statements
- 2.1 Each module under `plugin/lib/` MUST import only the Python standard library and modules under `plugin/lib/`.
- 2.2 Each module under `plugin/lib/` MUST run on Python 3.9, the `/usr/bin/python3` that the Makefile's `test` target runs as `FLOOR`.
- 2.3 `plugin/bin/agentik-harness` MUST run its runner with `/usr/bin/python3` when `AGENTIK_PYTHON` is unset and that interpreter exists.

## Coverage
- 2.1 to 2.3: Everything under `plugin/` runs on the macOS system Python 3.9 standard library with zero external packages so hooks execute in milliseconds on a bare checkout or frozen launcher.
