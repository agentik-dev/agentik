---
spec: 7
title: Interactive terminal pane switching via agentik harness session
status: accepted
area: Architecture
date: 2026-12-06
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 7
---
# Spec record 7: Interactive terminal pane switching via agentik harness session

## Statements
- 7.1 With the host `agy`, `agentik harness session` MUST run `agy` as a child process on the terminal's own stdin, stdout and stderr, with no PTY copy loop.
- 7.2 `SessionSupervisor` MUST start `agy -r <successor_cid>` in the same terminal when `agy` exits 0 and its meter names a `successor_cid`, unless `may_rotate` refuses the hop.
- 7.3 `SessionSupervisor` MUST NOT end a running `agy` to switch conversations unless `--auto-rotate` or `context.auto_rotate_tui` is set.
- 7.4 `handover_segment` MUST render `HANDED -> agy -r <successor[:8]>` when the meter names a `successor_cid` and `is_interactive_wrapper` is false.
- 7.5 `_handover_callout` MUST give a session without the wrapper the paste line `cd <repo> && agy -r <successor_cid>` from `successor_attach_command`.

## Coverage
- 7.1 to 7.5: agentik harness session runs agy directly on the terminal and re-attaches the same pane to agy -r <successor_cid> on clean /exit by default (--auto-rotate opts into idle auto-switching), while bare agy invocations surface cd <repo> && agy -r <successor_cid> in the status bar and observer.
