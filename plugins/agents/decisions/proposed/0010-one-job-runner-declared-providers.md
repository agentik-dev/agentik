---
adr: 10
title: One job runner, declared providers
status: proposed
area: The job runner
date: 2026-12-19
---
# ADR 10: One job runner, declared providers

## Context
(2026-12-19; a draft from hq design/64, sections 2 to 6, after its one refuter round; the owner accepts it at the landing of that record's step 1)

## Decision
Work on another model runs as a job of the one job runner, the fanout verb, whose worker is answered by a declared provider: the API with a key, or any server that speaks the Messages API form. No second runner is built, and a job that names no provider behaves as it did before this decision. A provider with no price costs zero and is bounded by time, turns and tokens; the key file is never decrypted for it. A worker for an endpoint on this machine reaches that endpoint's port and no other. A writing type holds Read, Edit, Grep and Glob and no shell, and a writing job runs only in a repository the user's file lists, whatever its provider. Inside an interactive session a local model only reads, through agents that a hook holds to the workspace, and writes or runs a test only as a job. The router serves that one case: it sends none of the session's credentials to a provider and follows no redirect.

## Consequences
ADR 1's sentence that a shard runs on the API key alone holds for the provider of kind anthropic; a shard of an endpoint provider runs on that provider's own credential, or on none. ADR 1's switch in the user's file turns the paid kind on; an endpoint provider is on where the user's file declares it. The two in-session agents that held Bash, Edit and Write are removed.
