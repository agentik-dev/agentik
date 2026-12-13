---
adr: 5
title: A pick of the first option accepts its draft
status: accepted
area: Questions
date: 2026-12-09
source: 2026-12-09, the owner's acceptance of the second batch
---
# ADR 5: A pick of the first option accepts its draft

## Context
On a format-1 ledger the owner picks an option and a session then writes the entry, so the wording in force is wording the owner has not read. The design (`design/d44-decision-records.md`, section 7, and question 6 of section 14) has `new --area` write the first option's statements, the recommended ones, into a draft ADR under the question's own number. Options considered: every pick records what the session drafts afterwards, and an objection is a rewording ADR; no pick records anything, and every draft waits for the next batch; a pick of the first option records its drafted statements at once, and any other pick leaves a draft for the next batch (chosen), since a statement then enters the ledger only as worded when the owner read it.

## Decision
- 5.1 `answer N --pick L` MUST accept draft ADR N, as `accept` does, when L is the first option of question N.
- 5.2 `answer N` MUST NOT accept draft ADR N on any other pick.
- 5.3 `ask` MUST print the drafts ready to accept as one `Accept` question, after the open questions.

## Consequences
A pick of another option appends one line to `decisions/answered.md` and leaves draft N in `decisions/proposed/`, its statements moved into its context; a session rewords the draft, and it enters the next batch. A question written without `--area` has no draft, and its answer records no statement. The owner is asked once per session: the open questions, then one question that accepts the drafts, of at most 30 statements.
