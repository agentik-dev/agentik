---
spec: 19
title: The service process runs deterministic transitions and calls a model once per ruling
status: accepted
area: The service
date: 2026-12-16
source: hq's ruling at the delta read of row hq-airlock-conversions (sitting 2026-12-16-5), landed by batch-merge 3; hq sitting 2026-12-16-11
---
# Spec record 19: The service process runs deterministic transitions and calls a model once per ruling

## Statements
- 19.1 `serve` MUST refuse, with exit 2, to start in a repository whose `.claude/agentik/config.yaml` does not set `serve: on` under `relay:`.
- 19.2 `_serve_locked` MUST hold its supervisor lock by an exclusive non-blocking `flock` on a file opened with `O_NOFOLLOW` and mode 0600.
- 19.3 `serve` MUST decide its polling, worktree staging, check dispatch, process-group reaping and merging by `agentik_relay.transitions.step`, with no model call.
- 19.4 `serve` MUST record each transition it applies in `state.db` before it acts on it.
- 19.5 `serve` MUST NOT keep a model process running while no model call is in flight.
- 19.6 `agentik_relay.transitions` MUST match, state for state, the transitions of a TLA+ specification of the run, `Night.tla`, that models several logins.
- 19.7 The relay's check MUST fail when the SHA-256 of `Night.tla` differs from the digest that the transition table of `agentik_relay.transitions` records.
- 19.8 `agentik_relay.transitions` MUST pause admission for one login alone when that login reaches its 5-hour or 7-day limit, and keep admitting work for the other logins.
- 19.9 `agentik_relay.transitions` MUST set the wake of a rate-limit pause to the limit's reset plus `WAKE_SLACK`, 120 seconds.
- 19.10 `say` MUST refuse, with exit 2, a directive from a process whose environment or ancestry marks an agent.
- 19.11 `say` MUST refuse, with exit 2, a directive that carries neither a confirmation typed at a terminal device with no agent attached nor a single-use question-batch code that `redeem_ask` takes.
- 19.12 `say` MUST refuse, with exit 2, a directive other than `pause`, `skip`, `stop` and `resume`.
- 19.13 `serve` MUST carry out `pause`, `skip`, `stop` and `resume` as transitions of `agentik_relay.transitions`, with no model call.
- 19.14 `say resume` MUST reset the review round of the work item it resumes.
- 19.15 `serve` MUST record a call's `triage_digest` in `state.db` before it spawns the model call that the digest keys.
- 19.16 `serve` MUST start each model call as a fresh `claude -p` process, with no prior conversation, whose answer a JSON schema bounds.
- 19.17 `serve` MUST end a model call that runs past `ONE_SHOT_TIMEOUT_SEC`, 60 seconds.
- 19.18 `serve` MUST call a model only to allocate an owed requirement id that needs no choice of architecture, to classify an ambiguous finding of review round 1 or 2, or to evaluate a spec proposal at the end of round 2.
- 19.19 `serve` MUST evaluate at most one spec proposal (`ROUND2_MAX_SPEC_PROPOSALS`) for a work item at the end of round 2, keyed by its `triage_digest`.
- 19.20 `serve` MUST, on restart, reap the process group of a model call that a crash left running.
- 19.21 `serve` MUST, on restart, match an in-flight `triage_digest` against the proposals log, and start no second call and write no second proposal for it.
