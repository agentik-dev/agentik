---
name: spec
description: Find the behaviour statements in force for an area, read their history and proof, and cite one in a test; use when building or reviewing code under SPEC.md.
allowed-tools: Bash(agentik spec statements *), Bash(agentik-spec statements *), Bash(agentik spec log *), Bash(agentik-spec log *), Bash(agentik spec render --check), Bash(agentik-spec render --check), Bash(agentik spec trace *), Bash(agentik-spec trace *), Bash(agentik spec status bakery), Bash(agentik-spec status bakery), Read, Grep, Glob
---

# Read and cite the spec statements

You build or review code in a repo with a spec store: `SPEC.md` at the top of the git checkout,
or in a plugin's folder its marketplace file registers, with `format: spec/1` in its front
matter. A statement is one sentence of behaviour with one RFC
2119 keyword (MUST, MUST NOT, SHOULD, SHOULD NOT or MAY) that a test of the repo proves. Its id `2.1` is statement 1 of
spec record 2, the file `spec/0002-<slug>.md`. A requirement's id, such as `R1.2`, is sentence 2
of requirement group `R1` of a requirements file, which the product side writes. The pages named
below are in the tool's repository.

## What you never do

- A test cites a statement and never a requirement's id.
- Never edit `SPEC.md`: it is generated from the records in `spec/`.
- Never write a proposal, never reword a statement and never edit a requirements file: tell your coordinator, who raises the proposal.
- Never run a command of the tool but the forms this page gives, with your own ids, area, key and file: each of them writes nothing.

## Where the statements are

`SPEC.md` lists the statements in force under `## In force`, under one `### <area>` heading each
area, one line a statement: `- 2.1 <sentence>` (`docs/spec-store.md`, "The layout"). Read the area of
the code you touch with Read or Grep. These command lines read the same store:

- `agentik spec statements --json` prints every statement in force with its `area` and `record`.
- `agentik spec statements --json --all` adds each removed statement and what removed it.
- `agentik spec log --area Transport` prints the log's events of the records of one area.
- `agentik spec log 2.1` prints the events that added and removed statement 2.1: its history.
- `agentik spec log 2` prints the events that name spec record 2 or a statement of it.
- `agentik spec render --check` names each problem of the store, `SPEC.md` behind its records among them, exit 1.

## How a test cites a statement

A `.feature` test cites a statement by a tag on its feature, rule, scenario or examples table
(`docs/spec-proof.md`, "The tags and the keys that rename them"):

- `@spec-N.K` for one statement, and `@spec-N` for every statement that spec record N added;
- `@reverses-spec-N.K` and `@reverses-spec-N` for a test that proves a removed statement no longer holds;
- `@milestone-M` puts the test in milestone M, one the log has opened, else the lint names the tag: `agentik spec log` prints the log's events, each milestone it opened among them, and where none is the one for your test, ask your coordinator for M; `@pending` says its result is not read, and `@manual` says a person checks it.

Those are all the tags. Each name is a key of `SPEC.md`'s front matter (`tag-adr`,
`tag-reverses`, `tag-milestone`, `tag-pending` and `tag-manual`) that a repo may set to rename
it: where `SPEC.md` sets `tag-adr: adr`, a test cites statement 9.1 as `@adr-9.1`. Read the front
matter before you write a tag. The tests are read from the folders its key `features` names.

## What is proven, and what a requirement waits for

- `agentik spec trace` prints each statement in force as `cited`, `pending` or `uncited`, with the places of the tests that cite it; each removed statement but a reworded or unbuilt one, as `replaced` or `retired by spec record N`, with its reversing tests; and each stale test, one that cites a statement since replaced or retired: where your task covers the statement that replaced it, make the test prove that statement and cite it, and otherwise name the test to your coordinator and change nothing. A citation of a reworded statement stands for the statement in force at the end of its rewordings, not for the next one alone.
- `agentik spec trace --lint` checks each tag in the forms above, under the names the store's front matter sets, one `path:line: sentence` a problem, exit 1 on a problem: a tag that cites no statement is one. A tag under any other name, such as `@Spec-2.1`, `@spec2.1`, a bare `@R1.2` or `@spec-2.1` where `SPEC.md` renames the tag, is passed over in silence, so the lint's silence does not show that a citation is read: after you write a tag, run `agentik spec trace` and see the test's `path:line` under the statement it cites.
- `agentik spec trace --results report.json` reads a runner's Cucumber JSON report: a statement is `proven` where a citing test passed and none failed, and `contradicted` where one failed.
- `agentik spec status bakery` gives each id of the requirements key `bakery` its state, from the key's logs in the records holder found from the working folder: states such as `owed` (no statement yet says how the product meets it), `specified` (a statement names it and is not proven) or `proven`; the whole list is in `docs/spec-status.md`, "The states, in order".

## Where the code and a statement disagree

Where the code does otherwise than a statement in force, where a statement or a requirement
cannot be met as worded, or where code has behaviour that no statement names, stop that part of
the work and tell your coordinator: the statement's id or the requirement's id, what the code
does, and why. The coordinator raises the proposal to the product side (`docs/spec-proposals.md`,
"The five kinds"). Until it answers, change neither the code nor a test to settle
which of them is right; a reviewer reports the disagreement as a finding.
