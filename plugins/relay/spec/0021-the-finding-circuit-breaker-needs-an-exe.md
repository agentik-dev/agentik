---
spec: 21
title: The finding circuit breaker needs an executed reproducer and keeps spec-bound findings at S1 or S2
status: accepted
area: The circuit breaker
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 21: The finding circuit breaker needs an executed reproducer and keeps spec-bound findings at S1 or S2

## Statements
- 21.1 `validate_finding` MUST refuse a finding of level S1 or S2 that names no reproducer command or test selector.
- 21.2 `validate_finding` MUST run an S1 or S2 finding's reproducer in the detached check worktree and refuse the finding when it exits 0, 126 or 127.
- 21.3 `s4_applies_to_task` MUST admit an S4 finding only to a task that changes the finding's normalized file path, within 30 days of the finding.
- 21.4 `is_spec_bound` MUST mark a finding bound to the spec when a check or holdout scenario failed, the finding names a criterion, or its text matches a requirement or spec statement id (`SPEC_ID_RE`).
- 21.5 `agentik_relay.triage` MUST refuse an S3 or S4 level for a finding that `is_spec_bound` marks, even where the triage output lacks a criterion field.
- 21.6 `resolve_round2_spec_unmet` MUST give a work item the state `proposal-raised` only when a proposal line has been written to the key's `proposals.jsonl`.
- 21.7 `resolve_round2_spec_unmet` MUST give a work item the state `specification-unmet`, and stop it, when round 2 ends with an unmet spec-bound criterion and no proposal line was written.
