# agentik-observer: the design

The design of record is `design/observer-r1.md` (r1, 2026-10-16): a stdlib Python reader over the state the session plugin, the agents tool and the relay already write, with one verdict per live session (busy, idle, waiting on a helper, waiting on you, stuck, gone), a twelve-line report with the owner's moves first, a cursor for "since you last looked", a findings file for agentik-hq, and a safety guard that is code. Read it by section with `/session:read design/observer-r1.md`.

Reviews of the record sit beside it as `design/review-r1.md`.

The band above every session's prompt (entry 6) is `design/band-r1.md`, its refuter round `design/review-band-r1.md`: `watch` and `report` write `headline.json`, and a Mod in the plugin draws it.
