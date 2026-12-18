---
spec: 18
title: Repository listing and external target registration
status: accepted
area: Repositories
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 18: Repository listing and external target registration

## Statements
- 18.1 `agentik repo list` MUST list each checkout once, merging checkouts and registered marketplace component prefixes that share the `st_dev` and `st_ino` of their git common directory or its realpath.
- 18.2 `agentik repo list` MUST finish within 500 milliseconds on a warm run over 12 components.
- 18.3 `agentik repo status` MUST classify each checkout as `product`, `managed`, `content`, external target or unconfigured.
- 18.4 `repo_config` MUST refuse, with exit 2 naming the file and the line, a configuration key it does not know.
- 18.5 `agentik repo status` MUST report the format headers of each checkout's `DECISIONS.md` and `SPEC.md`.
- 18.6 `agentik repo status` MUST report whether each checkout's working tree is clean.
- 18.7 `agentik repo status` MUST report the holder of each active lease on a checkout.
- 18.8 `agentik repo status` MUST report the count of owed spec allocations of each checkout.
- 18.9 `agentik repo status` MUST report, over every distinct checkout the check-queue history names, whether the queue's `result.json` files may stop being written beside `state.db`.
- 18.10 `agentik target add` MUST record a target in the `targets:` registry of the product manifest and in `targets/<name>/` of the product repository.
- 18.11 `agentik target add` MUST NOT write a file inside the external checkout.
- 18.12 `agentik target status` MUST exit 1 when the external checkout holds a suite configuration folder, an `.augment/` folder or an untracked suite file.
- 18.13 `agentik target status` MUST print as remediation only git inspection lines such as `git -C <top> status --short --ignored`, never a recursive delete.
- 18.14 `agentik target status` MUST exit 3 when the external checkout's path is not mounted.
