# Sitting 2026-12-09-1: agentik-observer, au1b-auggie-sight (Auggie sessions in the observer)

| item | value |
|---|---|
| goal | Auggie sessions found, shown and metered per `design/packets/au1b-auggie-sight.md`; `make check` green |
| budget | about 60 tool calls; the page current at each commit |
| pin | 1360221, branch `au1b-auggie-sight` |
| window | 200k |
| agents | 0 |

## Done-ness
- [x] page written at open: this file; the packet committed first
- [x] R1 the Node launcher form found; `tests/test_auggie.py` sources tests red at the pin (2 fail, 1 error), green after
- [x] R2 the surfaces pinned by tests (at the pin: the status table and quota tests green, the watch, report and inspect test red on the Node form)
- [x] R3 version 0.10.2 (the repo has no `stamp` target); `tests/run.py` 440 OK under /usr/bin/python3
- [x] fix 1 (review 1, F1): a value-taking node flag ends the script search; `nodejs` counts as `node` (N4); the four repro lines red then green
- [ ] gate: `make check` queued last

## Handover
- most of the row landed in 0.9.2; the gap measured at the pin is the Node launcher form

## Next act
The gate: `make check` queued last; its id goes in the hand-back.

## Choices
- `watch.py` keeps no `HOST_STYLE` of its own: it paints from `report.HOST_STYLE`, so the badge has one source
- the hosts line names auggie when an Auggie session shows, as at main (the design allows either)
- a `node` process counts as Auggie when its first non-flag word is a path named `auggie` or one under `@augmentcode/auggie/`; a known value-taking node flag ends the search; an unknown flag with a separate value (`--max-old-space-size 4096`) makes the value read as the script, so that form is not found
- review 1 notes N3, N5, N6, N7 left: none is a one-line fix in this file
