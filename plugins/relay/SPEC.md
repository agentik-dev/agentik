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

### The gate
- 10.1 `effects.Config.VerifyLimit` MUST return the config's `verify_seconds` when it is set, and `effects.Timeout` (900 s) when it is unset.
- 10.2 The config loader (`effects.Config.apply`) MUST refuse a `verify_seconds` that is not an integer from 1 to `effects.MaxVerifySeconds` (3600).
- 10.3 For a verify line that exits 0, `agentik relay doctor --verify` MUST suggest the `verify_seconds` that `effects.SuggestVerifySeconds` gives: twice the time taken, rounded up to a whole minute, at least 900 and at most `effects.MaxVerifySeconds`.
- 10.4 `gate.Run` MUST read a verify line cut at its limit red with the reason `verify-cut` (`relay.VerifyCut`) and the detail `verify cut at <n> s`.
- 15.1 `relay.Decide` MUST return `FailedResult` with `StreamError` for a gathered gate with no `Unrun` cause when the child's result was missing or its `is_error` was true.
- 15.2 `relay.Decide` MUST return `GreenResult` only when the child made a commit, its tree is clean, and the verify check's status is one that `passes` accepts.
- 15.3 `verifyLine` MUST resolve the queue's `verify: auto` to `make check` when `make -n check` exits 0 in the repo root.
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

### Usage limits
- 12.1 `pauseFor` MUST set a pause's `Scope` to the limit's `Scope` when the limit's `Kind` is `stream.KindModel` and it names a reset.
- 12.2 `ofModel` MUST report a row's model as in a scope word only when the model, lowered and cut at every rune that is not a letter or digit, holds that word as one piece, or when the scope is empty.
- 12.3 `night.Run` MUST kill and pause only the running rows that `inScope` reports in a model pause's scope, and keep the other rows running.
- 12.4 `night.Run` MUST NOT start a row that `inScope` reports in the paused scope while the run is paused.
- 12.5 `pauseFor` MUST set the wake of a limit that names a reset to that reset plus `WakeSlack` (2 minutes).
- 12.6 `pauseFor` MUST leave `Scope` empty for a `stream.KindWindow` limit, so that its pause holds every row.
