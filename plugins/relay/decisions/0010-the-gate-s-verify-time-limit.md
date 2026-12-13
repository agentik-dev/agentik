---
adr: 10
title: The gate's verify time limit
status: accepted
area: The gate
date: 2026-10-10
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 10: The gate's verify time limit

## Context
(2026-10-10; the owner's answer to decision 10, the owner's word in the observer session, 2026-10-10 15:37)

A repository whose full check takes longer than the default was read red with an empty reason, so the limit is the repository's to set and a cut says so. Evidence: `internal/effects/config.go` (`verify_seconds`, `VerifySeconds`, `VerifyLimit`), `internal/effects/effects.go` (`Timeout`, `MaxVerifySeconds`, `Cut`, `SuggestVerifySeconds`), `cmd/agentik-relay/verify.go` (`doctor --verify`, `Suggest`), `internal/gate/gate.go` (`Verify.Limit`, the `verify-cut` detail) and `internal/relay/types.go` (`VerifyCut`).

## Decision
A repo's relay config may carry its own verify limit; when it is unset, the limit stays 900 s. `agentik relay doctor --verify` measures the repo's verify line and suggests a limit. A verify line cut at its limit reads red with a reason that says the line was cut, never with an empty reason.

## Consequences
A contributor whose repository's full check runs past 900 s measures it with `agentik relay doctor --verify` and sets `verify_seconds` in the repository's relay config.
