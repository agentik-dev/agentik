# Sitting 2026-12-15-2: agentik-observer, ob9-observer-describe fix of review 1

| item | value |
|---|---|
| goal | R9 on branch `ob9-observer-describe`: `describe` judged on the raw argv, so the one accepted form is `describe --json`; `make check` green |
| budget | about 30 tool calls; the page current at each commit |
| pin | 80dd71f12 (the first build's head, 0.11.1) |
| window | 200k |
| agents | 0 |

## Done-ness
- [x] page written at open: this file
- [x] R9 the tests in `tests/test_ob9_describe.py`, one for each form review 1 names (B1: 3, B2: 6), seen red at the pin (9 failures)
- [x] R9 `observer/cli.py`: `_refuse_describe_form` judges the raw argv before the global flags; `tests.test_ob9_describe` 19 OK, `tests.test_cli` 17 OK under 3.9; compileall clean (pyflakes absent); `scripts/doclint` prints nothing
- [ ] gate: `make check` queued last, after the last commit

## Handover
- decide, owner: hq (consumer: review 2): `describe --help` and `describe -h` still print the verb's help (exit 0), as build 1's test asserts; R9's "any other flag" is read as the global flags, so `describe --json --help` also prints help

## Next act
Review 2 of the branch, once the gate's `make check` reads.

## Choices
- the verb is the first raw word not starting with `-`; any argv with that verb `describe` other than exactly `describe --json` is refused, `-- describe` included
- the refusal honours the global flags it can parse (`--ascii`, `--color`), and falls back to the plain writer where `--json` and `--plain` clash

## Exit
- R9 built; the check queued after this commit
