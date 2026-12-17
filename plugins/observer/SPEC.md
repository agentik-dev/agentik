---
format: spec/1
first-number: 7
tag-adr: adr
tag-reverses: reverses-adr
tag-milestone: milestone
tag-pending: pending
tag-manual: manual
---
# Spec

<!-- Generated from spec/ by `agentik spec render`; never edit this file. -->

## In force

### Every session
- 1.1 `agentik-observer status` MUST print one row per live session with its verdict and evidence.
- 1.2 The `guard` module's `write`, `append` and `make_dir` MUST refuse a path outside the observer's own state root.
- 1.3 `guard.run` MUST refuse to start any program outside `guard.PROGRAMS`.
- 7.1 `verdict.rule_handed_over` MUST report a handed-over session whose successor has been unattached for more than 15 minutes after the pointer's `created_at`.

### The shape
- 4.1 `agentik-observer watch` MUST run in the foreground, reading and redrawing every `--every` seconds until Ctrl-C ends it with exit 0.
- 4.2 `agentik-observer watch` MUST append a session line to the record for each live session whose verdict changed since its previous read.
- 4.3 The plugin command `/observer:report` MUST run `agentik-observer report` and relay its output verbatim.
- 4.4 `guard.run` MUST refuse to start `claude`.
- 4.5 `agentik-observer` MUST NOT start a process that outlives the command that started it, such as a launchd job or a cron entry.
- 4.6 `plugin/skills/observer/SKILL.md` MUST tell a session never to run the report on a loop of its own.
- 5.1 `agentik-observer watch` MUST redraw every 60 seconds when `--every` is not given.
- 5.2 `watch.screen` MUST draw the blocks `YOU`, `SESSIONS`, `CHANGES` and `TOOLS` in that order below its header.
- 5.3 `watch.screen` MUST print each YOU move's `paste` whole on its own line under the move.
- 5.4 `verdict.moves` MUST set a move's `paste`, where it has one, to the restart line of a chain stalled at RESPAWN, the session's own `/loop` line for a stopped loop, the holding STOP file's path, or the relay's first resume line for a stopped night.
- 5.5 `verdict.question_moves` MUST, with `copy_safe` as `watch` calls it, set an open question's `paste` to `agentik decisions ask` with the question's number, after `cd <repo> &&` when the repo's path is known.
- 5.6 `watch.screen` MUST list SESSIONS in the order of `watch.ORDER`, `stuck` first, when the sessions form no project groups.
- 5.7 `agentik-observer watch` MUST NOT write the last-look cursor.
- 5.8 `report.lines` MUST print, under each You line whose move has a `paste`, that line whole after two spaces, counting the pair as one of its `CAP` (12) lines.
- 6.1 `band.tsx` MUST draw the `line` of `headline.json`, after `Observer`, above the prompt of an interactive session when `AGENTIK_LEGACY_ABOVE_PROMPT` is `1` and the file is no older than its `fresh_s`.
- 6.2 `report.band_line` MUST return the session count, then the counts of sessions stuck, limited or waiting on you and of open questions, or `N sessions; nothing waits on you` when none holds.
- 6.3 `band.tsx` MUST NOT run a program, write a file or hook a gating event.
- 6.4 `plugin/hooks/hooks.json` MUST load `band.tsx` as its only module.
- 8.1 `agentik-observer describe --json` and `agentik-observer doctor --json` MUST run on the Python standard library alone.
- 8.2 `agentik-observer doctor --json` MUST keep the root fact keys it printed before the describe contract.
- 8.3 `agentik-observer describe --json` MUST NOT print the table-only `spec` key.
- 8.4 `agentik-observer doctor` MUST grade an absent state folder whose nearest existing ancestor is writable `note`, outside the passed count.
