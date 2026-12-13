---
description: "Answer once whether sessions restart from a written plan instead of compacting"
argument-hint: "[--yes | --no]"
allowed-tools: [Bash(agentik-session *)]
disable-model-invocation: true
---

!`agentik-session setup $ARGUMENTS`

With no argument and no terminal, the output is the question's how-to. Ask the user
"Restart from a written plan instead of compacting?" in one line, saying that a yes
names the `frontier` profile in the user file (the sitting discipline: a charter, and a
restart in place of a compaction) and a no keeps `starter`, which never restarts. Then
run `agentik-session setup --yes` or `--no` with their answer. Once answered, setup
asks nothing again.
