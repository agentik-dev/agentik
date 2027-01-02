---
spec: 23
title: An unanswered verify probe refuses the merge, and a signal ends the load wait
status: accepted
area: The gate
date: 2027-01-01
source: hq ruling of 2027-01-01 on rows 282 and 283, after the release that holds their code (hq ADRs 173, 175)
---
# Spec record 23: An unanswered verify probe refuses the merge, and a signal ends the load wait

## Statements
- 23.1 `verifyLine` MUST resolve the queue's `verify: auto` to `make check` when its dry run of `make check` in the repo root exits 0, to no verify line only where the root holds no makefile or make says in the C locale that it has no rule for the target `check` itself, and to an error that names the exit and make's last line in every other case. (rewords 15.3)
- 23.2 `MergeIfGreen` MUST refuse the merge, naming the reason, when the probe that resolves `verify: auto` gave an error.
- 23.3 `agentik-relay plan`, `gate` and `run` MUST end a measured line's wait for the machine's load on SIGTERM, SIGINT or SIGHUP, exit 1 naming the signal and start no measured line after it.
