---
description: "Check agentik-spec on this machine: python, the command on PATH, the marketplace and the plugin"
allowed-tools: [Bash(*/bin/agentik-spec doctor*)]
disable-model-invocation: true
---

!`${CLAUDE_PLUGIN_ROOT}/bin/agentik-spec doctor`

The plugin's own launcher runs this. Each row is ok, note, warn, fail or unknown; a row that
is not ok names the one command that mends it. Report the rows that are not ok, each with its
command, and the exit code: 0 all pass, 1 a check failed, 3 a check could not be read. Do not
run a remedy unless the user asks.
