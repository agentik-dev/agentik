---
adr: 17
title: Two repos at once
status: accepted
area: The orchestrator row
date: 2026-12-12
supersedes: 3
source: the owner's answer to question 19, in the hq session 2026-12-12-5: accept
---
# ADR 17: Two repos at once

## Context
ADR 3 limits an account to one orchestrated run at a time, since the account's lock allows one relay. The suite's design for one runner core and detached sessions (design 53 of the suite's hq) adds a second way the relay runs work: `serve` holds a service session for an hq checkout, one headless process for each chain, which takes requests when it is idle. That design lists this entry among those amended when `serve` is built, and the owner confirmed the list as written on 2026-12-09. A service session starts no queue and is no relay child, so the limit of one must not count it.

## Decision
One queue runs at a time on an account: one orchestrated run serves one repo, and while it runs any other repo's orchestrator stays attended. A service session, which `serve` holds for an hq checkout, is a session and not a relay child: the limit does not count it, and one runs for each chain.

## Consequences
A contributor who needs a second repository's queue worked in the same window runs it in an attended session, since a second `agentik relay run` on the account is refused. A service session and a queue's run can be live on one account at once. Until `serve` lands, nothing changes in effect.
