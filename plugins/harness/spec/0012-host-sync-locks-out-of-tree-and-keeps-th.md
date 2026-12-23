---
spec: 12
title: Host sync locks out of tree and keeps the user's file as it was
status: accepted
area: Host sync
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 12: Host sync locks out of tree and keeps the user's file as it was

## Statements
- 12.1 `_settings_lock` MUST take an exclusive advisory lock on a file under the user state folder and create no lock file inside a repository.
- 12.2 `agentik-harness sync` MUST exit 3 when the settings lock is not free within 2000 milliseconds.
- 12.3 `agentik-harness sync` MUST exit 2 on a target whose realpath lies outside the home folder and the repository roots, or inside a credentials folder.
- 12.4 `agentik-harness sync` MUST exit 2 on a settings or hook target that holds malformed JSON.
- 12.5 `agentik-harness sync` MUST write nothing, and leave the target's modification time unchanged, when its status-bar and hook entries already match.
- 12.6 `agentik-harness sync` MUST change only the status-bar and suite hook entries of a target and keep every other key.
- 12.7 `agentik-harness sync` MUST replace the resolved target atomically from a temporary file given the target's mode, so that a symbolic link and a 0600 mode survive.
