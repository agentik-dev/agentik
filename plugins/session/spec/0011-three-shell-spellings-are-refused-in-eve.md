---
spec: 11
title: Three shell spellings are refused in every session
status: accepted
area: The refusals
date: 2026-11-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 11
---
# Spec record 11: Three shell spellings are refused in every session

## Statements
- 11.1 `lineguard.RULES` MUST arm the `rm`, `init`, `identity` and `issue` rules as `PRODUCT`, so the PreToolUse hook applies them in every session with no ledger entry arming them.
- 11.2 The `rm` rule MUST refuse a recursive `rm` with an argument that holds a variable not guarded by `${NAME:?}`, wherever the shell stands.
- 11.3 The `init` rule MUST refuse `git init` while the shell stands in a checkout and the line names no other folder.
- 11.4 The `identity` rule MUST refuse a `git config` that sets `user.name` or `user.email` while the shell stands in a checkout and the line names no other folder.
- 11.5 The `issue` rule MUST refuse `agentik issue send` in any tool call, with a text that has the agent hand the user the line to run at a terminal.
- 11.6 The `rm` rule MUST NOT refuse a variable that the line's first command sets to a literal absolute path, as `_r4_value` reads it.
- 11.7 The `init` rule MUST NOT refuse a line of the form `mkdir [-p] W && cd W && git init` whose folder `W` does not exist when the hook reads it, as `_made` reads it.
- 11.8 The `rm` rule MUST refuse a variable that the line leaves unset or sets from a command substitution or another variable.
- 11.9 The `init` rule MUST refuse a `git init` that follows any `cd` other than the one `_made` admits.
- 11.10 Each refusal text from `_reason` MUST name a safe spelling: `${T:?}` for `rm`, `git -C <folder> init` for `init`, `git -c user.name=<name> -c user.email=<address>` for `identity`, and a line for the user's terminal for `issue`.

## Coverage
- 11.1 to 11.5: The plugin's PreToolUse hook refuses four shell spellings in every session, on every install, with no entry of any repo arming them: `rm -r` on a variable that may be empty, anywhere; `git init`, and a git identity being set, where the shell stands in a checkout and the line names no other place; and `agentik issue send` in a tool call, which a person types at a terminal, as the refusal says.
- 11.6 to 11.9: A variable the same line set to a fixed value is not one that may be empty, and a `cd` into a folder the same line just made is trusted for `git init`; an unset or computed variable, and any other `cd`, is still refused.
- 11.10: Each refusal names the safe spelling, so the hook refuses a spelling and never the act.
