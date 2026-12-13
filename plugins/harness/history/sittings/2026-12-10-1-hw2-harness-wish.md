# Sitting 2026-12-10-1: hw2-harness-wish, the wish list's small rows

| item | value |
|---|---|
| goal | fix what a small change fixes among n1, n2, n7, n9, n12, n13 and two rows filed from the cx1 reviews; leave the rest with a reason |
| budget | builder, about 80 tool calls |
| pin | main `709afc7` |
| window | 1000k |
| agents | 0 |

## Done-ness
- [x] the sitting's page written at open: this file; a small change (suite entry 17), no packet
- [x] n15 filed and fixed: `spawn` on a service answer that is not an object
- [x] n16 filed and fixed: a malformed `ANTIGRAVITY_LS_ADDRESS` gives a traceback
- [x] n12: the `help` form's refusal line
- [x] n1, n2, n7, n9, n13 read and left with a reason
- [x] tests red at the pin and green; lint, doclint, hygiene clean; the full check queued through the gate after the last commit

## Handover
- n15: `_create_answer_problem` is the one reading of a `CreateConversation` answer's shape, for spawn and respawn; under `--json` spawn now exits 2 on a non-object answer too, as the text form does (it printed the body and exited 0)
- n12: a flag before `help <alias>` is refused with `agentik harness help <alias>` and `<flag> is not read before help <alias>`; the verb form is unchanged
- left: n1 needs a design (no step-log format is recorded); n2 is in `plugin/lib/agentik_suite/`, outside this row's scope; n7 needs `auggie`, not on this Mac; n13's own fix is none, and `-- tasks x` still refuses exit 2 as at base
- Version 0.4.5 in the last commit under plugin/ (no stamp target here)
- decide, owner: n9, whether `--host agy` and `--host claude` on `--lane api` refuse as auggie does (consumer: `exec`'s exit code; both run on the api lane today, `host: api`)

## Waits on the owner
- none

## While waiting
- none

## Next act
The full check (queued after this commit); then review 1.

## Exit
closed: n12, n15 and n16 fixed at 0.4.5; n1, n2, n7, n9 and n13 left with a reason; the full check queued through the gate
