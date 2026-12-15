---
adr: 5
title: Behaviour statements are held in a spec store in the component they describe
status: accepted
area: Store
date: 2026-12-15
supersedes: 2
source: Owner rulings on update 7 (ANSWER-2026-12-15-update-7-rulings), item 3
---
# ADR 5: Behaviour statements are held in a spec store in the component they describe

## Context
Spec ADR 2 holds a repository's statements "in a spec store at the top of the repository whose code they describe, and nowhere else". Since Step 1 of the suite's consolidation (hq ADR 135) six components of this repository each keep a store beside their ledger (`plugins/<name>/SPEC.md` with `spec/`), and the repository's top holds none. The tool finds a store by the bounded lookup of `plugin/lib/spec/store.py`, the one runtime change Step 1 permits this tool (hq ADR 140). As built it tries each folder the root marketplace file registers and each of that folder's ancestors below the git top, then the git top, so a folder under `packages/` holds no store it finds; agentik ADR 1 names only the registered folders and the git top, and agentik ADR 2 corrects its sentence to the lookup as built.

Where is a statement's store when one repository holds several components?

- **At the top of the component whose code it describes (Recommended).** It matches the import and the lookup, and no statement changes its identifier.
- **One store at the repository's top.** It renumbers six stores and every test's tag, which Step 1 does not permit.

## Decision
A component's behaviour statements are held in a spec store at the top of the component whose code they describe, and nowhere else: the folder `plugins/<name>/` that holds a plugin the root marketplace file registers (its `plugins/<name>/plugin`), in a repository of several components, or the repository's top in a repository of one; the tool finds the store from the working folder by the bounded lookup as built (`plugin/lib/spec/store.py`), which agentik ADR 2 states. A store is `SPEC.md`, generated from the store, never edited and never rendered into an instruction file; one spec record a file under `spec/`, frozen when it is accepted; drafts under `spec/proposed/`; and `spec/log.jsonl`, one line an event, each with its record's SHA-256. A statement's identifier is `N.K`, where N is its record's number. The store's numbers are its own and run apart from the ADR ledger's, so a text names the kind with the number ("ADR 3", "spec record 3", "statement 3.2"), and a record names the choice its statements test in its `adr` key, never by its own number. A record that takes over the statements of an ADR keeps that ADR's number, so no statement changes its identifier when a ledger's statements move. The lint holds five invariants before every write: a record outside `spec/proposed/` has one digest in force and its file has it; every such file has a log line and every line its file; a number and a statement identifier are each used once; a statement is removed at most once, by another record, while in force; and `SPEC.md` equals its render. A store is created by `agentik spec propose` or `agentik spec adopt` alone.

## Consequences
- A hand edit of `SPEC.md`, a frozen record or the log fails the lint, and the next write is refused until it is repaired. A statement is changed by a new record that rewords, replaces or retires it; no verb amends a frozen record.
- Two tools hold the statement grammar until the ledger tool's copy is removed, and neither opens the other's files: a ledger's statements reach a store as one exported file that `adopt` reads; a number alone does not say whether it names an ADR or a spec record.
- A component's tests cite statements of its own store; a store under `packages/` waits for a change to the lookup.
