# Packet cx1-ephemeral-respawn: respawn's remaining gaps against the owner's answers

| item | value |
|---|---|
| from | hq `design/46` §4.2 slice 1 and §4.1a (the owner's answers of 2026-12-09); harness entries 6 and 7 |
| pin | main `69e1480` (0.3.4) |
| wall | this worktree only; no push, no install; temp HOME, XDG_STATE_HOME and XDG_CONFIG_HOME in every test; no live `~`; no `agy`, language server or model started |
| may touch | `plugin/lib/agentik_harness/{conversations_client,hooks,yaml_lite,__init__}.py`, `plugin/.claude-plugin/plugin.json`, `tests/test_respawn_handover.py`, `tests/test_hooks_handover.py`, `HANDOFF.md`, this packet, `history/sittings/2026-12-09-4-cx1-ephemeral-respawn.md` |
| acceptance | `PYTHONPATH=plugin/lib /usr/bin/python3 -m unittest tests.test_respawn_handover tests.test_hooks_handover` red at the pin on the R1 to R3 tests, green at the head; `scripts/doclint` prints nothing; `scripts/hygiene --require-private --commits main..HEAD` exits 0 |
| budget | one builder, about 80 tool calls |
| verify | `make check` through the gate |

## 1. What the source says

- Owner choice 1: at RESPAWN, a clean idle turn end in every interactive tab writes the handover
  (the charter where one is open, else the out-of-tree file) and starts a successor that orients
  and waits.
- Owner choice 2: a tab under `agentik harness session` switches on `/exit`; a plain `agy` tab
  gets the paste line.
- Slice 1 (respawn modes, the predecessor tag, the lineage in `meter.json`, `written_unspawned`)
  is already on main; this packet closes only what main still gets wrong against the answers.

## 2. Rulings

- R1: in interactive mode the paste line's `-i` prompt (stdout and the JSON `attach_command`) is
  exactly `build_handover_prompt("interactive", ...)`, the text already in the successor's meter
  `initial_prompt` and `initial-prompt.txt`. Unattended keeps its line with no `-i`.
- R2: with the conversation service unreachable, the interactive fallback is
  `cd <repo> && agy -i <orient-and-park prompt>`; unattended keeps `Read <path> and continue`.
  The meter keys, exit code 2 and the stderr line are unchanged; a later successful respawn
  still clears `fallback_command` and `handover_error`. `call_conversation_service` also turns
  `http.client.HTTPException` into `(None, error)`.
- R3: the context defaults gain `auto_handover_interactive: true`. A missing or `None` key reads
  as true, so a tab with no wrapper hands over; an explicit `false` is `(False, "opt-out")`. The
  PreInvocation RESPAWN notice is passive only under that explicit `false` and names it. The
  wrapper changes only the `/exit` text and the paste line, never whether Stop hands over.
- R4: version 0.4.0 by hand (no `stamp` target); one HANDOFF row after the highest.

## 3. Interfaces

- `_fallback_command(repo, mode, source_path, prompt)`: interactive takes the prompt, unattended
  the path.
- `evaluate_stop_handover` loses the `bare-interactive` reason.

Baseline measured at the pin: the two test files run 65 tests green; the paste line carries
`Read <path> and orient (3-line summary, wait for instruction).`; the fallback is always
`Read <path> and continue`; `evaluate_stop_handover` with an empty config and no wrapper returns
`(False, "bare-interactive")`; a `BadStatusLine` from `urlopen` escapes `call_conversation_service`.

## 4. Findings that name this row

- none

## 5. Forbidden reads

- live state under `~/.local/state`; files another builder holds (`agy_assets.py`, `cli.py`,
  `exec_run.py`, `sync.py`, `README.md`, `design/readme/`, `NICE_TO_HAVE.md`).

## 6. Report

The builder's record, one table of acceptance lines, the branch and head.
