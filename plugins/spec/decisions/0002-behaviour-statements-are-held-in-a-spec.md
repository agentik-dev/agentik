---
adr: 2
title: Behaviour statements are held in a spec store in the repository they describe
status: superseded
area: Store
date: 2026-12-10
source: the owner's answer to hq question 120
---
# ADR 2: Behaviour statements are held in a spec store in the repository they describe

## Context

A behaviour statement is one sentence a test can prove, such as "`intake` MUST refuse a draft". Until now a statement was an operation line of an ADR, so the ledger of choices also held everything a test proves, and one tool read both. The suite's design record separates the two: an ADR states a choice in prose, and the sentences that test it are held and proven by this tool. The store has to be somewhere a test's tag can reach, and its history has to survive a hand edit.

## Decision
A repository's behaviour statements are held in a spec store at the top of the repository whose code they describe, and nowhere else: `SPEC.md`, which is generated from the store, never edited and never rendered into an instruction file; one spec record a file under `spec/`, frozen when it is accepted; drafts under `spec/proposed/`; and `spec/log.jsonl`, one line an event, each with its record's SHA-256. A statement's identifier is `N.K`, where N is the number of its spec record. The store's numbers are its own and run apart from the ADR ledger's, so a text names the kind with the number ("ADR 3", "spec record 3", "statement 3.2"), and a record names the choice its statements test in its `adr` key, never by its own number. A record that takes over the statements of an ADR keeps that ADR's number, so no statement changes its identifier when a ledger's statements move. The store's lint holds five invariants and runs before every write: a record outside `spec/proposed/` has one digest in force, and its file has that digest; every such file has a log line and every line its file; a number and a statement identifier are each used once; a statement is removed at most once, by another record, while it is in force; and `SPEC.md` equals its render. A repository gets a store by `agentik spec propose` or by `agentik spec adopt`, and by no other way.

## Consequences

A hand edit of `SPEC.md`, of a frozen record or of the log fails the lint, and the next write is refused until it is repaired. A statement is changed by a new record that rewords, replaces or retires it; no verb amends a frozen record. Two tools hold the statement grammar until the ledger tool's copy is removed, and neither opens the other's files: a ledger's statements reach a store as one exported file that `adopt` reads. A number alone no longer says whether it names an ADR or a spec record.
