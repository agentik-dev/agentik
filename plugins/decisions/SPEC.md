---
format: spec/1
first-number: 10
tag-adr: adr
tag-reverses: reverses-adr
tag-milestone: milestone
tag-pending: pending
tag-manual: manual
---
# Spec

<!-- Generated from spec/ by `agentik spec render`; never edit this file. -->

## In force

### Acceptance tests
- 4.1 `agentik decisions` MUST NOT run a test, a step definition or a runner.

### Ledger format
- 1.1 `agentik decisions` MUST treat a `DECISIONS.md` whose front matter holds `format: 2` as a generated live view.
- 12.1 `agentik decisions` MUST NOT change any verb's behaviour on a ledger without `format: 2`, except to fix a bug that a test reproduces on the code before the fix, so that `migrate` imports each entry as an ADR in prose, or because the verb or flag leaves the tool for every ledger.

### Lint
- 11.1 `render --check` MUST exit 1 when an ADR named in `decisions/log.jsonl` is missing or its SHA-256 differs from its digest in force: its `release` line's digest where it has one, else its `convert` line's after an import, else its `accept`, `reject` or `import` line's.

### Preferences
- 6.1 `prefer` MUST refuse a paragraph that holds an RFC 2119 keyword in capitals.
- 6.2 `render --check` MUST exit 1 when `PREFERENCES.md` differs from its render from `preferences/log.jsonl`.
- 6.3 `accept` MUST NOT refuse an ADR for a preference that its `drawn-from` or `departs-from` key names.

### Questions
- 5.1 `answer N --pick L` MUST accept draft ADR N, as `accept` does, when L is the first option of question N.
- 5.2 `answer N` MUST NOT accept draft ADR N on any other pick.
- 5.3 `ask` MUST print the drafts ready to accept as one `Accept` question, after the open questions.
