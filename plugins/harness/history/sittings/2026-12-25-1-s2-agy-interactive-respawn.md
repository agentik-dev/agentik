# Sitting 2026-12-25-1: agentik-harness, interactive context switches

| item | value |
|---|---|
| goal | One session run command for agy and Auggie |
| budget | One builder, bounded local tests |
| pin | 0a55000b7 |
| window | 258400 |
| agents | none |

## Done-ness
- [x] Measure current behavior and record acceptance.
- [x] Dispatch both interactive hosts through one supervisor and test the terminal boundary.
- [x] Separate waiting and pending interactive handovers and align the opt-out notices.
- [x] Confirm each switch and test both hosts through two transfers on a drained terminal.
- [x] Document session run and update both plugin versions.
- [x] Resolve review 1. Preserve host option values across two transfers, align Auggie opt-outs and read nested Next act headings.

## Handover
The packet is in design/packets/s2-agy-interactive-respawn.md.

## Waits on the owner
- none

## While waiting
- none

## Next act
Review the fixes and run the repository check.
