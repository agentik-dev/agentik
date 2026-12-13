---
spec: 5
title: Non-destructive Claude Code coexistence
status: accepted
area: Architecture
date: 2026-12-05
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-4
adr: 5
---
# Spec record 5: Non-destructive Claude Code coexistence

## Statements
- 5.1 `agentik-harness sync` MUST write the Antigravity plugin files of `render_agy_plugin_files` under `~/.gemini/config/plugins/agentik-agy/` when neither `--plugin-dir` nor `AGENTIK_AGY_PLUGIN_DIR` names another directory.
- 5.2 `agentik-harness sync` MUST write the Auggie rules to `.augment/rules/agentik.md` at the git top of each repo it is given.
- 5.3 `agentik-harness sync` MUST NOT write `~/.claude/plugins/installed_plugins.json`.
- 5.4 `agentik-harness sync` MUST NOT replace a `statusLine` in `~/.claude/settings.json` whose command is not an agentik command unless `--force` is given.

## Coverage
- 5.1 to 5.4: `sync` writes Antigravity customizations under `~/.gemini/config/plugins/agentik-agy/` and Auggie rules under `.augment/rules/`, leaving installed Claude Code plugins untouched unless explicitly requested.
