---
spec: 23
title: A session with no model named runs Opus on its 1M window
status: accepted
area: The profiles
date: 2026-11-30
source: the owner's acceptance of 2026-12-10, hq sitting 2026-12-10-8
adr: 23
---
# Spec record 23: A session with no model named runs Opus on its 1M window

## Statements
- 23.1 `profiles.yaml` MUST set `model` to `opus[1m]` under `defaults`.
- 23.2 `profiles.yaml` MUST set `run.model` to `opus[1m]` under `defaults`.
- 23.3 `run_defaults` MUST put `--model` with the resolved `run.model` ahead of claude's arguments where they name no `--model`.
- 23.4 `_window_ceilings` MUST take a profile's `ceilings_1m` on a 1M window and its `ceilings` on a 200k window.
- 23.5 `profiles.yaml` MUST set `ceilings_1m.context` to 400000 under `defaults`, `orchestrator` and `orchestrator-opus`.
- 23.6 `profiles.yaml` MUST set `ceilings.context` to 180000 under `defaults`.
- 23.7 `profiles.yaml` MUST set `ceilings_1m.context` to 180000 under `builder`, which keeps `defaults`' 180000 for `ceilings.context`.
- 23.8 `profiles.yaml` MUST name each model of `defaults.tiers` without the `[1m]` marker.
- 23.9 `bandLine` MUST show the meter's `ceilings.context` in brackets after the context percent, as `windowLabel` writes it (`400K` for 400000).

## Coverage
- 23.1 to 23.3: A session whose launch names no model runs Opus on its 1M window: opus[1m] is the shipped default model, and the model a bare run adds.
- 23.4 to 23.6: A session on a 1M window is metered at a context ceiling of 400,000 tokens by default, as the orchestrators are, and one on a 200k window at 180,000.
- 23.7: The builder profile, which the relay starts a row's child on, keeps 180,000 on both.
- 23.8: A helper keeps its tier's model on that model's own window.
- 23.9: The band shows the ceiling beside the percent, as in ctx 14% (400K).
