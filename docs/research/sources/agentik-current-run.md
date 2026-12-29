---
repo: agentik-dev/agentik
path: plugins/session/plugin/lib/claude_session/cli.py
commit: e5fefd36f
title: "Session launch adapters"
author: agentik-dev
published: undated
accessed: 2026-12-28
kind: our-use
---

## What it says

Session accepts four harness choices. Antigravity and Auggie use a delegated launch.

## Local verification on December 29, 2026

The later checkout at 3e78a693f implements `--preview` in `plugins/session/plugin/lib/claude_session/preview.py`. With disposable executables, Claude reported starter guidance and Codex reported the missing charter. Antigravity and Auggie returned 1 without the driver and 0 with it. Trust, observation and runtime stayed unknown. No host or external driver started. Reproduce with `python3 -m unittest discover -s tests -p test_current_guide.py` from the repository root. These checks describe the checkout only.

## Limits

This records the implementation at the cited revision. Installed versions and local configuration can differ.

## Used in

- docs/tools/current.md
