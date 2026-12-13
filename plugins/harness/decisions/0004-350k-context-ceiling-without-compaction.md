---
adr: 4
title: 350K context ceiling without compaction
status: accepted
area: Architecture
date: 2026-12-05
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 4: 350K context ceiling without compaction

## Context
(2026-12-05; design/44 ruling 3)

A compacted conversation loses detail without notice, so a long session hands over to a fresh conversation instead, at marks set well inside the model's window. Evidence: `update_meter` in `band.py` reads `context.ceiling_tokens`, `context.checkpoint_pct` and `context.respawn_pct` with the defaults 350000, 0.80 and 0.90 (280,000 and 315,000 tokens), estimating tokens as transcript bytes over 4.2 when no exact count is given; `create_spawned_conversation` in `conversations_client.py` posts `CreateConversation` through `call_conversation_service`, which builds the URL `http://$ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/<method>`. The defaults are literals repeated at each reader (`band.py`, `hooks.py`, `statusline.py`, `agy_assets.py`), not one named constant.

## Decision
Antigravity sittings meter context against a 350,000-token ceiling, preparing charter handover at 280,000 tokens (`CHECKPOINT`) and starting a fresh continuation conversation via `ConversationService/CreateConversation` at 315,000 tokens (`RESPAWN`).

## Consequences
A contributor who changes a default changes every reader of the same key together, and a successor is always a new conversation, never a compaction of the current one.
