---
format: spec/1
first-number: 9
tag-adr: adr
tag-reverses: reverses-adr
tag-milestone: milestone
tag-pending: pending
tag-manual: manual
---
# Spec

<!-- Generated from spec/ by `agentik spec render`; never edit this file. -->

## In force

### Architecture
- 2.1 Each module under `plugin/lib/` MUST import only the Python standard library and modules under `plugin/lib/`.
- 2.2 Each module under `plugin/lib/` MUST run on Python 3.9, the `/usr/bin/python3` that the Makefile's `test` target runs as `FLOOR`.
- 2.3 `plugin/bin/agentik-harness` MUST run its runner with `/usr/bin/python3` when `AGENTIK_PYTHON` is unset and that interpreter exists.
- 3.1 `agentik-harness render` MUST run `agentik-decisions render --ledger DECISIONS.md` when `agentik-decisions` is on `PATH` and the repo top holds `DECISIONS.md`.
- 3.2 `sync_agents_md` MUST write the generated block of `CLAUDE.md` into `AGENTS.md` when the repo top holds `DECISIONS.md` and a `CLAUDE.md` with a generated block.
- 3.3 `sync_agents_md` MUST NOT leave an em-dash (U+2014) in the `AGENTS.md` it writes.
- 3.4 `sync_agents_md` MUST add `AGENTS.md` to the repo's `.claude/edit-gates` on each run that is neither a check nor a dry run.
- 3.5 `agentik-harness render --check` MUST exit 1 when `AGENTS.md` differs from what `sync_agents_md` would write.
- 4.1 `update_meter` MUST take the context ceiling from `context.ceiling_tokens`, 350000 tokens when unset.
- 4.2 `update_meter` MUST set `mark` to `CHECKPOINT` once the estimate reaches `context.checkpoint_pct` of the ceiling, 0.80 (280,000 tokens) when unset.
- 4.3 `update_meter` MUST set `mark` to `RESPAWN` once the estimate reaches `context.respawn_pct` of the ceiling, 0.90 (315,000 tokens) when unset.
- 4.4 `agentik-harness respawn` MUST start the successor conversation by a POST to `product.v1.ConversationService/CreateConversation` at `$ANTIGRAVITY_LS_ADDRESS`.
- 5.1 `agentik-harness sync` MUST write the Antigravity plugin files of `render_agy_plugin_files` under `~/.gemini/config/plugins/agentik-agy/` when neither `--plugin-dir` nor `AGENTIK_AGY_PLUGIN_DIR` names another directory.
- 5.2 `agentik-harness sync` MUST write the Auggie rules to `.augment/rules/agentik.md` at the git top of each repo it is given.
- 5.3 `agentik-harness sync` MUST NOT write `~/.claude/plugins/installed_plugins.json`.
- 5.4 `agentik-harness sync` MUST NOT replace a `statusLine` in `~/.claude/settings.json` whose command is not an agentik command unless `--force` is given.
- 6.1 `_handle_stop` MUST return `continue` at most once per conversation, latched by the exclusive file `handover.latch` in its `session_dir`.
- 6.2 `evaluate_stop_handover` MUST NOT fire unless the turn ended with `terminationReason` `NO_TOOL_CALL`, no `error`, `fullyIdle` true and no running subagent.
- 6.3 For a conversation that is not a `/swarm` coordinator, `evaluate_stop_handover` MUST NOT fire below `context.respawn_pct` of the ceiling, 0.90 (315,000 tokens) when unset.
- 6.4 `build_handover_instruction` MUST tell the handover turn to update the charter that `resolve_handover_target` found, or with none to write `handover.md` in the conversation's `session_dir`.
- 6.5 `build_handover_prompt` MUST give an `interactive` successor the orient-and-park prompt, which replies with a readiness summary and waits for the owner with zero file edits.
- 6.6 `build_handover_prompt` MUST give an `unattended` successor a prompt that reads the handover and executes its `Next act`.
- 7.1 With the host `agy`, `agentik harness session` MUST run `agy` as a child process on the terminal's own stdin, stdout and stderr, with no PTY copy loop.
- 7.2 `SessionSupervisor` MUST start `agy -r <successor_cid>` in the same terminal when `agy` exits 0 and its meter names a `successor_cid`, unless `may_rotate` refuses the hop.
- 7.3 `SessionSupervisor` MUST NOT end a running `agy` to switch conversations unless `--auto-rotate` or `context.auto_rotate_tui` is set.
- 7.4 `handover_segment` MUST render `HANDED -> agy -r <successor[:8]>` when the meter names a `successor_cid` and `is_interactive_wrapper` is false.
- 7.5 `_handover_callout` MUST give a session without the wrapper the paste line `cd <repo> && agy -r <successor_cid>` from `successor_attach_command`.
- 8.1 `evaluate_stop_handover` MUST NOT fire while the meter's `swarm_active` holds and its tokens are below `context.swarm_drain_ceiling_tokens`, 450000 when unset.
- 8.2 `_guard_swarm_call` MUST deny a `swarm` `add` with an empty roster once the tokens reach `context.swarm_wave_cutoff_pct` of the ceiling, 0.70 (245,000 tokens) when unset.
- 8.3 `_guard_swarm_call` MUST deny every `swarm` `add` once the tokens reach `context.swarm_drain_ceiling_tokens`.
- 8.4 `_swarm_notices` MUST tell a coordinator whose `swarm_active` holds past the wave cutoff to finish and land the active wave and kill its workers before the next wave.
- 8.5 `evaluate_stop_handover` MUST fire for a coordinator (`swarm_waves` above 0 or `swarm_wave_denied`) with `swarm_active` unset once its tokens reach the wave cutoff, when the turn passes the idle, latch and opt-out predicates.
- 8.6 `evaluate_stop_handover` MUST fire with the trigger `drain-cap` when `swarm_active` holds and the tokens reach both the respawn mark and `context.swarm_drain_ceiling_tokens`, when the turn passes the idle, latch and opt-out predicates.
- 8.7 `build_handover_instruction` MUST tell a coordinator's handover turn to write `wave-state.json` in its `session_dir` with `epoch`, `completed_waves`, `repo_heads`, `remaining_waves` and `open_decisions`.
- 14.2 `_handle_session_or_pre_invocation` MUST NOT end a wakeup of a handed-over conversation whose successor's recorded process is gone, as `_successor_gone` reads it.
- 14.3 `_handle_session_or_pre_invocation` MUST NOT end a turn whose `invocationNum` is above 0.
- 14.4 `_recorded_pid` MUST take a successor process id only where `type(pid) is int and 1 < pid < 2**31` holds.
- 14.5 `_successor_gone` MUST catch `OverflowError` and `OSError` from its process probe, so that the hook never exits 1 on them.
- 14.6 `_handle_session_or_pre_invocation` MUST show a notice naming the successor on a turn a person starts in a handed-over conversation.
- 14.7 `agentik-harness` MUST NOT let a timer turn the scheduled wakeups of a handed-over conversation back on while its pointer stands.
- 14.8 `agentik-harness respawn` MUST write a UTC `created_at` on the handover pointer it records.
- 14.9 The handover pointer's `created_at` MUST be read only to show the notice that its successor has been unattached for more than 15 minutes.
- 14.10 `statusline` MUST show a notice when a handover pointer's successor has been unattached for more than 15 minutes after its `created_at`.
- 14.11 `agentik harness handover clear` MUST remove an abandoned handover pointer.
- 14.12 `handle_hook_event` MUST NOT remove or change a handover pointer on any hook event.
- 14.13 `band` MUST pace a login to the 7-day ceiling with no weekly reserve floor such as `reserve_7d`.
- 14.14 `band` MUST take a login's pacing window from that login's window mode, `five_hour` or `none`.
- 14.15 The swarm worker records of `_record_swarm_call` MUST expire once a worker's process is gone and its heartbeat is older than its time-to-live.
- 14.16 `agy_banner` MUST suppress a busy resume only for the conversation whose turn is running.
- 16.1 `handle_hook_event` MUST take the session id from the native hook payload, with no parent environment variable.
- 16.2 `handle_hook_event` MUST take the driver from the native hook payload, with no parent environment variable.
- 16.3 `agentik-harness sync` MUST NOT merge a user-home settings or hook file without holding the exclusive lock of `_settings_lock`.
- 16.4 `agentik-harness` MUST accept `--driver` on each subcommand that takes a host.
- 16.5 `agentik-harness` MUST accept `--host` as an alias of `--driver` and print a notice that `--host` is deprecated.
- 16.6 The user-level `SessionStart` hook MUST inject an external target's prompt stub once per interactive session.
- 16.7 `agentik harness exec` MUST give a headless worker or service run its prompt through `--append-system-prompt`.
- 16.8 `read_auggie_usage` MUST NOT read a JavaScript bundle or an undocumented HTTPS endpoint.
- 16.9 `read_auggie_usage` MUST read usage from the Augment CLI at a pinned version.
- 16.10 `cmd_band` MUST print `available` false and exit 3 to an interactive driver caller when the Augment probe gives no credit ratio.
- 16.11 `cmd_band` MUST exit 1, printing remediation lines indented by four spaces that set no role variable, to an unattended worker or service caller when the Augment probe gives no credit ratio.
- 16.12 `resolve_external_target` MUST find an external checkout's target stub from its git common directory, whether it runs at the checkout's root, in a subdirectory or in a linked worktree.
- 16.13 `resolve_external_target` MUST exit 2 when more than one product root matches the checkout.
- 16.14 `external_target` MUST refuse, with exit 2 naming the file and the line, a target-stub configuration that declares an API proxy URL, a certificate authority path, an API enable switch, a write-repository allowlist or a dollar spend cap.
- 16.15 `repo_config` MUST refuse, with exit 2 naming the file and the line, a repository configuration that declares an API proxy URL, a certificate authority path, an API enable switch, a write-repository allowlist or a dollar spend cap at any depth.

### Checkout leases
- 11.1 `state_db` MUST key a `checkout_leases` row by the realpath of the git common checkout of the path it is given.
- 11.2 `state_db` MUST open `state.db` with a busy timeout of 1500 milliseconds.
- 11.3 A hook of the suite MUST NOT open `state.db`.
- 11.4 `agentik lease run` MUST wrap each commit, gate landing, gate publish and service run that writes a main checkout, holding the checkout's lease while it writes.
- 11.5 `agentik lease` MUST offer the verbs `run` and `status` alone, with no verb that takes or releases a lease by itself.
- 11.6 `agentik lease run` MUST NOT print a worktree remediation line when it refuses a busy checkout.
- 11.7 `agentik lease run` MUST export its lease token into the environment of the child it runs.
- 11.8 `agentik lease run` MUST renew its row's heartbeat and expiry every third of the lease's time-to-live while its child runs.
- 11.9 `agentik lease run` MUST delete on exit only the row whose checkout realpath and token digest match its own.
- 11.10 `state_db` MUST reclaim a stale lease row only inside a writer that takes a lease, and only when the row has expired or its process is missing under the same boot identifier, the Linux kernel boot id or the macOS boot session id.
- 11.11 `state_db` MUST treat a lease holder whose process probe fails with a permission error as live.

### Content repositories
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

### Every session
- 1.1 A session MUST stage only named paths, never with `git add -A`, `git add -u` or `git commit -a`.
- 1.2 A session MUST NOT run `git commit --amend`.
- 1.3 A session MUST NOT run `git push` without the owner's word.

### Health checks
- 20.2 `agentik-harness doctor` MUST grade `fail`, and exit 1, a suite entry of `~/.local/bin` that `lstat` finds but whose resolved path does not exist.
- 20.3 `agentik-harness doctor` MUST grade `fail`, and exit 1, a suite launcher whose commit or tree-hash folder does not exist.
- 20.4 `agentik-harness doctor` MUST probe an absent state folder without creating it, by the write and search permissions of its nearest existing ancestor.
- 20.5 `agentik-harness doctor` MUST grade an absent state folder whose nearest existing ancestor is writable `note`, outside the passed count.
- 20.6 `agentik-harness doctor` MUST grade `fail`, and exit 1, an absent state folder whose nearest existing ancestor is read-only.
- 20.7 `agentik-harness doctor` MUST grade an unconfigured optional host lane or model-router lane `note`, outside the passed count.
- 20.8 `agentik-harness doctor` MUST exit 0, with no `fail` and no `unknown` row, on a healthy default install.
- 27.1 `agentik-harness doctor` MUST show one group for each installed plugin of the root marketplace.

### Holdouts and milestones
- 21.1 `agentik holdouts run` MUST read a product's holdout feature files only from age or SOPS ciphertext committed in git, so that no git object of a holdout yields a plaintext scenario.
- 21.2 `run_holdouts` MUST decrypt and run the holdouts only after the builder's process has exited, in a mode-0700 folder of the supervisor.
- 21.3 `run_holdouts` MUST leave no decrypted holdout file on disk when a builder is spawned.
- 21.4 `run_holdouts` MUST return only scenario counts and the failed scenarios' spec tags, with no assertion diff.
- 21.5 `run_holdouts` MUST retry a failing run at most once.
- 21.6 `agentik milestone distill` MUST write nothing while the milestone's trace or its requirement allocations are incomplete.
- 21.7 `agentik milestone distill` MUST leave `STATE.md`, `DELTA-m<M>.md` and `state/snapshot-open.json` either all as before or all new when it fails part way.
- 21.8 `agentik milestone distill` MUST refuse to write any of its files through a symbolic link.

### Host sync
- 12.1 `_settings_lock` MUST take an exclusive advisory lock on a file under the user state folder and create no lock file inside a repository.
- 12.2 `agentik-harness sync` MUST exit 3 when the settings lock is not free within 2000 milliseconds.
- 12.3 `agentik-harness sync` MUST exit 2 on a target whose realpath lies outside the home folder and the repository roots, or inside a credentials folder.
- 12.4 `agentik-harness sync` MUST exit 2 on a settings or hook target that holds malformed JSON.
- 12.5 `agentik-harness sync` MUST write nothing, and leave the target's modification time unchanged, when its status-bar and hook entries already match.
- 12.6 `agentik-harness sync` MUST change only the status-bar and suite hook entries of a target and keep every other key.
- 12.7 `agentik-harness sync` MUST replace the resolved target atomically from a temporary file given the target's mode, so that a symbolic link and a 0600 mode survive.

### Instruction files
- 10.1 `validate_instruction_files` MUST refuse a `CLAUDE.md` that is a symbolic link.
- 10.3 `sync_agents_md` MUST refuse to write through a `CLAUDE.md` or an `AGENTS.md` that is a symbolic link `validate_instruction_files` refuses.

### Operational state
- 17.1 `agentik work`, `agentik findings`, `agentik state`, `agentik repo` and `agentik search` MUST open `state.db` at `$AGENTIK_STATE_DB` where no `--db` is given, else under `$XDG_STATE_HOME/agentik/`, else under `~/.local/state/agentik/`.
- 17.2 `state_db.open` MUST refuse, so that the verb that called it exits 2, an SQLite library older than `MIN_SQLITE`, 3.54.0, or one built without FTS5.
- 17.3 `state_db` MUST key a repository by its canonical identifier: its slug, then the first 8 hex characters of the SHA-256 of the realpath of its git common directory, held with that directory's `st_dev` and `st_ino`.
- 17.4 `agentik work import-rows` MUST exit 2, importing nothing, while a historical record path it imports has a staged or unstaged edit.
- 17.5 `agentik work import-rows` MUST read each record from the blob committed at `HEAD`, never from the working file.
- 17.6 `agentik work` MUST offer the subcommands `import-rows`, `add`, `update`, `review`, `list`, `status`, `show` and `close`.
- 17.7 `agentik work list --json` MUST print each item with the 22 keys of `ROWS_22_KEYS`, the rows schema that `agentik spec allocation --check --rows` and the plugins read.
- 17.8 `agentik work list --json` MUST read each item's worktree dirty count and latest check-queue job when it is called, never from the values the import stored.
- 17.9 `state_db.add_review_artifact` MUST write a review report as a mode-0600 file under the state folder's `artifacts/`.
- 17.10 `state_db.add_review_artifact` MUST record the SHA-256 of each review report it writes in `state.db`.
- 17.11 `state_db` MUST delete a review report once it is older than `ARTIFACT_DAYS`, 90 days.
- 17.12 `state_db` MUST record on a review report's row the time its file was pruned.
- 17.13 `agentik work show` MUST print a pruned review's stored summary, with no corruption error, after its report file is deleted.
- 17.14 `agentik findings` MUST offer the subcommands `list`, `level` and `admit`.
- 17.16 `agentik findings level` MUST refuse, with exit 2, a promotion to S1 or S2 that carries no reproduction text.
- 17.17 `agentik findings` MUST refuse, with exit 2, a text that holds a control character.
- 17.18 `agentik findings admit` MUST refuse an S3 admission that would take a milestone's admitted S3 findings past `s3_milestone_cap` of its planned tasks.
- 17.19 `agentik state export` MUST write the open work items and parked S3 findings to `state/snapshot-open.json` byte for byte the same for the same state.
- 17.20 `agentik state export` MUST write a tombstone for each item closed within the last 90 days.
- 17.21 `agentik state import` MUST close each open item that a tombstone of the snapshot names.
- 17.22 `agentik state import` MUST NOT reopen an item closed in the local `state.db`.
- 17.23 `agentik search` MUST return only results whose canonical repository identifier is the active repository's.
- 17.24 `agentik search` MUST search the Markdown files outside its persistent index through an in-memory FTS5 table.
- 17.25 `agentik search` MUST exit 2 on a query of malformed FTS5 syntax.
- 22.1 `agentik findings level` MUST refuse, with exit 2, an S3 or S4 level for a finding that `is_spec_bound` marks.
- 23.1 `state_db.open` MUST set `journal_mode` to WAL on a writable connection and raise `Unavailable` where SQLite answers another mode.
- 28.1 `agentik findings list --json` MUST print each finding with every key that `agentik decisions backlog --json` prints for an item, and may print more.

### Repositories
- 18.1 `agentik repo list` MUST list each checkout once, merging checkouts and registered marketplace component prefixes that share the `st_dev` and `st_ino` of their git common directory or its realpath.
- 18.2 `agentik repo list` MUST finish within 500 milliseconds on a warm run over 12 components.
- 18.3 `agentik repo status` MUST classify each checkout as `product`, `managed`, `content`, external target or unconfigured.
- 18.4 `repo_config` MUST refuse, with exit 2 naming the file and the line, a configuration key it does not know.
- 18.5 `agentik repo status` MUST report the format headers of each checkout's `DECISIONS.md` and `SPEC.md`.
- 18.6 `agentik repo status` MUST report whether each checkout's working tree is clean.
- 18.7 `agentik repo status` MUST report the holder of each active lease on a checkout.
- 18.8 `agentik repo status` MUST report the count of owed spec allocations of each checkout.
- 18.9 `agentik repo status` MUST report, over every distinct checkout the check-queue history names, whether the queue's `result.json` files may stop being written beside `state.db`.
- 18.10 `agentik target add` MUST record a target in the `targets:` registry of the product manifest and in `targets/<name>/` of the product repository.
- 18.11 `agentik target add` MUST NOT write a file inside the external checkout.
- 18.12 `agentik target status` MUST exit 1 when the external checkout holds a suite configuration folder, an `.augment/` folder or an untracked suite file.
- 18.13 `agentik target status` MUST print as remediation only git inspection lines such as `git -C <top> status --short --ignored`, never a recursive delete.
- 18.14 `agentik target status` MUST exit 3 when the external checkout's path is not mounted.

### Suite setup
- 19.1 `agentik-harness setup` MUST register the root marketplace manifest `.claude-plugin/marketplace.json` with each of its 9 plugins named by a path relative to the repository's top.
- 19.2 `agentik-harness setup` MUST remove the user's marketplace entry for the former commons repository when it registers the root manifest.
- 19.3 `agentik-harness setup` MUST record a checkout's repository coordinates only in `sources.json` under `$XDG_STATE_HOME/agentik-harness/`.
- 19.4 `agentik-harness setup` MUST record a GitHub remote as its owner and repository slug.
- 19.5 `agentik-harness setup` MUST record a remote of another host, a GitHub Enterprise server or a GitLab path of several segments among them, as its full URL with any user name, password or token removed.
- 19.6 `agentik-harness setup` MUST record an SSH remote as a PEP 508 URL that starts `git+ssh://`.
- 19.7 `agentik-harness setup`, `update` and `remove` MUST restore the prior entry of `known_marketplaces.json`, and write no `sources.json`, when the marketplace registration fails.
- 19.8 `agentik-harness update` MUST exit 2 while a live advisory lock or a live process holds an unattended run.
- 19.9 `agentik_install` MUST check, before it links or replaces an entry of `~/.local/bin`, that the resolved target tree folder and its runner exist and are readable and executable.
- 19.10 `agentik_install` MUST exit 1, leaving the existing `~/.local/bin` entry unchanged, when the target tree folder or its runner is missing.
- 19.11 `agentik_install` MUST replace an entry of `~/.local/bin` atomically, by a rename from a temporary file.
- 19.12 `agentik_install.prune` MUST remove a retired content-hashed tree only after it has found the newly linked target on disk.

### Usage caches
- 13.1 The quota reader MUST stamp each usage reading with the first 16 hex characters of the SHA-256 of the realpath of the Claude configuration folder (`CLAUDE_CONFIG_DIR`).
- 13.2 `statusline` MUST keep each login's usage cache in a mode-0600 file named by that digest.
- 13.3 `statusline` MUST keep Antigravity usage in a cache file of its own, `agy-usage.json`.
- 13.4 `statusline` MUST NOT show an admission band reading whose digest is missing or names another configuration folder.
- 13.5 `statusline` MUST treat a cached usage reading as stale when its fetch timestamp is missing, more than 5 seconds after the current time, or older than its time-to-live.
