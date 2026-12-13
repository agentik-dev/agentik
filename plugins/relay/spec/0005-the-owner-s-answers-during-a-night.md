---
spec: 5
title: The owner's answers during a night
status: accepted
area: The orchestrator row
date: 2026-09-29
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 5
---
# Spec record 5: The owner's answers during a night

## Statements
- 5.1 `night.RenderSitting` MUST put the run's words, from `agentik relay run --words` or else the queue's top-level `words` key, in the orchestrator session's CONTEXT line (`orchestratorFormat`).
- 5.2 `night.RenderSitting` MUST put the count of open questions in `OPEN-QUESTIONS.md` (`night.OpenQuestionsFile`) at main in the orchestrator session's CONTEXT line.

## Coverage
- context: While a night runs, the owner answers with `agentik relay words "<text>"`, which only the owner's terminal may run: a row and a helper are refused.
- context: The next orchestrator sitting receives the text and records it with `agentik decisions answer`.
- 5.1 to 5.2: Stopping the night, answering in the file, committing and starting again always works too.
