---
spec: 30
title: A check runs in a gate-owned detached worktree with a scrubbed git environment, and the edit-gate list is read by posture
status: accepted
area: The gate
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 30: A check runs in a gate-owned detached worktree with a scrubbed git environment, and the edit-gate list is read by posture

## Statements
- 30.1 `agentik session gate` MUST run every check of a candidate commit in a detached linked worktree that the gate owns.
- 30.3 `agentik session gate` MUST remove `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT` and each `GIT_CONFIG_KEY_<n>` and `GIT_CONFIG_VALUE_<n>` from the environment of every check command before it runs, except a `remote.<r>.pushurl` pair of an unattended run's push barrier, which it keeps and renumbers from 0.
- 30.4 `agentik session gate` MUST run every check command with `GIT_CONFIG_NOSYSTEM=1` and `GIT_CONFIG_GLOBAL=/dev/null`.
- 30.5 `agentik session gate` MUST run every check command with `core.attributesFile` and `core.excludesFile` set to `/dev/null`.
- 30.6 `agentik session gate` MUST run every check command with `GOWORK=off`.
- 30.7 `agentik session gate` MUST set `GIT_ATTR_SOURCE` to the empty tree during the hygiene and settle range scans.
- 30.8 `agentik session gate` MUST NOT pass `GIT_ATTR_SOURCE` to a check command.
- 30.9 `agentik session gate` MUST refuse a checkout whose `.claude/edit-gates` exists and is not tracked by git.
- 30.10 `agentik session gate` MUST refuse a repository of role `managed` or `product` that has no `.claude/edit-gates`.
- 30.11 `agentik session gate` MUST NOT refuse a checkout with no role and no `.claude/edit-gates`.
- 30.12 `agentik session gate` MUST NOT refuse a repository of role `content` whose `.claude/edit-gates` is tracked or absent.
