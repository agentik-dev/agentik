# Sitting 2026-10-16-5: helper-order, rule (b) yields to a fresh helper

| item | value |
|---|---|
| goal | rule (b) yields to a fresh helper on an Agent or Task call; the why says `an Agent call` |
| budget | 25 turns, 180k context; charter current at 80% |
| pin | efa5f52 |
| window | 200k |
| agents | 0 |

## Done-ness
- [x] charter written at open: this file
- [x] `rule_stuck_b` yields to a fresh helper sign, one `helper_signs` both rules read; `article` picks `a` or `an` in (b)'s why and its You move (727a174)
- [x] two tests in `tests/test_verdict.py`, both failing on main; the suite 157, OK
- [x] the finding's line out of NICE_TO_HAVE; the fixtures README's watch paragraph says `waiting-helper` still waits at 12:15
- [x] gates: `make test lint doclint hygiene`

## Handover
- open by level: none
- Choices, each with its consumer:
  - The helper sign is `rule_waiting_on_helper`'s own test (a fresh call, or helper activity fresh and newer than activity), not the design row's looser wording (helper activity within the window, newer or not). Consumer: `rule_stuck_b`.
  - The fixtures README's old line (`waiting-helper` reads stuck (b) by 12:10, so a quiet test reads at most at 12:05) was false after the fix; it now says the clock alone changes no verdict before 12:17 (`waiting-you-respawn-stop` reads gone), traced minute by minute. Consumer: `tests/test_watch.py`'s authors.
- The design amendment sits uncommitted in the main checkout, not on this branch; the coordinator lands it.

## Next act
Hand back to the coordinator: branch `helper-order` for review and merge; `make check` is the coordinator's on main.
