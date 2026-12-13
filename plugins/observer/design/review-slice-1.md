# Review of slice-1 (refuter round 1, 2026-10-16)

Verdict: 2 BLOCKS, 5 NON-BLOCKING. Head 9de85d5. `$T` is a temp copy of `tests/fixtures`; each run sets the three roots and `XDG_STATE_HOME` to temp folders, puts a fake `agentik-agents` first on PATH, and passes `--ps ps.txt --now 2026-10-16T12:00:00Z`.

Acceptance: A1 1, A2 31, A3 10, A4 25, A5 24, A8 0, A9 6; the suite runs 127 tests, OK. A6: `status --json` lists 13 live of 15 known, each with a verdict. A7: `report --peek` prints 12 lines, the You line second, and the state folder holds only `record.jsonl`, with no cursor.

Record: after `status` the state folder does not exist. Two `report` runs leave 14 lines, then 28 (13 session lines and 1 tool line each). There is no dedupe, the keys are exactly §3.6's, and there is no handling field.

§7: every invariant has a named test in `test_verdict`, `test_sources`, `test_cursor`, `test_report` or `test_roots`. Two examples are `test_order_the_earlier_rule_wins` and `test_pretooluse_one_second_past_meter_does_not_fire_b`; the latter tests its two conditions one at a time.

Guard, refused: `-c`, `--output=`, `--out=`, `-p --ext-diff`, `git -- log`, `--exec-path=`, `worktree add`, bare `status`, `/usr/bin/git`, and `sh`. `-C` with a path holding a space is safe, since argv is a list. `log -n --output=X` reaches git, which reads X as the count and exits 128; no file is written. `guard.write` refuses `..`, a symlinked folder, a dangling symlink, and the root itself.

Hygiene: `scripts/hygiene` reports 0 hits outside the allowlist. The branch diff holds no owner path, email, host or address.

## F1. A misshapen file overrides the verdict order. BLOCKS
`decide` runs `rule_unknown` right after `gone` whenever `errors` is not empty, before limited, stuck and waiting. That includes files no rule reads: `request.json`, `resolved.json`, `charter.json` and `calls/*`. This conflicts with §3.3 ("the first rule that fires wins", unknown last) and with ruling 2.
Evidence: `printf '{\n' > $T/state/session/sessions/62a565e4*/request.json`, then `status --json`. Session 62a565e4 changes from `stuck: (b) a Bash call open since 04:10 (49 min)`, level `S2`, with a You move, to `unknown: request.json misshapen: not JSON`, level `''`, with no move. The tool line already records the file. Fix: keep unknown last, or limit the precedence to the stamp files and `meter.json` and amend §3.3.

## F2. `guard.run` starts a program that the repo's config names. BLOCKS
The admitted `git -C <repo> --no-optional-locks status --porcelain` runs the repo's `core.fsmonitor` hook.
Evidence: a temp repo with `git config core.fsmonitor <script that touches a marker>`; the argv through `guard.run` creates the marker. No option trick is involved; every argv check holds.
`guard.py` is unchanged here, but slice-1's `sources.git_dirty` is its first caller, on every `status` and `report` for each watched repo. That breaks §3.8 (only three programs; never a write in a repo) and `guard.py`'s own claim that no configured program runs. With `core.fsmonitor=true`, the observer would start git's daemon, which outlives it.
Fix: give `guard.run`'s child env `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=false`; with it the hook did not run. Check `log.showSignature`/`gpg.program` too (not tested). The fix falls outside the packet's may-touch for `guard.py`, so the coordinator routes it.

## F3. A6 reads 13, not 14. NON-BLOCKING
A hand run cannot place the tail, so `nostamps` (92cd321b) reads gone. The fixtures README on main gives 13 without the tail, so A6 is met. By hand, 35bb716b reads `busy` because its charter sits under the unmapped `/opt/work`; the kit's mapped run reads `waiting on you`.

## F4. Rules read fields the design does not name. NON-BLOCKING
- `rule_gone` skips a ledger row when the ps elapsed time puts the process's start after the row.
- `rule_busy` narrows "a row not idle" to `running`.
- The pacing's waiting count is never read.
- An unreadable state dir reads unknown before `gone`.
Each is logged in the charter; fold them into §3.3.

## F5. The record is rewritten whole on each append. NON-BLOCKING
`record.append` reads the file, adds the lines and replaces it. Two concurrent writers, such as `watch` and a hand-run `report`, lose lines, and the cost grows with the file. An O_APPEND write through the guard would make "append-only" literal. Gone sessions get no session line, so hq never sees a session end.

## F6. The report can be misread. NON-BLOCKING
- Times are local with no zone mark: `--now ...T12:00:00Z` prints `Observer 05:00` here, and the kit runs on UTC, which hides it.
- In A7 the two waiting-on-you sessions never appear by name. Their moves fold into `You: and 3 more`, and their lines into a `+8 more in status` that hangs off an unrelated line: `beacon/9f8e7a6e: limited: rate_limit +8 more in status`.
- The Tools line names the chain and RESPAWN twice.
- `status` evidence prints full sids where the column cuts to 8.
- The helper evidence names the call file `toolu_...`.

## F7. The guard admits any argument after `agentik-agents status` and after `ps`. NON-BLOCKING
`check(["agentik-agents","status","--anything-at-all"])` passes, where ruling 4 names one form. This was already on main.
