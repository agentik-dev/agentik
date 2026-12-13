# Packet packet: kettle's --quiet flag silences the progress line

| item | value |
|---|---|
| from | the issue "kettle prints a progress line into my scripts' logs" (an imaginary repo, `kettle`, a small Go CLI) |
| pin | main at `0a1b2c3`; branch `packet`, in the worktree the relay makes for the row |
| wall | this repo's worktree only; no push, `--amend`, rebase or merge; no network; no test writes outside a temp folder |
| may touch | `cmd/kettle/main.go`, `internal/brew/progress.go`, `internal/brew/quiet_test.go` (new), `README.md` (the flags' list). Nothing else; `internal/brew/` is read |
| acceptance | `go test ./internal/brew -run '^TestQuiet_' -count=1 -v 2>&1 \| grep -c '^--- PASS'` reads `3`; `go test ./internal/brew -run '^TestProgress' -count=1 >/dev/null 2>&1; echo $?` reads 0; `grep -c -- '--quiet' README.md` reads 1 or more |
| budget | 40 turns, 150k context, $10 |
| verify | `make check` |

## 1. What the source says

The issue: "When kettle runs in cron, its progress line fills my log. I want a flag that turns it
off and keeps the errors."

`internal/brew/progress.go` writes the progress line to stderr on every tick, with no way to turn
it off. Errors go to stderr too, through `brew.Fail`.

## 2. Rulings

1. **R1, the flag.** `kettle --quiet` writes no progress line. Errors are still written, word for
   word as today.
2. **R2, the default.** Without the flag, the output is byte for byte today's.
3. **R3, the README.** The flags' list in `README.md` gains one line for `--quiet`.

## 3. Interfaces

`brew.Options` gains `Quiet bool`; `brew.Progress` returns at once when it is set. No other
signature changes.

## 4. Findings that name this row

None.

## 5. Forbidden reads

Anything outside the worktree; the network.

## 6. Report

The branch and its head sha; each acceptance line, its result at the pin and now; the tests seen
red before the change.
