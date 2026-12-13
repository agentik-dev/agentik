---
spec: 4
title: The tool reads acceptance tests and never runs them
status: accepted
area: Acceptance tests
date: 2026-12-08
source: 2026-12-08, the owner's acceptance of the first batch
adr: 4
---
# Spec record 4: The tool reads acceptance tests and never runs them

## Statements
- 4.1 `agentik decisions` MUST NOT run a test, a step definition or a runner.
- 4.2 `trace` MUST read from a `.feature` file only its keywords, names, tags and line numbers.
