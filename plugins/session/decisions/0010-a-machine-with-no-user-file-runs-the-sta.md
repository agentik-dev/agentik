---
adr: 10
title: A machine with no user file runs the starter profile
status: accepted
area: The profiles
date: 2026-11-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 10: A machine with no user file runs the starter profile

## Context
(2026-11-17; amended 2026-12-03, the owner's answer to decision 25, the owner's word, given in hq sitting 2026-12-03-2 and recorded in agentik-hq's history/sittings/2026-12-03-2.md)

A first session on a new machine should run with nothing asked of it; a person takes up the session discipline by naming `frontier` under `defaults.profile` in the user file. The profile is `starter`, shipped in `plugin/lib/claude_session/profiles.yaml`; the user file is the one `resolver._user_file` names, `$CLAUDE_CONFIG_DIR/agentik/profiles.yaml` where that file exists, else `~/.claude/agentik/profiles.yaml`. The meter has no profile key: `starter` leaves it as the shipped defaults have it. Evidence: `DEFAULT_PROFILE`, `FULL_PROFILE` and `fallback_profile` in `plugin/lib/claude_session/resolver.py`; `cmd_setup`, `SETUP_QUESTION`, `SETUP_MARK`, `_save_default_profile`, `starter_lines` and `cmd_run`'s starter branch in `plugin/lib/claude_session/cli.py`.

## Decision
With no user file the plugin runs the `starter` profile, its shipped default: the meter on, no charter asked, and no priority or pacing text. A first session on a new machine is told nothing of the sitting discipline, which a person takes up by naming the `frontier` profile in the user file. Setup asks once whether to restart from a written plan in place of compacting; a yes writes the frontier profile into the user file, and the launch command says what is missing in place of refusing.

## Consequences
A contributor keeps every field that asks more of a session off in `starter`, and a new such field is added to `starter` set off; the session discipline reaches a person only through `agentik session setup` or the user file.
