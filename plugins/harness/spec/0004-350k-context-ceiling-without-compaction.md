---
spec: 4
title: 350K context ceiling without compaction
status: accepted
area: Architecture
date: 2026-12-05
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 4
---
# Spec record 4: 350K context ceiling without compaction

## Statements
- 4.1 `update_meter` MUST take the context ceiling from `context.ceiling_tokens`, 350000 tokens when unset.
- 4.2 `update_meter` MUST set `mark` to `CHECKPOINT` once the estimate reaches `context.checkpoint_pct` of the ceiling, 0.80 (280,000 tokens) when unset.
- 4.3 `update_meter` MUST set `mark` to `RESPAWN` once the estimate reaches `context.respawn_pct` of the ceiling, 0.90 (315,000 tokens) when unset.
- 4.4 `agentik-harness respawn` MUST start the successor conversation by a POST to `product.v1.ConversationService/CreateConversation` at `$ANTIGRAVITY_LS_ADDRESS`.

## Coverage
- 4.1 to 4.4: Antigravity sittings meter context against a 350,000-token ceiling, preparing charter handover at 280,000 tokens (`CHECKPOINT`) and starting a fresh continuation conversation via `ConversationService/CreateConversation` at 315,000 tokens (`RESPAWN`).
