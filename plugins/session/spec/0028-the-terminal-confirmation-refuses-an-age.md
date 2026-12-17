---
spec: 28
title: The terminal confirmation refuses an agent before it prompts
status: accepted
area: The refusals
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 28: The terminal confirmation refuses an agent before it prompts

## Statements
- 28.1 `gatesconfirm.confirm` MUST refuse, before it prompts, when an agent's environment variable is set.
- 28.2 `gatesconfirm.confirm` MUST refuse, before it prompts, when an agent process is among its ancestors.
- 28.3 `gatesconfirm.confirm` MUST refuse, before it prompts, when an agent process holds the terminal device.
- 28.4 `gatesconfirm.confirm` MUST refuse, before it prompts, when its parent executable is neither a login process nor a terminal.
- 28.5 `gatesconfirm.confirm` MUST read one 6-character code from `/dev/tty` and refuse after one wrong attempt.
- 28.6 `gatesconfirm.confirm` MUST NOT print, in a refusal, a checkout command that discards work.
- 28.7 `gatesconfirm.confirm` MUST be the confirmation that admits a write to a `protect_design` path, or to a path outside a non-empty `allow_write` list, of a `content` repository.
