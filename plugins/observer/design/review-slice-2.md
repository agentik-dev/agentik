# Review of slice-2 (refuter round 1, 2026-10-16)

Verdict: 1 BLOCK, 5 NON-BLOCKING. Head a0ea3e6. A "kit probe" is a scratch `unittest` module over `kit.FixtureCase`, run from the worktree root with `PYTHONPATH=.`, `watch.sleep` patched and the mutation made in the patched sleep, as `tests/test_watch.py` does; a hand run sets the three roots to the fixtures and a temp folder and passes `--ps tests/fixtures/ps.txt --now 2026-10-16T12:00:00Z`.

Acceptance, run verbatim from the worktree root: A1 11, A2 3, A3 2, A4 0, A5 0, A6 29, A7 11; `tests/run.py` runs 148 tests, OK. A8 by hand: `watch --every 1 --ticks 2` exits 0 and prints two tables; the record holds 14 lines, read 2 adds 0, and the state folder holds only `record.jsonl`.

Held: `--version` prints `agentik-observer 0.2.0`, and the three pins read 0.2.0. `README.md` is a byte copy of the source, and `shasum -c` passes both sums. `scripts/hygiene` reports 0 hits outside the allowlist. `scripts/doclint` exits 0. The skill's description is 168 characters, and each command file is 7 lines. The grep and the AST walk both list the package with `os.listdir`, so `watch.py` is covered. `--ticks 0|x|-1` and `--every 0|1.5` exit 2 with argparse's line. A first read with the session root unreadable exits 2.
- Ctrl-C during a later read exits 0 with `watch: stopped at 12:05 after 1 read` and nothing on stderr. Ctrl-C during the first read prints `... after 0 reads`.
- A `--ps` file removed mid-run gives one stderr line per read, and the run exits 0.
- A vanished session (its folder and `ps` line removed) gets one `gone` line with §3.6's keys and `evidence: []`.
- A short write (1 byte per `os.write`) lands whole. `bytes` raises TypeError.
- The mask, against the clock: 40 reads at 300 s over untouched fixtures (3 h 20 of fixture time) append 8 lines after the baseline. Each is a real verdict change, and no session is re-recorded for an age that moved. A `WAITING 2` becoming `WAITING 3`, a rule letter and a chain name are each recorded (pure `watch.changes`).

## F1. A stamp with an out-of-range epoch kills `watch` mid-run. BLOCKS
`watch.py:120` catches only ReadFailed, UsageError, GuardError and OSError. `tick` calls `record.sightings` (record.py:112), whose meter-lag evidence calls `sources.iso`. On an epoch past year 9999, `sources.iso` raises ValueError, so the loop dies with a traceback. Ruling 4 says a later failed read prints one stderr line and the loop goes on. `status` on the same state exits 0, because it never builds sightings.
Evidence: in a kit probe, between reads write busy's `activity.json` as `{"event":"PreToolUse","tool":"Bash","at":<NOW*1000+60000>}`, a millisecond epoch, then run `watch --ticks 3`. Result: `RAISED ValueError: year must be in 1..9999, not 58761 (after 1 sleeps)`, while `status exit 0`. The traceback runs watch.py:119, then :101, then record.py:112, then sources.py:58.
`"at": 1e300` raises OverflowError the same way, and `status` crashes on it too (slice 1). `report --peek` raises the same ValueError (slice 1's path, now on a loop). A misshapen stamp is the very sighting the observer exists to record.
Fix: catch ValueError, OverflowError and ArithmeticError per read after the first; better, have `sources.iso` and `hhmm` treat an out-of-range epoch as misshapen.

## F2. The mask misses a busy session's stamp name, so a busy session is re-recorded while it stays busy. NON-BLOCKING
Rule busy's why is `<newest main stamp> <age>`. When the newest stamp moves between `activity` and `turn-ended`, the why differs with the verdict unchanged.
Evidence: in a kit probe, write busy's `turn-ended.json` at NOW+200 before read 2 and `activity.json` at NOW+500 before read 3. The record gains `12:05 7f58567f busy | turn-ended 1 min`, then `12:10 7f58567f busy | activity 1 min`.
Other non-age counts are recorded the same way: `night 7 running row 3`→`row 4`, `2 open calls`→`3`, and `(c) ... at 91%`→`92%` (pure `watch.changes`, each recorded). Each conforms to ruling 3, which compares the why, but not to §3.7, which says "when any verdict changes". A session that is working hard will churn the record.
Fix: compare a busy session's why with the stamp name masked too, or compare the name and the rule letter alone for busy and waiting-on-a-helper.

## F3. The mask also swallows a real change in free text. NON-BLOCKING
`AGE` (watch.py:32) masks any `<n> min` or `<n> h`, including inside the waiting-on-you why, which is the charter's own next-act text.
Evidence (pure `watch.changes`, the same sid before and after):
- `WAITING 2: rerun after 5 min` → `WAITING 2: rerun after 50 min` records nothing.
- `WAITING 4 h: owner review` → `WAITING 9 h: owner review` records nothing.
Fix: mask only the shapes `verdict.age` writes in the rules that write them, the `(<age>)` and the busy and helper tails, or carry the age outside the why.

## F4. A second session's identical sighting is never recorded. NON-BLOCKING
The `(tool, what)` key (watch.py:69) has no sid in it, and a misshape's what is `<file> <what>`.
Evidence: in a kit probe, busy's `turn-ended.json` is `[]` before read 1, and idle's becomes `[]` before read 2. Read 2 appends idle's `unknown` session line but no tool line, so the record holds 2 tool lines for 3 sightings. This conforms to ruling 3's key, but it breaks §3.6's "one line per sighting".
The builder says it filed this and the stuck-(b)-over-a-helper item. Both sit only in its charter's Handover; `NICE_TO_HAVE.md` gains no entry, and its may-touch allowed only the F5 line.
Fix: key a sighting on `(tool, what, evidence paths)`. The coordinator moves the two Handover items into `NICE_TO_HAVE.md`.

## F5. A torn append costs the next good line. NON-BLOCKING
`record.append` never reads the file first (ruling 5), so a write that fails partway leaves no trailing newline. The next append joins the fragment, and `record.read` skips the joined line. The old writer repaired a missing newline. The builder logged this as a choice.
Evidence: in a probe, `record.append([{n:1}])`. Patch `guard.os.write` to write 5 bytes and then raise ENOSPC, and `record.append([{n:2}])` fails. Then append `{n:3}` and `{n:4}`. `record.read()` gives `[1, 4]`, so the successful append of 3 is lost.
Fix: after a failed append, the next one in that process starts with a newline (no read needed), so only the fragment is lost.

## F6. "A symlink swapped in after the check cannot lead out" holds for the last part of the path only. NON-BLOCKING
`O_NOFOLLOW` (guard.py:229) guards only the final component of the path.
Evidence: in a probe, patch `guard.make_dir` to swap `state/deeper` for a symlink to an outside folder after the real call, then `guard.append(state/deeper/record.jsonl, ...)`. The outside folder now holds `['record.jsonl']`. The race needs a writer of the same user. The Handover's claim overstates it.
Fix: open the parent with `O_DIRECTORY|O_NOFOLLOW` and use `dir_fd`, or reword the claim.

## Observations
- The 40-read run records, at 12:10, `waiting on a helper` turning into `stuck: (b) a Agent call open since 11:35`. This is the builder's filed verdict-order item. "a Agent" is slice 1's wording.
- A FIFO at the record's path would block `os.open`, and `os.write` returning 0 would loop. Neither was tried.
- My scratch probes left `observer/__pycache__` and `tests/__pycache__` (both ignored) despite `PYTHONDONTWRITEBYTECODE`. I removed them, and the tree is clean.
