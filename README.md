# agentik

`agentik` is the unified repository for the agentik suite: nine plugins, two shared Python packages, and the documentation site.
Use it to meter sessions, run unattended task queues, enforce repository rules, and inspect multi-agent work across Claude Code, Antigravity, and Auggie.

## Quick start

Run the root checks and every component changed on your branch:

```sh
make check
```

Run checks for one component listed in `components.tsv`:

```sh
make check-session
make check-relay
```

Rebuild vendored plugin bundles and verify root lints:

```sh
make build-plugins
make root-lints
```

To bootstrap a workstation with the suite, use [plugins/harness](plugins/harness/README.md).

## Components

| Component | Path | Purpose |
| --- | --- | --- |
| `commons` | `packages/commons/` | Shared Python libraries (`agentik_core`, `agentik_term`), scripts, and conventions |
| `runner` | `packages/agentik_runner/` | Standard-library Python core for launches, worktrees, checks, merges, and restarts |
| `session` | `plugins/session/` | Context and turn metering, checkpoints, handoffs, and gate queues |
| `relay` | `plugins/relay/` | Unattended queue runner executing one branch and session per task |
| `decisions` | `plugins/decisions/` | Format-2 decision ledger (`DECISIONS.md`) and generated `CLAUDE.md` rule summaries |
| `spec` | `plugins/spec/` | `requirements/1` specification lint and acceptance trace checker |
| `agents` | `plugins/agents/` | Cross-session activity table and local-model helper routing |
| `consult` | `plugins/consult/` | Read-only auditor for `CLAUDE.md`, `AGENTS.md`, skills, and ledgers |
| `observer` | `plugins/observer/` | Read-only status watcher for active Claude Code and Antigravity sessions |
| `harness` | `plugins/harness/` | Multi-host setup and control plane for Claude Code, Antigravity, and Auggie |
| `respeak` | `plugins/respeak/` | Audience-aware report rewriter (`eli5`, `bluf`, `technical`) and prose metrics |
| `site` | `docs/` | Public documentation and research articles on long-running agent workflows |

## Repository rules

- Each component with its own `CLAUDE.md` and `DECISIONS.md` governs local work. The root `CLAUDE.md` and `DECISIONS.md` govern rules shared across components.
- Plugin bundles under `plugins/*/plugin/lib/_vendor/` are generated from `bundles.tsv` by `make build-plugins`.
- `scripts/import --verify` checks each component against `import.lock`. It requires a `git` build whose `merge-tree` supports `--write-tree --merge-base` with three trees.
- This repository is public. Keep hostnames, email addresses, and personal names out of all files and commit messages.
