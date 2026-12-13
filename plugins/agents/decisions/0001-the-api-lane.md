---
adr: 1
title: The API lane
status: accepted
area: The API lane
date: 2026-11-24
source: amended 2026-12-08, the owner's answer to decision 4, the owner's answer in agentik-agents session 2026-12-08-1, given through the session's one batch
---
# ADR 1: The API lane

## Context
(2026-11-24; amended 2026-12-08, the owner's answer to decision 4, the owner's answer in agentik-agents session 2026-12-08-1, given through the session's one batch)

## Decision
The API lane, the fanout verb and the api verbs of agentik-agents, is off unless the one file in the account's own home turns it on. A shard runs on the API key alone, behind the wall, and reads only, unless its type is a writing type, which the user file enables for the repos it lists and which writes one new worktree that the lane commits and never pushes. The two ceilings, one per fan-out and one per day, guard against an accident, and the Console's spending limit is the wall on money. A session with live shards reports their count by type. A writing job may name check commands, which the lane alone runs, at a writing shard's request during its turn or after its turn, in that shard's worktree or in the job's trial-merge worktree, inside the sandbox with the network cut, under a wall-clock and a memory cap, for any repo the user file lists for writing and only where a probe has proved that sandbox on the machine. A job may hold several writing shards, each with its own worktree, and each writing shard's record states whether its check passed.

## Consequences
