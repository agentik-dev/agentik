# Sitting 2026-12-09-3: cw1b-suite-in-harness, six suite wish-list rows built where their code lives

| item | value |
|---|---|
| goal | the shared wish-list rows n154, n204, n212, n233, n313, n336, built in `plugin/lib/agentik_suite/` and its tests |
| budget | builder, about 80 tool calls |
| pin | main `69e1480` |
| window | 1000k |
| agents | 0 |

## Done-ness
- [x] the sitting's page written at open: this file
- [x] n212: the interrupted init leaves nothing beside DIR, held by a test
- [x] n154: a mended `config` line is offered only where its first name is a tool here
- [x] n204: `status` and `inbox` reach a tool through the finder, as `config` and `doctor` do
- [x] n313: the lone `v` after `-` or `_`, held by a test
- [x] n233, n336: left, each with its reason in the build's record
- [x] the version moves to 0.3.5; tests green on 3.12, 3.15 and /usr/bin/python3; lint, doclint, hygiene over main..HEAD clean
- [x] the full check queued through the gate after this commit; its job id goes to the coordinator

## Handover
- A small change (suite entry 17): no packet; the rows and their reasons live in the build's record.
- The page is named `2026-12-09-3-cw1b-suite-in-harness.md`, since row hw1-harness-wish works beside this one and may take `2026-12-09-3.md`.
- decide, owner: the landing (consumer: the merge with row hw1-harness-wish). The version lives in `plugin.json` and in `agentik_harness/__init__.py`, which a test holds equal; this row moved that one line in hw1's folder to 0.3.5. The second row to land takes the next patch.
- n154's choice: a one-word `config` search word that is no tool's name (`confg branch`) is now mended to the help line of config, since `offer` reads no tool's answer.

## Waits on the owner
- none

## While waiting
- none

## Next act
Review 1 of the branch; a red check goes to a fix round.

## Exit
closed: n154, n204 built, n212 and n313 held by tests, n233 and n336 left; the full check queued through the gate
