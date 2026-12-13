---
format: 2
---
# Decisions

<!-- Generated from decisions/ by `agentik decisions render`; never edit this file. -->

## In force

### Acceptance
- 2.1 `accept` MUST refuse an ADR that removes a statement not in force.
- 2.2 `accept` MUST refuse a statement that holds no RFC 2119 keyword or more than one.

### Acceptance tests
- 4.1 `agentik decisions` MUST NOT run a test, a step definition or a runner.
- 4.2 `trace` MUST read from a `.feature` file only its keywords, names, tags and line numbers.

### Ledger format
- 1.1 `agentik decisions` MUST treat a `DECISIONS.md` whose front matter holds `format: 2` as a generated live view.
- 9.1 `agentik decisions` MUST NOT change any verb's behaviour on a ledger without `format: 2`, except to fix a bug that a test reproduces on the code before the fix, or so that `migrate` imports each entry as an ADR in prose.

### Lint
- 7.1 `render --check` MUST exit 1 when an ADR named in `decisions/log.jsonl` is missing or its SHA-256 differs from the digest of the newest log line that wrote its file.

### Preferences
- 6.1 `prefer` MUST refuse a paragraph that holds an RFC 2119 keyword in capitals.
- 6.2 `render --check` MUST exit 1 when `PREFERENCES.md` differs from its render from `preferences/log.jsonl`.
- 6.3 `accept` MUST NOT refuse an ADR for a preference that its `drawn-from` or `departs-from` key names.

### Questions
- 5.1 `answer N --pick L` MUST accept draft ADR N, as `accept` does, when L is the first option of question N.
- 5.2 `answer N` MUST NOT accept draft ADR N on any other pick.
- 5.3 `ask` MUST print the drafts ready to accept as one `Accept` question, after the open questions.
