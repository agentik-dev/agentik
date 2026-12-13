# Sitting 2026-12-10-2: cw2a-suite-rows, the fix round after review 1

| item | value |
|---|---|
| goal | brief 2 of cw2a-suite-rows: F1 (n315's whole id case-folded), N3 (a blank `--say` is none), N1 and N2 in the records |
| budget | builder, about 80 tool calls |
| pin | branch head `5922d2f` (0.4.6; 0.4.7 at the end, the coordinator's choice) |
| window | 1000k |
| agents | 0 |

## Done-ness
- [x] the sitting's page written at open: this file; the earlier check job `20261210-053652-6601` dropped
- [x] F1 (6307dc1): `_sources` compares a public tool's id and an installed id's marketplace part case-folded, held by the review's probe as a test
- [x] N3 (61d6b99): `inbox answer --say " "` refused as none, held by a test
- [x] N1, N2: build-1's n306 reads `left`; build-2 says n305's dead-key check is a new row for the landing
- [x] version 0.4.7 (00aae6f), the coordinator's choice after the fix commits changed plugin/; plugin-version-check exits 0; check 20261210-054141-6607 dropped
- [x] the full check queued through the gate after the last commit

## Handover
- N2: n305's dead-key check is a new wish-list row for the landing to file (consumer: the landing).
- A small change (suite entry 17): no packet; the record is agentik-hq's `history/rows/cw2a-suite-rows/build-2.md`.

## Waits on the owner
- none

## Next act
The check's result; then review 2 of the branch or the landing.

## Exit
closed: F1 and N3 built with tests red at 5922d2f; N1 and N2 in the records; the full check queued through the gate
