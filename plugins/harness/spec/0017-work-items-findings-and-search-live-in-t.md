---
spec: 17
title: Work items, findings and search live in the machine's state database
status: accepted
area: Operational state
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 17: Work items, findings and search live in the machine's state database

## Statements
- 17.1 `agentik work`, `agentik findings`, `agentik state`, `agentik repo` and `agentik search` MUST open `state.db` at `$AGENTIK_STATE_DB` where no `--db` is given, else under `$XDG_STATE_HOME/agentik/`, else under `~/.local/state/agentik/`.
- 17.2 `state_db.open` MUST refuse, so that the verb that called it exits 2, an SQLite library older than `MIN_SQLITE`, 3.54.0, or one built without FTS5.
- 17.3 `state_db` MUST key a repository by its canonical identifier: its slug, then the first 8 hex characters of the SHA-256 of the realpath of its git common directory, held with that directory's `st_dev` and `st_ino`.
- 17.4 `agentik work import-rows` MUST exit 2, importing nothing, while a historical record path it imports has a staged or unstaged edit.
- 17.5 `agentik work import-rows` MUST read each record from the blob committed at `HEAD`, never from the working file.
- 17.6 `agentik work` MUST offer the subcommands `import-rows`, `add`, `update`, `review`, `list`, `status`, `show` and `close`.
- 17.7 `agentik work list --json` MUST print each item with the 22 keys of `ROWS_22_KEYS`, the rows schema that `agentik spec allocation --check --rows` and the plugins read.
- 17.8 `agentik work list --json` MUST read each item's worktree dirty count and latest check-queue job when it is called, never from the values the import stored.
- 17.9 `state_db.add_review_artifact` MUST write a review report as a mode-0600 file under the state folder's `artifacts/`.
- 17.10 `state_db.add_review_artifact` MUST record the SHA-256 of each review report it writes in `state.db`.
- 17.11 `state_db` MUST delete a review report once it is older than `ARTIFACT_DAYS`, 90 days.
- 17.12 `state_db` MUST record on a review report's row the time its file was pruned.
- 17.13 `agentik work show` MUST print a pruned review's stored summary, with no corruption error, after its report file is deleted.
- 17.14 `agentik findings` MUST offer the subcommands `list`, `level` and `admit`.
- 17.15 `agentik findings list --json` MUST print each finding with the keys that `agentik decisions backlog --json` prints.
- 17.16 `agentik findings level` MUST refuse, with exit 2, a promotion to S1 or S2 that carries no reproduction text.
- 17.17 `agentik findings` MUST refuse, with exit 2, a text that holds a control character.
- 17.18 `agentik findings admit` MUST refuse an S3 admission that would take a milestone's admitted S3 findings past `s3_milestone_cap` of its planned tasks.
- 17.19 `agentik state export` MUST write the open work items and parked S3 findings to `state/snapshot-open.json` byte for byte the same for the same state.
- 17.20 `agentik state export` MUST write a tombstone for each item closed within the last 90 days.
- 17.21 `agentik state import` MUST close each open item that a tombstone of the snapshot names.
- 17.22 `agentik state import` MUST NOT reopen an item closed in the local `state.db`.
- 17.23 `agentik search` MUST return only results whose canonical repository identifier is the active repository's.
- 17.24 `agentik search` MUST search the Markdown files outside its persistent index through an in-memory FTS5 table.
- 17.25 `agentik search` MUST exit 2 on a query of malformed FTS5 syntax.
