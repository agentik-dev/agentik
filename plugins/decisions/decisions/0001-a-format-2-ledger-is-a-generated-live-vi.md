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
A ledger opts into format 2 by the key `format: 2` in the front matter of its `DECISIONS.md`. In such a ledger each decision is one ADR file in `decisions/` with an append-only log, and `DECISIONS.md` is generated from them as the live view; the tool never reads it as a source. A ledger without the key stays in format 1, under the terms ADR 9 now sets.

## Consequences
A hand edit of a format-2 `DECISIONS.md` fails `render --check`, and the next `render` overwrites it. An installed version without the format guard can still append to the generated file with `new`, so a repo opts in once its installed tool has the guard.
