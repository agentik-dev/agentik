---
description: "Ask a model to review this repo's CLAUDE.md, AGENTS.md, skills, agent definitions and format-2 decision ledger, and propose changes outside the repo"
argument-hint: "[PATH...]"
allowed-tools: [Bash(*/bin/agentik-consult review*)]
disable-model-invocation: true
---

!`${CLAUDE_PLUGIN_ROOT}/bin/agentik-consult review --yes $ARGUMENTS`

The plugin's own launcher ran this, on the user's command, over the current repo or the PATHs
given. Each file got one model run against this tool's rubric for its kind; its findings table
is `<repo>/<path>.review.md` and its proposed text `<repo>/<path>.proposed`, both under the
output folder the report names, outside the repo. A format-2 ledger gets
`<repo>/<ledger>.review.md` and `<repo>/<ledger>.proposals.txt`, the ledger tool's commands
its proposals passed, for the user to run. Report each file's row, the output folder,
and the exit code: 0 every file reviewed, 1 the repo changed during a run, 3 a file could not
be reviewed. Do not apply a proposed rewrite or run a proposal's command unless the user asks.
