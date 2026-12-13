---
adr: 1
title: A read-only reviewer
status: accepted
area: Surface
date: 2026-12-09
source: the owner's answer of 2026-12-09 in the session's batch: accept as worded; statement 1.2 was split for the one-keyword rule with its meaning kept
---
# ADR 1: A read-only reviewer

## Context
agentik-consult reads the files agents load and keep in a repository: CLAUDE.md, AGENTS.md, skills, agent definitions and decision ledgers. Each kind of file already has a tool in the suite that owns its rules. A reviewer that edits the files it reads, or keeps its own copy of another tool's rules, would drift from those tools and change a repository no person asked it to change. Its two verbs are `check`, a report from the owning tools' checks, and `review`, a proposed rewrite that a person asks for.

## Decision
agentik-consult reviews the files agents load and changes none of them: no verb writes in the repo it reads. `check` gets each existing rule's verdict by running the tool that owns the rule; it holds no copy of such a rule and starts no model. `review` starts only on a person's command, never from a hook, a schedule or another tool, and writes its proposed rewrite outside the repo under review.

## Consequences
A finding comes from the tool that owns the rule, so a rule changes in one place. `check` can run in a test queue or a hook at no model cost. A rewrite is a file the person reads and applies, never an edit in place.
