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
`codex <your options> -- <the start prompt>`: the profile's `run.prompt` on the first start,
then `METER`, then the chain's tag,
`[agentik chain <name> <random hex>]`, the same at each start of one launch. The launcher
reads the record
Codex writes under `$CODEX_HOME/sessions/` (the one its start made: begun after the start,
in this folder, and whose first prompt holds the tag, so another Codex's record is never
taken) and changes nothing of Codex. Use `agentik session checkpoint --commit FILE --respawn --charter FILE`
at the repository root with the exact relative charter path. Only a successful commit
that changes that charter and opens Next act with `RESPAWN` publishes a handoff.
Keep the opening line outside examples and checklists. If the first instruction changes
when Session excludes those blocks, checkpoint refuses the restart before committing.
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

A fresh manual launch shows the remaining restart allowance before each
start. With the default cap, it allows 40 more restarts in 24 hours even
if an earlier launch used all 40. Automatic restarts and unattended work
cannot renew that allowance. A configured `respawn.cap` or `--cap` always
counts the chain's full 24-hour history. Use `--cap 0` for one start.

`## Limits` is optional. Write `- none` or one line per limit.
`- <restriction>; covers <scope>; by <author>, <date>[, <source>]; until <event>`
Keep the line word for word until its event. Only the owner can set
a standing limit. Use `standing` for an owner limit without a sourced
event. When it ends, record in Handover
`- limit ended: <restriction>; <evidence>`, which ends a limit only
where no other limit shares its restriction; else name the one that ended:
`- limit ended: <restriction>; covers <scope>; <evidence>`.
A fenced example is no limit and no ending. Other work continues.
Ending a limit grants no permission.

Each start prompt ends with one text, `METER` in `codex_chain.py`, the same on
the first start and every restart. It says that the charter leads and what to do
when its next act cannot move, and it names two commands for the rest.
`agentik session rules` prints how sessions work: the priority levels, continuous
work, messages, waits, the confidence number and the handoff. `agentik session
status --host codex` prints every step of the handoff at `CHECKPOINT` and `EXIT`.
Tests bound both texts: a new rule replaces an old one.

Before checkpoint, [account for open work](RUNBOOK.md#accounting-for-open-work).
Keep the full text of each unchecked item and each pending wait, including any
retained worktree details. On refusal, restore missing items or explicitly
record each completion, cancellation, deferral, edit or transfer and retry.
The check includes changes committed since launch. On restart, `resume --inspect`
reports open charter line numbers (`open_lines` in JSON) separately from the
Next act. Read those lines as data within the existing assignment.

Before the first handoff, `resume --inspect` uses the charter directory saved
when Codex started. If that folder has no charter, inspection shows no task.
Inspection checks the selection again after reading gate results. If the
selected file or its contents changed, inspect again before acting.
Check the launch and its directory if inspection refuses a missing handoff,
a different checkout or a symbolic link. Outside a chain, inspection without
a handoff looks in `history/sittings`. Both modes refuse symbolic links in
the charter directory path or at the selected file.

A checkpoint carries the chain's open gate jobs. Add `--pending-gate ID` for each
job from another chain. If a queued job ID disagrees with its filename, the
Codex checkpoint stops before committing. Reconcile the named queue entry
and retry with the same charter. A later checkpoint keeps an inherited job
until it can verify a finished attempt for the recorded inputs. A failed
attempt can finish a job. A missing or mismatched result keeps the job
visible for reconciliation. On either host, `agentik session resume --inspect [--json]`
reads the handoff and checks each job's ID, repository, branch and commit.
If one job ID has conflicting repositories, branches or commits, reconcile
the original gate records before reporting progress or checkpointing. Repeated
copies of the same job with the same inputs count once.
Before skipping a landing step tied to a job, inspection requires a finished
attempt. A branch or commit given alone refers to the current repository,
including its linked worktrees. To select a job in a different repository,
name its gate job ID or give its branch and commit together.
If the gate reports an interruption, its exit code must match the
reason. An interrupted attempt cannot trigger a load retry. A job dropped
before it ran proves no check. Reconcile conflicting results before continuing.

For a rerun, both results must identify the same candidate and refer
to each other, even if the handoff names the rerun directly. A conflicting
queue entry, a missing parent result or an unfinished rerun requires reconciliation.
While the retry waits, both job IDs show `queued`. If the gate withdraws it
before it starts, the original shows `failed`. A handoff that also names the
retry keeps that ID open as `mismatch`. Inspection names the original job
(`withdrawn_from` in JSON) because the retry checked no commit.
If only the original result remains, its withdrawal marker still counts.
If retry records remain, they must agree that the retry never started.
A queued retry without a withdrawal receipt or a conflicting result keeps
the original job open for reconciliation.
In a Codex successor, inspection also verifies that the current launch
still names the expected generation, checkout, commit and charter directory.
If these disagree, check which launch is active before continuing.
To inspect a different chain's handoff, specify `--handoff FILE`. The report compares landing
instructions against local `origin/main` without fetching. It shows the candidate commit,
the tracking commit and the time of the local read. The branch and tracking
reference must exist under their exact names. A similarly named tag or
branch cannot stand in for a missing reference. If a name changes or
disappears during comparison, inspect again before continuing. The ancestry
result uses the parents stored in the commits. Inspection ignores local
replacement objects and grafts. The remote's current state remains unknown.
For a push or publication step, check a fresh receipt for the destination and
commit before acting. A moved branch and a result for another commit need
reconciliation. `gate status` and `gate wait ID` only observe
the queue. They neither start the runner nor take another chain's inbox messages.

### One supervised writer per checkout

Current Session supervisors for Claude and Codex and Harness supervisors for
agy and Auggie take an advisory lock on the physical checkout directory while
they run. Changing a chain name, using a subdirectory or entering through a
symlink shares the lock. Separate linked worktrees can run concurrently.
Outside a checkout the supervisor locks just the working directory.

Read-only inspection remains available. An older launcher, a direct host
process or a shell can still write. The lock ends when the supervisor exits
or replaces itself. After a crash, check for a surviving child before
restarting. This lock alone cannot establish exclusive control of the files.

### Record progress after a restart

In the incoming Codex session, run `agentik session resume --inspect --json`.
Check `recovery.committed` and `recovery.handoff_published` against the expected
commit and local generation. Each job names the original job, current attempt,
expected commit and local comparison. A missing handoff after a commit calls
for checking HEAD and the checkpoint result before retrying.

The successor can optionally report milestones while the incoming commit and
charter still match. Run `agentik session resume --record acknowledged` once
you have checked the assignment. After starting that action, run
`agentik session resume --record first_action`. If you stop at this checkpoint,
use `agentik session resume --record stopped`, even if you never acknowledged it.
Each report records its first timestamp in private chain state. A stop closes
the sequence. A changed action requires another inspection. If a local ref,
checkout or gate result used to select the action changes while reading the
report, inspect again before recording progress. If the successor reports
new progress while Session verifies that evidence, repeat the inspection
to see the new event. Unrelated jobs can finish during inspection.

These are self-reports. Inspection shows report times in UTC. Missing reports
appear as unknown. A clock that moves backwards can leave a report unverified.
Check `recovery_advice` before acting on `next_act`. If work has already started,
compare its output and outstanding jobs with the charter before repeating it.
Inspection writes nothing and no report triggers a launch, job or remote operation.

Run `python3 plugins/session/scripts/demo-recovery` from the checkout root
for a local exercise. It uses a temporary home and Git repository, the
checkout launcher and a stub successor. Watch the two refusals and compare
the advice before and after the stop. The exercise needs no model host.

For the full recovery checks, use the Session test environment from
`plugins/session`. Run `PYTHONPATH=plugin/lib .venv/bin/python -m pytest -v tests/test_resume_evidence.py`.
The tests use temporary checkouts and a stub host. They interrupt a checkpoint
between commit and handoff, change the candidate and replay successor reports.
They also remove the local tracking ref and check that even a matching ref
leaves remote freshness unknown.

`agentik session status --host codex` (the default inside Codex, where `CODEX_THREAD_ID` is
set or `AGENTIK_CODEX_CHAIN` names a chain) reads only the current thread. Use
`--host claude` for Claude, including transcripts. Both text and `--json` exit 1 if the
Codex meter is unavailable. Use `--all` to list open sessions on both hosts.
The Codex meter
prints the band, the context's percent of the record's window and its zone, a
`CHECKPOINT` line past the profile's `checkpoint_at`, and an `EXIT` line past 90%.
Both lines, and the handoff in `agentik session rules`, give the steps that work in
that session: without a chain, `checkpoint --commit FILE` alone, and no restart.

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

If Codex exits with the terminal still in raw mode, the launcher restores shell
input and unwinds keyboard reporting on the alternate and main screens. With
`--no-alt-screen` it restores only the main screen. It also turns off mouse
and focus reports and bracketed paste. A clean exit leaves keyboard reporting
to Codex. If the launcher itself is killed, use the terminal's reset command.

You end the chain by quitting Codex, or with a stop file (`touch
<state>/respawn-codex/<name>/STOP`, or `<state>/respawn/STOP` for every chain): it then ends
when Codex does. A stop file, a hangup or a termination also stops the next start, the first
one included: the launcher checks before it reserves a restart, before it prepares a launch
and directly before the spawn, and the first readiness check of an unattended start withholds
its work. A stop is honoured when it is visible at the last observation before the spawn,
before work is released or before the interrupt; one that lands later is honoured at the next
of those points, and no lock makes the last check and the spawn one operation. A stop file
that cannot be read ends the chain with `stop-unreadable` and status 1, and holds the
interrupt while Codex runs; an absent file is no stop. A restart line already written stays
charged to the cap, and the stop line counts only the successors that started.
A crash or an unreadable record ends the chain with the reason. A record
is the child's only where its start is at or after the launch and its first prompt holds
the tag; where two qualify the launcher takes neither, restarts nothing, and says so after its bound. An
interactive start warns after 60 seconds without a match and keeps checking
while Codex runs. A late match must pass the same restart checks. Unattended
starts still require a readable record and a verified first-turn guard by
the deadline. An unreadable ledger holds the restart as `cap`. A Codex chain's ledger lines are named
`codex:<name>`, so a Claude Code chain of the same name never counts them, nor the reverse.

## Messages and receipts

`agentik session rules` says what the owner authorizes and how to answer. The
commands below work in an existing session at once; none needs hooks, and only
`line show` writes a receipt.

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
messages and gate results on a prompt. An idle Codex session does not wake for
new messages while `session.wake.codex` is off, as it ships. A wake is offered
for one message, the oldest that has waited a minute and may wake the session.
The turn it starts shows that message with the wake's prompt and marks it taken;
any others stay in the inbox, and the next idle turn is woken for the next one.
A text then leaves the inbox; a request stays listed as taken. Where the hook is
cut before its output is out, the message waits again and the next prompt shows
it, so a message may be shown twice. The prompt hook puts `agentik wake accepted`
with the wake's own tag first beside the prompt, and the prompt asks for nothing
without it. A hook that failed or is gone costs one short turn and no work, after
a STOP too. No wake is then offered until a prompt you type has ended and its
Stop hook has run, and the message waits. With `wake.codex` on, run no Claude
session in the same checkout, since both may be woken for one message.

An idle turn has two wakes at most, and a chain four in an hour, attended or not,
counted over its restarts in the chain's folder; only an unattended chain started
with `--wake-work` has no such bound (below). The second comes a minute
after the first was refused, or ten minutes after it was lost, with its message
waiting again. However late a wake arrives, the trusted hooks accept one at most
for each idle turn. A turn you interrupted is not woken from. A turn that ended
in an error is, ten minutes later; a spent usage window holds wakes until its
reset. Where the woken turn itself ended in an error, its message is given back,
so work that turn had begun may be done again. A new thread opened in the same
client gets no wake: its messages show at its next prompt. The thread before it
gets none either, until the next prompt typed in it has ended; a side
conversation counts as another thread. No wake is offered within five minutes of
a key pressed, or where the terminal cannot be asked. The chain's `chain.log`
says once for each idle turn why a waiting message gets no wake.

A missing registration cannot tell whether an unregistered terminal
is running.

The `agentik session line show ID` receipt is optional for a reply. If the
receipt cannot be written, the command still prints the pointer JSON on stdout,
explains the failure on stderr and exits 1. Opening a request leaves it open
until closed.

### Waking an idle session

This ships off. With `session.wake.codex: "on"` in a settings file, a session started with
`agentik session run --harness codex` is woken once for a request or text that waits in the inbox.
Adding `--wake-work` to that command also wakes it in two more cases, over all its restarts:

- Its charter's Next act opens `WAITING` and names exactly one ID. For a line this checkout sent,
  the reply that closes it as `done` or `declined` wakes the session. For a gate job, its result
  does, whatever the exit. Two IDs in the line register nothing.
- Its Next act is ready work and the session has been idle for 30 minutes. Ready work is a Next act
  that opens with `READY:` and some text, after its list mark, emphasis and any `RESPAWN:`. Anything
  else is not ready. With `--wake-work`, each start's text tells the session to open the Next act
  with `READY:` only where the work can go on with no answer, no result and no one to wait for, and
  else with `WAITING`, as `agentik session rules` has it.

Where a wake starts a turn, the prompt hook shows the oldest waiting message with the wake's
prompt, or the reply or gate result it waits for, and marks it taken: a text or a reply then leaves
the inbox, and a request stays listed as taken. Any others stay in the inbox. The wake's text says
so, and says to close each message with `agentik session line close ID --as done` once it is done.
Where that is refused, as in an unattended session that may not write the state folder, the session
goes on and the message stays as it is. A result that an earlier turn was shown still wakes the
session while its Next act waits for it. It is not shown again: `agentik session gate show ID`
prints it, as the text says.

A session is woken only for the charter it opened in this start. Under `--wake-work`, `charter open`
in the session's own thread writes one more row in the charter's table, `chain`: digests that
stand for the chain, for this start and thread, and for the file's name, so a row copied or renamed
counts as none. It writes the checkout alone, so it needs no approval. Each start's text says to
run `charter open --continue` first: it opens a new charter at each start and leaves the handed one
alone, and run twice in one start it gives the same one. A rewrite of the file must keep the row.
A later charter in the folder without another chain's row stops these wakes until the session opens
its own. The charter must be open, a regular file right in the charter folder, and no link.
Where the Next act's first line is `RESPAWN:` alone, the next line that is not blank is read instead.
Wakes for ready work stop after two in a row with no progress, or eight, until the owner types.
Starting the chain again at a terminal, attended, counts as typing, also where a script starts it
there; a restart does not.
Progress is a changed Next act that is ready, or a commit by `agentik session checkpoint`. With one
among them, there are at most four wakes an hour. Otherwise a chain has at most four wakes
an hour for lines and results, over its restarts, attended or not; an unattended chain started
with `--wake-work` has no such bound. Turning
`wake.codex` off stops every wake at once.
These two cases follow the rules above for a message: the turn does nothing without the accepted
line beside its prompt, a refused or lost wake may have a second offer, and no wake goes to a
thread you have left. Ready work has no second offer for one idle turn, and a wake for it that was
refused or never queued counts toward neither the two nor the eight.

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
requests the status command. Codex may report its first token count after the first
tool result. In that case the guard blocks the command and the prompt requests one
retry of the same command. The guard supplies work only after it can read this
thread's meter and the command passes the normal checks. A failed retry, missing
guard or unreadable thread stops the launch.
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
