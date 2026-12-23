---
spec: 20
title: The suite doctor fails on a dangling launcher and notes what is optional
status: accepted
area: Health checks
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 20: The suite doctor fails on a dangling launcher and notes what is optional

## Statements
- 20.1 `agentik-harness doctor` MUST show one group for each of the 9 plugins of the root marketplace.
- 20.2 `agentik-harness doctor` MUST grade `fail`, and exit 1, a suite entry of `~/.local/bin` that `lstat` finds but whose resolved path does not exist.
- 20.3 `agentik-harness doctor` MUST grade `fail`, and exit 1, a suite launcher whose commit or tree-hash folder does not exist.
- 20.4 `agentik-harness doctor` MUST probe an absent state folder without creating it, by the write and search permissions of its nearest existing ancestor.
- 20.5 `agentik-harness doctor` MUST grade an absent state folder whose nearest existing ancestor is writable `note`, outside the passed count.
- 20.6 `agentik-harness doctor` MUST grade `fail`, and exit 1, an absent state folder whose nearest existing ancestor is read-only.
- 20.7 `agentik-harness doctor` MUST grade an unconfigured optional host lane or model-router lane `note`, outside the passed count.
- 20.8 `agentik-harness doctor` MUST exit 0, with no `fail` and no `unknown` row, on a healthy default install.
