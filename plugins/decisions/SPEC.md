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

### Batch acceptance
- 15.1 `agentik decisions accept --preview` with no ledger named MUST take every ledger of the component prefixes the repository registers and of the product repository that encloses it.
- 15.2 `agentik decisions accept --preview` MUST take explicit ledger files, each with a range of ADR numbers.
- 15.3 `agentik decisions accept --preview` MUST fold every ledger of the batch in memory and write no file.
- 15.5 `agentik decisions accept --preview` MUST read a superseding draft's clause mappings from the draft file itself when no manifest is given.
- 15.6 `agentik decisions accept --preview` MUST refuse a manifest entry for any ADR but a component ADR that the batch affirms or retires and that no draft of the batch changes.
- 15.7 `agentik decisions accept --preview` MUST print a SHA-256 digest of the batch over every draft file, the head of each ledger's log and the manifest file.
- 15.8 `TerminalChallenge` MUST read one 6-character code from `/dev/tty` and refuse after one wrong attempt.
- 15.9 `agentik decisions accept` MUST refuse, before it prompts, when an agent's environment variable is set.
- 15.10 `agentik decisions accept` MUST refuse, before it prompts, when an agent process is among its ancestors.
- 15.11 `agentik decisions accept` MUST refuse, before it prompts, when a live agent process is attached to its terminal session.
- 15.13 `agentik decisions accept` MUST take, in place of the terminal code, a batch code at most 30 minutes old and unused, whose SHA-256 equals the stored token and whose batch digest equals the preview's.
- 15.14 `agentik decisions` MUST NOT print a batch code to an agent's standard output.
- 15.15 `agentik decisions accept` MUST stage each replacement file in the folder of the ledger it replaces.
- 15.16 `agentik decisions accept` MUST write each ledger file's pre-image to a journal and fsync a commit marker before it marks a batch code used.
- 15.17 `decisions.recover` MUST restore the pre-images and leave the batch code unused after a crash before the commit marker.
- 15.18 `decisions.recover` MUST finish the batch's draft clean-up after a crash after the commit marker.
- 15.19 `decisions.recover` MUST leave every ledger of a batch either all as before or all as accepted after a kill at any point of `accept`.
- 19.1 `agentik decisions accept` and `agentik decisions render --repair` MUST refuse, before they prompt, a terminal that is not a person's terminal session, a terminal multiplexer, `screen` or an editor's terminal panel among them, even when no agent process is attached to it.
- 20.1 `commit_texts` MUST leave each target, when a replacement fails while the process lives, whole with its previous bytes, whole with its new bytes or, with a journal, missing with its new bytes in the journal's temp file.
- 20.2 `commit_texts` MUST raise a `PartWritten` that names each target that holds its new bytes or is missing, and the kept copy of its previous bytes, when its rollback cannot restore every target.
- 20.3 A caller of `commit_texts` MUST NOT say of a `PartWritten` that nothing was written.
- 20.4 `commit_texts` with a journal MUST keep the journal and its temp files when its rollback cannot restore every target, so that `render --repair` completes the write.

### Health checks
- 16.1 `agentik decisions doctor` MUST read the repository's role from its block-YAML `.claude/agentik/config.yaml` with no import of the harness.
- 16.2 `agentik decisions doctor` MUST grade `fail`, and exit 1, a missing ledger in a repository whose role is `managed` or `product`.
- 16.3 `agentik decisions doctor` MUST grade a missing ledger `note`, and exit 0, in a repository whose role is `content`, a checkout with no role, or the user's home folder.

### Ledger format
- 1.1 `agentik decisions` MUST treat a `DECISIONS.md` whose front matter holds `format: 2` as a generated live view.
- 12.1 `agentik decisions` MUST NOT change any verb's behaviour on a ledger without `format: 2`, except to fix a bug that a test reproduces on the code before the fix, so that `migrate` imports each entry as an ADR in prose, or because the verb or flag leaves the tool for every ledger.
- 13.1 `agentik decisions migrate` MUST move a format-1 ledger by its own `--plan` and `--import` steps, starting no other program to do it.
- 14.1 `agentik decisions propose` MUST write a draft ADR in a linked worktree.
- 18.1 `agentik decisions accept` without `--preview` MUST refuse to run outside the main checkout.
- 18.2 `agentik decisions accept --preview` MUST run in any checkout and write nothing there.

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
