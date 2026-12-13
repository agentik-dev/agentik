---
adr: 4
title: The tags by which a test cites a statement
status: accepted
area: Proof
date: 2026-12-10
source: the owner's answer to hq question 120
---
# ADR 4: The tags by which a test cites a statement

## Context

A test in a `.feature` file says which statement it proves by a tag, and the tool reads the tags to say which statements are cited, proven or contradicted. The repositories whose statements were ADR operation lines already carry tags named for that form, and one of them has an accepted milestone whose log line holds a digest of its feature files. Renaming those tags at the move would rewrite every feature file and break that digest.

## Decision
A test cites a statement by a tag on its feature, rule, scenario or examples table. In a new spec store the tags are `@spec-N.K` for one statement and `@spec-N` for every statement that spec record N added; `@reverses-spec-N.K` and `@reverses-spec-N` for a test that proves a removed statement no longer holds; and `@milestone-M`, `@pending` and `@manual` as marks. Each name is a key of `SPEC.md`'s front matter, `tag-adr`, `tag-reverses`, `tag-milestone`, `tag-pending` and `tag-manual`, which a repository may set to rename it; the keys keep the names they had in the ledger tool. A store that takes over a ledger's statements keeps that ledger's tag names, written into its front matter when the statements are adopted, so no feature file and no accepted milestone's digest changes at the move.

## Consequences

A repository whose statements moved keeps tags such as `@adr-9.1`, which then cite statement 9.1 of spec record 9 and no ADR; its `SPEC.md` front matter says so. Two repositories of one suite can use different tag names, and a reader finds a repository's names in its `SPEC.md`. A tag whose tail is no statement or record of the store is a problem that `agentik spec trace --lint` names, not a silent miss.
