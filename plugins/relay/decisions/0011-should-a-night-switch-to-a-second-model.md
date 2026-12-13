---
adr: 11
title: Should a night switch to a second model when one model's limit is hit
status: superseded
area: Usage limits
date: 2026-10-12
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 11: Should a night switch to a second model when one model's limit is hit

## Context
(2026-10-12; the owner's answer to decision 11, the owner's word in the observer session, 2026-10-12, entered 03:18)

The entry answered whether a run should move a row to a second model when its own model's limit is hit, so that a less critical repo keeps working through that limit. The key it names is not built: `Config.apply` in `internal/effects/config.go` has no case for `limit_fallback_model` and records it through `unknown` as a key no layer knows, and no code in `internal/night` changes a row's model after a limit. What a run does on one model's limit today is ADR 12's subject (`pauseFor` and `ofModel` in `internal/night/pause.go`).

## Decision

## Consequences
A contributor who builds the fallback adds `limit_fallback_model` to the config parser and to ADR 12's pause path in one change, with a new ADR that states it; until then the key is reported as unknown and changes nothing.

## Coverage
- context: A repo's relay config may name `limit_fallback_model`; when it is unset, nothing changes.
- context: When it is set, a row stopped by its own model's limit continues at once on that model, in its own tree (packet 7).
- preference: Only a less critical repo sets it; example-app never does.
