---
adr: 1
title: The repository's layout and its ledgers
status: accepted
area: The repository
date: 2026-12-14
source: the owner's answer in Step 1's confirmation batch
---
# ADR 1: The repository's layout and its ledgers

## Context
The suite's tool repositories were imported into this repository, each whole and with its history under one prefix, and each kept its own ledger. Nothing in this repository yet stated where its components sit, which ledger governs which folder, or how a citation names an ADR when several ledgers number from 1.

## Decision
This repository holds the suite's twelve components, each at the prefix that `components.tsv` names: the shared packages commons and runner under `packages/`, the plugins session, relay, decisions, spec, agents, consult, observer, harness and respeak under `plugins/<name>/`, and the site under `docs/`. Eight components (session, relay, decisions, spec, agents, consult, observer and harness) keep their own format-2 ledger at `<prefix>/DECISIONS.md` with `<prefix>/decisions/`, its ADR numbers, log and digests unchanged by the import, and six of them keep a spec store (`SPEC.md` with `spec/`) beside it. This ledger, at the repository's root, holds every decision that binds more than one component, and the decisions of a component that has no ledger of its own. The decisions and spec tools resolve a ledger or a spec store from the working folder by a bounded lookup: the deepest of the git top and the folders that the root `.claude-plugin/marketplace.json` registers that contains the working folder and lists both of the tool's markers, else the git top; no other folder is tried. A citation written from this ADR on names its ledger (`agentik ADR 1` for this one, `session ADR 17` for a component's, `hq ADR 135` for the product's ledger, which lies outside this repository); a bare number survives only on an older line inside a component, where it names that component's ledger. Each component's `CLAUDE.md` holds the generated block of its own ledger and the root `CLAUDE.md` holds this ledger's, and the root `.claude/edit-gates`, which `scripts/root-gates` generates, gates every ledger, spec store, feature file and `CLAUDE.md` of the repository.

## Consequences
- Commons, runner, respeak and the site have no ledger: the decisions tool run under `packages/` or `docs/` reads this one.
- A decision that binds one component with a ledger is proposed in that component's folder; one that binds several is proposed here.
