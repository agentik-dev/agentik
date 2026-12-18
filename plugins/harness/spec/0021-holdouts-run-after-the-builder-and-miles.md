---
spec: 21
title: Holdouts run after the builder and milestone summaries are written whole
status: accepted
area: Holdouts and milestones
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 21: Holdouts run after the builder and milestone summaries are written whole

## Statements
- 21.1 `agentik holdouts run` MUST read a product's holdout feature files only from age or SOPS ciphertext committed in git, so that no git object of a holdout yields a plaintext scenario.
- 21.2 `run_holdouts` MUST decrypt and run the holdouts only after the builder's process has exited, in a mode-0700 folder of the supervisor.
- 21.3 `run_holdouts` MUST leave no decrypted holdout file on disk when a builder is spawned.
- 21.4 `run_holdouts` MUST return only scenario counts and the failed scenarios' spec tags, with no assertion diff.
- 21.5 `run_holdouts` MUST retry a failing run at most once.
- 21.6 `agentik milestone distill` MUST write nothing while the milestone's trace or its requirement allocations are incomplete.
- 21.7 `agentik milestone distill` MUST leave `STATE.md`, `DELTA-m<M>.md` and `state/snapshot-open.json` either all as before or all new when it fails part way.
- 21.8 `agentik milestone distill` MUST refuse to write any of its files through a symbolic link.
