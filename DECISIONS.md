---
format: 2
---
# Decisions

<!-- Generated from decisions/ by `agentik decisions render`; never edit this file. -->

## In force

### The repository

#### ADR 1: The repository's layout and its ledgers

This repository holds the suite's twelve components, each at the prefix that `components.tsv` names: the shared packages commons and runner under `packages/`, the plugins session, relay, decisions, spec, agents, consult, observer, harness and respeak under `plugins/<name>/`, and the site under `docs/`. Eight components (session, relay, decisions, spec, agents, consult, observer and harness) keep their own format-2 ledger at `<prefix>/DECISIONS.md` with `<prefix>/decisions/`, its ADR numbers, log and digests unchanged by the import, and six of them keep a spec store (`SPEC.md` with `spec/`) beside it. This ledger, at the repository's root, holds every decision that binds more than one component, and the decisions of a component that has no ledger of its own. The decisions and spec tools resolve a ledger or a spec store from the working folder by a bounded lookup: the deepest of the git top and the folders that the root `.claude-plugin/marketplace.json` registers that contains the working folder and lists both of the tool's markers, else the git top; no other folder is tried. A citation written from this ADR on names its ledger (`agentik ADR 1` for this one, `session ADR 17` for a component's, `hq ADR 135` for the product's ledger, which lies outside this repository); a bare number survives only on an older line inside a component, where it names that component's ledger. Each component's `CLAUDE.md` holds the generated block of its own ledger and the root `CLAUDE.md` holds this ledger's, and the root `.claude/edit-gates`, which `scripts/root-gates` generates, gates every ledger, spec store, feature file and `CLAUDE.md` of the repository.

#### ADR 2: The bounded lookup also tries each ancestor of a registered folder below the git top

Amending agentik ADR 1, the decisions and spec tools resolve a ledger or a spec store from the working folder by this bounded lookup. The candidates are each folder that the root `.claude-plugin/marketplace.json` registers, each ancestor of such a folder below the git top, and the git top. The answer is the deepest candidate that is the working folder or one of its ancestors and lists both of the tool's markers, else the git top; no other folder is tried. A component's ledger and store at `plugins/<name>/` are found as an ancestor of the registered `plugins/<name>/plugin`. A folder under `packages/` or `docs/` is no candidate, so from there the root's ledger is the one found. Every other sentence of agentik ADR 1 stands.
