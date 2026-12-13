---
adr: 1
title: A format-2 ledger is a generated live view
status: accepted
area: Ledger format
date: 2026-12-08
source: 2026-12-08, the owner's acceptance of the first batch
---
# ADR 1: A format-2 ledger is a generated live view

## Context
Through version 0.25.0 a ledger was one file, `DECISIONS.md`, which the tool appended to and amended in place, so an entry's earlier wording and the reason for a change stayed in that file or were lost. The design `design/d44-decision-records.md` (sections 2, 4 and 8) makes each decision one ADR file in `decisions/`, with an append-only log, and makes `DECISIONS.md` the rendered set of statements in force. Options considered: change format 1 in place; a second file name; a `format:` key in the front matter that selects the verb table (chosen), so a repo opts in and every other ledger is untouched.

## Decision
- 1.1 `agentik decisions` MUST treat a `DECISIONS.md` whose front matter holds `format: 2` as a generated live view.
- 1.2 `agentik decisions` MUST NOT change any verb's behaviour on a ledger without `format: 2`.

## Consequences
A hand edit of a format-2 `DECISIONS.md` fails `render --check`, and the next `render` overwrites it. An installed version without the format guard can still append to the generated file with `new`, so a repo opts in once its installed tool has the guard.
