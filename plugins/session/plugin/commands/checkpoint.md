---
description: "Mark a handoff-ready point in this session"
argument-hint: "[-m message] [--commit <paths...>]"
allowed-tools: [Bash(agentik-session *)]
disable-model-invocation: true
---

!`agentik-session checkpoint $ARGUMENTS`

The output confirms the checkpoint and resets the prompt counter behind the
checkpoint nudge. A checkpoint means the work is committed or durably recorded
and the charter (session handoff file) is current, so the session can be handed off now. If it
refuses because no session is set, say so; `--commit <paths...>` commits the
named paths and nothing else (another writer's staged file stays out), and
`--commit` with no path is refused.

A RESPAWN close is not marked here: this command makes no tool call, and only a
main-thread Bash call run in the foreground confirms the mark (a background one is
refused). Run `agentik-session checkpoint --respawn --charter <file>` in a
foreground Bash call of its own as the session's last act, then end the turn.
