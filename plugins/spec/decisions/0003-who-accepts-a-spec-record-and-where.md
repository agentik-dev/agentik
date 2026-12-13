---
adr: 3
title: Who accepts a spec record, and where
status: accepted
area: Store
date: 2026-12-10
source: the owner's answer to hq question 120
---
# ADR 3: Who accepts a spec record, and where

## Context

An ADR is a choice, and the owner of a repository accepts it. A spec record holds the sentences that test choices already made and requirements already taken in, and one change of a product can need many of them. If each waited for the owner, the statements would trail the code they describe. Two checkouts of one repository can also draft records at the same time, so the place where a number becomes final has to be one.

## Decision
A spec record is accepted or rejected by whoever coordinates the repository's work, a maintainer or the session that coordinates its build, and not by the repository's owner: the owner decides choices, which are ADRs, and a spec record states what a test must prove of a choice or of a requirement. `agentik spec accept` takes `--source`, which names on whose word and from which record of the work the statements come, and `agentik spec reject` takes a reason; the tool writes both into the record and the log. Acceptance, rejection, a milestone's acceptance and the taking of a number as final run only in the main working tree, on the branch the store's front matter names (`main` where it names none); in any other checkout they are refused and nothing is written. A draft may be written in any checkout, and its number is provisional until it is accepted or rejected.

## Consequences

A builder working in a linked worktree can draft a record and cannot accept one. Two drafts that took one number in two checkouts are repaired by `agentik spec propose --renumber` before either is accepted. Where a spec record would settle a choice that no ADR holds, the choice goes to the owner as an ADR first, and the record then names it in its `adr` key.
