---
description: "Mark a handoff-ready point in this session"
argument-hint: "[-m message] [--commit <paths...>]"
allowed-tools: [Bash(agentik-session *)]
disable-model-invocation: true
---

!`agentik-session checkpoint $ARGUMENTS`

Report the result or missing session. Success resets the prompt counter.
Keep the charter (session handoff file) current and work durable. `--commit` requires paths and commits only those.
This command cannot confirm a RESPAWN close. As the final act run
`agentik-session checkpoint --respawn --charter <file>` in its own foreground
Bash call on the main thread, then end the turn. Background closes are refused.
In Claude Code, optionally add `--state <s>` to that call. Adapt this sample for `<s>`.

```markdown
# State for the successor of demo, 2026-01-12 09:30
## Helpers
- none
## Gates
- none
## Last acts
- none
## Read first
- README.md lines 1-5
- read nothing else before the first act
```
