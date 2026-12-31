# Start with Agentik

Use this guide for the current suite. The [five case studies](index.md) describe the October 2026 research snapshot. The unified repository now contains nine plugins, two shared packages and this site. Each plugin has its own version. The list on your machine depends on what you installed.[^components]

## Try a plan before changing anything

From a checkout on macOS with Git and Python 3.9 or later, preview the steps for a machine with Claude Code.[^setup]

```text
git clone https://github.com/agentik-dev/agentik
cd agentik
./plugins/harness/setup --host claude --dry-run
```

Read the prerequisite rows first. A dry run can succeed with a **blocked** step.[^cli] For a check that exits 1 on missing prerequisites, run `./plugins/harness/setup --host claude --check --json` in this checkout. Read `blocked` and the individual `steps` before installing.

If you want the listed changes, repeat the command without `--dry-run` and review the confirmation. The default Claude setup selects Session, Decisions and Agents. Check that `~/.local/bin` is on your PATH. Open a fresh terminal if you changed your shell configuration.[^setup]

```text
agentik --help
agentik doctor
agentik status
```

Doctor checks the installation. Status describes work. Read any warnings even on a successful exit. To review a future change, use `agentik update --dry-run` or `agentik remove --all --dry-run`. An update may affect several installed tools and host files.[^harness]

## Try a restart offline

From the checkout root, run `python3 plugins/session/scripts/demo-recovery`. You need Git and Python 3.9 or later. The exercise creates a temporary repository, uses the checkout's Session command and simulates a host restart. It needs no account or installed launcher.[^resume]

Watch what happens when the handoff disappears and when a single charter byte changes. Session refuses both attempts. After the exercise restores the original files, the successor reports acknowledgement, its first action and a stop. Read the advice before repeating work. The exercise removes its temporary repository on exit.

## Pick the host separately

Setup supports Claude Code, Antigravity and Auggie. Session can also launch Codex.[^setup][^run] Check automatic task selection from the project where you intend to work. The preview looks for the executable without starting the host.

| Host | First check | What to look for |
|---|---|---|
| Claude Code | `agentik session run --harness claude --preview` | The starter profile disables automatic restarts. Follow the setup guidance in `next`. |
| Codex | `agentik session run --harness codex --preview` | Check the selected charter and start at the repository root for checkpointing. |
| Antigravity | `agentik session run --harness agy --preview` | Check both the host executable and the Harness driver. |
| Auggie | `agentik session run --harness auggie --preview` | Harness controls rotation. The preview leaves its version unverified. |

Read `readiness` and `next` first. A known blocker gives `blocked` and exit 1. Exit 0 means `unknown`. The host still has to start and load its hooks. For Codex, run `agentik session doctor --host codex --json` and review hook trust in the host. A hook file can be present without being trusted.[^codex]

For Claude Code and Codex, preview checks the default chain for a new foreground launch. An unreadable restart ledger or a spent restart cap blocks automatic rotation. A fresh manual launch using the shipped default can still get 40 further restarts. An explicit cap counts earlier restarts even if you set it to 40. Preview reserves nothing. The launcher checks again at startup.

If an older installation lacks `--preview`, try `./plugins/session/plugin/bin/agentik-session run --harness codex --preview` from the checkout. Substitute your host and check `session_version` and `executable`. The preview reads the current directory. To check another project, change to that directory and use the launcher’s absolute path.

For Codex, start in a project with a charter under `history/sittings/`. Run `agentik session charter show .` to see the selected charter, next action and any waits. If the project appears under `skipped`, resolve the reason first. Open the charter itself to check the goal and limits. Use `--dry-run` separately to see the command. It can print a command even when the charter is missing.[^charter][^codex][^run]

```text
agentik session run --harness codex --dry-run
agentik session run --harness codex
```

A checkpoint warning asks the session to save its work. For a Codex restart the session must change and commit the charter with a next action beginning with `RESPAWN`, then successfully publish the handoff. A commit alone does not establish that the next session started. Inside the successor, `agentik session resume --inspect` checks the handoff and outstanding gate jobs. It does not restore files or start a host.[^codex][^resume]

For unattended Codex, check `agentik session run --harness codex --unattended --diagnose` first. Resolve any reported errors. This checks readiness without starting work.[^codex]

## Choose the smallest tool for the job

These are separate capabilities. Check the installed command list first. Relay needs its own Go executable and Observer needs its own Python command. A marketplace entry alone is insufficient.[^registry][^components]

| Plugin | Start here | Boundary |
|---|---|---|
| Harness | `agentik doctor` | Check the machine before changing setup. |
| Session | `agentik session status --host codex` | Inspect the meter for a running Codex session. |
| Decisions | `agentik decisions render --check` | Check generated instructions against the decision ledger. |
| Spec | `agentik spec status` | Find pending requirements and revisions. Passing tests only cover the statements they exercise. |
| Consult | `agentik consult check .` | Run local checks. Preview a model review separately with `agentik consult review --dry-run CLAUDE.md`. |
| Observer | `agentik observer status` | Take a snapshot. Use `inspect TARGET` for evidence or `watch` for a foreground monitor. |
| Agents | `agentik agents status` | Inspect agent activity before delegating work. |
| Relay | `agentik relay status` | Inspect an unattended queue. A worktree separates files but does not isolate processes or credentials. |
| Respeak | `/respeak:respeak bluf README.md` | A Claude Code plugin command for rewriting prose. Review the resulting text. |

Observer watches Claude Code, Antigravity and Auggie. Use Session for Codex readiness. Observer's `watch` writes local observations and a headline for the banner. Closing the monitor stops that collector. A stale headline cannot tell you whether a session is still running.[^observer]

## Sources

[^components]: agentik-dev/agentik, "components.tsv", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/components.tsv>.
[^setup]: agentik-dev/agentik, "plugins/harness/plugin/lib/agentik_suite/plan.py", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/harness/plugin/lib/agentik_suite/plan.py>.
[^cli]: agentik-dev/agentik, "plugins/harness/plugin/lib/agentik_suite/cli.py", commit e5fefd36f. For the checkout’s `--check` behavior see `tests/test_current_guide.py`. <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/harness/plugin/lib/agentik_suite/cli.py>.
[^harness]: agentik-dev/agentik, "plugins/harness/README.md", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/harness/README.md>.
[^run]: agentik-dev/agentik, "plugins/session/plugin/lib/claude_session/cli.py", commit e5fefd36f. For the checkout’s `--preview` behavior see `plugins/session/plugin/lib/claude_session/preview.py` and `tests/test_current_guide.py`. <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/session/plugin/lib/claude_session/cli.py>.
[^charter]: agentik-dev/agentik, "plugins/session/plugin/lib/claude_session/charter.py", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/session/plugin/lib/claude_session/charter.py>.
[^codex]: agentik-dev/agentik, "plugins/session/CODEX.md", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/session/CODEX.md>.
[^resume]: agentik-dev/agentik, "plugins/session/plugin/lib/claude_session/resume.py", commit e5fefd36f. For the checkout exercise see `plugins/session/scripts/demo-recovery` and `tests/test_current_guide.py`. <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/session/plugin/lib/claude_session/resume.py>.
[^registry]: agentik-dev/agentik, "plugins/harness/plugin/lib/public.json", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/harness/plugin/lib/public.json>.
[^observer]: agentik-dev/agentik, "plugins/observer/README.md", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/observer/README.md>.
