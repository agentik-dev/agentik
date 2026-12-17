---
spec: 13
title: Each login's usage cache is its own
status: accepted
area: Usage caches
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 13: Each login's usage cache is its own

## Statements
- 13.1 The quota reader MUST stamp each usage reading with the first 16 hex characters of the SHA-256 of the realpath of the Claude configuration folder (`CLAUDE_CONFIG_DIR`).
- 13.2 `statusline` MUST keep each login's usage cache in a mode-0600 file named by that digest.
- 13.3 `statusline` MUST keep Antigravity usage in a cache file of its own, `agy-usage.json`.
- 13.4 `statusline` MUST NOT show an admission band reading whose digest is missing or names another configuration folder.
- 13.5 `statusline` MUST treat a cached usage reading as stale when its fetch timestamp is missing, more than 5 seconds after the current time, or older than its time-to-live.
