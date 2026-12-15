---
adr: 17
title: One check proves a landing
status: superseded
area: The gate
date: 2026-11-23
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 17: One check proves a landing

## Context
(2026-11-23; amended 2026-11-28, the owner's answer to decision 21, the owner's answer to design/36 section 8 question 3, given in hq sitting 2026-11-28-5 through the selector)

A full `make check` runs for about half an hour, so a landing takes the builder's green check of the same tree instead of running a second, and a train of branches runs one check for all of them. Evidence: `run_check`, `check_main`, `kept_check`, `newer_red` and `SessionChecks` in `plugin/lib/claude_session/land.py`; `land` (its check step, through the seam's `kept` and `run`) in the vendored `agentik_runner/land.py`; `train` and `scratch_add` in the vendored `agentik_runner/train.py`. `kept_check` is the function that decides a kept check proves a landing.

## Decision
A landing is proved by one green `make check` of the tree that lands, run by the gate's check function in that branch's worktree with main where the landing reads it: the landing's own run, or one kept for the same tree with no commit since but the landing's own. A train's landings are proved together: one green `make check` of the last merge's tree, run by the same function in a scratch worktree at main's head, proves each merge under it, though each was tested only as part of that tree; a red train voids no car's own kept check.

## Consequences
A contributor who adds a field a check depends on (a link, an environment name) records it in `check.json` and tests it in `kept_check` in the same change, so a kept record is never taken for a tree it did not prove.
