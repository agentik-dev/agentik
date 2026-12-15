---
format: 2
---
# Decisions

<!-- Generated from decisions/ by `agentik decisions render`; never edit this file. -->

## In force

### Format

#### ADR 1: The requirements file is the product side's, and its lint is one file

The requirements file belongs to the product side: no verb of this tool writes a live requirements file. The format's checker, `reqlint`, is one file that imports the standard library alone and runs when it is copied out of this repository with nothing beside it. `agentik spec lint` runs that same file and gives the output and the exit code that `reqlint` gives for the same input.

### Proof

#### ADR 4: The tags by which a test cites a statement

A test cites a statement by a tag on its feature, rule, scenario or examples table. In a new spec store the tags are `@spec-N.K` for one statement and `@spec-N` for every statement that spec record N added; `@reverses-spec-N.K` and `@reverses-spec-N` for a test that proves a removed statement no longer holds; and `@milestone-M`, `@pending` and `@manual` as marks. Each name is a key of `SPEC.md`'s front matter, `tag-adr`, `tag-reverses`, `tag-milestone`, `tag-pending` and `tag-manual`, which a repository may set to rename it; the keys keep the names they had in the ledger tool. A store that takes over a ledger's statements keeps that ledger's tag names, written into its front matter when the statements are adopted, so no feature file and no accepted milestone's digest changes at the move.

### Store

#### ADR 3: Who accepts a spec record, and where

A spec record is accepted or rejected by whoever coordinates the repository's work, a maintainer or the session that coordinates its build, and not by the repository's owner: the owner decides choices, which are ADRs, and a spec record states what a test must prove of a choice or of a requirement. `agentik spec accept` takes `--source`, which names on whose word and from which record of the work the statements come, and `agentik spec reject` takes a reason; the tool writes both into the record and the log. Acceptance, rejection, a milestone's acceptance and the taking of a number as final run only in the main working tree, on the branch the store's front matter names (`main` where it names none); in any other checkout they are refused and nothing is written. A draft may be written in any checkout, and its number is provisional until it is accepted or rejected.

#### ADR 5: Behaviour statements are held in a spec store in the component they describe

A component's behaviour statements are held in a spec store at the top of the component whose code they describe, and nowhere else: the folder `plugins/<name>/` that holds a plugin the root marketplace file registers (its `plugins/<name>/plugin`), in a repository of several components, or the repository's top in a repository of one; the tool finds the store from the working folder by the bounded lookup as built (`plugin/lib/spec/store.py`), which agentik ADR 2 states. A store is `SPEC.md`, generated from the store, never edited and never rendered into an instruction file; one spec record a file under `spec/`, frozen when it is accepted; drafts under `spec/proposed/`; and `spec/log.jsonl`, one line an event, each with its record's SHA-256. A statement's identifier is `N.K`, where N is its record's number. The store's numbers are its own and run apart from the ADR ledger's, so a text names the kind with the number ("ADR 3", "spec record 3", "statement 3.2"), and a record names the choice its statements test in its `adr` key, never by its own number. A record that takes over the statements of an ADR keeps that ADR's number, so no statement changes its identifier when a ledger's statements move. The lint holds five invariants before every write: a record outside `spec/proposed/` has one digest in force and its file has it; every such file has a log line and every line its file; a number and a statement identifier are each used once; a statement is removed at most once, by another record, while in force; and `SPEC.md` equals its render. A store is created by `agentik spec propose` or `agentik spec adopt` alone.
