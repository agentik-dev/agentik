---
spec: 9
title: The content repository's configuration, write fence and foreground check
status: accepted
area: Content repositories
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 9: The content repository's configuration, write fence and foreground check

## Statements
- 9.1 `repo_config` MUST refuse, with exit 2, a `content` key in a `.claude/agentik/config.yaml` whose `role` is not `content`.
- 9.2 `repo_config` MUST refuse, with exit 2, a `check_timeout_sec` below 5 or above 600 seconds.
- 9.3 `repo_config` MUST read an unset `check_timeout_sec` of a `content` repository as 120 seconds.
- 9.4 `repo_config` MUST refuse a configuration file that is not block-mapping YAML with exit 2, naming the file and the line.
- 9.5 `repo_config` MUST print, with each refusal of a configuration file, one line that says how to repair it.
- 9.6 `content_fence` MUST resolve a candidate path through the realpath of its deepest existing parent before it matches the path against a glob.
- 9.7 `content_fence.glob_match` MUST match `**` against whole path segments only.
- 9.8 In a `content` repository, the `PreToolUse` hook MUST deny an unconfirmed file-tool write to a path a `protect_design` glob matches, even where an `allow_write` glob also matches it.
- 9.9 In a `content` repository, the `PreToolUse` hook MUST deny an unconfirmed file-tool write to a path outside a non-empty `allow_write` list.
- 9.10 In a `content` repository, the `PreToolUse` hook MUST NOT deny a Bash command that runs a validator under a `protect_design` path.
- 9.11 In a `content` repository, the commit check MUST refuse a working-tree change to an edit-gated or `protect_design` path made by a shell command, as `screen_git_changes` finds it.
- 9.12 `agentik_core.settle` MUST refuse a branch of a `content` repository whose diff against its base changes an edit-gated or `protect_design` path without confirmation.
- 9.13 `run_foreground_check` MUST end a `content` repository's check at its `check_timeout_sec`, 120 seconds when unset.
- 9.14 `run_foreground_check` MUST run a `content` repository's check in its checkout and create no detached worktree.
- 9.15 A publish of a `content` repository MUST run in the foreground and end within its `check_timeout_sec`.
- 9.16 A verb of the suite MUST NOT create or require a handoff file, an `OPEN-QUESTIONS.md`, a spec store or a work queue in a repository whose `role` is `content`.
