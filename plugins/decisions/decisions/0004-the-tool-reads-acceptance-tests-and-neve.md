---
adr: 4
title: The tool reads acceptance tests and never runs them
status: superseded
area: Acceptance tests
date: 2026-12-08
source: 2026-12-08, the owner's acceptance of the first batch
---
# ADR 4: The tool reads acceptance tests and never runs them

## Context
The design ties a statement to acceptance tests written in Gherkin, by a tag that names the statement (`design/d44-decision-records.md`, section 6). The tool could run those tests or only read them. Running them would bring a runner, its language and its failures into a stdlib tool that every session starts. Chosen: the tool reads `.feature` files and the result file a runner wrote, and the repo's own check runs the tests.

## Decision
The tool runs no test, step definition or runner. `trace` reads from a `.feature` file only its keywords, names, tags and line numbers, and the repo's own check runs the tests, so no runner, language or test failure enters a tool that every session starts.

## Consequences
Whether a test passes is known only from a result file the repo's runner wrote. `trace` is not built yet; it is step 4 of the design's build order.
