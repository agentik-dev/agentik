---
status: current
updated: 2026-10-16
---
# agentik-observer: a lightweight watcher, a design session

Run from the agentik-observer checkout, beside the other agentik repos, attended and continuous, as an orchestrator on Fable 5.1, with Opus helpers. Start Claude with:
- `cd agentik-observer && CLAUDE_SESSION_PROFILE=orchestrator agentik session run --chain agentik-observer -- --model fable '/loop Continue from the Next act of the newest history/sittings/*-observer.md charter. With no such charter, or if this session has not read it yet, read history/sessions/PROMPT-2026-10-16-observer.md by section: How this runs, How decisions are made here, The boundary, Settled, and the act named.'`

The launcher sends that loop line at every start, and a successor gets it the same way.

The goal, in the owner's words (2026-10-16): "an observer that keeps track of my open sessions and is a lightweight watcher and making sure things are making progress … Once we have it working we will use that as our observer." Nothing is observed until it works; that is fine.

## How this runs
- **Continuous.** Each loop entry does the Next act of the newest charter. The sitting never stops to wait for the owner.
- **Pace.** While work remains, the next entry is at 60 s; while a helper runs, only an 1800 s fallback. An act whose proof fails twice is parked (a Handover line, a `NICE_TO_HAVE.md` line) and the Next act moves on. With no act ready, the Next act is `WAITING: <what, whose act>` at 1800 s; the third WAITING in a row brings the charter current, commits and stops the loop.
- **Answers first.** Each sitting first records the `Your answer:` lines of `OPEN-QUESTIONS.md` with `agentik decisions answer`.
- **The exit.** The meter's ceilings: 400k on Fable's 1M window, 400 turns. At the 80% checkpoint, or at 320 turns, the sitting restarts and never compacts: land the act, bring the charter current, set the Next act to `RESPAWN: <next act>` and commit it, delete every cron, stop the loop, wait for every helper to report, then run `agentik session checkpoint --respawn --charter <this sitting's charter, absolute path>` and end the turn. If it prints "no launcher runs this sitting", print the start line and stop.
- **The charter.** One per sitting, `history/sittings/<date>-<n>-observer.md`, under 4 KB: Done-ness, Handover, Next act. Open it at once with `RELAY_ROW=observer agentik session charter open --dir history/sittings "<goal>"`.
- **Helpers.** Up to eight Opus helpers for well-defined work, each writing to a file and handing back at most six lines. Two helpers never edit one file at once; a builder works in a worktree under `.claude/worktrees/`.
- **Commits.** One per act, by explicit path (`git add <paths>`, never `-A` or `-u`). Ledger text and commit messages go through Write or Edit and `git commit -F`.

## How decisions are made here
1. **An entry is closed.** Only a new fact that breaks it reopens it.
2. **A reversible choice** is made by whoever meets it and logged in one sentence under "Decided without asking" in `OPEN-QUESTIONS.md`.
3. **The owner is asked** only about vision, user experience and architecture, once per sitting, one batch: `agentik decisions new --ledger DECISIONS.md …` (two to four options, the recommended first), `agentik decisions ask`, then `agentik decisions answer`. A question never blocks; work proceeds on the recommendation.
4. **Rigor where it pays.** The design record gets one refuter round before code. Landed work gets at most two review rounds, which block only on an unmet acceptance line, a bug or failing test, or a conflict with `DECISIONS.md`; the rest goes to `NICE_TO_HAVE.md`.
5. **Budget each act** before it starts; an act at twice its budget is cut smaller.

## The boundary
- This sitting writes only in this repo. It reads the other agentik repos and the private context file below, and writes in none of them.
- **Nothing private is committed here** (`DECISIONS.md` entry 2). Read the private context, generalize from it, and use made-up names in examples, tests and fixtures. Before each push, run agentik-commons' hygiene scan (`../agentik-commons/scripts/hygiene --repo .`).
- While it builds and tests, the tool reads real sessions only through read-only paths, and a test uses fixtures. It never writes into another tool's state directory, never runs a relay verb that changes state (`run`, `plan`, `gate`, `stop`, `kill`, `clean`, `resume`), never builds or runs a relay binary, and never stops or restarts a session.

## Settled; record, do not ask
- The owner's word of 2026-10-16, `DECISIONS.md` entries 1 to 3: a lightweight watcher over the owner's open sessions that makes sure they progress; private to start and clean enough to go public; Fable designs, Opus helpers build.
- It follows the suite's conventions: agentik-commons' `GUIDE.md`, MIT, a plugin listed in the `agentik` marketplace as `observer@agentik` if the design makes it a plugin.
- The suite's private management repo, agentik-hq, holds the private context: `../agentik-hq/history/sessions/CONTEXT-2026-10-16-observer.md`. It describes the hand-run observer this replaces (its brief, about 135 check-ins of record, the signals that worked, its safety contract, the report the owner reads, what it cost) and the first two sessions to watch.
- A defect the observer finds in another agentik tool is a finding for agentik-hq, which runs the suite's development. How it gets there is the design's to say.

## Act 0: orient (one short act)
Open the charter. Read the private context file whole (it is short), then, by sections, the record it points to: the hand-run observer's "What you read", "A check-in" and "Never", and a sample of its check-in log. Read the READMEs of agentik-session (meter, band, respawn chains, ledger of ended sessions) and agentik-relay (`status --json`, `report`, the attendant agent): much of what a watcher needs may already be measured there. Note in the charter's Handover what exists and what is missing.

## Act 1: the design
Write `design/01-the-observer.md`. It answers at least: what it is (a plugin, a command, a hook, a scheduled job, a status line, or a mix); where its list of watched sessions lives (the user's own configuration, outside any repo); what it reads, and the signals for busy, waiting on the owner, and stuck, with the traps the private context names; when it runs and what it costs, with a model used only where judgment is needed and the reading done by plain code; what the owner sees and where (the terminal, a dated log, later a notification); how a tool defect reaches agentik-hq; how it watches itself. Then one refuter round, the owner's questions in one batch, and `DESIGN.md` pointing at the record.

## Act 2: the smallest slice
One watched session end to end: the reading, the verdict, one report line, tests on fixtures. Then widen.

## Act 3: the takeover
Watch the first two sessions the private context names, beside nothing else, for a day. When its reports match what the owner sees, tell the owner it is ready; the owner retires the hand-run observer.

## Each sitting closes
With the charter current, every helper reported, the hygiene scan clean, and a commit. Push after the commit.
