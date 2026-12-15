# agentik-harness: the agent contract

This repository compiles declarative Agentik preferences (`preferences.yaml`, `.agentik/config.yaml`) and project vocabulary (`.agentik/vocabulary.yaml`) into native configurations, lifecycle hooks, and unattended pacing workflows for Antigravity, Claude Code, and Auggie.

- Run `make check` before finishing any slice; `make install` freezes `plugin/lib/` and places `agentik-harness` on `PATH`.
- Keep every module under `plugin/lib/agentik_harness/` compatible with the Python 3.9 standard library and free of external dependencies.
- Zero em-dashes in tracked files.

<!-- BEGIN GENERATED: decisions -->
Generated from `decisions/` by `agentik decisions render --into AGENTS.md`; change a rule with `agentik decisions propose`, never by editing this block or `DECISIONS.md`.

9. **Commit by explicit path, and the suite's rule for a push.** Stage and commit named files only: never `git add -A`, `git add -u`, `git commit -a` or `--amend`. A push of this repository's `main` follows the suite's push rule, hq ADR 5 until the landing of Step 2 and hq ADR 136 from then on: it follows a green check, the required review and a clean hygiene scan, and a worker never pushes.

The other ADRs in force, one line each; `agentik decisions show N` reads one.

- 2 Stdlib Python 3.9 floor (Architecture)
- 3 Dual instruction rendering (Architecture)
- 4 350K context ceiling without compaction (Architecture)
- 5 Non-destructive Claude Code coexistence (Architecture)
- 6 At-most-once Stop handover and XDG fallback for interactive tabs (Architecture)
- 7 Interactive terminal pane switching via agentik harness session (Architecture)
- 8 Multi-wave /swarm coordinator rotation at wave boundaries (Architecture)
<!-- END GENERATED: decisions -->
