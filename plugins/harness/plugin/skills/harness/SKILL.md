---
name: harness
description: Sync declarative Agentik preferences, usage-window pacing, and project vocabulary across Antigravity, Claude Code, and Auggie.
allowed-tools: Bash(agentik-harness *)
---

# Agentik Harness

Run `agentik harness <verb>` to launch interactive multi-host sessions (`session --host claude --profile orchestrator-opus --park`, `-m/--model`, `-i/--prompt`), run one non-interactive task (`exec --host claude --model opus -- "<prompt>"`), synchronize declarative preferences (`~/.config/agentik/preferences.yaml`, `.agentik/config.yaml`, `.agentik/vocabulary.yaml`), inspect the live usage-window pacing band (`steady`, `paced`, `conserve`, `reserve`), validate project vocabulary, dual-render `CLAUDE.md` and `AGENTS.md`, or start a non-compacting charter respawn. Use `agentik observer watch` / `inspect` for live multi-project session and quota monitoring.
