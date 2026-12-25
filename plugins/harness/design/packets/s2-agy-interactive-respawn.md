# Packet s2-agy-interactive-respawn

| item | value |
|---|---|
| from | Interactive sessions should survive context switches on the same terminal. Use one session run command for agy and Auggie. |
| pin | main 0a55000b7, harness 0.5.52 and session 2.0.0-alpha.400 |
| wall | Product worktree only. Temporary homes and fake hosts. No installation, service or push. |
| may touch | Harness and session launch, handover, hooks, tests, rendered instructions, version and README files |
| acceptance | Section 3 |
| budget | One builder, one test process at a time |
| verify | Focused tests on both interpreters, then full check by coordinator after independent review |

## 1. What the source says

At the pin, session run rejects agy at argument parsing. The interactive Stop test expects
an instruction to end the session when no tasks remain. The launch test expects a prompt
to be marked consumed before a successful launch. Both tests pass at the pin.

## 2. Rulings

Follow harness ADR 7 and statements 6.1 to 6.6 and 7.1 to 7.5 with the pending revision
of 6.5. Execute pending work once. On a supervised interactive handoff with no work,
summarize and wait. Explicit completion ends the session. Keep manual and unattended
completion separate. Request automatic rotation only on the new session run routes.

## 3. Interfaces and acceptance

| Interface | Expected result |
|---|---|
| session run --host agy or auggie | One supervisor on the same terminal, no Claude defaults, no launch on dry run |
| Stop and respawn | Idle and opt-out checks agree with notices. A manual attach carries the saved prompt. |
| Two transfers | Retain options and pass only the new prompt. Confirm a new binding before recording attachment. |
| Failure, cancellation and limits | No blind retry. Show recovery when an attempted transfer fails. |

## 4. Findings that name this row

A completion prefix could hide pending work. The wrapper recorded attachment before launch.

## 5. Forbidden reads

No live host, account, user state, configuration or conversation service.

## 6. Report

Record the fake terminal results, interpreter versions, limitations and any spec changes.
