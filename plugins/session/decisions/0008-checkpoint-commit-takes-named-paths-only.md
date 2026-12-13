---
adr: 8
title: checkpoint --commit takes named paths only
status: accepted
area: The verbs that write
date: 2026-11-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 8: checkpoint --commit takes named paths only

## Context
(2026-11-17; the owner's answer to decision 8, the owner's answer to hq's decision 40 on 2026-11-12, moved here by the owner's answer to hq's decision 43)

Several sessions write in one checkout, so a sweep of every tracked file commits another's files. Evidence: `cmd_checkpoint` and `CHECKPOINT_FORM` in `plugin/lib/claude_session/cli.py`, the `checkpoint` parser's `--commit` flag there, and `commit_paths` with `_core` in `plugin/lib/claude_session/commit.py`, which runs `git commit --only -- <paths>`.

## Decision
`agentik session checkpoint --commit` commits the paths named on its line and nothing else. With no path it refuses with exit 2 and names the form. No flag brings back the sweep of every tracked file, because several sittings write in one checkout and a sweep commits another's files.

## Consequences
A contributor names each path to commit on the `checkpoint --commit` line; a change that adds a sweep flag to `checkpoint` contradicts this ADR.
