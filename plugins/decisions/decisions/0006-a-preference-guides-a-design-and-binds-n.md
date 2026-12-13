---
adr: 6
title: A preference guides a design and binds nothing
status: accepted
area: Preferences
date: 2026-12-09
source: 2026-12-09, the owner's acceptance of the second batch
---
# ADR 6: A preference guides a design and binds nothing

## Context
The owner makes some design choices the same way each time, such as plain files before a service. Before `prefer`, such a choice was recorded nowhere, or as a ledger entry that then bound cases it did not fit. The design (`design/d44-decision-records.md`, section 5, and questions 4 and 9 of section 14) adds `PREFERENCES.md`, generated from `preferences/log.jsonl` as `DECISIONS.md` is from its log. Options considered for its unit: free prose per theme, which no ADR can name; labelled fields per preference; one short paragraph with an identifier `P<n>` (chosen), holding the choice as "X even over Y", the reason, where it applies and where it yields. An ADR names a preference in its `drawn-from` or `departs-from` key. What binds stays in `DECISIONS.md`: a preference becomes a rule only as a statement the owner accepts.

## Decision
A preference is one short paragraph of `PREFERENCES.md`, rendered from `preferences/log.jsonl`, and it binds nothing: `prefer` refuses a paragraph that holds an RFC 2119 keyword in capitals, `render --check` fails when `PREFERENCES.md` differs from its render, and `accept` never refuses an ADR for a preference its `drawn-from` or `departs-from` key names. A preference binds only as a decision the owner accepts.

## Consequences
A review cites a statement, never a preference. A design departs from a preference by naming it in `departs-from` with the reason in its context; `accept` prints a warning when a named preference is not in force in its file, and writes the ADR. When two accepted ADRs depart from one preference since its last change, `ask` puts a question on that preference. A hand edit of `PREFERENCES.md` fails the repo's check, and the next `render` overwrites it. This repo has no preferences file yet: the skill `/decisions:preferences`, which only a person starts, builds the first one.
