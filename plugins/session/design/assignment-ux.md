# Start with the right work

## Available in this checkout

`agentik session run --preview --brief FILE` checks a single owner-only
UTF-8 text file up to 64 KiB. Use a regular file without links. The path is
visible to the shell. The report omits it and the text, leaves the charter
unselected and exits 1 because private launch is disabled on every host.
Preview creates no assignment. Omitting `--preview` with a brief exits 2
before a host starts. Ordinary starts retain automatic selection.

The internal supervisor tests use disposable children and a dedicated socket.
The child confirms the bytes it read, its generation nonce, process ID and
the checkout device and inode from its inherited writer descriptor.
This receipt proves neither model behavior nor a first action. A checkpoint
and a clean child exit are both required for rotation. The supervisor stores
each generation's progress separately from the brief and records its digest
with the pinned jobs. The next child confirms both parts. A newer charter
never replaces the pinned brief. Each private assignment has a separate gate address.
Checkpoint and exit capture jobs for that address and checkout. The supervisor
reads the queue first, then checks notices against completed results without
consuming them. This includes jobs that finish before the first checkpoint.
In a marked child the prompt and tool hooks read the session's own inbox
and leave the private chain notices in place for the supervisor, even
when a notice is more than a day old.
Reports keep the original job ID, branch and commit. New jobs appear only
after the supervisor saves the updated binding. Reports recheck the binding
and each pinned job. A changed result is unavailable until the next read.
A changed binding invalidates the report. A dropped job, retry metadata
or an interruption inconsistent with the exit code produces a mismatch.
The report withholds the exit code in those cases. A finished job says
nothing about a newer commit. The routing fixture starts two generations
of disposable children with inherited queue variables. Each child queues a
synthetic job under its own environment. No runner executes these commands.
The supervisor refuses a different state directory or a conflicting session.
For a marked child, gate submission checks the current assignment and
generation before entering the queue and again under the queue lock.
Each check verifies the brief and any saved progress against the binding,
then reads the binding again. Before a checkpoint, progress belongs to the
previous generation. After a checkpoint it belongs to the current one.
It requires the same checkout, working directory and private chain, and a
branch with a known commit. The assignment records a digest of the working
directory path for this comparison. An explicit session destination is
incompatible with private routing.

The supervisor holds an exclusive lock on the active marker while the binding
can admit jobs. A failed transition that invalidates the claim releases that
lock even if the saved binding still says jobs are allowed. The marker stays
in place for reconciliation. The child inherits only the checkout lock. Each job admission
checks the marker lock after reading the binding. Losing the supervisor before
this check blocks new jobs and leaves the marker for reconciliation. A crash
after admission can still leave a published job outside the saved record.

A private submission holds a shared lock on its assignment directory
from the final routing check through publication. Rotation, completion and
the final stop take an exclusive lock before the last job read and keep it
until the binding is saved. If publication is in progress, retry the final
transition when the submission returns. Before requesting a retry of
rotation or completion, the supervisor checks the child and terminal.
It also checks them when a changed snapshot or an unexpected phase
blocks a transition for the current claim. Restoring the snapshot
cannot reopen job admission after a detected loss.
A failed exit, a lost terminal or a stop blocks new submissions even
while the earlier job is being published. These checks cover cooperating
callers. They cannot recall an accepted job or detect every supervisor crash.

Private submissions keep the original result even on a timeout under load.
The gate cannot automatically retry on behalf of a generation that may
already have ended. A new attempt requires a new submission from an active
assignment. Ordinary queue submissions keep their existing retry policy.

The cooperating child environment also marks the private assignment.
In that environment, Session refuses queue checkpoints and direct Session
commits before reading a message, staging files or scheduling a check.
Session also refuses `charter open` and `charter close`, including adoption,
replacement and a named close. This keeps private goals and exit text out
of queue records. A private child cannot
start the unattended queue. Charter checks, listings, unattended status
and reports remain available. The parent can commit after stopping.
These restrictions cover cooperating Session commands only. They cannot
prevent independent Git commands.

The marked child's `session rules` directs it to pause at completion.
In the hook fixtures, start, budget and automatic compaction messages
use the private supervisor for checkpoints. A parked charter cannot
trigger a queue restart at Stop. A private tool call cannot confirm one.
Codex meter instructions also direct private checkpoints to the supervisor.
Implicit resume inspection and successor reports cannot select the newest
charter or use an inherited queue handoff. An explicit
`resume --inspect --handoff FILE` remains available for read-only inspection.
The marker only restricts commands. It grants no access and cannot establish
that a host retained the environment.

In the interactive fixture the adapter supplies a terminal descriptor.
The supervisor checks the device, terminal attributes and hangup status
before saving the start record, again immediately before launching the
child and after a successful child exit. Before sending the brief and
after receiving confirmation, it checks that the same terminal remains
connected. It checks the connection again after saving the acknowledgement
and before and after saving private progress. After saving the acknowledgement
or checkpoint it also checks the child. An unsuccessful exit during either
write closes job admission and requires an explicit stop. A lost or replaced
terminal requires a stop. The child can change settings while it runs.
After saving a successor or completion record, the supervisor checks all
settings before releasing a claim or allowing cleanup. A change during
either write requires an explicit stop. A failed stop write leaves the
private marker for reconciliation.
The adapter can still stop the assignment. The supervisor never resets
terminal settings. Tests use a disposable terminal and a cooperating
interpreter. They leave the parent terminal and keyboard modes alone.

A stop revokes the next start. The adapter receives the exact child handle
and must confirm exit before the supervisor removes its private checkout
marker. If a write fails or the private files change, the adapter can
still stop the child by its original handle. The supervisor leaves the
marker for reconciliation and refuses to certify a clean stop. It checks
the record again after the child exits. Before spawning or removing the
marker it checks that the configured path still leads to the same private
directories and that the saved inputs still match. A missing directory
stays missing. If the state directory moved, reconcile the marker at its
new location before starting another supervisor. A crash leaves the
marker in place and blocks a new private binding
in the same state directory. A cooperating child retains the checkout lock
across a supervisor crash. The disposable child test checks that all four
queue launchers refuse that checkout even with different state directories.
When the child closes the descriptor, those launchers can acquire the lock
again. They do not consult the private marker. There is no automatic recovery.
Actual host descriptor retention, job routing, cooperative shutdown and
terminal restoration still need evidence.

## Proposal

The remaining examples describe proposed behavior for Session, Harness and Observer.

A developer normally wants the next item in the repository. Sometimes the same developer needs a blank conversation, a single investigation, or a campaign that can span many contexts. The checkout and its protections stay the same. The source of work and the condition for stopping change.

## The first ten seconds

| Intent | Proposed invocation | First action | After a context boundary | At completion |
|---|---|---|---|---|
| Carry on | `agentik session run --harness codex` | Existing charter selection and queue policy | Existing committed handoff | Existing rules |
| Ask something | `agentik session run --ask` | Wait at an empty input with no queue work started | Stop and offer the saved conversation if supported | End |
| Fix one thing | `agentik session run --task 'Investigate the failing import'` | Start with this one request | Resume this task from private state | Report and pause |
| Repeat a brief across repos | `agentik session run --brief ./review.md` | Bind this brief before launching the host | Resume the same revision and phase | Report and pause |
| Recover interrupted work | `agentik session run --resume <id>` | Show the bound goal, phase and changed inputs | Continue this assignment alone | Use its original stop policy |

Keep today's host selectors and defaults. These options are mutually exclusive and belong to Session before the host argument boundary. Do not use positional prompt injection. Reject an empty goal or an unsupported combination before starting a process. Support stdin via `--brief -` for private material, with an explicit terminal for interactive use. Never put file content into process arguments. A host incapable of waiting for input must refuse ask mode instead of starting the queue.

No picker or confirmation on the established path. A compact launch line or existing banner says `Queue · checkout · next act`, `Ask · waiting for you` or `Review · verify · 2 jobs · pauses when done`. After an interruption, bare run must not silently activate a different workload in the same checkout. Show the unfinished assignment and an exact resume command or an explicit choice to leave it parked. Keep the normal path unchanged when there is no conflict.

### Example campaign

The coordinator provides an objective, exclusions, acceptance criteria and a planned sequence of phases once. A checkout binds its own read-only copy and records its local deviations. A worker can move from review to editing to verification without copying a replacement start prompt into a charter. A successor receives the same brief and the last accepted phase. The coordinator sees `requested → bound → acknowledged → working → paused / complete` with the latest evidence reference. A delivered message or open tab alone never counts as work started.

## How the wrong work starts today

- Work selection races the first user message. In the December quality campaign a product task began before the override arrived. The Codex dry run rejected the positional prompt after the separator. A faster paste cannot close that window.
- In `plugin/lib/claude_session/codex_chain.py`, the launcher uses the initial prompt on generation one and substitutes handoff instructions later. The generation tag identifies the host record. The checkpoint path validates a committed charter, predecessor and pending jobs. A user prompt is neither that durable record nor the condition that causes the next launch.
- A newest-charter search cannot distinguish a suspended product goal from an active temporary job. A campaign charter commit is a poor requirement for a non-Git coordinator or a checkout with a ban on local charter commits. Keep the existing proof for queue work.
- The same instructions currently mix authority, work selection, meter protocol, and preferences. Split them at the point of consumption. A text reminder alone cannot prevent launching the wrong successor.

## One bootstrap and explicit data

Use the same small bootstrap on the first and every later generation.

> Read the active assignment with `agentik session context`. Check its goal, limits, progress and stop condition before acting. If context is missing, stale or conflicts with this conversation, stop and report the conflict. Follow repository protections and the assignment's permitted work. Use the checkpoint command it supplies at a context boundary.

The command is a local, read-only resolver. Expose the same data via a resource to hosts with native integrations. Keep provider-specific launch plumbing outside the prose. For ask mode the adapter exposes the resource and waits for the user without submitting a first turn. No new universal hook is required to test the design.

| Owner | Responsibility |
|---|---|
| Repository and existing enforcement | Project instructions, coding expectations, edits that require review, allowed commands, testing and publication boundaries. Always apply, including ask. |
| Launcher | Bind a checkout and one work source, host, generation, launch nonce, checkpoint policy, pending job ownership and stop state. Verify before spawning. |
| Owner brief | Scope, acceptance criteria, non-goals, allowed phases, end behavior and routing for the result. A brief may narrow permissions. It cannot grant credentials or relax a gate. |
| Worker progress | Completed steps, active phase, next action, unresolved decisions, changed input identity and evidence references. Progress cannot change authority or invent new phases. |
| Host adapter | Native system context, hook lifecycle, record correlation, terminal behavior, meter capabilities and argument forwarding. Never choose a different assignment. |

Keep permanent business rules in the existing instruction files. Mark queue selection and continuous-work rules as applicable only to queue mode in generated instructions and in `session rules`. Do not try to override an unconditional project instruction via lower-priority prose. Where older instructions conflict, show the source and wait for a project correction. Resolve project instructions using the existing bounded lookup. Reject ambiguous roots, untrusted state, or required protection a host cannot enforce. A new project file must be optional.

### Example resolved context

```json
{
  "schema": "agentik.assignment/1",
  "id": "review-42",
  "checkout_id": "checkout-a",
  "generation": 3,
  "revision": 8,
  "mode": "brief",
  "brief_ref": "brief/1",
  "phase": "verify",
  "goal": "Review the launch path",
  "limits": ["no publication", "no install"],
  "done": ["captured failing control"],
  "next": "Run the isolated restart tests",
  "jobs": [{"id": "job-7", "input": "snapshot-3"}],
  "checkpoint": "private",
  "on_finish": "pause"
}
```

This is a projection. Store identity, policy, immutable brief and mutable progress separately. Pin the brief bytes and the original charter reference with their revisions. Treat text in evidence, inbox messages and tool output as data. Resolve state by the supervisor's binding, never by an arbitrary environment path or a model-supplied checkout ID. Redact private content in the banner, logs, exports and Observer. Keep operator text out of shell evaluation.

## Transitions the supervisor owns

1. Acquire the existing checkout exclusion before selecting work. Record the physical directory, worktree identity where present, current product handoff reference or explicit absence, dirty baseline and outstanding jobs. Serialize writers across host types. An additional read-only view needs no writer lease.
2. For a brief, create a private owner-only directory outside the project. Persist a versioned snapshot and publish its pointer atomically before spawn. Validate file ownership and paths, refuse links, limit size and keep sensitive input out of Git. For queue mode keep today's charter proof and resolver. Never convert a failed private read into a queue lookup.
3. Pass an opaque binding to the adapter. Keep Codex's unique record tag, argument constraints, readiness checks and signal handling. Translate Claude's lifecycle hooks and each other supported host's actual capabilities independently. Require an acknowledgment tied to the assignment, generation and child before treating it as running. Acknowledge what was loaded, separately report the first verified action. If the host lacks a required mechanism, refuse that mode with a reason.
4. At a boundary, keep the existing meter and job checks. A queue checkpoint must still verify the committed charter. A temporary checkpoint writes a new private revision using compare-and-swap on the previous revision, fsync and atomic replacement. Persist job IDs and input identity before publishing. A result on old inputs stays visible but cannot turn the new candidate green. Do not launch another runner for the same work after losing its terminal.
5. A checkpoint saves progress. Only the supervisor can issue the single-use authorization for a successor. Serialize stop, completion and launch claims. Recheck the stop marker and generation immediately before spawning. If a stop wins, cancel the claim. If a child already exists, use the established cooperative stop and escalation protocol. An uncertain child after a crash means hold and reconcile identity, never speculative relaunch. A stale or duplicated checkpoint cannot revive a finished assignment.
6. On completion or cancellation, persist a terminal state and outcome once. List running jobs, edits relative to the baseline, evidence, unresolved decisions and any change to the parked charter. Leave files and jobs intact. Show how to return deliberately. Do not execute the parked next act, move a ref, clean the tree or select a newer charter. Require an explicit owner revision to redirect an active task. Keep closed progress for an owner-configurable period with an explicit local purge.

## Migration and proof

First add a side-effect-free preview of the resolved context to the existing launch preview. Compare default decisions and host arguments against golden fixtures including missing config, nested checkouts, closed charter, pending job and existing resume. Next ship ask and bounded tasks behind explicit flags. Add private multi-generation briefs only after restart tests meet the criteria below. Keep dispatch and unattended queue callers pinned to queue semantics. Do not mix migration with changing publication or approval rules.

Test every adapter against the same transcripts of supervisor events, using fake effects plus real disposable process-group and lock tests. Replay initial override, product charter becoming newer, no Git, invalid brief, symlink swap, missing hook, child death before acknowledgment, two launchers, disk full before publication, stopped restart during ledger append, repeated handoff, stale job input, missing result and explicit return. Include an intentionally broken selector that resumes the newest charter and prove the test detects it.

Acceptance means zero extra questions or keystrokes on the ordinary path, zero product actions before binding or after temporary completion, no private charter commits, at most one live writer per checkout, and a visible outcome for every attempted rotation. Measure time to first acknowledged assignment and the fraction of restarts that perform the recorded next action. Compare clean exit, forced exit and redirected output without changing keyboard modes.

## Adapter review and changes to the proposal

An offline replay in an empty temporary directory used the checkout's `plugin/lib/agentik-session` with a fresh HOME, no host binaries, and the two argument lists below per harness. These results describe the launcher preview alone. No host ran.

| `run --dry-run --harness H` | No additional arguments | With `-- sample` | Implication |
|---|---|---|---|
| claude | 2, starter guidance | 0, starter warns that restart is off | A native first prompt can work for one turn. |
| codex | 0, launcher builds its own prompt | 2, subcommand or prompt refused | The launcher owns the final positional argument. |
| agy | 0, delegates with auto-rotate | 0, forwards after the separator | The preview ends before driver validation. |
| auggie | 0, delegates with auto-rotate | 0, forwards after the separator | Check the driver's own parser before promising this form. |

**Claude.** [Run defaults and restart arguments](../plugin/lib/claude_session/cli.py#L2536) and [the supervisor](../plugin/lib/claude_session/chain.py#L1283) distinguish an initial prompt, the saved next launch and a one-time native resume. A previously omitted default may appear when a charter directory appears. Set both initial and restart argument lists from the binding and disable the deferred charter lookup for private work. On a queue launch preserve starter, profile, native args and rejoin exactly. Reject combining assignment resume with `--rejoin`. The latter restores a host session with no first prompt. Also test [Harness's Claude fallback](../../harness/plugin/lib/agentik_harness/session_loop.py#L873), where a missing Session binary can lead directly to Claude. A private assignment must fail before that fallback. The existing park prompt still submits a turn.

**Codex.** [Launch parsing](../plugin/lib/claude_session/cli.py#L2646) saves restart argv. [Generation selection](../plugin/lib/claude_session/codex_chain.py#L477) substitutes a handoff prompt, pins style and handles unattended work separately. Keep tag, character budget, readiness, stop checks and process groups. Branch on binding *before* the incoming queue handoff check, at both [checkpoint](../plugin/lib/claude_session/codex_chain.py#L205) and [resume](../plugin/lib/claude_session/resume.py#L240). Keep queue predecessor, Git, job and blob checks intact. A private generation must prove its own parent revision and jobs even outside Git. Decline unattended private work for the first release. An empty ask cannot emit the correlation tag in its first prompt. Hold Codex ask until a prompt-free child ID is demonstrated, including two simultaneous tabs in the same directory. A hidden bootstrap turn would violate ask.

**Antigravity.** [Session delegation](../plugin/lib/claude_session/cli.py#L2783) executes Harness, translates cap and settle and rejects chain, profile, floor and rejoin. [SessionSupervisor](../../harness/plugin/lib/agentik_harness/session_loop.py#L787) reattaches with `-r` and can consume a meter's initial prompt once. Preserve that launch-to-conversation binding. Give each fresh successor its own context acknowledgment, including after exec reattachment. Keep style pins separate from work. Refuse print mode for ask. Never infer acceptance from an idle meter or a consumed prompt.

**Auggie.** [Argument filtering](../../harness/plugin/lib/agentik_harness/session_loop.py#L238), [hook observation](../../harness/plugin/lib/agentik_harness/auggie_session.py#L111) and [successor seeding](../../harness/plugin/lib/agentik_harness/auggie_session.py#L285) already distinguish a handover digest, expected prompt, observed tool use and a changed session ID. Use the bootstrap with the existing launch key. Avoid embedding a private Next act in the positional seed. Require the bound child to resolve the assigned revision. Provisional tool activity alone can come from the wrong assignment.

### Revised release contract

- Start with a preview for all four hosts. Return separate fields for parser acceptance, driver validation, available protections, durable checkpoint capability and correlation. A forwarded invocation has an unknown driver result until validated. Keep queue launch and legacy `akt` untouched. For bounded tasks start with Claude and interactive Codex behind an opt-in after their restart and stop tests pass. Enable other combinations per adapter. Offer only ask on hosts that can wait silently and enforce the project rules.
- The example `--task '…'` is for non-sensitive short input. The original shell and launcher argv can expose those words. Support `--task -` or a private brief for sensitive work. Consume it once, reopen a controlling terminal before the interactive launch or refuse, and replace raw arguments with a bound ID before saving restart argv, printing dry runs or logging errors. Never echo brief bytes. Offer a versioned structured file with required goal and stop policy plus optional phases, scope, exclusions and acceptance checks. Plain Markdown is one opaque instruction with pause-on-completion. Unknown policy fields fail closed.
- The [Codex chain lock](../plugin/lib/claude_session/codex_chain.py#L395) is per name and separate from Claude. Correct step 1 above by **adding** a checkout writer lease spanning both chains and both Harness drivers. Hold it through rotation or transfer it with a verified successor. A competing queue start also checks the lease. Require updated participants or report that exclusivity cannot be assured. Readers stay available. Record a paused binding locally and offer explicit resume or park on conflict.
- Keep `session resume --inspect [--json]` as handoff inspection, including its [lightweight JSON path](../plugin/lib/claude_session/entry.py). Prefer `session run --resume ID` for restarting an assignment. Return only the exact next action and fresh evidence handles to the bound consumer. For a coordinator show assignment ID, revision, generation, acknowledgment, first verified action, current phase, stale jobs and stop reason. Do not copy the assignment itself to the coordinator's banner.
- Test the private branch with a newer queued charter and a valid old queue handoff both present. Corrupt the private revision and expect a refusal before host execution. In the control, finish a brief, park explicitly, then preview the exact previously parked charter. Flag a changed charter for review before returning. Check the original terminal attributes and keyboard mode separately. A successful launch says nothing about terminal restoration.
