# agentik-observer: the agent contract

agentik-observer watches open Claude Code sessions and reports their progress. It reads; it never acts on a watched session.

- Authority: `DECISIONS.md` holds this repo's decisions, and its `Every session` block is below. The suite's shared conventions are agentik-commons' `GUIDE.md`.
- Open work is in `HANDOFF.md`, findings that block nothing in `NICE_TO_HAVE.md`, and the owner's open questions in `OPEN-QUESTIONS.md`.
- A sitting's charter is `history/sittings/<date>-<n>-observer.md`; session briefs are in `history/sessions/`.
- This repo is open source, so no private metadata is stored in it; private context lives in the suite's management repo, agentik-hq.

<!-- BEGIN GENERATED: decisions -->
Generated from `decisions/` by `agentik decisions render`; change a rule with `agentik decisions propose`, never by editing this block or `DECISIONS.md`.

1. **A lightweight watcher over open sessions.** agentik-observer keeps track of the owner's open Claude Code sessions and makes sure they are making progress: what each did, what it waits on, and whether it is stuck. It is lightweight. Once it works, it is the owner's observer over their long-running sessions.

The other ADRs in force, one line each; `agentik decisions show N` reads one.

- 4 What the observer is at rest (The shape)
- 5 The watch window is a live screen (The shape)
- 6 A band above every session's prompt (The shape)
<!-- END GENERATED: decisions -->
