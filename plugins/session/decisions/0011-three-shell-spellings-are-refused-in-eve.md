---
adr: 11
title: Three shell spellings are refused in every session
status: accepted
area: The refusals
date: 2026-11-17
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 11: Three shell spellings are refused in every session

## Context
(2026-11-17; amended once, 2026-11-22; amended 2026-12-03, the owner's answer to decision 26, the owner's word, given in hq sitting 2026-12-03-2 and recorded in agentik-hq's history/sittings/2026-12-03-2.md)

Each of these spellings can do lasting harm in one tool call (a recursive delete from the root, a repository or identity made inside another checkout, a public issue filed without a person's word), and each has a safe spelling, so the hook refuses the spelling and never the act. The hook arms five rules as `PRODUCT` today: the four this ADR names and the `reply` rule, which no entry holds. Evidence: `RULES`, `PRODUCT`, `_rm`, `_r4_value`, `_init`, `_made`, `_identity`, `_issue` and `_reason` in `plugin/lib/claude_session/lineguard.py`, which the PreToolUse hook in `plugin/lib/claude_session/hooks.py` calls.

## Decision
The plugin's PreToolUse hook refuses four shell spellings in every session, on every install, with no entry of any repo arming them: `rm -r` on a variable that may be empty, anywhere; `git init`, and a git identity being set, where the shell stands in a checkout and the line names no other place; and `agentik issue send` in a tool call, which a person types at a terminal, as the refusal says. A variable the same line set to a fixed value is not one that may be empty, and a `cd` into a folder the same line just made is trusted for `git init`; an unset or computed variable, and any other `cd`, is still refused. Each refusal names the safe spelling, so the hook refuses a spelling and never the act.

## Consequences
A contributor who adds a rule to `RULES` as `PRODUCT` gives it a refusal text in `_reason` that names the safe spelling, and a test of the spelling it refuses and the spelling it admits.
