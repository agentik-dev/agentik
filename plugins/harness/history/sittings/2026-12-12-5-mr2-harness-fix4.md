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
- [x] F7: the band's open-question count at the ledger's folder (`band._count_open_questions` through `find_ledger_top`); 1 test red at the pin, green now. The status bar starts no subprocess (`test_statusline_caches_quota_for_band_and_hooks_without_subprocess`), so it passes the lookup a `top=` from the walk over the resolved path
- [x] R11: `render --ledger` and `sync_agents_md`'s `ledger_dir=` removed; the Makefile step runs `render --check`; the log line `render: read <file> (agentik-decisions exit <n>)` under default discovery; 3 tests red without the change. Run in `plugins/harness`: `render: read <wt>/plugins/harness/DECISIONS.md (agentik-decisions exit 0)`
- [x] R11: the allow row for `c38ce818d`'s two hits (`.hygiene-allow`, `tests/test_mr2_linked_component.py: email`, with its reason); commons' copy on `main..HEAD` from the component's folder: 21 commits, 0 hits outside the allowlist, exit 0
- [x] the version, 0.5.4, one step above 0.5.3, in its own commit
- [ ] the check through the gate, queued once after this commit (`main` at `b37002223`, already merged); single tests 321 OK under both interpreters, doclint and recordlint clean

## Handover
- decide, owner: hq, consumer the review: the status bar's question count takes its top from the walk over the resolved start folder (`find_git_top(realpath(cwd))`), not from `git rev-parse`, since an existing test forbids any subprocess on the status bar's path; an empty `.git` folder below the ledger's folder would make the count 0 there

## Waits on the owner
- none

## Next act
The check's result, at the coordinator.

## Exit
closed: every item of brief 6 built and committed; the check queued through the gate after this commit
