# Sitting 2026-12-10-1: cw2a-suite-rows, the suite's low-hanging wish-list rows

| item | value |
|---|---|
| goal | the shared wish-list rows n233 and n291 to n320, triaged; the small ones built in `plugin/lib/agentik_suite/` and its tests |
| budget | builder, about 80 tool calls |
| pin | main `709afc7` (0.4.4) |
| window | 1000k |
| agents | 0 |

## Done-ness
- [x] the sitting's page written at open: this file
- [x] n300: a failed uninstall's `ran:` row in remove's close is marked failed, held by a test
- [x] n302: a child's line of escape sequences alone is not its last line, held by a test
- [x] n305: the five dead `doctor.records.*` keys gone from `messages.md`, held by a test
- [x] n315: a marketplace part in another case is compared with the public name case-folded
- [x] n319, n320: `inbox`'s `--pick=x` named whole; `inbox answer`'s empty value read as none
- [x] n299: `prog.typed_starts`, the one public answer `Command.by_door` reads
- [x] the version moves to 0.4.6 (the coordinator: hw2 0.4.5, cw2a 0.4.6, cw2b 0.4.7); tests green on 3.15 and /usr/bin/python3; lint, doclint, hygiene clean
- [x] the full check queued through the gate after the last commit

## Handover
- A small change (suite entry 17): no packet; each row's verdict and reason live in the build's record.
- The page is named `2026-12-10-1-cw2a-suite-rows.md`, since another builder works in this repo beside this row.
- decide, owner: the landing (consumer: the merge with the builder in `plugin/lib/agentik_harness/`). The version lives in `plugin.json` and in `agentik_harness/__init__.py`, which a test holds equal; the coordinator set 0.4.6 for this row, both files this row's for that one line.
- Left rows and their reasons are in the build's record; n313 is fixed at main (row sv2), n293, n295 and n306 name files no longer in the suite.

## Waits on the owner
- none

## While waiting
- none

## Next act
Review 1 of the branch; a red check goes to a fix round.

## Exit
closed: n299, n300, n302, n305, n315, n319, n320 built with tests; the rest triaged with reasons; the full check queued through the gate
