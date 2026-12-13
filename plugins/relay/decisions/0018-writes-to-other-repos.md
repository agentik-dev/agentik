---
adr: 18
title: Writes to other repos
status: accepted
area: The orchestrator row
date: 2026-12-12
supersedes: 6
source: the owner's answer to question 19, in the hq session 2026-12-12-5: accept
---
# ADR 18: Writes to other repos

## Context
ADR 6 keeps every write to a second repository in an attended session, since a run with no one watching must not change a repository other than the one it was started in. The suite's design for one runner core and detached sessions (design 53 of the suite's hq) adds the service session: `serve` holds an hq's coordinating session as a headless process with no one at it. An hq session's work is to write in the repositories of its folder, under that hq's own ledger. The owner's answer of 2026-12-09 gives a service session an hq session's authority and no more, and the design lists this entry among those amended when `serve` is built.

## Decision
An orchestrator row writes only its own repo. It reads a sibling repo as plain files and files a cross-repo ask as an intake file in its own `history/sessions/`. Work that writes several repos, such as example-ops's cross-repo moves, stays in an attended session, with one exception: an hq's service session, which writes in the repos of its folder only as that hq's own ledger lets an hq session write.

## Consequences
A contributor who needs work in several repositories runs it in an attended session or leaves it to the hq's service session; an orchestrator row still files a cross-repo ask as a file in its own repository. The exception widens no grant: what a service session may write is what its hq's ledger already lets an attended hq session write.
