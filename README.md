# agentik

The [Agentik](https://github.com/agentik-dev) suite includes nine plugins, two shared Python packages and the documentation site.
Use it when a coding session needs to pick up the right work after a restart or you need to check what ran before accepting changes.
Session supports Claude Code, Codex, Antigravity and Auggie. Each host has different setup and restart behavior.

On macOS with Git and Python 3.9 or later, start in the folder containing the clone and preview the Claude Code installation.

```sh
cd agentik
./plugins/harness/setup --host claude --dry-run
```

## Check the plan

In this checkout, `./plugins/harness/setup --host claude --check --json` reports blocked prerequisites and exits 1 if any are missing. It never applies the plan. The ordinary dry run still exits 0 when it can produce a plan.

Use `agentik session run --harness codex --preview` to check automatic task selection and executable discovery. Substitute `claude`, `agy` or `auggie` as appropriate. Read `readiness` and `next` first. A known blocker such as a nested launch reports `blocked` and exits 1. An exit of 0 reports `unknown` because runtime behavior and hook trust still need verification. A zero `respawn.cap` disables automatic restarts for Claude and Codex. For Codex checkpointing, start at the repository root. Use `--dry-run` separately to see the command.

If an older installation lacks `--preview`, use `./plugins/session/plugin/bin/agentik-session run --harness codex --preview` from this checkout. Check the reported Session version and executable path. The preview leaves external driver versions unknown because it never runs them. Codex reports whether hook and policy files are present. Trust and live observation require separate checks.

Read the plan for blocked steps. The default Claude selection includes Session, Decisions and Agents. If the plan matches what you want, repeat it without `--dry-run` and review the confirmation. Put `~/.local/bin` on PATH, then run `agentik doctor` to check the installation and `agentik status` to inspect work.

For an existing Codex setup, run `agentik session doctor --host codex --json` and review the hook checks. From a project with a charter, preview `agentik session run --harness codex --dry-run`. Remove `--dry-run` to launch. See the [Codex guide](plugins/session/CODEX.md) and [current suite guide](docs/docs/tools/current.md) for prerequisites and limits.

## Check a development checkout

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
| `observer` | `plugins/observer/` | Watch Claude Code, Antigravity and Auggie sessions and record local observations |
| `harness` | `plugins/harness/` | Multi-host setup and control plane for Claude Code, Antigravity, and Auggie |
| `respeak` | `plugins/respeak/` | Audience-aware report rewriter (`eli5`, `bluf`, `technical`) and prose metrics |
| `site` | `docs/` | Public documentation and research articles on long-running agent workflows |

## Repository rules

- Each component with its own `CLAUDE.md` and `DECISIONS.md` governs local work. The root `CLAUDE.md` and `DECISIONS.md` govern rules shared across components.
- Plugin bundles under `plugins/*/plugin/lib/_vendor/` are generated from `bundles.tsv` by `make build-plugins`.
- `scripts/import --verify` checks each component against `import.lock`. It requires a `git` build whose `merge-tree` supports `--write-tree --merge-base` with three trees.
- This repository is public. Keep hostnames, email addresses, and personal names out of all files and commit messages.
