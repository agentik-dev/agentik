---
format: 2
---
# Decisions

<!-- Generated from decisions/ by `agentik decisions render`; never edit this file. -->

## In force

### The API lane

#### ADR 1: The API lane

The API lane, the fanout verb and the api verbs of agentik-agents, is off unless the one file in the account's own home turns it on. A shard runs on the API key alone, behind the wall, and reads only, unless its type is a writing type, which the user file enables for the repos it lists and which writes one new worktree that the lane commits and never pushes. The two ceilings, one per fan-out and one per day, guard against an accident, and the Console's spending limit is the wall on money. A session with live shards reports their count by type. A writing job may name check commands, which the lane alone runs, at a writing shard's request during its turn or after its turn, in that shard's worktree or in the job's trial-merge worktree, inside the sandbox with the network cut, under a wall-clock and a memory cap, for any repo the user file lists for writing and only where a probe has proved that sandbox on the machine. A job may hold several writing shards, each with its own worktree, and each writing shard's record states whether its check passed.

#### ADR 2: The bar that retires the older fan-out tool

The older fan-out tool that scripts/measure compares the lane with is retired once two clean cards each show no leak where the older tool holds, answers within one, and a median cost a shard within a quarter on the same model. Its checkout stays until 2026-12-31 whatever the cards say.

#### ADR 8: The API lane's sign-off bar

The API lane is signed off at 1.46.0 under hq decision 20, principle 6. Its S4 rows in NICE_TO_HAVE.md stay filed and are read when a packet touches their area; a row becomes a build only when it is a reproduced correctness or safety bug, or when the owner asks for the work.
