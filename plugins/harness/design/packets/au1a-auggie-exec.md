# Packet au1a-auggie-exec: `exec --host auggie` and `.augment` command sync

| item | value |
|---|---|
| from | the suite's Auggie parity design, part a (harness) |
| pin | main `ccd8e29` |
| wall | this worktree only; no push, no install; temp HOME and temp folders in every test; no live `~` |
| may touch | `plugin/lib/agentik_harness/{exec_run,cli,sync,agy_assets,__init__}.py`, `plugin/.claude-plugin/plugin.json`, `tests/test_exec_run.py`, `tests/test_sync.py`, this packet, `history/sittings/2026-12-09-1.md` |
| acceptance | `PYTHONPATH=plugin/lib python3 -m unittest tests.test_exec_run tests.test_sync` red at the pin, green at the head, on 3.12 and `/usr/bin/python3`; `make lint`; `make doclint`; `make hygiene` |
| budget | one builder, about 60 tool calls |
| verify | `make check` through the gate |

## 1. What the source says

- `agentik harness exec --host auggie` on `--lane subscription` runs `auggie --print <prompt>`
  (plus `--model <m>` when given) and writes the standard `agentik.harness.run/1` record with
  `host: "auggie"`.
- `sync --host auggie` and `--host all` write portable `.augment/commands/agentik-<skill>.md`
  command files for three skills of the Antigravity and Claude skill set (cli-ux, session and the
  ledger skill).

## 2. Rulings

- R1: `exec --host auggie` on the subscription lane spawns `auggie --print <prompt> [--model <m>]`
  in `--cwd` and writes the run record with `host: "auggie"`, `lane: "subscription"`; the child's
  exit code passes through; a missing binary exits 127 with a failed record, as for claude and
  agy. `--host auggie` on `--lane api` or `--lane local` is refused with exit 2 and the copy-safe
  line `agentik harness exec --host auggie --lane subscription -- <prompt>`.
- R2: `sync --host auggie` and `--host all` write the three command files under each repo's
  `.augment/commands/`; `sync --check` reports every target without writing and exits 1 when any
  would be written.
- R3: plugin version bump (`plugin.json`, `__init__.py`); `exec --help` names auggie.

## 3. Interfaces

- `exec --host` choices: `auto`, `claude`, `agy`, `auggie`. `$AUGGIE_BIN` overrides the PATH lookup.
- A host resolved to auggie by `$AGENTIK_HOST` or `defaults.host` on the subscription lane now runs
  auggie; at the pin it was refused.
- `sync --check`: new flag; implies `--dry-run`; a `would_write` target grades as fail.
- `agy_assets.auggie_command_files(prefs)` returns `{relative path: text}` for the three files.

Baseline measured at the pin:
- `exec --host auggie ...` exits 2 in argparse (`invalid choice`).
- `sync --host auggie` writes `~/.augment/settings.json`, `.augment/rules/agentik.md` and
  `AGENTS.md` (when the repo has a ledger); no `.augment/commands/`.
- `sync --check` exits 2 (`unrecognized arguments`). `--host auggie` already parses on `sync`,
  `band`, `statusline`, `hook` and `session`; only `exec` lacked it.

## 4. Findings that name this row

- none

## 5. Forbidden reads

- live state under `~/.local/state`; the live `~/.augment`.

## 6. Report

The builder's record, one table of acceptance lines, the branch and head.
