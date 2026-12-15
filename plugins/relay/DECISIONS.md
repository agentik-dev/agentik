---
status: current
updated: 2026-10-30
format: 2
---
# Decisions

<!-- Generated from decisions/ by `agentik decisions render`; never edit this file. -->
This ledger was released at `decisions/log.jsonl:34`; its statements are in agentik-spec, and `agentik spec statements` prints them.

## In force

### Packets

#### ADR 1: A row may declare its packet copy-in skipped, and the gate then compares nothing

When a packets source is configured, the gate compares the packet committed under `design/packets/` against the source for every row, and a mismatch or a missing copy reads red. A row that leaves its packet at its source on purpose, as a review row does when its prompt names a path the public-hygiene scan refuses in this repository (the adv-16 precedent, dd8bd3f), declares the copy-in skipped in its queue row; for that row the gate runs no comparison and records the check as skipped. The field's name and its place in the queue schema are the builder's.

#### ADR 2: Packets are written before their rows and copied in at act 0

A packet is written before its row runs, by the sitting that cuts it or by a helper agent that sitting spawns; no row gets a packet-writer sitting, since those sittings took 58 of run 13's 183 sittings and $261 of its $653. The Go queue's `packet` lies inside the repository (relay-r1 §3), so the cutting sitting commits the packet at `design/packets/<row>.md` on main, with its queue row, before the night. Act 0 comes before any other act: a packet that lies outside the repository is copied verbatim into `design/packets/<row>.md` and committed alone, so the history shows what each row was asked. `internal/prompt/rules.txt` carries act 0 and the headless sentences, and the CONTEXT line names the packet. A packet that needs the target repository's toolchain before it can be written keeps its packet-writer sitting. Every packet follows relay-r1 §2, its writer's appended notes included: under 9,216 bytes, six sections, and acceptance on the allowlist.

#### ADR 21: A packet is a slice that fits one session

A packet is a small, finishable slice with an acceptance table; about four acts fit one builder. A target repository keeps one queue and one packet folder at its top; in this repository they serve every component, and a commit to either selects every component's check. The builder's copy-in at its first act, the skipped copy-in a row may declare, and the one packet-writer session left, for a packet that needs the target repository's toolchain first, are relay ADRs 2 and 1.

### The gate

#### ADR 10: The gate's verify time limit

A repo's relay config may carry its own verify limit; when it is unset, the limit stays 900 s. `agentik relay doctor --verify` measures the repo's verify line and suggests a limit. A verify line cut at its limit reads red with a reason that says the line was cut, never with an empty reason.

#### ADR 15: The gate, and what a red row does

A child whose result is an error is red. Otherwise the row is green only when three checks hold: the child made a commit, its tree is clean, and the verify line is green or exits as its baseline on main did. The verify line is the repo's own `make check` by default, cut at entry 10's limit. A line already red on main is compared, never failed on its own. A gate that could not run is unrun, and unrun is red: unknown is never a pass. A red row is parked with its reason, never retried the same day; a new attempt is a new row with a new id. A gate red moves the night on; a sitting failure stops it. An expired login stops the whole run, not one row: the child's uncommitted files stay in its tree, and the next attempt is free. A usage limit pauses the run and no longer stops it: the turn it ended stands as it is, the child's uncommitted files stay in its tree, a wake armed across the plan's reset re-enters the loop, and the sitting reads its charter's act in flight before it starts anything, so no act is duplicated; agentik-session's launcher, `agentik session run`, restarts a sitting the same way. One model's own limit pauses only that model's rows (entry 12).

### The guards

#### ADR 8: The guard's shell reader

Inside a relay row, the guard parses each Bash command with the mvdan.cc/sh Go library and judges every command in the syntax tree. A line the parser rejects is denied inside a row, and so is a zsh-only spelling the parser does not know. agentik-relay takes mvdan.cc/sh as its first outside dependency. The hand-written reader in internal/hooks/guards.go is replaced by packets that follow a design record with one refuter round; until they land, the reader stays as AR44 left it and takes no further patch.

#### ADR 9: The guard's zsh test table

The owner writes the table of about twenty zsh-only spellings, each shown read or denied, in one test file and at a time of the owner's choosing; no helper writes it, because Claude Code's safety check stops a helper that composes those lines. The tree reader (AR46, merged at 98f488c) stays live meanwhile, and the table stays an open risk in design/guard-parser-r1.md. Packet 3, which deletes the hand-written reader, waits for the table.

### The night

#### ADR 16: How a row and a night stop

A classifier refusal is final for the run. When the auto-mode classifier refuses an act, such as a merge, the orchestrator never retries or routes around it. The act becomes the owner's, and dependent rows chain from the refused row's branch as their base. The ceiling kill is for runaway tasks. A relay child is asked to stop at 90% of its row's context ceiling, so it lands the act in flight. The hard kill comes at 120% of the ceiling or later. Each exit records what would tune the kill; it is tuned from those records, never made more rigid. A night's stops and questions go to its log, and the owner reads them in the morning. An ntfy topic is optional, and the owner is not notified overnight (entry 7).

#### ADR 20: The relay in one repository: one child, one worktree, one branch

The relay runs unattended, headless Claude Code sessions from a queue of rows, one child at a time. Each row runs in its own worktree on a branch named for the row, cut from main, or from an earlier row's branch when rows form a chain the owner merges in order. A row id is one word. The child never pushes (relay ADR 4); the driver reads its ledger line, never its transcript, and must show a live view: the rows, the acts as commits land, and the live line. In this repository two drivers read that queue: the Go relay (`plugins/relay`, run as `agentik relay`) and `agentik session unattended` (`plugins/session`), as hq ADR 14 rules.

### The orchestrator row

#### ADR 4: Who pushes after a night

After an orchestrated night's merges, the relay runs the repo's full check in a linked worktree of the root and, when the row says `push: main`, pushes main through the repo's pre-push gate. A relay child still never pushes.

#### ADR 5: The owner's answers during a night

While a night runs, the owner answers with `agentik relay words "<text>"`, which only the owner's terminal may run: a row and a helper are refused. The next orchestrator sitting receives the text and records it with `agentik decisions answer`. Stopping the night, answering in the file, committing and starting again always works too.

#### ADR 7: Notices keep quiet hours

Notices keep quiet hours, not nights: the config names a quiet window (the owner's is 21:00 to 07:00, America/Los_Angeles), and a notice raised inside it goes to the log only. When the window ends and the run is still going, one catch-up notice gives the count of those held, never their text; outside the window, an unattended run notifies as it goes, whatever the hour it started. An orchestrated run refuses to start with no ntfy topic unless it is started with `--no-notify`, which keeps every notice of that run in its log.

#### ADR 17: Two repos at once

One queue runs at a time on an account: one orchestrated run serves one repo, and while it runs any other repo's orchestrator stays attended. A service session, which `serve` holds for an hq checkout, is a session and not a relay child: the limit does not count it, and one runs for each chain.

#### ADR 18: Writes to other repos

An orchestrator row writes only its own repo. It reads a sibling repo as plain files and files a cross-repo ask as an intake file in its own `history/sessions/`. Work that writes several repos, such as example-ops's cross-repo moves, stays in an attended session, with one exception: an hq's service session, which writes in the repos of its folder only as that hq's own ledger lets an hq session write.

### Usage limits

#### ADR 12: When one model's limit is hit, should only that model's rows pause

When one model's own limit is hit and names its reset, only that model's rows pause; rows on other models keep running, and the paused rows continue at the reset (packet AR71). The five-hour window's limit still pauses the whole night, as the owner ruled on 10-10. Entry 15 carries this sentence, by citation.
