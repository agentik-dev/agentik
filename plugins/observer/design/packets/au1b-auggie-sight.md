# Packet au1b-auggie-sight: Auggie sessions in the observer

The suite's row au1 (Auggie parity), part b: the observer finds Auggie sessions, shows them in every surface, and reads Auggie's usage file. Most of it landed in 0.9.2 (`oss-watch-and-auggie`); this packet closes the one gap measured at the pin, the Node launcher form of a live `auggie` process, and pins the rulings with `tests/test_auggie.py`. Version 0.10.2.

| item | value |
|---|---|
| from | the suite's row au1, part b; its design §2.1 (process and meter discovery, host badge and verdicts, optional quota row) |
| pin | this repo's `main` at 1360221; worktree `.claude/worktrees/au1b-auggie-sight`, branch `au1b-auggie-sight` |
| wall | writes only in the worktree; no test reads this machine's processes or the live state roots; no network; no relay verb; no push, no install; `DECISIONS.md`, `CLAUDE.md`, `HANDOFF.md`, `observer/guard.py` untouched |
| may touch | `observer/sources.py`, `observer/report.py`, `observer/watch.py`, `observer/__init__.py`; `tests/test_auggie.py` (new), `tests/test_cli.py` (the version lines); `pyproject.toml`; `plugin/.claude-plugin/plugin.json`; this packet; the sitting's page |
| acceptance | At the worktree's root, under `/usr/bin/python3`. A1 `tests/run.py tests.test_auggie.TestAuggieSources` OK, 4 tests; A2 `tests/run.py tests.test_auggie.TestAuggieSurfaces` OK, 3 tests; A3 `grep -c '0\.10\.2' observer/__init__.py pyproject.toml plugin/.claude-plugin/plugin.json` reads 1 in each; A4 `scripts/hygiene --require-private --commits main..HEAD` exits 0; A5 `git diff main..HEAD \| grep -c "$(printf '\342\200\224')"` (U+2014) reads 0. Baselines at 1360221: A1 3 of 3 red (the Node form is not found), A2 1 of 3 red (the same cause; the status table and the quota row are green at main), A3 0 in each, A5 0 |
| budget | about 60 tool calls, `claude-opus-5-5`; one commit per ruling |
| verify | `make check` through the gate; one review |

## 1. What the source says (quoted)
Design §2.1 item 1: "Classify live `auggie` CLI processes in `sources.processes()` (`row["auggie"] = True`, excluding `auggie --help`, `--version`, `login`, `logout`, `mcp`)". Item 2: "Add `"auggie"` to `report.HOST_STYLE` (`▲ auggie` in teal/emerald `\x1b[38;5;43m`, ASCII fallback `^ auggie`)". Item 3: "When `$XDG_STATE_HOME/agentik-harness/auggie-usage.json` exists, render an `auggie` row in `USAGE / QUOTA`".

## 2. Rulings
1. **R1, the sources.** `processes()` finds an `auggie` process in both forms: the bare program and `node [node flags] <path>/auggie <args>` (Auggie ships as a Node script, so `ps` shows the interpreter first); a script path under the package folder `@augmentcode/auggie/` counts too. The search skips node's own flags (`--flag`, `--flag=value`, bare `-x`) and ends at a node flag that takes the next word as its value (`-e`, `--eval`, `-p`, `--print`, `-r`, `--require`, `--import`, `--loader`, `-C`, `--conditions`): a value-taking flag before the script ends the search, so its value is never read as the script (review 1, F1). `nodejs` counts as `node`. The exclusions and the option parsing are the bare form's. The meter is the harness's document (`session_id`, `workspace`, `model`, `estimated_tokens`, `ceiling_tokens`, `mark`, `band`, `updated_at_epoch`), filed under its safe sid; the raw sid inside binds the process. An unbound pid is bound by its `lsof` cwd only under `allow_lsof`.
2. **R2, the surfaces.** At main since 0.9.2: the badge, the hosts line in `status` and `watch` when an Auggie session shows, `report`, `inspect`, and the quota row. Tests pin each, with colored output stripped equal to the NO_COLOR output.
3. **R3, the version.** 0.10.2 in `pyproject.toml`, `observer/__init__.py`, `plugin/.claude-plugin/plugin.json` and the two lines of `tests/test_cli.py`.

## 3. Interfaces (signatures, not prose)
`sources._node_auggie(words) -> list | None`; `sources.NODE_PROG`; `sources.NODE_VALUED_FLAGS`; `sources.AUGGIE_PACKAGE_PART`.

## 4. Findings that name this row
None open.

## 5. Forbidden reads
The live state roots; this machine's process list; other repos' state. Other agentik repos' source is read-only and allowed.

## 6. Report (capped)
The head sha; A1 to A5; the gate's job id; the choices made inside the rulings.
