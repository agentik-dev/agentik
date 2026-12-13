---
adr: 23
title: A session with no model named runs Opus on its 1M window
status: accepted
area: The profiles
date: 2026-11-30
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
---
# ADR 23: A session with no model named runs Opus on its 1M window

## Context
(2026-11-30; the owner's answer to decision 23, the owner's word of 2026-11-30)

A session that names no model should get the most room the account's default model offers, while a relay child stays small and a helper runs the model its tier names. Evidence: `defaults`, `builder`, `orchestrator` and `orchestrator-opus` in `profiles.yaml`; `_window_ceilings` in `resolver.py`; `run_defaults` in `cli.py`; `bandLine` and `windowLabel` in `plugin/hooks/session.ts`. The shipped model is the alias `opus[1m]`; which Opus version it names is the engine's choice.

## Decision
A session whose launch names no model runs Opus on its 1M window: opus[1m] is the shipped default model, and the model a bare run adds. A session on a 1M window is metered at a context ceiling of 400,000 tokens by default, as the orchestrators are, and one on a 200k window at 180,000. The builder profile, which the relay starts a row's child on, keeps 180,000 on both. A helper keeps its tier's model on that model's own window. The band shows the ceiling beside the percent, as in ctx 14% (400K).

## Consequences
A contributor who changes a shipped model or ceiling changes `profiles.yaml` and the tests that read it together, and a profile that should not take 400000 on a 1M window states its own `ceilings_1m`.
