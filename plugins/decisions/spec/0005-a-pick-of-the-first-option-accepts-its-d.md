---
spec: 5
title: A pick of the first option accepts its draft
status: accepted
area: Questions
date: 2026-12-09
source: 2026-12-09, the owner's acceptance of the second batch
adr: 5
---
# Spec record 5: A pick of the first option accepts its draft

## Statements
- 5.1 `answer N --pick L` MUST accept draft ADR N, as `accept` does, when L is the first option of question N.
- 5.2 `answer N` MUST NOT accept draft ADR N on any other pick.
- 5.3 `ask` MUST print the drafts ready to accept as one `Accept` question, after the open questions.
