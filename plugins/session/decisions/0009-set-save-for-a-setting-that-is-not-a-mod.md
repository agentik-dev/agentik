---
adr: 9
title: set --save for a setting that is not a model tier
status: accepted
area: The verbs that write
date: 2026-11-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 9: set --save for a setting that is not a model tier

## Context
(2026-11-17; the owner's answer to decision 9, the owner's answer to hq's decision 41 on 2026-11-12, moved here by the owner's answer to hq's decision 43)

No command an agent can run changes posture for later sessions: a setting other than a model tier is kept only by a person's hand edit of the user's profiles file. Evidence: `cmd_set`, `_set_tier`, `_set_cap`, `_layer_file` and `_save_tier` in `plugin/lib/claude_session/cli.py`, and `_user_file` in `plugin/lib/claude_session/resolver.py`.

## Decision
A session setting that is not a model tier is kept by a hand edit of the user's profiles file. `agentik session set <key> <value> --save` writes a model tier alone, to the user's file or the repo's. For any other key it refuses with exit 2 and names the file and the block to edit, so no command an agent can run changes posture for later sessions.

## Consequences
A contributor adds no verb or flag that writes a profile field for later sessions; a new setting other than a model tier is documented as a hand edit of the user's `profiles.yaml`.
