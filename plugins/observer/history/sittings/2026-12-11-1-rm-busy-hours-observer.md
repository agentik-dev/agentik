# Sitting 2026-12-11-1: agentik-observer, rm-busy-hours-observer (the `demand` reader goes)

| item | value |
|---|---|
| goal | band.json's `demand` no longer read, per `design/packets/rm-busy-hours-observer.md`; `make check` green |
| budget | about 40 tool calls; the page current at each commit |
| pin | 66e0cad, branch `rm-busy-hours-observer` |
| window | 200k |
| agents | 0 |

## Done-ness
- [x] page written at open: this file; the packet committed first
- [x] R3 the demand cases out of `tests/test_verdict.py`: the fixture's `demand`, two band tests, the band name path; 93 OK at main's code
- [x] R1 `sources._demand` out; `session_band` holds no `demand` or `at` (only `band_part` read `at`); `TestSessionBandDemand` red at main's code, green after
- [x] R2 `verdict.band_part` out with its use in `week_ev` and the limited move; `DAY` and `day_hhmm` (its only users) out; `TestWindowModeNoBandWords` red at main's code, green after; 441 OK
- [x] R4 `design/readme/source.md` line 36 and `README.md` (the `readme` target prints the by-hand steps; followed, sums fresh); two dated lines in `design/observer-r1.md`; the zoneless `demand.until` row out of `NICE_TO_HAVE.md`; version 0.10.3; no spec statement names the band words
- [ ] gate: `make check` queued last

## Handover
- R3 lands before R1: once `session_band` drops `demand` the old band assertions would read red

## Next act
The gate: `make check` queued last; its id goes in the hand-back.

## Choices
- `week_ev(band, now)` keeps its signature, `now` unused, so its two callers stay as they are
- `DAY` and `day_hhmm` go with `band_part`, their only reader
