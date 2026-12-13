# Packet rm-busy-hours-observer: the observer stops reading band.json's `demand`

| item | value |
|---|---|
| from | the coordinating ledger's row rm-busy-hours: the session tool no longer writes a busy-hours schedule (`demand`) into band.json, and the relay dropped its reader; the observer is the last reader |
| pin | this repo's `main` at 66e0cad; worktree `.claude/worktrees/rm-busy-hours-observer`, branch `rm-busy-hours-observer` |
| wall | writes only in the worktree; no test reads the live state roots; no network; no relay verb; no push, no install; `DECISIONS.md`, `CLAUDE.md`, `HANDOFF.md` untouched; no spec record changes |
| may touch | `observer/sources.py`, `observer/verdict.py`, `observer/__init__.py`; `tests/test_verdict.py`, `tests/test_sources.py`, `tests/test_cli.py` (the version lines); `design/readme/source.md`, `design/readme/rendered.sha256`, `README.md` (by `make readme`); `design/observer-r1.md` (two dated lines); `NICE_TO_HAVE.md` (one row out); `pyproject.toml`; `plugin/.claude-plugin/plugin.json`; this packet; the sitting's page |
| acceptance | At the worktree's root, under `/usr/bin/python3`. A1 `tests/run.py tests.test_sources.TestSessionBandDemand` OK; A2 `tests/run.py tests.test_verdict.TestWindowModeNoBandWords` OK; A3 `tests/run.py tests.test_verdict tests.test_cli` OK; A4 `grep -rn -i demand observer tests` lists only A1's and A2's fixtures and assertions; A5 `scripts/hygiene --require-private --commits main..HEAD` exits 0. Baselines at 66e0cad: A1 red (the result holds `demand`), A2 red (the band words print), A3 OK, A4 lists `sources._demand`, `verdict.band_part` and five test lines |
| budget | about 40 tool calls, `claude-opus-5-5`; one commit per ruling |
| verify | `make check` through the gate; one review |

## 1. What the source says (quoted)
The row: "A login with no five-hour window keeps `(week resets HH:MM)` and the seven-day figure; only the `band <name> to HH:MM` words go."

## 2. Rulings
1. **R1, the sources.** `sources._demand` goes; `session_band` returns no `demand` key and no `at` key (only `verdict.band_part` read `at`). A band.json entry that still carries a `demand` of any shape reads as before for every other key and never errs.
2. **R2, the verdict.** `verdict.band_part` goes with its use in `week_ev` and in the limited move. A `none` login's move reads `(week resets HH:MM)` and its evidence `week resets HH:MM, 7d NN%`, whatever band.json holds.
3. **R3, the tests.** `tests/test_verdict.py` loses its demand cases and keeps the week reset, the seven-day figure and the unprintable-figure path. The unprintable band name path goes with the name.
4. **R4, the docs and the version.** `design/readme/source.md` loses the `demand` clause, `README.md` rendered by `make readme`; `design/observer-r1.md` gains one dated line at the state root's list and at the `limited` row; `NICE_TO_HAVE.md`'s zoneless `demand.until` row goes; version 0.10.3.

## 3. Interfaces (signatures, not prose)
`sources.session_band(bnd, sid) -> dict | None`, a `none` entry's keys now `path`, `resets_at`, `window`, `p7`; `verdict.week_ev(band, now) -> list`. Removed: `sources._demand`, `verdict.band_part`.

## 4. Findings that name this row
`NICE_TO_HAVE.md`'s S4 row on a zoneless `demand.until`: its subject is gone, so the row goes.

## 5. Forbidden reads
The live state roots; other repos' state; the relay's ledgers.

## 6. Report (capped)
The head sha; A1 to A5; the gate's job id; the choices made inside the rulings.
