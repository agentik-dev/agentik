---
description: "The gate (repository test and merge queue): what runs, what waits, the last five done"
argument-hint: "[--json]"
allowed-tools: [Bash(agentik-session *)]
disable-model-invocation: true
---
!`agentik-session gate status $ARGUMENTS`

Each gate (test/merge queue) job reads as its state, folder name, label, age and `; id <id>` (for `gate wait`): the
running, the queued with position and wait, the last five as `green`, `red <exit>`, `dropped` or
`cut` with minutes, then `runner: pid <n>` or `runner: none`. A running or queued line adds
`; est <m> min` once its repo has three greens of the same command (`make check`, never a stamp
or an install): the median of its last five. `--json` keeps paths and exit codes: 124 the wall's
cut, 125 a dead runner, 126 a lock held past the wall, 130 a dropped job. A result keeps `head` and `key`. Never open a queue file: `gate show <id>` prints its
JSON, the environment's names alone, those `withheld` (the job runs without them) and `head`.

Queue a gate through Bash, not here: `agentik-session gate run <repo> -- <command>`, or a
check a landing of that tree takes, `gate run <worktree> --check` (`gate land --fresh` runs
its own); then wake on `agentik-session gate wait <id>` in a background Bash with a timeout
past the gate's length, or on the hook's line. `wait` exits 0 whatever the job's code; `gate
wait <id> --strict` exits the job's code, and a line on stdout marks the code as the job's.

Under a chain the result follows the chain: a job queued by the chain's session or its
helper, by any verb, lands in the chain's inbox, and the chain's live session takes it,
the successor where the queuing session has closed. Its line adds the head, the dirt
when not 0, and the label cut to 48 bytes. `agentik-session gate wait --chain` wakes on
the chain's next line (0), exits 2 with no open job and no line, 1 past `--timeout` (in a
closed session: the lines wait for the successor); `gate status --chain` lists the chain's
open jobs and its last day's results. A job outside a chain reaches its caller as before.
