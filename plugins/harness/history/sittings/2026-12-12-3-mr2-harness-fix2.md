# Sitting 2026-12-12-3: mr2-harness fix 2, a linked component keyed to its clone, and the re-sync

| item | value |
|---|---|
| goal | review 2's F1 (a folder's repo is the repo git acts on there: links resolved before the git top is found), then the merge of main, the re-sync of this component's copies from `packages/commons`, the version line and the check |
| budget | builder, about 90 tool calls |
| pin | branch head `3de24dd68` (0.5.2), main `1fc1acf85` (row mr2-commons merged) |
| window | 1000k |
| agents | 0 |

## Done-ness
- [x] F1: `repo_key` resolves the path's links before it finds the git top; `_is_git_checkout` seeks the listing from the path as spelled and from the resolved path; 2 new tests in `tests/test_mr2_linked_component.py`, red at the pin, green now
- [ ] main merged and the copies re-synced from `packages/commons`, in a commit of their own
- [ ] the version line, where the version check asks
- [ ] the full check through the gate, queued once

## Handover
- decide, owner: the coordinator, consumer the root: a root `.claude/edit-gates` naming this component's twelve gated paths (unchanged from fix 1)

## Waits on the owner
- none

## Next act
Merge main, re-sync from commons, the version line, the check through the gate.

## Exit
open
