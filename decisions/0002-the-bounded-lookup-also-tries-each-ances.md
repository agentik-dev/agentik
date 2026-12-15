---
adr: 2
title: The bounded lookup also tries each ancestor of a registered folder below the git top
status: accepted
area: The repository
date: 2026-12-15
source: Owner rulings on update 7 (ANSWER-2026-12-15-update-7-rulings), item 3
---
# ADR 2: The bounded lookup also tries each ancestor of a registered folder below the git top

## Context
agentik ADR 1 states how the decisions and spec tools resolve a ledger or a spec store from the working folder: "the deepest of the git top and the folders that the root `.claude-plugin/marketplace.json` registers that contains the working folder and lists both of the tool's markers, else the git top; no other folder is tried." The code tries more. In `plugins/decisions/plugin/lib/decisions/common.py` and `plugins/spec/plugin/lib/spec/store.py` the candidates are each folder the marketplace file registers (a plugin's relative `source`, `plugins/<name>/plugin`), each ancestor of such a folder below the git top (`plugins/<name>` and `plugins`), and the git top. The ancestor is the folder that matters: each of the eight component ledgers and each of the six stores is at `plugins/<name>/`, which the marketplace file does not register, so ADR 1's sentence read to the letter finds no component's ledger. A cold review of Step 1's closing batch found the difference while reading spec ADR 5, which describes the lookup as built.

Which states the lookup, ADR 1's sentence or the code?

- **The sentence is corrected to the lookup as built (Recommended).** No code changes, and the ledger says what both tools do.
- **The code is narrowed to ADR 1's words.** No component's ledger or store is found from its own folder.

## Decision
Amending agentik ADR 1, the decisions and spec tools resolve a ledger or a spec store from the working folder by this bounded lookup. The candidates are each folder that the root `.claude-plugin/marketplace.json` registers, each ancestor of such a folder below the git top, and the git top. The answer is the deepest candidate that is the working folder or one of its ancestors and lists both of the tool's markers, else the git top; no other folder is tried. A component's ledger and store at `plugins/<name>/` are found as an ancestor of the registered `plugins/<name>/plugin`. A folder under `packages/` or `docs/` is no candidate, so from there the root's ledger is the one found. Every other sentence of agentik ADR 1 stands.

## Consequences
- No code changes with this ADR; spec ADR 5 cites the lookup in these words.
- A component whose plugin the marketplace file does not register, or that sits under `packages/`, has no ledger or store of its own that the tools find, until a later ADR changes the lookup.
