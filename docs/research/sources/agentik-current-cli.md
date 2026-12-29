---
repo: agentik-dev/agentik
path: plugins/harness/plugin/lib/agentik_suite/cli.py
commit: e5fefd36f
title: "Setup preview and blocked steps"
author: agentik-dev
published: undated
accessed: 2026-12-28
kind: our-use
---

## What it says

The JSON dry run reports plan generation independently of the state of each step.

## Local verification on December 29, 2026

With the later setup launcher at 3e78a693f, `--check --json` returned 1 for blocked prerequisites on Claude, Antigravity, Auggie and the combined plan. The ordinary dry run still produced a plan and returned 0. Reproduce with `python3 -m unittest discover -s tests -p test_current_guide.py` from the repository root. These checks describe the checkout only.

## Limits

This records the implementation at the cited revision. Installed versions and local configuration can differ.

## Used in

- docs/tools/current.md
