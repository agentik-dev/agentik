---
spec: 6
title: A preference guides a design and binds nothing
status: accepted
area: Preferences
date: 2026-12-09
source: 2026-12-09, the owner's acceptance of the second batch
adr: 6
---
# Spec record 6: A preference guides a design and binds nothing

## Statements
- 6.1 `prefer` MUST refuse a paragraph that holds an RFC 2119 keyword in capitals.
- 6.2 `render --check` MUST exit 1 when `PREFERENCES.md` differs from its render from `preferences/log.jsonl`.
- 6.3 `accept` MUST NOT refuse an ADR for a preference that its `drawn-from` or `departs-from` key names.
