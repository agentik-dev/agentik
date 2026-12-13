---
spec: 12
title: When one model's limit is hit, should only that model's rows pause
status: accepted
area: Usage limits
date: 2026-10-12
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 12
---
# Spec record 12: When one model's limit is hit, should only that model's rows pause

## Statements
- 12.1 `pauseFor` MUST set a pause's `Scope` to the limit's `Scope` when the limit's `Kind` is `stream.KindModel` and it names a reset.
- 12.2 `ofModel` MUST report a row's model as in a scope word only when the model, lowered and cut at every rune that is not a letter or digit, holds that word as one piece, or when the scope is empty.
- 12.3 `night.Run` MUST kill and pause only the running rows that `inScope` reports in a model pause's scope, and keep the other rows running.
- 12.4 `night.Run` MUST NOT start a row that `inScope` reports in the paused scope while the run is paused.
- 12.5 `pauseFor` MUST set the wake of a limit that names a reset to that reset plus `WakeSlack` (2 minutes).
- 12.6 `pauseFor` MUST leave `Scope` empty for a `stream.KindWindow` limit, so that its pause holds every row.

## Coverage
- 12.1 to 12.5: When one model's own limit is hit and names its reset, only that model's rows pause; rows on other models keep running, and the paused rows continue at the reset (packet AR71).
- 12.6: The five-hour window's limit still pauses the whole night, as the owner ruled on 10-10.
- context: Entry 15 carries this sentence, by citation.
