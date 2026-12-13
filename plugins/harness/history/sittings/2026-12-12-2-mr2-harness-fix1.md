# Sitting 2026-12-12-2: mr2-harness fix 1, a checkout is a clone or a listed component

| item | value |
|---|---|
| goal | review 1's rulings: F1 (a folder is a checkout only where it holds its own `.git` or the `components.tsv` at its work tree's top lists it), N3 riding (a repo two tools share is pulled once), N2 (the root's edit gates named as a need) |
| budget | builder, about 90 tool calls |
| pin | branch head `989f08b1d` (0.5.1), main `b4d941a9e` |
| window | 1000k |
| agents | 0 |

## Done-ness
- [x] F1: `_is_git_checkout` takes a folder with its own `.git`, or a component folder the `components.tsv` at its top lists, matched by identity (`os.path.samefile`), not text; the sibling probe, the recorded sources and the clean check all use it
- [x] N3: `checkouts.repo_key` (the git top's device and inode); `update` plans and runs one pull per repo, each tool's reinstall kept
- [x] 13 new tests in `tests/test_mr2_source_repos.py`, 8 red at the pin, all green now; the case-insensitive two probe the temporary folder and skip elsewhere
- [x] the version line: 0.5.2, one above the branch's 0.5.1, in its own commit (`8c28aaeaa`)
- [x] every step of `check-unlocked` run by hand green (both interpreters' tests, 285 each; lint, doclint, recordlint, hygiene, version, descriptions, decisions, readme sidecar, em-dash); the full check queued through the gate on this commit
- [ ] owed: the re-sync from commons once its row is on main (main is still `b4d941a9e`)

## Handover
- decide, owner: the coordinator, consumer the root: a root `.claude/edit-gates` naming this component's twelve gated paths under `plugins/harness/` (its own `.claude/edit-gates`: the three ledger files, `decisions/`, `spec/` and `preferences/` records, `SPEC.md`, `PREFERENCES.md`), since the session guard reads the git top's list only (review 1 N2)
- the hygiene range scan still needs commons' fix (see the first sitting's handover); `main..HEAD` now reports 31 hits, the one more a word of this page, excused by the component's own allow file

## Waits on the owner
- none

## Next act
The re-sync from commons once its row is on main, then the full check through the gate.

## Exit
closed: F1 and N3 built with tests, N2 named for the root, 0.5.2; the check queued; the re-sync from commons owed
