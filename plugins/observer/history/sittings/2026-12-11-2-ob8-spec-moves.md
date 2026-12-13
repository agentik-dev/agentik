# Sitting 2026-12-11-2: agentik-observer, ob8-spec-moves (the spec tool's answers as moves)

| item | value |
|---|---|
| goal | `agentik-spec`'s waiting revisions, held ids and open proposals shown as moves, per `design/packets/ob8-spec-moves.md`; `make check` green |
| budget | about 90 tool calls; the page current at each commit |
| pin | d087aba, branch `ob8-spec-moves` |
| window | 200k |
| agents | 0 |

## Done-ness
- [x] page written at open: this file; the packet committed first
- [x] R1 the guard: `agentik-spec` and its two forms, the `<dir>` placeholder (`guard.DIR`, `guard.valid_dir`, `guard.CONTROL`); `tests/test_ob8_spec_moves.py` whole, 13 of 17 red at the pin's code; `tests/test_guard.py`'s table pin gains the program; README's guard paragraph
- [x] R2 to R6, one commit: `sources.spec_reads` and its pins, `cli._checkouts`, `meta["spec"]` where `--ps` is absent, `verdict.spec_moves`, `cli._moves(spec=)` at its three readers, `doctor`'s `spec` row; the skill's paragraph; 17 of 17 green under 3.9 and 3.12.7, the suite 458 OK under 3.9
- [x] the five review notes as wish-list rows (rm-busy-hours-observer review 1, N1 to N5), no code; HANDOFF row 6; A6 by hand: the pin's and this branch's `status`, `status --json`, `report`, `report --json` and `watch` equal byte for byte over the fixture, with no tool and with a stub answering empty; A12 by hand: the installed tool's `waiting` holds `loans`
- [x] R8 version 0.11.0, alone in the commit after this one (so this page names it here)
- [ ] gate: `make check` queued last

## Handover
- decide, owner: coordinator (consumer: R8, A13, A14): the version lives in `observer/__init__.py` and `tests/test_cli.py` too (its `--version` pin), neither in may-touch; R8 moves all four, as each earlier version did
- decide, owner: coordinator (consumer: R5): `report.band_line`'s `open question` phrase counts OPEN-QUESTIONS.md's blocks, not moves; a spec move counts in `headline.waits`, the glyph summary and `first:`, and the band's text names none alone
- decide, owner: coordinator (consumer: A14's file list): README.md is checked equal to `design/readme/source.md` by `design/readme/rendered.sha256`, so R1's README line also edits those two, outside may-touch

## Next act
The gates: doclint, hygiene, the version check, then `make check` queued once through the gate; its id goes in the hand-back.

## Choices
- `status --json` keeps no paste (slice 3 ruling 2): A2's paste is read in `report --json`'s `you`
- `doctor --json` keeps its keys (`tests/test_cli.py` pins them): the spec row is the table's
- the count move's repo and text: `requirements`, `requirements  N more moves`
- both forms run for a checkout even where the first timed out; the 4 s bound is checked before a checkout
