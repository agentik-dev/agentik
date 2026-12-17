---
spec: 31
title: The sweep check reads git's options by their arity
status: proposed
area: The refusals
date: 2026-12-16
---
# Spec record 31: The sweep check reads git's options by their arity

## Statements
- 31.1 The sweep check (`git_sweep_guard`) MUST read past git's `-C`, `-c`, `--git-dir`, `--work-tree`, `--namespace`, `--super-prefix` and `--config-env` options with their values when it finds the subcommand.
- 31.2 The sweep check (`git_sweep_guard`) MUST refuse `git add -A`, `-u`, `--all` and `--update` and `git commit -a` and `--all`, inside a cluster of short flags as well.
- 31.3 The sweep check (`git_sweep_guard`) MUST NOT refuse a `git commit` whose message text holds a sweeping form.
