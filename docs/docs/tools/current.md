# Start with Agentik

Use this guide for the current suite. The [five case studies](index.md) describe the October 2026 research snapshot. The unified repository now contains nine plugins, two shared packages and this site. Each plugin has its own version. The list on your machine depends on what you installed.[^components]

## Try a plan before changing anything

From a checkout on macOS with Git and Python 3.9 or later, preview the steps for a machine with Claude Code.[^setup]

```text
git clone https://github.com/agentik-dev/agentik
cd agentik
./plugins/harness/setup --host claude --dry-run
```

Read the prerequisite rows first. A successful preview means the planner could describe the steps. A missing host can still appear as **blocked**. In JSON, inspect each entry in `steps` even when `ok` is true. Fix missing prerequisites before installing.[^cli]

If you want the listed changes, repeat the command without `--dry-run` and review the confirmation. The default Claude setup selects Session, Decisions and Agents. Check that `~/.local/bin` is on your PATH. Open a fresh terminal if you changed your shell configuration.[^setup]

```text
agentik --help
agentik doctor
agentik status
```

Doctor checks the installation. Status describes work. Read any warnings even on a successful exit. To review a future change, use `agentik update --dry-run` or `agentik remove --all --dry-run`. An update may affect several installed tools and host files.[^harness]

## Pick the host separately

Setup and Session answer different questions. Setup targets Claude Code, Antigravity or Auggie. Session can also launch Codex. A launch preview shows what the launcher would try. It cannot prove the host will start or that its hooks ran.[^setup][^run][^codex]

| Host | First check | What to look for |
|---|---|---|
| Claude Code | `agentik session run --harness claude --dry-run` | A new folder may select the starter profile. Follow its setup guidance before expecting automatic restarts. |
| Codex | `agentik session doctor --host codex --json` | Distinguish configured, loadable and observed hooks. Review hook trust in the host. |
| Antigravity | `agentik session run --harness agy --dry-run` | Session delegates rotation to Harness. Check the installed driver. |
| Auggie | `agentik session run --harness auggie --dry-run` | The preview can name a driver even when that driver is absent. |

For Codex, start in a project with a charter under `history/sittings/`. Run `agentik session charter show .` to see the selected charter, next action and any waits. If the project appears under `skipped`, resolve the reason first. Open the charter itself to check the goal and limits. The launch preview can print a command even when the charter is missing.[^charter][^codex][^run]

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
[^cli]: agentik-dev/agentik, "plugins/harness/plugin/lib/agentik_suite/cli.py", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/harness/plugin/lib/agentik_suite/cli.py>.
[^harness]: agentik-dev/agentik, "plugins/harness/README.md", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/harness/README.md>.
[^run]: agentik-dev/agentik, "plugins/session/plugin/lib/claude_session/cli.py", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/session/plugin/lib/claude_session/cli.py>.
[^charter]: agentik-dev/agentik, "plugins/session/plugin/lib/claude_session/charter.py", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/session/plugin/lib/claude_session/charter.py>.
[^codex]: agentik-dev/agentik, "plugins/session/CODEX.md", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/session/CODEX.md>.
[^resume]: agentik-dev/agentik, "plugins/session/plugin/lib/claude_session/resume.py", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/session/plugin/lib/claude_session/resume.py>.
[^registry]: agentik-dev/agentik, "plugins/harness/plugin/lib/public.json", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/harness/plugin/lib/public.json>.
[^observer]: agentik-dev/agentik, "plugins/observer/README.md", commit e5fefd36f, <https://github.com/agentik-dev/agentik/blob/e5fefd36f/plugins/observer/README.md>.
