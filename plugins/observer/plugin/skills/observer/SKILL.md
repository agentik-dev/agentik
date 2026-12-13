---
name: observer
description: Read the observer's verdicts on open Claude Code sessions (busy, idle, waiting, stuck, gone) and its report. Use when asked how the sessions are doing; never on a loop.
allowed-tools: Bash(agentik-observer *)
---

# The observer

`agentik-observer` reads the state the session plugin, the agents tool and the
relay already write, and gives each open session one verdict with its evidence.
It reads; it never acts on a watched session. In version 0.3.0 its five verbs
work. Run four of them through the commands: `/observer:status`,
`/observer:report`, `/observer:findings`, `/observer:doctor`. The fifth,
`watch`, is the owner's own process in a terminal of theirs, not a command of
the plugin: a session never starts it. It draws a live screen every 60 seconds:
the headline, YOU (each move with its paste line, the exact line to feed in),
SESSIONS with the stuck first, CHANGES (this run's verdict changes) and TOOLS.

## The verdicts

One per session, the first rule that fires wins, each with its evidence (the
file or field, and its age):

- `gone`: the ledger ended the session, or it has no process and nothing of it
  moved within the horizon (6 h).
- `limited: <error>`: a usage limit ended its turn and no turn has followed; it
  waits on the reset or a model switch. On a login with no five-hour window the
  reset is the week's, shown with the band; there a `server_error` is no usage limit.
- `stuck: <why>`: (a) a respawn that never came, (b) a tool call open past the
  quiet window, (c) past its checkpoint with no stamp, (d) a wake that did not
  come, (e) its repo's night stopped on a failure, or (f) a night running with
  its pid gone.
- `waiting on you: <what>`: the owner's move: a question open in the selector
  (an `AskUserQuestion` call, at once), a third WAITING, a RESPAWN under a STOP
  file or a stopped chain, STOPPED, or no loop armed.
- `idle`: it scheduled its wake and the wake is still due.
- `waiting on a helper`: a helper's call is open within the quiet window (30 min).
- `busy`: the main thread stamped within the quiet window, or its night runs a row.
- `unknown: <evidence>`: a state file misshapen, or no rule fired.

A dirty worktree and a sitting past 80% that still acts are attributes, not
verdicts; an open question is a move on the You line, not a verdict, and so are the spec tool's
answers for a live session's checkout (`agentik-spec status`): a requirements revision waiting for
its intake, ids held by an open question, open proposals and unreadable requirements files, at
most six, then a count. "No loop armed" may be the
owner typing; the observer says so rather than "stopped".

## The report

At most twelve lines, the owner's moves first:

```
Observer 14:05 PDT: 3 sessions; 2 busy, 1 waits on you; nothing stuck
You: beacon stopped at its third WAITING (13:57); re-enter its loop in its terminal: /loop ...
  /loop Continue from the Next act of the newest history/sittings/*-beacon.md charter.
alpha: busy; 4 commits since 11:00 (newest: act 5, the drain handle); night running
beacon: waiting on you; 2 commits since 11:00; Next act WAITING 3: the served plan
Tools: none
```

1. The headline: the time with its zone mark, once (`14:05 PDT`), the count, the
   verdicts in brief.
2. The You line: the session and the exact move, or "nothing". Under it, when the
   move has one, the paste line: two spaces and the exact line to feed in, whole,
   never cut (the restart line for a chain stalled at RESPAWN, the `/loop` line, a
   STOP file's path, the relay's resume line, the ask command for an open
   question). The cap counts the pair as one line. A question in the selector
   says to answer it in its terminal, with no paste line. Four moves keep their
   own line, or every stuck, limited or waiting move when those are more, as many
   as the twelve lines leave room for (seven beside the fold line when the
   sessions pass one line); the rest fold from the bottom of the rank into the
   fold line `You: and N more; report --json has them`.
3. One line per session: its verdict, the commits since the last look, its night.
4. The Tools line: the defects seen in the tools it reads.

`report` moves the last-look cursor; `report --peek` leaves it. `report --json`
gives the same facts as one object, each move with its `paste` (or null).

## The rule

A session never runs the report on a loop of its own. Continuous watching is
`agentik observer watch`, a foreground process in the owner's terminal that costs
no tokens. Run `status` or `report` once, when asked, and relay the output
verbatim.

The band above the prompt reads `headline.json`, which `watch` and `report` write;
`/observer:report` runs `report`, so it writes the file too. The band's
`stale; is watch running?` means the owner's watch is off: a session never starts
`watch` to clear it, and never writes the file by hand.
