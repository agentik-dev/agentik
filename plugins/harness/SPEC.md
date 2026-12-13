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

### Every session
- 1.1 A session MUST stage only named paths, never with `git add -A`, `git add -u` or `git commit -a`.
- 1.2 A session MUST NOT run `git commit --amend`.
- 1.3 A session MUST NOT run `git push` without the owner's word.
