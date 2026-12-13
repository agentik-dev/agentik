---
adr: 12
title: When one model's limit is hit, should only that model's rows pause
status: accepted
area: Usage limits
date: 2026-10-12
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 12: When one model's limit is hit, should only that model's rows pause

## Context
(2026-10-12; the owner's answer to decision 12, the owner's word in the observer session, 2026-10-12, entered 03:18)

One model's own limit leaves the account's other models free, so pausing every row for it wastes the run; the account's five-hour window binds every model, so its limit still pauses all rows. Evidence: `pauseFor` in `internal/night/pause.go` gives a pause on a `stream.KindModel` limit the limit's `Scope` and any other pause an empty one; `ofModel` matches a row's model against that word; in `night.Run` (`internal/night/night.go`) `widen` takes the hit's scope, `holdRunning` with `inScope` kills and pauses only the running rows in it, and `PickIn`'s `Hold` keeps rows in it from starting. A model's limit with no reset stops the run, and one whose wake the run cannot reach shelves that model's rows to the run's end (`late` in `pauseFor`).

## Decision
When one model's own limit is hit and names its reset, only that model's rows pause; rows on other models keep running, and the paused rows continue at the reset (packet AR71). The five-hour window's limit still pauses the whole night, as the owner ruled on 10-10. Entry 15 carries this sentence, by citation.

## Consequences
A contributor who adds a limit kind decides its scope in `pauseFor` and keeps the window's pause unscoped; a test of a model's pause runs one row on the limited model and one on another.
