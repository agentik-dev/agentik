---
description: "List the session profiles, or show one resolved for this repo"
argument-hint: "[name]"
allowed-tools: [Bash(agentik-session *)]
disable-model-invocation: true
---

!`agentik-session profile $ARGUMENTS`

With no name, the output opens with a header line naming its columns, then
lists the profiles, `starter` first (then frontier, balanced, local,
local-only, scratch, review, packets, builder, orchestrator,
orchestrator-opus, security-review), with their one-line descriptions. `(shipped default)`
marks `starter`, which runs when nothing names a profile; `(your default)`
marks the profile `defaults.profile` names in the user file, and `(runs here)`
what runs in its place when that name is no profile. Naming `frontier` under
`defaults.profile` takes up the session discipline. With a name, it is that profile resolved for this repo: the
model, subagents, posture, ceilings, charter (session handoff) directory and the dependent
plugins' sections. A profile is chosen at launch (`agentik session start
<profile>`); this command only shows it. Summarise what differs from the
current session if the user is choosing one.
