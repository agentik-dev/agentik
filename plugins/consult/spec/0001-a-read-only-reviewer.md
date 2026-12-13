---
spec: 1
title: A read-only reviewer
status: accepted
area: Surface
date: 2026-12-09
source: the owner's answer of 2026-12-09 in the session's batch: accept as worded; statement 1.2 was split for the one-keyword rule with its meaning kept
adr: 1
---
# Spec record 1: A read-only reviewer

## Statements
- 1.1 A verb MUST leave every file of the repo it reads unchanged.
- 1.2 `check` MUST get an existing rule's verdict by running the tool that owns the rule.
- 1.3 `check` MUST NOT hold a copy of a rule another tool owns.
- 1.4 `check` MUST NOT start a model.
- 1.5 `review` MUST start only on a person's command, never from a hook, a schedule or another tool.
- 1.6 `review` MUST write a proposed rewrite outside the repo under review.
