---
spec: 15
title: A helper is never the wait
status: accepted
area: The refusals
date: 2026-11-22
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 15
---
# Spec record 15: A helper is never the wait

## Statements
- 15.1 Under `helpers.wait: refuse`, `pre_tool_use` MUST deny a helper's Bash call whose `run_in_background` is true.
- 15.2 Under `helpers.wait: refuse`, `pre_tool_use` MUST deny a helper's `gate run --wait`.
- 15.3 Under `helpers.wait: refuse`, `pre_tool_use` MUST deny a helper's `gate wait` that has no `--timeout` or one over `WAIT_BOUND` (100 seconds).
- 15.4 Under `helpers.wait: refuse`, `pre_tool_use` MUST deny a helper's second `gate wait` on one job, as `helper-waits.json` records its first.
- 15.5 Under `helpers.wait: refuse`, `pre_tool_use` MUST deny a helper's Bash line whose `sleep` commands add to `LONG_SLEEP` (60 seconds) or more.
- 15.6 Under `helpers.wait: refuse`, `pre_tool_use` MUST deny a helper's `sleep` on a line that holds a loop (`while`, `until` or `for`).
- 15.7 The denial of a helper's wait MUST end with `HELPER_WAIT_RULE`, which says to queue the run with `agentik session gate run`, write the job's id in the hand-back and end the turn.
- 15.8 `profiles.yaml` MUST set `helpers.wait` to `allow` under `defaults`.
- 15.9 `_helper_wait` MUST return no decision under `helpers.wait: allow`.
- 15.10 Under `helpers.wait: refuse`, `pre_tool_use` MUST deny a helper's run of a command a `helpers.heavy` pattern matches once `heavy_judged` judges its tree's log, that is with `helpers.heavy_read` of `HEAVY_TELLINGS` (20) or more, that many tellings of the tree among the lines read, and each pattern hit in one of them.
- 15.11 `HELPER_START`, the helper's standing text, MUST NOT tell a helper to set its brief aside.
- 15.12 `subagent_start` MUST give no paragraph to a helper whose type is in `READ_ONLY_TYPES` (`Explore`, `Plan`) or whose every agent file lists `tools:` with no `Bash`.

## Coverage
- 15.1 to 15.7: Under the profile key `helpers.wait: refuse` the plugin refuses a helper's background shell, each wait on a gate job but one of 100 seconds or less, and a helper's `sleep` of a minute or more or inside a loop, and its refusal says to queue the run, record its id and hand back.
- 15.8 to 15.9: The shipped default allows all of them.
- 15.10: Once a tree's telling log holds twenty tellings that name every entry of its `helpers.heavy` list and its sitting has read them clean (`helpers.heavy_read`), under `refuse` the plugin also refuses a helper's direct run of a listed command.
- 15.11 to 15.12: Where the plugin's standing text to a helper and the helper's brief disagree, the brief wins: the standing text tells no helper to set a brief aside, and read-only helper types are not given its queue paragraph; where the brief is silent, the rule that a helper never waits holds.
