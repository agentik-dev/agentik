# Refuter round: slice-5, the band (agentik-observer, branch slice-5 at 20d37a2, base 42981f4)

3 blocking, 1 non-blocking, 9 observations.

## What was checked and held
1. `make check` exits 0 in 26.8 s. It ran 229 tests, all OK, and hygiene found 0 hits outside the allowlist. `validate` passed with no `gating hook` line, `modtest` passed 38 of 38 (19 on each surface), `decisions render --check` passed, and `readme: fresh`. The tree was clean afterwards.
2. Acceptance lines:
   - A1 16, A2 26, A3 31, A4 11, A5 1.
   - A6 0, and the grep finds only `session.start` and `ui.render`.
   - A7 1, A8 0.
   - A9 0: the sidecar checks, and `cmp` shows README.md is a byte copy of source.md.
   - A10 1: the slice-5 line.
   - A11, through the kit with a fresh root each time: `watch --ticks 1` writes 175 B with six keys, `at` 1792152000, `fresh_s` 180, §6 line 1's line, `waits` true; `--every 300` gives `fresh_s` 900; `report --peek` writes 176 B with `report` and 300; `status` and `status --json` leave the directory empty.
3. `make modtest` with PATH=/usr/bin:/bin prints `modtest: unrun, no claude on PATH` and exits 2.
4. Ruling 1a:
   - `band_line` counts only the three owner ranks, then the questions per repo (F4).
   - `first:` takes the first move sorted by rank, the order report.py and watch.py use.
   - Moves come only from those three verdicts and `question_moves` (verdict.py:606-691), so the counts, `first:` and `waits` cannot disagree.
5. The §3 interfaces match: `band_line`, `path`, `facts`, `write`, and `observer.band` as `{text, waits}`.
6. The Mod:
   - The age, stale and 24 h rules, and the -60 s rule, inclusive at -60 on both sides as in Python.
   - `~/` is expanded (F5); `isInteractive` is read as agentik-session reads it (session.ts:193).
   - It reads once at start, then once every 30 s; both `.catch` handlers call `next(e)`.
   - It composes with another band as agentik-session's does (session.ts:334-364).
   - Probes under the engine's kit: P1, `env.get` throwing after `next`, runs the chain beneath once; P5, two starts (a reload), still makes one read per 30 s.
7. F8 and F9: the tick's catch and its record count (14 lines, none repeated) hold. §6 line 4 (a failed second read leaves the file byte for byte) holds in test_watch.
8. The wall: DECISIONS, OPEN-QUESTIONS, CLAUDE, HANDOFF and guard.py untouched; every changed path is in the may-touch row except the sitting's charter; no added line holds a private name, path, IP or email (grep).
9. Ledger entries 1 to 6: no conflict. Entry 6 amends entry 4 for the band alone.

## Findings

F1 BLOCKING (observer/watch.py:291-296; ruling 1b, F8). On a TTY the headline error line is wiped in the tick that prints it.
- The line goes to stderr, then `_lead` (watch.py:259-263) writes `\x1b[H\x1b[2J`.
- Probe: `watch --ticks 2 --every 1` on a pty from `pty.openpty()`, with `headline.json` made a directory so the replace fails. Every `watch: headline.json was not written: [Errno 21] Is a directory ...` line is the last thing before a clear; the final screen holds none.
- So the owner never sees the error on watch's own surface while the band reads `stale; is watch running?`. On a pipe the line survives, which is why test_watch passes.
- Fix: print the error after the screen, or carry it on the screen.

F2 BLOCKING (observer/headline.py:61-69, cli.py:376; review-band-r1 F1). The design round's F1 is still reachable with one more report.
- The keep rule fires only when `writer` is `watch`, and a report writes `writer: report`.
- Kit probe: a watch file at NOW-10 with `fresh_s` 1800 (as `--every 600` gives); `report --peek` at NOW keeps 1800; `report --peek` at NOW+20 writes 300, so stale from NOW+320 while the watch next writes at NOW+590.
- That is false against headline.py:8-10 ("a report never makes a running watch look stale") and SKILL.md:83. Ruling 1b's letter is met; the behavior the slice claims is not.
- Fix: keep max(300, the fresh_s on disk) while the file on disk is fresh, whoever wrote it.

F3 BLOCKING (observer/headline.py:68, cli.py:375-379). A valid-JSON `headline.json` crashes `report`.
- Python's json reads `"fresh_s": 1e400` as inf, and `int(inf)` raises OverflowError, which `except (GuardError, OSError, ValueError)` does not catch.
- Kit probe: `report raised OverflowError: cannot convert float infinity to integer`; afterwards the directory holds only `headline.json`, no record and no cursor. Before this slice, report never read this file.
- Fix: treat a non-finite `at` or `fresh_s` as absent in `report_fresh_s`, or catch OverflowError there.

F4 NON-BLOCKING (README.md:35, the same line in design/readme/source.md). The README says `report`'s `fresh_s` is 300 and leaves out the rule that a report keeps a fresh watch's `fresh_s`; tests/test_report.py `test_a_fresh_watch_file_keeps_its_fresh_s` asserts 1800.
- Fix: add "or the watch's own while its file is fresh".

## Observations (unfinished or not reproduced)
- `at: null` draws nothing rather than `unreadable`: `Number(null)` is 0, which reads as past 24 h (probe P3). `fresh_s: null` would read stale at once (not probed).
- `refresh`'s outer catch keeps the last value when the clock or state call fails, where band-r1 §1 says any error draws nothing. No `clock.now` fault was injected.
- A `fresh_s` over 24 h (`--every` over 8 h) is hidden by the 24 h rule. Reasoned only.
- SKILL.md:83-84 says a session "never writes the file", but `/observer:report` (commands/report.md:7) runs `report`, which writes it.
- With an empty HOME the Mod leaves `~/obs` literal, where Python's `expanduser` falls back to the password database; a relative override resolves against different working directories. Not probed.
- The charter says "228 tests OK"; this run counted 229.
- The charter sits outside the packet's may-touch row; the builder noted it, and ledger entry 17 asks for it.
- §6 line 7's "no hook skipped" was not checked on its own.
- §6 line 14, the live proof, is still owed by hand outside `make check` (F9).
