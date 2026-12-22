# agentik-session

<img src="assets/icon.svg" alt="" width="56" align="left">

`session` is a Claude Code plugin. It gives each session a visible budget: a meter that tracks context and turns, a checkpoint at 80%, and a note of what is done and what is next.

Use it when a session runs long enough that it loses track of where it left off.

Install it from a terminal, then run the second line in a new Claude Code session:

```
claude plugin marketplace add agentik-dev/agentik-commons; claude plugin install session@agentik
/session:status
```

It needs Claude Code and the system's Python 3.9+, and it refuses Claude Code's Workflow tool. It needs no repository clone and no separate package: it works on its own.
This plugin is part of [agentik](https://github.com/agentik-dev), which covers the suite's other tools and how to leave it.

## Why it exists

Each session gets three things: a named profile, a budget with a stop point, and a written charter. Together they set what the session may spend and what happens when it runs out.

## Install

- The plugin ships its own code (`plugin/lib/claude_session/`) and runs it with `/usr/bin/python3`. Hooks never use PATH, so a session keeps the version it started with until it respawns.
- `/session:install-cli` installs the command-line tool a fresh Mac's relay band needs. It freezes the plugin's `lib/` under `~/.local/share/agentik-session/<hash>/` and writes `~/.local/bin/agentik-session`, which runs with `-I` under `/usr/bin/python3`. From a clone, run `make install`; a dirty tree exits with code 2.
- Then `agentik session doctor` checks the tool, the plugin and the hooks. It notes any optional sibling plugin that is missing, and lists the instruction files the repo's last session loaded; exit 2 names the failing check and the fix.
- To upgrade, run `claude plugin update session@agentik`. New sessions pick it up right away; sessions already running pick it up at their next respawn. A new session also moves a launcher forward.
- At run time, the tool uses only Python's standard library.

## Commands and skills

| command | example | what it does |
|---|---|---|
| `/session:status` | `/session:status --json` | this session's meter: context, turns, zone |
| `/session:profile` | `/session:profile builder` | list the profiles, or show the one resolved for this repo |
| `/session:set` | `/session:set posture ask` | change one setting for this session |
| `/session:checkpoint` | `/session:checkpoint -m "act 2 landed" --commit a.md` | a point ready for handoff; `--commit` takes only the named paths |
| `/session:doctor` | `/session:doctor` | check the setup |
| `/session:report` | `/session:report --since 2026-09-01` | the ledger, one row per ended session |
| `/session:gate` | `/session:gate --json` | the gate queue: running, queued, and the last five done |
| `/session:install-cli` | `/session:install-cli` | write the terminal's launcher |

Skills:

- The `session` skill covers profiles, session-only settings, the budget (the meter, the zones, CHECKPOINT and EXIT), the charter, and the priority and pacing rules.
- The `read` skill (`/session:read <file> [SPEC]`) reads a markdown record by sections, never as a whole, for example: `/session:read design/overhaul-r1.md '§5'`.
- The `unattended` skill (`/session:unattended [report]`) shows the newest run's status or report; it never starts a run.

CLI verbs (`agentik session --help`):

| verb | example |
|---|---|
| `start` | `agentik session start builder --max-turns 60` |
| `config` | `agentik session config show --resolved` |
| `doctor` | `agentik session doctor --json` |
| `profile` | `agentik session profile balanced` |
| `set` | `agentik session set tier.build haiku --save` |
| `checkpoint` | `agentik session checkpoint -m "tests green"` |
| `status` | `agentik session status` |
| `report` | `agentik session report --since 2026-09-01` |
| `charter` | `agentik session charter open "fix the tests"` |
| `budget` | `agentik session budget` |
| `rules` | `agentik session rules` |
| `run` | `agentik session run --chain loop -- --model 'opus[1m]' "/loop 30m check in"` |
| `gate` | `agentik session gate run . -- make check` |
| `reconcile` | `agentik session reconcile` |
| `unattended` | `agentik session unattended run . --until 06:30` |
| `akt` | `akt --dry-run`; `akt` is `run --`, used alone with `run.prompt` (it needs an agentik setup) |

Hooks (`plugin/hooks/hooks.json`) fire at these points: SessionStart; PreToolUse on every tool, which gates `Agent|Task`, denies `Workflow`, and refuses writes to files that the checkout's, a folder's or the user's gate list names (`*` matches one path segment; `agentik session guard` says what arms each guard and what each refused this session); PostToolUse; PostToolUseFailure; PostToolBatch; UserPromptSubmit; Stop; SessionEnd; and PreCompact, which blocks an automatic compaction (a sitting restarts instead; `starter` allows it) but never blocks a typed `/compact`.

## Profiles

Profiles live in `plugin/lib/claude_session/profiles.yaml`. The `defaults` profile carries every field; any other profile carries only the fields it changes. Each holds `tiers`: design fable, build opus, words, mend sonnet, lookup haiku. `start` exports build as `CLAUDE_CODE_SUBAGENT_MODEL`.

| profile | for |
|---|---|
| `starter` | the default: the meter is on; no charter, priority, pacing or respawn |
| `frontier` | everything runs on the seat, at full effort |
| `balanced` | Opus on the main thread, Sonnet on subagents |
| `local` | the main thread runs on the seat; subagents run locally via `agentik-agents local` |
| `local-only` | the main thread and subagents both run on the local model; posture `off` |
| `scratch` | a test project; posture `off`, no charter |
| `review` | read-only: Read, Glob, Grep; permission mode `plan` |
| `packets` | writes packets and designs, never builds |
| `builder` | what the relay spawns; posture `deny` |
| `orchestrator` | large, complex work: Fable 5.1 on its 1M window |
| `orchestrator-opus` | small and medium orchestrated work: Opus 5.5 on its 1M window |

- `agentik session start <profile>` launches Claude Code with that profile using flags, never `settings.json`. `--max-turns N` sets `CLAUDE_SESSION_MAX_TURNS`, which caps the turn ceiling. At a terminal on the seat lane, outside any session, `start` runs under the launcher the same way `run` does, so a RESPAWN close restarts the sitting with `run.prompt`, never the first prompt. With `--no-launcher`, or where no launcher can hold it, it sets `CLAUDE_SESSION_DEPTH` to the parent's depth plus one. A `start` nested in such a start exits 2 unless you pass `--nested`.
- `agentik session set <knob> <value>` changes only this session; a launch-time knob prints its in-session form, if it has one. `set tier.<role> <model>` and `set cap <model>` (each takes `--until`) hold the tiers. `--save` writes a tier to a layer file, and `posture` applies at once. `set fill <reset|opus> [--until <zoned time>]` is the owner's word alone: it gives an orchestrator a 1M main thread for this session, never past the week's reset. `run` carries it forward; `set fill off` ends it from any seat.
- A session's profile is its role. SessionStart reads the role from `CLAUDE_SESSION_PROFILE` (or `CLAUDE_SESSION_CONFIG`, set by `start`); failing that, from `session.profile` in `config.local.yaml`, then `config.yaml`, then the user's `defaults.profile`, and failing all of those, from `starter`. Naming `frontier` takes on the sitting discipline. A helper (`CLAUDE_SESSION_HELPER=1`) inherits the role but resolves as `builder`.
- The measured window (`context.window`) decides this. A model change moves the window, the ceilings and the context-percent figure at its next measurement. Before that first measurement, the `models:` table in `profiles.yaml` decides instead: fable and mythos get 1M, a bare `opus` gets 200k (or 1M as `opus[1m]`), and sonnet and haiku get 200k.
- The role decides the ceilings: the `ceilings` key applies on the 200k window, `ceilings_1m` on the 1M window. Every role gets 400 turns, plus 180000 context tokens on the 200k window or 400000 on the 1M window; `builder` keeps 180000 on both.
- Precedence order: a user or project layer's `ceilings` setting (for both windows) or `ceilings_1m` setting (for the 1M window) wins first, field by field. Then the role's own setting applies, then the shipped defaults, and the turn cap (`CLAUDE_SESSION_MAX_TURNS`) applies last.

To start an orchestrator session, quote `opus[1m]`, since zsh treats brackets as a glob pattern:

```sh
CLAUDE_SESSION_PROFILE=orchestrator claude --model fable
CLAUDE_SESSION_PROFILE=orchestrator-opus claude --model 'opus[1m]'
```

A repo that always orchestrates sets this in `.claude/agentik/config.local.yaml`: `session: {profile: orchestrator-opus}`.

House rules: by default, the plugin denies `Workflow` and denies a helper running above its session's model family. Setting `house_rules: off` under the user file's `defaults:` turns both off, except for a profile that states `house_rules: keep`, as the suite's six profiles do. `agentik session rules` reports which rule is in force.

## Budget

- After each tool call, PostToolUse reads the transcript's new lines, writes `meter.json` (each ceiling's used share), re-picks the window (favoring the engine's reported value first), and records `window_source` and `limits_source`.
- The zones are set by whichever ceiling's share is larger: clear from 0%, notice from 80%, wind-down from 90%, reserve from 92%, and exhausted at 100%.
- `CHECKPOINT: ...` fires at the profile's `checkpoint_at` threshold (80%), then again every tenth tool call after that: bring the charter current, commit, and run `agentik session checkpoint`. Under `agentik session run`, `ALL IN` past `burst.line` (50%) also triggers it, without making its own background call out.
- `EXIT: ...` fires at 100%: land the act in flight, then exit.
- A RESPAWN close is the sitting's last act, run by Bash: `agentik-session checkpoint --respawn --charter <file>` reads only the charter's `## Next act` section, which must open with `RESPAWN` (otherwise it exits 2 and writes nothing). It checkpoints, writes `sessions/<session_id>/respawn.json`, and then ends the turn. `--state <s>` hands the successor a checked state file. PostToolUse confirms the mark only for the main thread's own Bash calls.
- `respawn` (`cap: 40`, `floor: 600`, `settle: 60`) holds a chain's guards and layers, the same as any other session key.
- `agentik session run` is the respawn chain: each restart starts with the same `claude` arguments and a fresh `--session-id`. After a confirmed RESPAWN, once `settle` idle seconds pass with no helper open, it ends the sitting, waits 10 s, and starts the next one; it never compacts, resumes, or crash-restarts. The cap (restarts per 24 h), the floor (a sitting's least age), or a STOP file (`respawn/[<chain>/]STOP`) holds back a restart; `status` names which one applies. Every stop but a hangup prints a restart line. With no first prompt or `--model` given, it adds `run.prompt` (none without an agentik setup: `history/sittings/` in a git repo, or records) or `run.model` (`null` meaning the profile's own). `--profile NAME` names its profile. Under `starter`, a bare `run` points to `agentik session setup` and exits 2. An unsent prompt (`draft.json`) delays the end; a successor restores it.
- The spawn gate (a PreToolUse hook) behaves by posture: `off` stays silent; `signal` (the default) speaks but never blocks; `ask` asks first starting from wind-down; `deny` also refuses a spawn during the reserve.
- `agentik session status` prints the one-line meter. `report` reads the SessionEnd ledger, `<state>/ledger.jsonl`, with one row per ended session (if a session was resumed, its last row); `--chains` prints a chain's restart and stop lines. `report --hooks` prints only this plugin's hooks, per event: the count, p50, p95, and nonzero exits (from `hooks.jsonl`), then `claude_md_bytes`.

## Priority and pacing

- Two session keys apply: `session.priority` (S1 harm, S2 blocks the goal, S3 the build order, S4 everything else) and `session.pacing` (a wakeup happens on the act's last tool call; a pending helper is also a wake signal; a wait is reported as `WAITING <n>: <what>; <how to tell>; by <who>; est <zoned time|none>`, or `STALLED` when it sits at `waiting`; fill is off).
- SessionStart's line carries both priority and pacing in one block of at most 320 bytes; `agentik session rules` prints both in full, as resolved.
- Any configuration layer can override them, field by field; `set` cannot. A level's text is quoted because it contains ": ". No hook enforces either one.

## Sharing the resolved configuration

Layers apply lowest first: the shipped profiles; `~/.claude/agentik/profiles.yaml`; the repo's `.claude/agentik/config.yaml`, then `config.local.yaml` beside it (gitignored); the launch profile; the session's overlay; and the invocation.

SessionStart writes the result to `${XDG_STATE_HOME:-~/.local/state}/agentik-session/sessions/<session_id>/resolved.json`, shaped as `{"provider": {plugin, version, profile, resolved_at, inputs: [{path, sha256}]}, "<plugin>": {...}}`.

A dependent plugin takes `session_id` from hook stdin or from `$CLAUDE_CODE_SESSION_ID`. It accepts the file only when `provider.version` is in range, reads its own section, and never writes to it; with no file present, it runs on its own. `agentik session config show --resolved` prints this session's file.

The sibling plugins `decisions`, `respeak` and `relay` are optional: this plugin needs none of them and works with any version of each. `agentik session doctor` notes when one is missing, and what it would add.


## The charter

Each sitting has one file, `history/sittings/<date>-<n>.md` (the path set by the profile's `charter.dir`).

- `agentik session charter open "<goal>"` creates the charter file.
- `agentik session charter check <file>` exits 2, naming the failing part, or exits 1 on a red.
- `agentik session charter close --exit "<text>"` appends the meter's exit line.
- With `session.priority` turned on, `open` writes `- open by level: none yet` under Handover, which lists open items by level, highest first.
- `check` and `close` warn about a missing line, or about a `WAITING` entry that is malformed or stuck at `waiting`.

The charter has six parts, all under 4,096 bytes: a title; a table (goal, budget, pin, window, agents); `## Done-ness`; `## Handover`; `## While waiting` (either `- none`, or ready or owed lines; a wait next to an S1 to S3 item, or an owed line, counts as red); and `## Next act`.

## Reading records

- `scripts/record FILE --sections` lists a record's sections. `--section SPEC` prints the named ones: an index like `3`, a list like `3,5`, a range like `3-5`, or a heading prefix like `'§5'`.
- It exits 3 when it goes past `--max-bytes` (8192) without `--force`, naming the subsections you should ask for instead.

## The gate queue

Gates queue one per repo, under a load ceiling (RUNBOOK §5), and are cut off at `gate.wall`.

- `gate run <repo> [--lock PATH]... -- <command>` prints `queued <id>`, then prints `est <m> min` on stderr (the median of the key's last green runs; never under 3). An existing lock path, or a running gate's lock, holds the job back.
- It wakes on a background `gate wait <id>` call, or on the hook's line; successors re-arm `## Gates`. It exits 0 normally, 2 when there is no such id, or 1 on timeout. With `gate wait <id> --strict`, the exit code is the job's own: 124 for the wall, 125 for a dead runner, 126 for a lock that outlasted it. Results keep the `head`.
- `gate land` marks red a nested worktree, a branch behind main, or a bad merge file.

## The unattended loop

`agentik session unattended run <repo> [--rows a,b] [--until HH:MM] [--max-rows N] [--land PATH]` runs the rows in `relay/queue.yaml` in order, each as a `claude -p` builder in its own worktree, never alongside a relay run.

- After each turn, the packet's acceptance lines run in a fresh tree. A failing line resumes the session in a continuation that names it, up to two times; after that, the row is marked red `acceptance`. The builder's `--effort` comes from the row's `effort`, or else from the `builder` profile's, or else defaults to `high`.
- A `merge-on-green` row merges as one gate job, through `--land` or `<repo>/scripts/land`; any verdict in the log other than `ok` or `red <step>` counts as red `gate-unrun`.
- It exits 0 at the queue's end, or at `--until` or `--max-rows`; it exits 3 on a limit, an auth error, or the run's `stop` file. `status` and `report` read its ledger.

## Codex

A Codex chain uses `run --host codex`; its meter is documented in `CODEX.md`.

## Design of record

- `design/overhaul-r1.md` is this version's design.
- `design/conventions.md` holds the sibling plugins' shared conventions.
- `design/packets/` holds a packet per build row.
- A sitting's decisions live in its charter's `## Handover`.

## Tests

- `make test` runs the whole suite, using a fake `claude` on PATH, and spends no quota.
- To run one file: `.venv/bin/python -m pytest -q tests/<file>.py`. `tests/test_readme.py` checks this README.
- `make check` is the gate: it runs test, lint, doclint, hygiene, and validate (`claude plugin validate`), then checks README freshness using `design/readme/rendered.sha256` (`readme: stale` means exit 2).
- `make readme` renders this README from `design/readme/source.md` (using respeak in technical mode) and writes both sidecar lines. Edit the source file, never the README directly.

## Conventions shared with the sibling plugins

`session`, `decisions`, `respeak` and `relay` each work on their own, under shared conventions.

- `scripts/hygiene` (for public hygiene) and `scripts/doclint` (for docs) are byte-identical across the four repos.
- The README sidecar file, `design/readme/rendered.sha256`, holds two `shasum -a 256` lines.
- Sibling plugins are named by their plugin id only.

## Status

Status: version `v2.0.0-alpha.389`, rendered `2026-12-20`, `12002` tests in the suite.

## Credit

Two ideas come from [claude-nextsession](https://github.com/pcx-wave/claude-nextsession) by pcx-wave (MIT): the reset time from Claude Code's statusline `rate_limits` payload, and a working `claude --resume` line built from a headless run's JSON `session_id`. The implementation here is new.

## License

MIT
