---
adr: 2
title: Stdlib Python 3.9 floor
status: accepted
area: Architecture
date: 2026-12-05
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 2: Stdlib Python 3.9 floor

## Context
(2026-12-05; design/44 ruling 1)

The hooks and the status bar run on every turn, so they must start in milliseconds on a bare checkout or a frozen launcher, with no package install and no virtual environment. Evidence: the launcher `plugin/bin/agentik-harness` picks `${AGENTIK_PYTHON:-/usr/bin/python3}`; the Makefile's `test` target runs the suite under `PY` and again under `FLOOR` (`/usr/bin/python3`); `doctor.py` fails its `python` check below 3.9; the modules under `plugin/lib/` import only the standard library and each other.

## Decision
Everything under `plugin/` runs on the macOS system Python 3.9 standard library with zero external packages so hooks execute in milliseconds on a bare checkout or frozen launcher.

## Consequences
A contributor uses no syntax or library call newer than Python 3.9 and adds no third-party package; `make test` fails when the floor interpreter cannot import or pass a module.
