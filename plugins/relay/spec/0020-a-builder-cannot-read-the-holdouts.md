---
spec: 20
title: A builder cannot read the holdouts
status: accepted
area: The service
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 20: A builder cannot read the holdouts

## Statements
- 20.1 `agentik_runner.sandbox_settings` MUST name each `features/*.feature` file of a managed repository in a builder's `denyWrite` list and leave it readable.
- 20.2 On Linux, `agentik_runner.sandbox_settings` MUST start a builder in a namespace sandbox that does not mount the product repository.
- 20.3 On macOS, `agentik_runner.sandbox_settings` MUST deny a builder reads of the product's holdout paths through Claude Code's read-deny settings.
- 20.4 On macOS, the builder's `PreToolUse` path guard MUST deny a tool call that names a holdout path.
- 20.5 `agentik_runner` MUST NOT wrap a builder in an outer `sandbox-exec` on macOS.
- 20.6 `serve` MUST, before it spawns a builder, read a holdout canary by file and by `git show` inside the builder's sandbox, and refuse to spawn when either read yields the canary's plaintext.
