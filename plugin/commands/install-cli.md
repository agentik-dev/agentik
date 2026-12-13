---
description: "Give the terminal the Python side: freeze this plugin's code and write the agentik-relay-serve launcher"
argument-hint: "[--prefix DIR]"
allowed-tools: [Bash(*/bin/agentik-relay-serve install-cli*)]
disable-model-invocation: true
---

!`${CLAUDE_PLUGIN_ROOT}/bin/agentik-relay-serve install-cli $ARGUMENTS`

The plugin's own launcher runs this, never one on PATH: the one on PATH may be the old one or
the broken one this repairs. It freezes the plugin's lib/ under the user's
.local/share/agentik-relay-serve/, writes .local/bin/agentik-relay-serve and, where none or an
older one is there, the agentik entrypoint, and prunes old trees no live process names. The Go
binary, agentik-relay, is not this command's: `make install` in a clone places both. Report the
lines it printed, or its error and exit code. Do not retry unless the user asks.
