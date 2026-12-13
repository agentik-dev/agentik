# Sitting 2026-12-10-1: cw2b-suite-rows, commons' wish-list rows n321 to n348 triaged and the small ones built in the suite's code

| item | value |
|---|---|
| goal | commons' rows n321 to n348: the small ones on `plugin/lib/agentik_suite/` built with a test red at the pin, the rest left with a reason |
| budget | builder, about 80 tool calls |
| pin | main `709afc7` |
| window | 1000k |
| agents | 0 |

## Done-ness
- [x] the sitting's page written at open: this file
- [x] triage: rows on commons' own files, gone code, decided behaviour and outside races left with a reason
- [x] init.py rows: n341, n342, n343, n345, n346, n347 held by tests; n344 left (fixed in the fix round)
- [x] inbox.py rows: n322, n323 held by tests
- [x] issues.py rows: n330, n332 held by tests; n331 left
- [x] tests green on 3.12, 3.15 and /usr/bin/python3; lint and doclint clean
- [x] the version moves to 0.4.7 on the coordinator's ruling (hw2 0.4.5, cw2a 0.4.6, this row 0.4.7); the full check queued
- [x] fix round of review 1 (pin `0004a72`, about 40 tool calls): F1, a timed-out close keeps `err.issues.write.timeout`, `1035531`
- [x] fix round: F2, n344, the undo removes DIR only where this run's rename made it
- [x] fix round: tests green on 3.12, 3.15 and /usr/bin/python3, lint, doclint and hygiene clean; version 0.4.8 on the coordinator's ruling (cw2a takes 0.4.7), plugin-version-check exit 0; the check queued once

## Handover
- A small change (suite entry 17): no packet; the rows and their reasons live in the build's record.
- The page is named for the row, since another row works beside this one on 2026-12-10.
- The version: the coordinator ruled the landing order hw2 (0.4.5), cw2a (0.4.6), this row (0.4.7), and gave this row the one `VERSION` line in `plugin/lib/agentik_harness/__init__.py`.
- n341's choice: SIGINT and SIGTERM are blocked (held, then delivered) across `mkdtemp`, not ignored, so a signal there still ends init after the stage is removed.
- n323's choice: `tools.run_all` gains an optional `drop` keyword (keys whose stdout is read and thrown away); with no `drop` the call is as it was.
- n330, n332: two new messages in `agentik_term/messages.md`, `err.issues.write.posted` and `err.issues.closed`, each exit 1.

- n344's choice (fix round): `_staged` sets a `renamed` flag with the rename, both inside one `_hold`/`_release`, and `_back` takes it; a stage gone without that rename leaves DIR to whoever made it.

## Waits on the owner
- none

## While waiting
- none

## Next act
The coordinator reads the fix round's check; review 1's two blocks are built.

## Exit
closed: n322, n323, n330, n332, n341 to n347 built with tests; the rest left with reasons; review 1's F1 and F2 fixed; version 0.4.8; the fix round's check queued through the gate
