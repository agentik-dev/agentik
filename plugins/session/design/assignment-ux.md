# Start with the right work

Proposal for Session, Harness and Observer. The examples below describe a proposed interface. They do not change the current launch protocol.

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
