---
adr: 30
title: One check of the affected targets proves a landing
status: accepted
area: The gate
date: 2026-12-15
supersedes: 17
source: Owner rulings on update 7 (ANSWER-2026-12-15-update-7-rulings), item 3
---
# ADR 30: One check of the affected targets proves a landing

## Context
Session ADR 17 proves a landing by "one green `make check` of the tree that lands", and a train of landings by one green `make check` of the last merge's tree, where "a red train voids no car's own kept check". Since Step 1 of the suite's consolidation (hq ADR 135) the root `make check` of this repository runs the checks of the targets a change affects (`scripts/check-affected --run`), and hq ADR 135 states the rule: a landing, or a batch-merge of several branches, needs a green check of the affected targets on the exact merged tree. The suite's terminology names the multi-branch landing a batch-merge. The code is unchanged by the move: `run_check`, `check_main`, `kept_check`, `newer_red` and `SessionChecks` in `plugin/lib/claude_session/land.py`, and `train` and `scratch_add` in the vendored `agentik_runner/train.py`.

What proves a landing in a repository whose check is scoped by path?

- **One green check of the targets the change affects, on the exact merged tree (Recommended).** It is what the root `make check` runs and what hq ADR 135 states.
- **One green run of every component's check.** It takes about 50 minutes a landing (hq ADR 135) and adds nothing that the scoped check misses.

## Decision
A landing is proved by one green `make check` of the merged tree that lands, run by the gate's check function in that branch's worktree with main where the landing reads it: the landing's own run, or one kept for the same tree with no commit since but the landing's own. In a repository of several components that check runs the targets the change affects, on the exact merged tree. A batch-merge of several branches is proved by one green check of the targets the merged changes affect, on the last merge's tree, run by the same function in a scratch worktree at main's head; it proves each merge under it, though each was tested only as part of that tree, and a red batch-merge voids no branch's own kept check.

## Consequences
- A contributor who adds a field a check depends on (a link, an environment name) records it in `check.json` and tests it in `kept_check` in the same change, so a kept record is never taken for a tree it did not prove.
- The functions keep their names (`train`, `scratch_add`) until a change that renames them; the ADR text uses the term batch-merge.
- A citation written here names its ledger (agentik ADR 1).
