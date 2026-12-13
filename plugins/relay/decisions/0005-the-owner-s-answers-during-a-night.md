---
adr: 5
title: The owner's answers during a night
status: accepted
area: The orchestrator row
date: 2026-09-29
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 5: The owner's answers during a night

## Context
(2026-09-29; the owner's answer to decision 5, given in the selector, example-mac sitting 2026-09-28-6; design/relay-orchestrator-r1.md)

The owner needs a way to steer a run without stopping it, and the restart path (stop, answer, commit, start again) needs the answer to reach the next session. The live verb is not built: `relay` has no `words` verb (the verb switch of `run` in `cmd/agentik-relay/main.go`), and `internal/prompt/orchestrator.go` names live words as not yet built (`orchestratorFormat`, "less ar32c's push and live words"); `agentik decisions answer` is the decisions tool's verb, not the relay's. Evidence for the restart path: `night.RenderSitting` (`internal/night/orchestrator.go`), `OpenQuestionsFile`, and `agentik relay run --words` in `cmd/agentik-relay/main.go`.

## Decision
While a night runs, the owner answers with `agentik relay words "<text>"`, which only the owner's terminal may run: a row and a helper are refused. The next orchestrator sitting receives the text and records it with `agentik decisions answer`. Stopping the night, answering in the file, committing and starting again always works too.

## Consequences
A contributor who answers the owner's question between runs commits the answer, or passes it with `agentik relay run --words`, before the next start, so the next orchestrator session reads it.
