---
spec: 16
title: Hooks take their identity from the payload, Augment usage is read honestly, and an external target is found and kept clean
status: accepted
area: Architecture
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 16: Hooks take their identity from the payload, Augment usage is read honestly, and an external target is found and kept clean

## Statements
- 16.1 `handle_hook_event` MUST take the session id from the native hook payload, with no parent environment variable.
- 16.2 `handle_hook_event` MUST take the driver from the native hook payload, with no parent environment variable.
- 16.3 `agentik-harness sync` MUST NOT merge a user-home settings or hook file without holding the exclusive lock of `_settings_lock`.
- 16.4 `agentik-harness` MUST accept `--driver` on each subcommand that takes a host.
- 16.5 `agentik-harness` MUST accept `--host` as an alias of `--driver` and print a notice that `--host` is deprecated.
- 16.6 The user-level `SessionStart` hook MUST inject an external target's prompt stub once per interactive session.
- 16.7 `agentik harness exec` MUST give a headless worker or service run its prompt through `--append-system-prompt`.
- 16.8 `read_auggie_usage` MUST NOT read a JavaScript bundle or an undocumented HTTPS endpoint.
- 16.9 `read_auggie_usage` MUST read usage from the Augment CLI at a pinned version.
- 16.10 `cmd_band` MUST print `available` false and exit 3 to an interactive driver caller when the Augment probe gives no credit ratio.
- 16.11 `cmd_band` MUST exit 1, printing remediation lines indented by four spaces that set no role variable, to an unattended worker or service caller when the Augment probe gives no credit ratio.
- 16.12 `resolve_external_target` MUST find an external checkout's target stub from its git common directory, whether it runs at the checkout's root, in a subdirectory or in a linked worktree.
- 16.13 `resolve_external_target` MUST exit 2 when more than one product root matches the checkout.
- 16.14 `external_target` MUST refuse, with exit 2 naming the file and the line, a target-stub configuration that declares an API proxy URL, a certificate authority path, an API enable switch, a write-repository allowlist or a dollar spend cap.
- 16.15 `repo_config` MUST refuse, with exit 2 naming the file and the line, a repository configuration that declares an API proxy URL, a certificate authority path, an API enable switch, a write-repository allowlist or a dollar spend cap at any depth.
