---
spec: 10
title: A machine with no user file runs the starter profile
status: accepted
area: The profiles
date: 2026-11-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 10
---
# Spec record 10: A machine with no user file runs the starter profile

## Statements
- 10.1 `resolver.fallback_profile` MUST return `DEFAULT_PROFILE`, which is `starter`, when no layer names a profile and the environment carries no `CLAUDE_SESSION_CHAIN` mark of a launched chain.
- 10.2 The shipped `starter` profile in `profiles.yaml` MUST set `charter.required`, `charter.discipline`, `priority.enabled` and `pacing.enabled` to false.
- 10.3 `agentik session setup` MUST ask `SETUP_QUESTION` at most once, since either answer writes the `setup.json` mark in the state folder and a later call that finds it asks nothing.
- 10.4 `agentik session setup --yes` MUST write `profile: frontier` under the top-level `defaults:` block of the user's `profiles.yaml`.
- 10.5 `agentik session run` under `starter` with no prompt of its own MUST print `starter_lines` to stderr, which name `agentik session setup` and the user file's `defaults.profile` line.

## Coverage
- 10.1 to 10.2: With no user file the plugin runs the `starter` profile, its shipped default: the meter on, no charter asked, and no priority or pacing text.
- 10.2: A first session on a new machine is told nothing of the sitting discipline, which a person takes up by naming the `frontier` profile in the user file.
- 10.3 to 10.5: Setup asks once whether to restart from a written plan in place of compacting; a yes writes the frontier profile into the user file, and the launch command says what is missing in place of refusing.
