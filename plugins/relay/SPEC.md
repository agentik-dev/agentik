---
format: spec/1
first-number: 17
tag-adr: adr
tag-reverses: reverses-adr
tag-milestone: milestone
tag-pending: pending
tag-manual: manual
---
# Spec

<!-- Generated from spec/ by `agentik spec render`; never edit this file. -->

## In force

### Install
- 18.1 The relay's `make install` MUST place `relay_serve` and its checksum-pinned vendored copy of `agentik_runner.service` under the relay's share folder, reached only through `agentik relay` subcommands.
- 18.2 The relay's `make install` MUST remove an `agentik-relay-serve` entry from `~/.local/bin`.

### Packets
- 1.1 When the config key `packets` names a directory, `gate.Run` MUST read a build row red when its `design/packets/<id>.md` (`gate.PacketDir`) at the branch head is missing or differs byte for byte from the file `gate.PacketSource` finds for the row there.
- 1.2 `gate.Run` MUST record the `packet-source` check as skipped, and compare nothing, for a row whose `Verify.CopyInSkipped` is set or whose file the `packets` directory does not hold.
- 1.3 `agentik relay run` MUST set `Verify.CopyInSkipped` for the session of an orchestrator row (`queue.KindOrchestrator`).
- 2.1 `queue.Validate` MUST report a problem for a build row whose `packet` key is empty or names a file that is missing from the repository.
- 2.2 `queue.Load` MUST refuse to read a row's `packet` path that is absolute or climbs out of the repository, with the problem `packet path leaves the repo`.
- 2.3 `queue.Validate` MUST report a problem for a row whose `id` is not the file stem of its `packet` path.
- 2.4 `internal/prompt/rules.txt` MUST tell the session, as act 0 before any other act, to copy a packet that lies outside the repository verbatim into `design/packets/<row>.md` and commit that file alone.
- 2.5 `internal/prompt/rules.txt` MUST tell the session that it is headless (`claude -p`) and that it ends when its turn ends.
- 2.6 The CONTEXT line (`contextFormat` in `internal/prompt/template.go`) MUST name the row's packet after `your packet:`.
- 2.7 `packet.Parse` MUST refuse a packet whose six numbered sections, titled as `packet.SectionTitles` lists, are missing, extra or out of order.
- 2.8 `packet.Parse` MUST refuse, for a packet id outside `legacy` and `spent`, an acceptance line that `packet.Unbounded` reports, such as one whose verb is off the acceptance `allowlist`.
- 14.1 `packet.Parse` MUST refuse a packet of `Ceiling` (9216) bytes or more.
- 14.2 `packet.Parse` MUST refuse a packet whose header table lacks one of the rows of `Rows`, holds one out of order, or leaves one empty.
- 14.3 `packet.Parse` MUST refuse a packet whose `acceptance` row holds no item.
- 14.4 `LoadConfig` MUST refuse a `queue` path that leaves the repo.
- 14.5 `packetDiffers` MUST read a row's committed packet at `PacketDir` (`design/packets`), `<id>.md`, in the row's own tree.

### Retirement
- 22.1 `agentik relay pilot status --check` MUST exit 3 while fewer than 10 packet-backed work items are complete.
- 22.2 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while the coordinator and triage share of model tokens is above 20%.
- 22.3 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while the review and retry share of model tokens is above 35%.
- 22.4 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while the first-review and holdout block rate is above 35%.
- 22.5 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while a statement in force of the Go relay's spec records 1 to 16 has no recorded disposition.
- 22.6 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while a process of the Go relay, `session unattended`, the runner's streamed service or the scribe agent is live.
- 22.7 `agentik relay pilot status --check` MUST exit 1, authorizing no retirement, while a search of the active tree finds a caller of the Go relay, `session unattended`, the runner's streamed service or the scribe agent.

### Status for callers
- 17.1 `agentik relay status --json` MUST read the legacy night status and the checkout leases of `state.db` with no write transaction.
- 17.2 `agentik relay status --json` MUST find the checkout of its working directory whether it runs at the checkout's root, in a subdirectory, or in a parent tree whose one-level child symbolic links name the checkout.
- 17.3 `agentik relay status --json` MUST exit 0 with the state `running` and the probed checkout's root, as a lexical same-place check reads it, when another holder's lease on that checkout is active.
- 17.4 `agentik relay status --json` MUST exit 0 with empty `night`, `state` and `root` strings when no lease on the checkout is active or the active one carries the caller's lease token.
- 17.5 `agentik relay status --json` MUST exit 3 with relay-run JSON whose status is `unknown` and whose reason is a busy database, and write 0 bytes to stderr, when its 1500-millisecond busy timeout expires.

### The circuit breaker
- 21.1 `validate_finding` MUST refuse a finding of level S1 or S2 that names no reproducer command or test selector.
- 21.2 `validate_finding` MUST run an S1 or S2 finding's reproducer in the detached check worktree and refuse the finding when it exits 0, 126 or 127.
- 21.3 `s4_applies_to_task` MUST admit an S4 finding only to a task that changes the finding's normalized file path, within 30 days of the finding.
- 21.4 `is_spec_bound` MUST mark a finding bound to the spec when a check or holdout scenario failed, the finding names a criterion, or its text matches a requirement or spec statement id (`SPEC_ID_RE`).
- 21.5 `agentik_relay.triage` MUST refuse an S3 or S4 level for a finding that `is_spec_bound` marks, even where the triage output lacks a criterion field.
- 21.6 `resolve_round2_spec_unmet` MUST give a work item the state `proposal-raised` only when a proposal line has been written to the key's `proposals.jsonl`.
- 21.7 `resolve_round2_spec_unmet` MUST give a work item the state `specification-unmet`, and stop it, when round 2 ends with an unmet spec-bound criterion and no proposal line was written.

### The gate
- 10.1 `effects.Config.VerifyLimit` MUST return the config's `verify_seconds` when it is set, and `effects.Timeout` (900 s) when it is unset.
- 10.2 The config loader (`effects.Config.apply`) MUST refuse a `verify_seconds` that is not an integer from 1 to `effects.MaxVerifySeconds` (3600).
- 10.3 For a verify line that exits 0, `agentik relay doctor --verify` MUST suggest the `verify_seconds` that `effects.SuggestVerifySeconds` gives: twice the time taken, rounded up to a whole minute, at least 900 and at most `effects.MaxVerifySeconds`.
- 10.4 `gate.Run` MUST read a verify line cut at its limit red with the reason `verify-cut` (`relay.VerifyCut`) and the detail `verify cut at <n> s`.
- 15.1 `relay.Decide` MUST return `FailedResult` with `StreamError` for a gathered gate with no `Unrun` cause when the child's result was missing or its `is_error` was true.
- 15.2 `relay.Decide` MUST return `GreenResult` only when the child made a commit, its tree is clean, and the verify check's status is one that `passes` accepts.
- 15.4 `verify` in `internal/gate/gate.go` MUST mark a verify line cut at its limit `CheckRed`, whatever the line's exit on main.
- 15.5 `verify` in `internal/gate/gate.go` MUST mark a failing verify line `CheckSameAsMain` when its exit and last line equal its baseline's on main.
- 15.6 `passes` MUST accept `CheckSameAsMain` as a pass.
- 15.7 `relay.Decide` MUST return `Unrun`, never `GreenResult`, when the gate did not gather its facts.
- 15.8 `relay.Step` MUST move a row from `Exited` to `Red` on `GateUnrun`.
- 15.9 `relay.NightStep` MUST keep a `NightRunning` run running on `OnSittingRed`.
- 15.10 `relay.NightStep` MUST stop a running run with the reason on `OnSittingFailed` when the reason is in `SittingFailures`.
- 15.11 `night.Run` MUST kill every running row with `Auth` when one row fails with `Auth`.
- 15.12 `OSGit.WorktreeRemove` MUST NOT force a worktree's removal, so a child's uncommitted files stay in its tree.
- 15.13 `pauseFor` MUST return a pause, not a stop, for a `stream.KindWindow` limit that names a reset later than any reset the run last woke from, while the run is not draining, has taken fewer than `MaxPauses` (12) pauses, and the wake lies before `--until` or, with no `--until`, within `PauseReach` (6 hours).
- 15.14 `pauseFor` MUST set the wake of a limit that names no reset to the hit plus `FallbackWait` (30 minutes).
- 15.15 `relay.NightStep` MUST move a `NightPaused` run to `NightRunning` on `OnWake`.
- 15.16 `ResumeBlock` MUST list the commits since the cut and the uncommitted paths and end with `resumeSentence`, which tells the child to continue from the first act its commits do not cover.
- 23.1 `verifyLine` MUST resolve the queue's `verify: auto` to `make check` when its dry run of `make check` in the repo root exits 0, to no verify line only where the root holds no makefile or make says in the C locale that it has no rule for the target `check` itself, and to an error that names the exit and make's last line in every other case.
- 23.2 `MergeIfGreen` MUST refuse the merge, naming the reason, when the probe that resolves `verify: auto` gave an error.
- 23.3 `agentik-relay plan`, `gate` and `run` MUST end a measured line's wait for the machine's load on SIGTERM, SIGINT or SIGHUP, exit 1 naming the signal and start no measured line after it.

### The guards
- 8.1 `hooks.segments` MUST read each Bash command through `treeSegments`, which parses it with `mvdan.cc/sh/v3/syntax` under each grammar of `dialects` (`syntax.LangBash` and `syntax.LangZsh`).
- 8.2 In a row (`RELAY_ROW` set), the `hooks.Unreadable` guard MUST deny a command the reader marks `unreadMark`, as it marks a line that either grammar of `dialects` fails to parse.
- 8.3 The module in `go.mod` MAY require `mvdan.cc/sh/v3` as an outside dependency.
- 9.1 `hooks.segments` MUST NOT reach `handSegments`, the reader kept from before the tree reader.

### The night
- 13.1 `night.Run` MUST run at most one child at a time when `NightOptions.Parallel` is unset or under 1.
- 13.2 `agentik relay run --orchestrate` MUST refuse a `--parallel` value above 1.
- 13.3 `BuildPlan` MUST name each row's branch by the row's id and its worktree `.claude/worktrees/<id>` under the repo root.
- 13.4 `BuildPlan` MUST cut a row's branch from the row's `base` when it names one and from `main` otherwise.
- 13.5 `Stage` MUST refuse to stage a row whose worktree path or branch already exists.
- 13.6 `Stage` MUST refuse to stage a row whose worktree lock `takeLock` cannot take or in whose worktree `LiveClaude` finds a live claude.
- 13.7 `Queue.Validate` MUST report a problem for a row id that does not match `idShape`, `^[A-Za-z0-9][A-Za-z0-9._-]*$`.
- 13.8 `Open` MUST start the tmux session `relay-<night>` whose first window watches the run's status when the tmux mode is `auto` or `required` and tmux is present.
- 13.9 `RowStatus` MUST carry the row's acts in `Acts` as their commits land.
- 16.1 `RunRow` MUST write the soft request at `hooks.SoftPath` and a `soft` line once the child's context reaches `SoftLine` (0.9) of the row's context ceiling.
- 16.2 `RunRow` MUST kill the child with the reason `CeilingKill` once its context reaches `HardCap` (1.2) of the row's context ceiling.
- 16.3 `RunRow` MUST send SIGTERM when it kills a child and SIGKILL only if the child has not exited `KillGrace` (30 seconds) later.
- 16.4 `RunRow` MUST write in each `exit` line a `tune` record holding `soft_turn`, `commit_turn`, `context_exit` and `killed`.
- 16.5 `night.Run` MUST write a `stop` line holding the run's `reason` and `detail` to the run's ledger when the run ends without an internal error.
- 16.6 `agentik relay run` MUST send notices to `ntfy` only when the config names both `ntfy.url` and `ntfy.topic` and `--no-notify` is absent.

### The orchestrator row
- 3.1 `queue.Validate` MUST report a problem for a second orchestrator row in one queue (`orchestratorQueueProblems`).
- 3.2 `night.PidFile` MUST refuse with `NestedError` while another process holds the account's lock port (`LockPort`: `LockPortBase` 20000 plus the uid modulo `LockPortSpan` 10000).
- 4.1 In a row (`RELAY_ROW` set), the `hooks.Push` guard MUST deny `git push`, `git send-pack`, `git http-push` and `git subtree push`.
- 4.2 `effects.OSGit.InstallPrePush` MUST give each relay worktree its own pre-push hook, `effects.PrePushHook`, which refuses every push.
- 5.1 `night.RenderSitting` MUST put the run's words, from `agentik relay run --words` or else the queue's top-level `words` key, in the orchestrator session's CONTEXT line (`orchestratorFormat`).
- 5.2 `night.RenderSitting` MUST put the count of open questions in `OPEN-QUESTIONS.md` (`night.OpenQuestionsFile`) at main in the orchestrator session's CONTEXT line.
- 6.1 `gate.orchestratorInside` MUST admit into an orchestrator row's bounds a path, such as an intake file under `history/sessions/`, that lies outside `gate.pinnedPaths` and the row's harness.
- 6.2 In a row whose project directory is a relay worktree, the `hooks.RootWrite` guard MUST deny a git command that may run inside the root checkout and outside that worktree.
- 7.1 `agentik relay run --orchestrate` MUST refuse to start when the config lacks `ntfy.url` or `ntfy.topic`, unless `--no-notify` is given (`orchestrateRefusalFor`).
- 7.2 With `--no-notify`, `agentik relay run` MUST send every notice only to the run's log through `effects.LogNotify`.

### The service
- 19.1 `serve` MUST refuse, with exit 2, to start in a repository whose `.claude/agentik/config.yaml` does not set `serve: on` under `relay:`.
- 19.2 `_serve_locked` MUST hold its supervisor lock by an exclusive non-blocking `flock` on a file opened with `O_NOFOLLOW` and mode 0600.
- 19.3 `serve` MUST decide its polling, worktree staging, check dispatch, process-group reaping and merging by `agentik_relay.transitions.step`, with no model call.
- 19.4 `serve` MUST record each transition it applies in `state.db` before it acts on it.
- 19.5 `serve` MUST NOT keep a model process running while no model call is in flight.
- 19.6 `agentik_relay.transitions` MUST match, state for state, the transitions of a TLA+ specification of the run, `Night.tla`, that models several logins.
- 19.7 The relay's check MUST fail when the SHA-256 of `Night.tla` differs from the digest that the transition table of `agentik_relay.transitions` records.
- 19.8 `agentik_relay.transitions` MUST pause admission for one login alone when that login reaches its 5-hour or 7-day limit, and keep admitting work for the other logins.
- 19.9 `agentik_relay.transitions` MUST set the wake of a rate-limit pause to the limit's reset plus `WAKE_SLACK`, 120 seconds.
- 19.10 `say` MUST refuse, with exit 2, a directive from a process whose environment or ancestry marks an agent.
- 19.11 `say` MUST refuse, with exit 2, a directive that carries neither a confirmation typed at a terminal device with no agent attached nor a single-use question-batch code that `redeem_ask` takes.
- 19.12 `say` MUST refuse, with exit 2, a directive other than `pause`, `skip`, `stop` and `resume`.
- 19.13 `serve` MUST carry out `pause`, `skip`, `stop` and `resume` as transitions of `agentik_relay.transitions`, with no model call.
- 19.14 `say resume` MUST reset the review round of the work item it resumes.
- 19.15 `serve` MUST record a call's `triage_digest` in `state.db` before it spawns the model call that the digest keys.
- 19.16 `serve` MUST start each model call as a fresh `claude -p` process, with no prior conversation, whose answer a JSON schema bounds.
- 19.17 `serve` MUST end a model call that runs past `ONE_SHOT_TIMEOUT_SEC`, 60 seconds.
- 19.18 `serve` MUST call a model only to allocate an owed requirement id that needs no choice of architecture, to classify an ambiguous finding of review round 1 or 2, or to evaluate a spec proposal at the end of round 2.
- 19.19 `serve` MUST evaluate at most one spec proposal (`ROUND2_MAX_SPEC_PROPOSALS`) for a work item at the end of round 2, keyed by its `triage_digest`.
- 19.20 `serve` MUST, on restart, reap the process group of a model call that a crash left running.
- 19.21 `serve` MUST, on restart, match an in-flight `triage_digest` against the proposals log, and start no second call and write no second proposal for it.
- 20.1 `agentik_runner.sandbox_settings` MUST name each `features/*.feature` file of a managed repository in a builder's `denyWrite` list and leave it readable.
- 20.2 On Linux, `agentik_runner.sandbox_settings` MUST start a builder in a namespace sandbox that does not mount the product repository.
- 20.3 On macOS, `agentik_runner.sandbox_settings` MUST deny a builder reads of the product's holdout paths through Claude Code's read-deny settings.
- 20.4 On macOS, the builder's `PreToolUse` path guard MUST deny a tool call that names a holdout path.
- 20.5 `agentik_runner` MUST NOT wrap a builder in an outer `sandbox-exec` on macOS.
- 20.6 `serve` MUST, before it spawns a builder, read a holdout canary by file and by `git show` inside the builder's sandbox, and refuse to spawn when either read yields the canary's plaintext.

### Usage limits
- 12.1 `pauseFor` MUST set a pause's `Scope` to the limit's `Scope` when the limit's `Kind` is `stream.KindModel` and it names a reset.
- 12.2 `ofModel` MUST report a row's model as in a scope word only when the model, lowered and cut at every rune that is not a letter or digit, holds that word as one piece, or when the scope is empty.
- 12.3 `night.Run` MUST kill and pause only the running rows that `inScope` reports in a model pause's scope, and keep the other rows running.
- 12.4 `night.Run` MUST NOT start a row that `inScope` reports in the paused scope while the run is paused.
- 12.5 `pauseFor` MUST set the wake of a limit that names a reset to that reset plus `WakeSlack` (2 minutes).
- 12.6 `pauseFor` MUST leave `Scope` empty for a `stream.KindWindow` limit, so that its pause holds every row.
