---
format: 2
---
# Decisions

<!-- Generated from decisions/ by `agentik decisions render`; never edit this file. -->
This ledger was released at `decisions/log.jsonl:10`; its statements are in agentik-spec, and `agentik spec statements` prints them.

## In force

### Ledger format

#### ADR 1: A format-2 ledger is a generated live view

A ledger opts into format 2 by the key `format: 2` in the front matter of its `DECISIONS.md`. In such a ledger each decision is one ADR file in `decisions/` with an append-only log, and `DECISIONS.md` is generated from them as the live view; the tool never reads it as a source. A ledger without the key stays in format 1, under the terms ADR 9 now sets.

#### ADR 10: Statements and their proof belong to agentik-spec

This tool keeps choices in prose and nothing else. It writes no behaviour statement, reads no acceptance test and proves nothing. A draft whose decision holds a statement or an operation is refused by `accept`, `answer` and `reject`, and the refusal names `agentik spec propose`. The verbs `trace`, `milestone`, `convert`, `statements` and `release` and the flags `accept --except`, `new --statement`, `new --retires` and `log --milestone` are gone. The log of a ledger moved at stage B stays valid: its statement keys, `convert` lines and milestone lines are read past, never refused.

#### ADR 12: Format 1 changes for fixes, imports and removals

A verb's behaviour on a ledger without `format: 2` changes only to fix a bug that a test reproduces on the code before the fix, so that `migrate` imports each entry as an ADR in prose, or because the verb or flag leaves the tool for every ledger. Other new behaviour on format 1 stays barred.

### Lint

#### ADR 11: The digest lint after the move

`render --check` fails when an ADR named in `decisions/log.jsonl` is missing or its file's SHA-256 differs from its digest in force. The digest in force is the one from its `release` line where it has one. Otherwise it is the one from its `convert` line after an import, and otherwise the one from its `accept`, `reject` or `import` line. Only a ledger moved at stage B holds `convert` and `release` lines, and no verb writes either one now. A release line's carried status is still checked against the status before it.

### Preferences

#### ADR 6: A preference guides a design and binds nothing

A preference is one short paragraph of `PREFERENCES.md`, rendered from `preferences/log.jsonl`, and it binds nothing: `prefer` refuses a paragraph that holds an RFC 2119 keyword in capitals, `render --check` fails when `PREFERENCES.md` differs from its render, and `accept` never refuses an ADR for a preference its `drawn-from` or `departs-from` key names. A preference binds only as a decision the owner accepts.

### Questions

#### ADR 5: A pick of the first option accepts its draft

When the owner picks the first option of question N, `answer` accepts draft ADR N as `accept` does, so its text enters the ledger as the owner read it. Any other pick accepts nothing and leaves the draft for the next batch. `ask` puts the drafts ready to accept to the owner as one `Accept` question, after the open questions.
