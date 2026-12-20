---
adr: 9
title: No machine fact in the code
status: proposed
area: The local model path
date: 2026-12-19
---
# ADR 9: No machine fact in the code

## Context
(2026-12-19; a draft from hq design/64, sections 2.6 and 3, after its one refuter round; the owner accepts it at the landing of that record's step 1)

## Decision
No code path of this component that chooses where a model request goes names a local model, a vendor's server or a port, and no text of an agent, a skill or a command names a model, a size, a speed or a machine. An alias of an upstream Anthropic model tier (`sonnet`), which the launcher keeps as the default of a subagent that names no model, is not a machine's fact. Where a request goes is a provider, declared only in the user's own configuration file: its url, the names of the variables that hold its credential and its headers, its model and its limits. A repository's file may name a declared provider and nothing more of it, so a url, a header or a variable's name written there is refused with the file and the line. With no provider declared, a request for a local model is refused with the line that declares one, and nothing falls back to a built-in value.

## Consequences
The built-in local model, its server's address and its port go. A machine that relied on them declares a provider before this version is installed. The script that started inference servers is no part of the component: whoever provides an endpoint starts it.
