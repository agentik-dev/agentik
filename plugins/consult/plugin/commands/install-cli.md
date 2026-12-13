---
description: "Give the terminal the CLI: freeze this plugin's code and write the agentik-consult launcher"
argument-hint: "[--prefix DIR] [--force]"
allowed-tools: [Bash(*/bin/agentik-consult install-cli*)]
disable-model-invocation: true
---

!`${CLAUDE_PLUGIN_ROOT}/bin/agentik-consult install-cli $ARGUMENTS`

The plugin's own launcher runs this, never one on PATH: the one on PATH may be the old one or
the broken one this repairs. It freezes the plugin's lib/ under the user's
.local/share/agentik-consult/, writes .local/bin/agentik-consult and the agentik command, and
prunes old trees no running process names. Report the line it printed, or its error and exit
code. Do not retry unless the user asks.
