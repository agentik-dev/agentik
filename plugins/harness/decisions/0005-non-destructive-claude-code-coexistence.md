---
adr: 5
title: Non-destructive Claude Code coexistence
status: accepted
area: Architecture
date: 2026-12-05
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
---
# ADR 5: Non-destructive Claude Code coexistence

## Context
(2026-12-05; design/44 ruling 4)

One machine runs Claude Code, Antigravity and Auggie side by side, so compiling preferences for one host must not break another host's own install. Evidence: `sync_targets` in `sync.py` writes `render_agy_plugin_files` output under `default_agy_plugin_dir` (`$AGENTIK_AGY_PLUGIN_DIR`, else `$HOME/.gemini/config/plugins/agentik-agy`) and `.augment/rules/agentik.md` per repo; for Claude Code it only reports `installed_plugins.json` as `preserved` or `absent`, and `_sync_claude_statusline` returns `preserved_custom` for a foreign `statusLine` unless `--force`.

## Decision
`sync` writes Antigravity customizations under `~/.gemini/config/plugins/agentik-agy/` and Auggie rules under `.augment/rules/`, leaving installed Claude Code plugins untouched unless explicitly requested.

## Consequences
A contributor who adds a Claude Code target to `sync` writes only keys agentik owns and preserves a foreign value unless the owner passes `--force`.
