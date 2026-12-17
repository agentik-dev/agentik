---
format: spec/1
first-number: 28
tag-adr: adr
tag-reverses: reverses-adr
tag-milestone: milestone
tag-pending: pending
tag-manual: manual
---
# Spec

<!-- Generated from spec/ by `agentik spec render`; never edit this file. -->

## In force

### The gate
- 13.1 `gate.enqueue` MUST write each entry's `chain` key from `gate.chain_for`, for every verb that queues a gate job.
- 13.2 `gate.chain_for` MUST return the chain that `CLAUDE_SESSION_CHAIN` names when the caller is that chain's main session or its helper and, where the chain's home holds `sitting.json`, is the session that file names.
- 13.3 `gate.inbox_write` MUST write the result line of an entry with a `chain` to the chain's inbox, `gate.chain_inbox`, and never to a session's.
- 13.4 `gate.chain_taker` MUST give a chain's inbox to the session its `sitting.json` names, or with no `sitting.json` to a main-thread session of the chain that is no helper and no `claude -p` or SDK child.
- 13.5 `gate.inbox_take` MUST leave each chain line in place for the chain's next session, after showing it once, when `gate.sitting_closed` holds for the session.
- 13.6 `gate.chain_for` MUST return None for a caller outside a chain or under `--session`, so `gate.inbox_write` writes the result line to the caller's own inbox.
- 13.7 `Chain._ready` MUST NOT wait for any gate job before a respawn starts.
- 13.8 `Chain._ready` MUST stop holding a restart for a helper once `Chain._past_ceiling` holds, at the first confirmed mark plus the `respawn.hold_max` guard, 1800 seconds in the shipped `profiles.yaml` defaults.
- 17.1 `check_main` and `SessionChecks.run` MUST each run `make check` through `run_check`, the one function both `gate run --check` and a landing use.
- 17.2 `run_check` MUST write `check.json` in the gate job's folder at its start, with `exit` null and the tree, head, main and worktree it runs in, and again at its end with the exit code.
- 17.3 `land` MUST skip its own `make check` where `checks.kept` returns a record's id and `--fresh` is not given.
- 17.4 `kept_check` MUST take a record only where its `exit` is 0, it is `clean` and not `cut`, and it is of the landing's head or a head that only the job's own trailed commits follow.
- 17.5 `kept_check` MUST take a record only where it ran in the landing's worktree, with `main` at the commit the landing read, the same links and the same environment digest, within `gate.check_age` of its end.
- 17.6 `kept_check` MUST refuse a record that `newer_red` finds a red after, of that worktree or naming the branch.
- 17.7 `train` MUST run `checks.run` once, after the last merge, in a scratch worktree added detached at main's head, and read no kept check.
- 17.8 `newer_red` MUST NOT count the red of a `train` run against the kept record of one of that run's branches.
- 29.1 `gate._prune` MUST keep a gate result for 14 days.
- 29.2 `gate._prune` MUST NOT prune the gate results below the greater of 64 records or twice the count of live worktrees.
- 29.5 `agentik session gate` MUST offer no subcommand other than `wait` that takes a job's id to wait on.
- 29.6 `agentik session gate run` MUST exit 0 once it queues a job, when neither `--no-queue` nor `--within` is given.
- 29.7 `agentik session gate run --within` MUST exit 75 when its wait ends before the job does.
- 29.8 `agentik session gate run --no-queue` MUST NOT read a stored result.
- 29.9 `agentik session gate run --no-queue` MUST exit 2, whether or not the slot is busy, on a usage error, `--within` with it among them, a configuration error, a `.claude/edit-gates` missing where the posture requires one or not tracked by git, a target that resolves to no one checkout, or a build or hook recipe change with no approval for its tree.
- 29.10 `agentik session gate run --no-queue` MUST exit 1 on a red check, a refused merge proof or a settle refusal of work it ran with the slot free.
- 29.11 `agentik session gate run --no-queue` MUST exit 3 before any work runs when the slot is busy, queue nothing, and under `--json` print one object with the position the job would take.
- 29.12 `agentik session gate run --no-queue` MUST exit 0 on a green check it ran.
- 29.13 `agentik session gate` MUST print each copy-safe `gate` command of a refusal on a line of its own indented by four spaces.
- 29.14 `agentik session gate` MUST NOT offer a flag that reverses a merge or skips the check of the tree being landed.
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

### The helpers
- 16.1 `room.told_parts` MUST give a launch line only for a main thread's `Agent` or `Task` call under the posture `signal`, `ask` or `deny` in a session whose `charter.discipline` is not false.
- 16.2 `room.room` MUST give the room as the checkpoint line, in points of the ceiling, less the meter's used share and less the hand-back cost `back` of each helper out.
- 16.3 `room.verdict` MUST give `wide` where the room less the new helper's cost is `launch.narrow.points` (10) or more, `none` where it is below 0, and else `fits` or `narrow` by whether the helper ends by the latest end out, or by `launch.narrow.alone` (15) minutes from now where none is out or every one is overdue.
- 16.4 `_told` MUST put the launch line in both the hook's `additionalContext` and its `systemMessage`.
- 16.5 `_held` MUST deny a launch whose verdict is in `room.HELD` (`narrow`, `none`) under the posture `deny` alone.
- 18.1 `profiles.yaml` MUST set `respawn.hold_max` to 1800 seconds under `defaults`.
- 18.2 `Chain._ready` MUST hold a marked session while `helper_hold` finds a helper's call open or its stamp under `settle`, until `Chain._past_ceiling` holds.
- 18.3 `Chain._until` MUST give the session's first confirmed mark, as `first_mark` reads it, plus `hold_max`.
- 18.4 `Chain._past_ceiling` MUST hold once the wall-clock time reaches `Chain._until`.
- 18.5 `Chain._until` MUST give no ceiling where `hold_max` is 0.

### The lines
- 24.1 `waiter.wait` MUST return `WAKE` (90), which the shim turns into the engine's exit 2, once a line of its checkout's box that the take would print has waited `WAITED` (60) seconds while the session's turn is not running.
- 24.2 `waiter._hold` MUST let one waiter at a time hold a box, by an flock on its `waiter.lock`.
- 24.3 `waiter._wake` MUST NOT wake a session again for a line whose id its `wakes/<session>.json` records.
- 24.4 `waiter._wake` MUST count as one wake every takable line found at the poll that finds one due.
- 24.5 `waiter._wake` MUST NOT wake a session that has had `MOST` (4) wakes within `HOUR` (3600 seconds) of now.
- 24.6 `waiter._wake` MUST NOT wake for a close-back (`closes`), a line marked `tool`, or a line whose `by` is the session itself.
- 24.7 `waiter.on` MUST read `lines.wake` as it resolves at each poll and treat anything but `on`, a value that cannot be resolved included, as off.
- 24.8 `resolver.resolve` MUST refuse a `lines.wake` other than `on` or `off`.
- 24.9 `resolver.resolve` MUST keep a repo file's `lines.wake` above a named launch profile's.
- 24.10 `profiles.yaml` MUST set `lines.wake` to `on` under `defaults`.

### The profiles
- 10.1 `resolver.fallback_profile` MUST return `DEFAULT_PROFILE`, which is `starter`, when no layer names a profile and the environment carries no `CLAUDE_SESSION_CHAIN` mark of a launched chain.
- 10.2 The shipped `starter` profile in `profiles.yaml` MUST set `charter.required`, `charter.discipline`, `priority.enabled` and `pacing.enabled` to false.
- 10.3 `agentik session setup` MUST ask `SETUP_QUESTION` at most once, since either answer writes the `setup.json` mark in the state folder and a later call that finds it asks nothing.
- 10.4 `agentik session setup --yes` MUST write `profile: frontier` under the top-level `defaults:` block of the user's `profiles.yaml`.
- 10.5 `agentik session run` under `starter` with no prompt of its own MUST print `starter_lines` to stderr, which name `agentik session setup` and the user file's `defaults.profile` line.
- 23.1 `profiles.yaml` MUST set `model` to `opus[1m]` under `defaults`.
- 23.2 `profiles.yaml` MUST set `run.model` to `opus[1m]` under `defaults`.
- 23.3 `run_defaults` MUST put `--model` with the resolved `run.model` ahead of claude's arguments where they name no `--model`.
- 23.4 `_window_ceilings` MUST take a profile's `ceilings_1m` on a 1M window and its `ceilings` on a 200k window.
- 23.5 `profiles.yaml` MUST set `ceilings_1m.context` to 400000 under `defaults`, `orchestrator` and `orchestrator-opus`.
- 23.6 `profiles.yaml` MUST set `ceilings.context` to 180000 under `defaults`.
- 23.7 `profiles.yaml` MUST set `ceilings_1m.context` to 180000 under `builder`, which keeps `defaults`' 180000 for `ceilings.context`.
- 23.8 `profiles.yaml` MUST name each model of `defaults.tiers` without the `[1m]` marker.
- 23.9 `bandLine` MUST show the meter's `ceilings.context` in brackets after the context percent, as `windowLabel` writes it (`400K` for 400000).

### The refusals
- 11.1 `lineguard.RULES` MUST arm the `rm`, `init`, `identity` and `issue` rules as `PRODUCT`, so the PreToolUse hook applies them in every session with no ledger entry arming them.
- 11.2 The `rm` rule MUST refuse a recursive `rm` with an argument that holds a variable not guarded by `${NAME:?}`, wherever the shell stands.
- 11.3 The `init` rule MUST refuse `git init` while the shell stands in a checkout and the line names no other folder.
- 11.4 The `identity` rule MUST refuse a `git config` that sets `user.name` or `user.email` while the shell stands in a checkout and the line names no other folder.
- 11.5 The `issue` rule MUST refuse `agentik issue send` in any tool call, with a text that has the agent hand the user the line to run at a terminal.
- 11.6 The `rm` rule MUST NOT refuse a variable that the line's first command sets to a literal absolute path, as `_r4_value` reads it.
- 11.7 The `init` rule MUST NOT refuse a line of the form `mkdir [-p] W && cd W && git init` whose folder `W` does not exist when the hook reads it, as `_made` reads it.
- 11.8 The `rm` rule MUST refuse a variable that the line leaves unset or sets from a command substitution or another variable.
- 11.9 The `init` rule MUST refuse a `git init` that follows any `cd` other than the one `_made` admits.
- 11.10 Each refusal text from `_reason` MUST name a safe spelling: `${T:?}` for `rm`, `git -C <folder> init` for `init`, `git -c user.name=<name> -c user.email=<address>` for `identity`, and a line for the user's terminal for `issue`.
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
- 28.1 `gatesconfirm.confirm` MUST refuse, before it prompts, when an agent's environment variable is set.
- 28.2 `gatesconfirm.confirm` MUST refuse, before it prompts, when an agent process is among its ancestors.
- 28.3 `gatesconfirm.confirm` MUST refuse, before it prompts, when an agent process holds the terminal device.
- 28.4 `gatesconfirm.confirm` MUST refuse, before it prompts, when its parent executable is neither a login process nor a terminal.
- 28.5 `gatesconfirm.confirm` MUST read one 6-character code from `/dev/tty` and refuse after one wrong attempt.
- 28.6 `gatesconfirm.confirm` MUST NOT print, in a refusal, a checkout command that discards work.
- 28.7 `gatesconfirm.confirm` MUST be the confirmation that admits a write to a `protect_design` path, or to a path outside a non-empty `allow_write` list, of a `content` repository.
- 31.1 The sweep check (`git_sweep_guard`) MUST read past git's `-C`, `-c`, `--git-dir`, `--work-tree`, `--namespace`, `--super-prefix` and `--config-env` options with their values when it finds the subcommand.
- 31.2 The sweep check (`git_sweep_guard`) MUST refuse `git add -A`, `-u`, `--all` and `--update` and `git commit -a` and `--all`, inside a cluster of short flags as well.
- 31.3 The sweep check (`git_sweep_guard`) MUST NOT refuse a `git commit` whose message text holds a sweeping form.

### The session's start
- 12.1 `watcher_share` MUST run `~/.local/bin/agentik-suite` with `WATCH_ARGS`, `status --check`, under a wall of `WATCH_WALL`, 2.0 seconds, and return its first non-blank stdout line, with `WATCH_MORE` naming how many lines follow, only when it exits 1.
- 12.2 `_with_watcher` MUST put that line first in both the SessionStart hook's `systemMessage`, on the person's screen, and its `additionalContext`, to the session.
- 12.3 `watcher_share` MUST return nothing when the launcher exits with any code but 1, prints no text, or runs past `WATCH_WALL`.
- 12.4 `watcher_share` MUST be called by the SessionStart hook's `_start_said` alone, never by the prompt band's code.

### The verbs that write
- 8.1 `agentik session checkpoint --commit <paths...>` MUST commit only the paths named on its line, through `git commit --only -- <paths>`.
- 8.2 `agentik session checkpoint --commit` with no path MUST exit 2 and print the form `CHECKPOINT_FORM`.
- 8.3 `agentik session checkpoint` MUST NOT take a flag that commits every tracked file.
- 9.1 `agentik session set tier.<role> <model> --save` MUST write the tier into the top-level `tiers:` block of the user's `profiles.yaml`, or with `--save repo` of the repo's `.claude/agentik/config.yaml`.
- 9.2 `agentik session set <key> <value> --save`, for a key of `SETTABLE`, MUST exit 2, write no file, and name the `profiles: <name>:` block of the user's `profiles.yaml` to edit by hand.
- 9.3 `agentik session set cap <value> --save` MUST exit 2 and write no file.
