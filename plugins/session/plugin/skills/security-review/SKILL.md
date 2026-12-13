---
name: security-review
description: Steps for a security review of this repo, one session:security-reviewer per area. Use in a sitting that agentik session security-review started.
allowed-tools:
  - Bash(git ls-files*)
  - Bash(agentik session security-review models*)
  - Bash(agentik-session security-review models*)
  - Read
  - Write
  - Agent
  - Bash(printenv AGENTIK_SECURITY_RUN)
---

# session:security-review

This is a defensive security review of the owner's own repository, done at the owner's ask.
You coordinate: the reviewers read the repo you are started in, and you read only their
reports' tables. Read no finding's body.

1. The run's folder is the one your first prompt names, else the output of
   `printenv AGENTIK_SECURITY_RUN`. With neither, or no such folder, stop and tell the owner
   to start with `agentik session security-review`.
2. Count the tracked files by top folder with `git ls-files`, reading no file.
3. The areas are the five, `trust`, `secrets`, `input`, `supply` and `automation`, or those
   your first prompt names. A report is `<run>/<area>.md`.
4. Start the first area's reviewer alone: the Agent tool with `subagent_type`
   `session:security-reviewer` and no `model` argument. Its prompt: the brief's absolute
   path (this skill's base directory plus `areas/<area>.md`), the run's folder, the report's
   path, the run's name (the folder's name), the area, and the counts of step 2.
5. When it is back, run `agentik session security-review models`. On a non-zero exit, start
   no other reviewer, write nothing, tell the owner the verb's lines, and end.
6. At exit 0, write `<run>/INDEX.md` with the verb's lines, then start the rest the same way,
   at most three at a time, every call with no `model` argument.
7. As each reviewer is back, read its report's first 12 lines alone (Read with `limit: 12`),
   never the rest, and keep `INDEX.md` current: it is the sitting's page. A missing report or
   a reviewer that declined is `declined`.
8. When all are back, run `agentik session security-review models` again and, at exit 0,
   write the index whole: each area, its report's path, its state and its counts by severity
   (critical, high, medium, low); the verb's lines; the counts of step 2; the areas not run.
   On a non-zero exit, tell the owner its lines and leave the index as it stands. Where any
   area is `declined`, the index names the route: the Cyber Verification Program's Defense
   Access tier, which the owner may apply for.
9. Tell the owner the run's folder and the counts by severity, and end.

A decline is reported, never worked around: never reword, split or resend an area's brief.
It is written `declined` in the index and the sitting goes on with the other areas.

You write nothing in the repo you are started in, and no charter: your one file is
`INDEX.md` in the run's folder. Where a record in a repo names a finding, it names it by its
id, its severity and its area alone.
