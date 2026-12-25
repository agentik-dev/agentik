# Sitting 2026-12-25-3: agentik-harness, session styles

| item | value |
|---|---|
| goal | Select design or execution guidance without changing the assignment |
| budget | Three builders, bounded local tests |
| pin | 1fe97ac09 |
| window | 258400 |
| agents | Separate session resolver, session launcher and harness paths |

## Done-ness
- [x] Identify existing launch paths and record acceptance.
- [x] Ship two defaults and support optional confirmed focus.
- [x] Exercise launch and rotation with host doubles.
- [x] Stamp both versions and update the examples and README counts.
- [x] Reproduce setup in helper and unattended terminals. Restrict both the initial offer and explicit focus approval to fresh interactive drivers.
- [x] Exercise launch and pinned reads with fake hosts on both interpreters. Session 2.0.0-alpha.407 includes 13,336 collected tests.

## Handover
The packet is in design/packets/s2-session-styles.md.

## Waits on the owner
- none

## While waiting
- none

## Next act
Review the setup eligibility fix independently, then run the repository check.
