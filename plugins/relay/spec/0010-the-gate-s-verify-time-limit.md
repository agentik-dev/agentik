---
spec: 10
title: The gate's verify time limit
status: accepted
area: The gate
date: 2026-10-10
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 10
---
# Spec record 10: The gate's verify time limit

## Statements
- 10.1 `effects.Config.VerifyLimit` MUST return the config's `verify_seconds` when it is set, and `effects.Timeout` (900 s) when it is unset.
- 10.2 The config loader (`effects.Config.apply`) MUST refuse a `verify_seconds` that is not an integer from 1 to `effects.MaxVerifySeconds` (3600).
- 10.3 For a verify line that exits 0, `agentik relay doctor --verify` MUST suggest the `verify_seconds` that `effects.SuggestVerifySeconds` gives: twice the time taken, rounded up to a whole minute, at least 900 and at most `effects.MaxVerifySeconds`.
- 10.4 `gate.Run` MUST read a verify line cut at its limit red with the reason `verify-cut` (`relay.VerifyCut`) and the detail `verify cut at <n> s`.

## Coverage
- 10.1 to 10.2: A repo's relay config may carry its own verify limit; when it is unset, the limit stays 900 s.
- 10.3: `agentik relay doctor --verify` measures the repo's verify line and suggests a limit.
- 10.4: A verify line cut at its limit reads red with a reason that says the line was cut, never with an empty reason.
