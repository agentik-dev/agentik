# Sitting 2026-12-12-5: mr2-harness fix 4, the fix of review 3

| item | value |
|---|---|
| goal | review 3's blocks F1 to F7 (rules 2a, 5a and 1 of hq's bounded-lookup ruling, cases 13 to 18, the exact-marks and deepest-candidate tests; the status bar's question count at the ledger's folder); R11 (no `render --ledger`; the ledger step with no flag names the file it read; an allow row for the two range-scan hits in `c38ce818d`); one version step |
| budget | builder, about 90 tool calls |
| pin | branch `mr2-harness` at `5c32888b2` (0.5.3); main merged at `b37002223` |
| window | 1000k |
| agents | 0 |

## Done-ness
- [x] F1 to F5: the marketplace file read as rule 2a has it (a regular file of at most 1 MiB, by `lstat` then `O_NONBLOCK|O_NOFOLLOW` and `fstat`; any exception registers nothing; duplicates in a set; a NUL source skipped), containment by identity (rule 5a); cases 13 to 18 and the two required tests, 5 red at the pin, green now
- [x] F6: the top from `git rev-parse --show-toplevel`, `GIT_DIR` and `GIT_WORK_TREE` dropped for the call; a path not made yet starts at its nearest existing folder, as the walk did; 3 tests red at the pin (two links, an empty `.git` folder), a fourth guards an exported `GIT_DIR`. One commit with F1 to F5, since both rewrite `find_ledger_top`
- [ ] F7: the band's open-question count at the ledger's folder
- [ ] R11: `render --ledger` removed; the Makefile step with no flag; the log line names the file
- [ ] R11: the allow row for `c38ce818d`'s two hits
- [ ] the version, one step above 0.5.3, in its own commit
- [ ] the check through the gate, queued once after the last commit

## Handover
- none yet

## Waits on the owner
- none

## Next act
F7.

## Exit
open
