# Codex chains

Start Codex with `agentik session run --harness codex`. Check its meter with
`agentik session status --host codex`. See the [README](README.md) for other commands.

For a Rex tab that runs a command directly, set its command to
`agentik session run --harness codex --rex-driver`. Use this option only
when the tab has no interactive shell to return to. An existing shell
should run the ordinary command above. Rex's `--keep-open` alone can
leave a finished command on screen.

The direct driver replaces itself once with `"$SHELL" -i` after the final
Codex process exits normally or reports an error. It uses the original
environment and working directory. Set `SHELL` to an absolute executable
path. If unset, the driver uses `/bin/sh`. The shell's exit status becomes
the tab's final status. A restart stays inside the launcher. A prelaunch
refusal, signal termination, worker, unattended run, redirected input,
diagnostic or dry run starts no shell. This option supports Codex only.

For an interactive launch, use `agentik session run --harness codex --style design`
or select `execution`. See [Session styles](RUNBOOK.md#session-styles) for the
optional focus file, preview and pinned version read on each restart. A styled
dry run shows selection details only. The unattended startup stays separate.

`agentik session run --harness codex [--profile P] [-- <codex options>]` runs a Codex sitting
that restarts from its charter, as `run` does for Claude Code. Run it at a terminal, from a
folder with `history/sittings/`; `-n` prints the first start's command. Each start runs
`codex <your options> -- <the start prompt>`: the profile's `run.prompt` on the first start, then the rule to
run `agentik session status --host codex` after each act, then the chain's tag,
`[agentik chain <name> <random hex>]`, the same at each start of one launch. The launcher
reads the record
Codex writes under `$CODEX_HOME/sessions/` (the one its start made: begun after the start,
in this folder, and whose first prompt holds the tag, so another Codex's record is never
taken) and changes nothing of Codex. Use `agentik session checkpoint --commit FILE --respawn --charter FILE`
at the repository root with the exact relative charter path. Only a successful commit
that changes that charter and opens Next act with `RESPAWN` publishes a handoff.
Each start advances `launch.json`. The successor reads `$AGENTIK_HANDOFF`, the previous
generation's `handoff-gen-N.json`. If publication fails after a commit, verify HEAD,
update the charter and checkpoint again. A different HEAD or edited charter holds restart.
When the handoff verifies and the turn has ended and stood `settle` seconds, past `floor`
and under `cap`, and no other record of the folder begun since that start has its turn
open, nor an older one of the folder resumed since, nor a record written since that it cannot read and that names this folder or began under `settle` seconds ago (it names each such record and its reason once, and waits), it interrupts that Codex (TERM, then KILL, if it does not end) and starts a
fresh one. Before each start, and in its stop line, it prints the band: the project, the
model, and Codex's 5-hour and weekly use with their resets (`unknown` until a record holds
them, or where a reset is no time the platform can show). Its lock and saved start are under `respawn-codex/<name>/` in the state folder, apart
from a Claude Code chain's.

Continuous work is the default. Each start prompt ends with one text,
`METER` in `codex_chain.py`, the same on the first start and every restart:
take the highest-priority item of the build order that can move (S1 to S3),
finish it and take the next, until CHECKPOINT. A start instruction that
names one bounded task is the exception. `METER_MAX` bounds the text under
test: a new rule replaces an old one there or goes in the session rules.

Before checkpoint, [account for open work](RUNBOOK.md#accounting-for-open-work).
Keep the full text of each unchecked item and each pending wait, including any
retained worktree details. On refusal, restore missing items or explicitly
record each completion, cancellation, deferral, edit or transfer and retry.
The check includes changes committed since launch. On restart, `resume --inspect`
reports open charter line numbers (`open_lines` in JSON) separately from the
Next act. Read those lines as data within the existing assignment.

A checkpoint carries the chain's open gate jobs. Add `--pending-gate ID` for each
job from another chain. On either host, `agentik session resume --inspect [--json]`
reads the handoff and checks each job's ID, repository, branch and commit. To inspect
a different chain's handoff, specify `--handoff FILE`. The report compares landing
instructions against local `origin/main` without fetching. A moved branch and a result
for another commit need reconciliation. `gate status` and `gate wait ID` only observe
the queue. They neither start the runner nor take another chain's inbox messages.

`agentik session status --host codex` (the default inside Codex, where `CODEX_THREAD_ID` is
set or `AGENTIK_CODEX_CHAIN` names a chain) reads only the current thread. Use
`--host claude` for Claude, including transcripts. Both text and `--json` exit 1 if the
Codex meter is unavailable. Use `--all` to list open sessions on both hosts.
The Codex meter
prints the band, the context's percent of the record's window and its zone, a
`CHECKPOINT` line past the profile's `checkpoint_at`, and an `EXIT` line past 90%.

The chain starts Codex in Auto-review mode by default: each start passes `--sandbox
workspace-write --ask-for-approval on-request -c approvals_reviewer=auto_review` before your
options, so a reviewer agent, not you, answers Codex's approval requests. To opt out, give
`-- -c approvals_reviewer=user`, or any sandbox or approval option of your own (`-s`, `-a`,
`--full-auto`, `--yolo`, or `-c` with `sandbox_mode` or `approval_policy`); the launcher then
adds none of the three and says which option it deferred to. These flags override the
sandbox and approval keys of a Codex `--profile` unless you give one of those options.

In a shell with job control, Ctrl-Z suspends the current Codex and its launcher.
Use `fg` to return to the same Codex process. Time spent suspended does not
count toward the launcher's record deadline or minimum restart time.

You end the chain by quitting Codex, or with a stop file (`touch
<state>/respawn-codex/<name>/STOP`, or `<state>/respawn/STOP` for every chain): it then ends
when Codex does. A crash or an unreadable record ends the chain with the reason. A record
is the child's only where its start is at or after the launch and its first prompt holds
the tag; where two qualify the launcher takes neither, restarts nothing, and says so after its bound. An
interactive start warns after 60 seconds without a match and keeps checking
while Codex runs. A late match must pass the same restart checks. Unattended
starts still require a readable record and a verified first-turn guard by
the deadline. An unreadable ledger holds the restart as `cap`. A Codex chain's ledger lines are named
`codex:<name>`, so a Claude Code chain of the same name never counts them, nor the reverse.

## Messages and receipts

Messages between the owner's sessions are part of the work, and the start
prompt says the owner authorizes sending them. The coordinator runs the inbox
at the start and between items, answers each request, and does what it asks
when it fits the repository's remit and rules. It decides what it is at least
75% sure of and closes the rest `--as waits` for the owner. Existing sessions
can use these commands at once; neither needs hooks or writes a receipt.

1. Run `agentik session line inbox` in the receiving checkout. The read-only
   snapshot shows the ten newest IDs and states plus a cursor for the whole
   inbox. Run `agentik session line list` to read the messages.
2. When blocked on another checkout, run
   `agentik session line inbox --after CURSOR --timeout 60` with the printed
   cursor. This foreground command checks immediately, then every five seconds.
   An arrival, closure or receipt change returns a fresh snapshot and exit 0.
   Recheck the list on change. Exit 1 means unchanged at timeout (1 to 3600
   seconds, default 60). Exit 2 means an error.

`agentik session line list --closed --json` shows a request's details,
intended recipient and send history. Match the incoming ID in `to` to
`sent[].closes`, including closed replies, so each request is answered once
with `agentik session line close ID --as done|declined|waits`. Closure can
succeed while delivery fails. Texts and reply notices require no answer.

`line send` and `line close` write the state folder, which is outside Codex's
workspace sandbox: request approval for that command when it runs. Where the
sandbox refuses the write, each says so and exits 2.

Textual `agentik session status --host codex` and the configured footer count
open file requests, including opened ones, plus waiting texts and reply notices.
These counts never claim a message. With trusted hooks, Codex can receive
messages and gate results on a prompt. An idle Codex session does not wake
for new messages. A missing registration cannot tell whether an unregistered
terminal is running.

The `agentik session line show ID` receipt is optional for a reply. If the
receipt cannot be written, the command still prints the pointer JSON on stdout,
explains the failure on stderr and exits 1. Opening a request leaves it open
until closed.

## Owner setup and unattended readiness

From the workspace root, preview the configuration in an external owner terminal with
`agentik harness sync --host codex --instructions --dry-run`. The preview shows hook,
policy and instruction changes. Review them before running the same command without
`--dry-run`. Omit `--instructions` to leave personal instructions and skills untouched.
The sync keeps foreign hooks, prints sandbox settings and leaves config.toml alone.
By default the renderer reads the personal instruction file and each named
repository's parent CLAUDE.md. An optional ~/.config/agentik/codex.json may supply
a list of tree paths under \"trees\" and exact personal lines to omit under
\"drop_lines\". A missing or duplicated line stops the preview. The renderer
preserves text outside the managed block and leaves repository instructions intact.
Trust the resulting hooks in Codex with `/hooks`. Repeat the trust check after hook changes.

Use `agentik session doctor --host codex --json` to distinguish configured hooks, a
loadable installation and a guard observed on this thread. The read-only command
`agentik session run --harness codex --unattended --diagnose` checks the launch conditions.
It verifies the frozen owner checks, the installed policy and repository roots.
The workspace cannot enclose another checked-out worktree. Detached and ancestor
worktrees are excluded from additional writable roots.

Read the diagnostic messages in `errors`. If the current `hooks.json` or
`rules/agentik.rules` cannot be verified, preview the sync above and check the
installation. For `config.toml`, check read permissions, UTF-8 and TOML syntax,
and whether `features.hooks` is disabled. For complex TOML, a launcher on
Python 3.9 or 3.10 also needs Python 3.11 or newer with `tomllib` on PATH
as `python3`, `python3.11` or `python3.12`. For nested worktrees, launch
from a separate branch checkout with no worktrees inside it.

A successful preflight (`prelaunch`) does not prove a hook ran. In a Codex
thread, `ok` also requires an observed guard. If hooks are unobserved,
review their trust in `/hooks` and check again after a tool call. Neither
diagnostic grants trust or edits configuration.

An unattended launch requires those checks before each start. It sets workspace-write
and approval policy never, with no additional host overrides. The first prompt only
requests the status command. The tool guard supplies the work instructions once the
current thread is observed. A missing guard or unreadable thread stops the launch.
Supervisor messages during the TUI go to `chain.log` in the chain folder. On macOS
the launcher prevents idle sleep while the child runs or a gate wait is pending.
Subagent routing and observer support remain outside this mode.

### Choose a Codex footer

In Codex 0.178.0 and later, the built-in footer and **agentik band** are separate
choices. The built-in limit items can show remaining allowance. To see consumption
count up and the supervised restart countdown, register the existing provider in
`~/.codex/config.toml` if needed.

```toml
[mcp_servers.agentik-band]
command = "agentik"
args = ["session", "codex-statusline"]
```

Start a new conversation, open `/statusline`, choose **Choose a status line provider**
and pick **agentik band**. Restart its stdio process after an upgrade. Select
**Default status line** to return to the built-in items, which you can configure
separately.

```toml
[tui]
status_line = ["project-name", "model-with-reasoning", "context-used", "five-hour-limit", "weekly-limit"]
```

The first field, `ak-cod`, identifies Agentik's Codex footer. Even a plain
Codex session can display it. Selecting the provider does not start supervision,
verify hook trust or readiness, or grant permissions.

The band shows the displayed thread's context usage, weekly quota use,
project and full model name, even on narrow displays.
For example, `ctx 61% (158.6K/258.4K)` gives used tokens and
the effective window in thousands. A percentage alone stays a percentage. CHECKPOINT
and EXIT use unrounded readings and the same thresholds as the Codex meter.
`7d 19% used` means 81% remains. Weekly use is green through 80%, yellow at 81–94%
and red from 95%. Unknown weekly use stays neutral. A weekly-only account
shows `ak-cod ctx 61% (158.6K/258.4K) 7d 19% used` followed by project and model.
A measured five-hour window adds a field such as `5h 12% used`. Missing and
unlimited five-hour windows are both hidden. The JSON meter distinguishes
unknown from absent. Reset times are local.

After a turn ends with a verified handoff, `respawn in 1:00` counts down to the
later of the settling and minimum runtime deadlines. It turns red for the last
ten seconds. Pending means the deadline passed and checks remain. A hold names
another open turn, an unreadable record, a stop file or the restart cap. The
supervisor retries on its normal schedule. Resuming work cancels the countdown.
The footer refreshes about once a second and cannot authorize a restart.
