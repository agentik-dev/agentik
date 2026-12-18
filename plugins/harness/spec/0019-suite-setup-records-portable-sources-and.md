---
spec: 19
title: Suite setup records portable sources and installs launchers that point at a tree on disk
status: accepted
area: Suite setup
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 19: Suite setup records portable sources and installs launchers that point at a tree on disk

## Statements
- 19.1 `agentik-harness setup` MUST register the root marketplace manifest `.claude-plugin/marketplace.json` with each of its 9 plugins named by a path relative to the repository's top.
- 19.2 `agentik-harness setup` MUST remove the user's marketplace entry for the former commons repository when it registers the root manifest.
- 19.3 `agentik-harness setup` MUST record a checkout's repository coordinates only in `sources.json` under `$XDG_STATE_HOME/agentik-harness/`.
- 19.4 `agentik-harness setup` MUST record a GitHub remote as its owner and repository slug.
- 19.5 `agentik-harness setup` MUST record a remote of another host, a GitHub Enterprise server or a GitLab path of several segments among them, as its full URL with any user name, password or token removed.
- 19.6 `agentik-harness setup` MUST record an SSH remote as a PEP 508 URL that starts `git+ssh://`.
- 19.7 `agentik-harness setup`, `update` and `remove` MUST restore the prior entry of `known_marketplaces.json`, and write no `sources.json`, when the marketplace registration fails.
- 19.8 `agentik-harness update` MUST exit 2 while a live advisory lock or a live process holds an unattended run.
- 19.9 `agentik_install` MUST check, before it links or replaces an entry of `~/.local/bin`, that the resolved target tree folder and its runner exist and are readable and executable.
- 19.10 `agentik_install` MUST exit 1, leaving the existing `~/.local/bin` entry unchanged, when the target tree folder or its runner is missing.
- 19.11 `agentik_install` MUST replace an entry of `~/.local/bin` atomically, by a rename from a temporary file.
- 19.12 `agentik_install.prune` MUST remove a retired content-hashed tree only after it has found the newly linked target on disk.
