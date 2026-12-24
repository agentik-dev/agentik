---
allowed-tools: Bash(agentik-agents *), Bash(echo:*)
description: What each agent on this computer does now, and whether the local lane is usable
disable-model-invocation: false
---

Report what the agents on this computer are doing. Run, in order, and relay the results plainly.
Call `agentik-agents` by its bare name; if it is not on PATH, say that `/agents:install-cli`
in a session puts it there, and stop.

1. `echo "${ANTHROPIC_BASE_URL:-unset}"` — say whether **this session** is routed through
   the local router (an `http://127.0.0.1:…` address) or not. If not, say that local agents
   are unavailable here and that `agentik agents local` is the launcher that routes a session.
2. `agentik-agents status` — relay the table: one row per seat (a session) and one per
   helper under it, with its lane (`seat`, `helper`, or `local`), model, elapsed time, turns, context, cost, last tool and
   state (`busy`, `idle`, `quiet` or `done`). A seat's cost is its whole session's; a
   `local` helper costs 0. A last line `no price for <model>` names a helper's model the
   price table does not hold, whose cost reads `-`: relay it. If it prints `no agents in the
   last 30 min`, say so. If it prints `no rows: they come from the session plugin, ...`, say
   the rows come from the session plugin and none of its sessions has run here yet. An exit of 1
   means the session plugin's state dir exists and could not be read: say that, and nothing more.
3. `agentik-agents route --check` — relay the table. Any `FAIL` row is the headline for the local lane.

Keep it to the facts the commands printed. Do not diagnose beyond what a `FAIL` row says,
and do not start, restart, stop or reconfigure anything from this command.
