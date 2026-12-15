---
format: 2
---
# Decisions

<!-- Generated from decisions/ by `agentik decisions render`; never edit this file. -->
This ledger was released at `decisions/log.jsonl:18`; its statements are in agentik-spec, and `agentik spec statements` prints them.

## In force

### Every session

#### ADR 9: Commit by explicit path, and the suite's rule for a push

Stage and commit named files only: never `git add -A`, `git add -u`, `git commit -a` or `--amend`. A push of this repository's `main` follows the suite's push rule, hq ADR 5 until the landing of Step 2 and hq ADR 136 from then on: it follows a green check, the required review and a clean hygiene scan, and a worker never pushes.

### Architecture

#### ADR 2: Stdlib Python 3.9 floor

Everything under `plugin/` runs on the macOS system Python 3.9 standard library with zero external packages so hooks execute in milliseconds on a bare checkout or frozen launcher.

#### ADR 3: Dual instruction rendering

Repositories using Agentik decisions keep both `CLAUDE.md` and `AGENTS.md` synchronized from `DECISIONS.md` and listed on `.claude/edit-gates`, with zero em-dashes in generated blocks.

#### ADR 4: 350K context ceiling without compaction

Antigravity sittings meter context against a 350,000-token ceiling, preparing charter handover at 280,000 tokens (`CHECKPOINT`) and starting a fresh continuation conversation via `ConversationService/CreateConversation` at 315,000 tokens (`RESPAWN`).

#### ADR 5: Non-destructive Claude Code coexistence

`sync` writes Antigravity customizations under `~/.gemini/config/plugins/agentik-agy/` and Auggie rules under `.augment/rules/`, leaving installed Claude Code plugins untouched unless explicitly requested.

#### ADR 6: At-most-once Stop handover and XDG fallback for interactive tabs

When a non-swarm Antigravity turn ends idle at RESPAWN (315,000 tokens), Stop triggers at most one latched handover turn that updates the sitting charter when present or writes an out-of-tree handover file under XDG_STATE_HOME, spawning an orient-and-park successor for interactive tabs and an autonomous Next-act successor for unattended loops.

#### ADR 7: Interactive terminal pane switching via agentik harness session

agentik harness session runs agy directly on the terminal and re-attaches the same pane to agy -r <successor_cid> on clean /exit by default (--auto-rotate opts into idle auto-switching), while bare agy invocations surface cd <repo> && agy -r <successor_cid> in the status bar and observer.

#### ADR 8: Multi-wave /swarm coordinator rotation at wave boundaries

While /swarm workers are active, Stop suppresses handover under a 450,000-token drain cap so live workers are never orphaned; past 245,000 tokens (70%), the coordinator finishes landing and closing the active wave, records wave state and charter, and spawns a fresh coordinator conversation for the next wave without compacting.
