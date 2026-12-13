"""agentik-observer: a lightweight watcher over open Claude Code sessions.

It reads the state the session plugin, the agents tool and the relay already
write, and reports each session's progress; it never acts on a watched session.
The design of record is design/observer-r1.md.
"""

__version__ = "0.11.1"
