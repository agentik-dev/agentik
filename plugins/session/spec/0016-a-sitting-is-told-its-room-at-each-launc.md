---
spec: 16
title: A sitting is told its room at each launch
status: accepted
area: The helpers
date: 2026-11-22
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 16
---
# Spec record 16: A sitting is told its room at each launch

## Statements
- 16.1 `room.told_parts` MUST give a launch line only for a main thread's `Agent` or `Task` call under the posture `signal`, `ask` or `deny` in a session whose `charter.discipline` is not false.
- 16.2 `room.room` MUST give the room as the checkpoint line, in points of the ceiling, less the meter's used share and less the hand-back cost `back` of each helper out.
- 16.3 `room.verdict` MUST give `wide` where the room less the new helper's cost is `launch.narrow.points` (10) or more, `none` where it is below 0, and else `fits` or `narrow` by whether the helper ends by the latest end out, or by `launch.narrow.alone` (15) minutes from now where none is out or every one is overdue.
- 16.4 `_told` MUST put the launch line in both the hook's `additionalContext` and its `systemMessage`.
- 16.5 `_held` MUST deny a launch whose verdict is in `room.HELD` (`narrow`, `none`) under the posture `deny` alone.

## Coverage
- 16.1 to 16.4: In a session whose profile asks the sitting discipline, before a helper starts, the plugin says how many points of context are left to the checkpoint once every helper out has handed back, and whether the new helper fits.
- 16.5: It refuses only under the posture `deny`.
