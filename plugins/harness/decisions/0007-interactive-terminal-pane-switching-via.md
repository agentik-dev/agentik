---
adr: 7
title: Interactive terminal pane switching via agentik harness session
status: accepted
area: Architecture
date: 2026-12-06
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 7: Interactive terminal pane switching via agentik harness session

## Context
(2026-12-06; the owner's answer to decision 7, owner answer in sitting 2026-12-05-3 (design/46 choice 2))

The owner works in one terminal tab, so a handover must land the successor in that same tab, and a session started without the wrapper still needs one line to reach it. Evidence: `SessionSupervisor` in `session_loop.py` starts `agy` by `subprocess.Popen` with the terminal's own streams, and `_loop` hops to `strip_pinning_flags(args) + ["-r", succ]` when `agy` exits 0 and its meter names a `successor_cid`, within `may_rotate`'s `max_rotations_24h` (12) cap; `wait_child` ends `agy` only under `--auto-rotate` or `context.auto_rotate_tui`. Without the wrapper, `handover_segment` in `statusline.py` renders `HANDED -> agy -r <successor[:8]>` and `_handover_callout` in `hooks.py` gives the paste line of `successor_attach_command`. This repo writes the meter the observer reads; what the observer shows is not in this repo.

## Decision
agentik harness session runs agy directly on the terminal and re-attaches the same pane to agy -r <successor_cid> on clean /exit by default (--auto-rotate opts into idle auto-switching), while bare agy invocations surface cd <repo> && agy -r <successor_cid> in the status bar and observer.

## Consequences
A contributor who changes the hop keeps the switch in the same tab on a clean exit and keeps the paste line identical in the status bar, the hook callout and `respawn`'s output.
