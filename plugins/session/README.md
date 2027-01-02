# agentik-session

<img src="assets/icon.svg" alt="" width="56" align="left">

`session` is a Claude Code plugin. It gives each session a budget it can see: a meter for context and turns, a checkpoint at 80%, and a note of what is done and what is next.

Use it when a session runs long enough to lose its thread.

Install it in a terminal, then type the second line in a new Claude Code session:

```
claude plugin marketplace add agentik-dev/agentik; claude plugin install session@agentik
/session:status
```

It needs Claude Code and the system's Python 3.9+. It refuses Claude Code's Workflow tool. It needs no clone and no package: it works alone.
It is part of [agentik](https://github.com/agentik-dev): see the other tools, and how to leave.

## Why it exists

Each session gets a named profile, a budget with a stop, and a written charter. The charter says what the session may spend and what happens when it runs out.

## Install

- The plugin carries its own code (`plugin/lib/claude_session/`) and runs it under `/usr/bin/python3`. Hooks never use PATH, so a session keeps its version until it respawns.
- `/session:install-cli` gives the terminal the CLI a fresh Mac's relay band needs. It freezes the plugin's `lib/` under `~/.local/share/agentik-session/<hash>/` and writes `~/.local/bin/agentik-session`, which runs with `-I` under `/usr/bin/python3`. From a clone, run `make install`; a dirty tree exits 2.
- Then `agentik session doctor` checks the tool, the plugin and the hooks. It notes an absent optional sibling and lists the instruction files the repo's last session loaded. Exit 2 names the failing check and the remedy.
- To upgrade, run `claude plugin update session@agentik`. New sessions pick it up at once; live sessions pick it up at their respawn. A new session moves a launcher forward.
- At run time, the tool uses only Python's standard library.

## Commands and skills

| command | example | what it does |
|---|---|---|
| `/session:status` | `/session:status --json` | shows this session's meter: context, turns, and zone |
| `/session:profile` | `/session:profile builder` | lists the profiles, or the one resolved for this repo |
| `/session:set` | `/session:set posture ask` | changes one setting for this session |
| `/session:checkpoint` | `/session:checkpoint -m "act 2 landed" --commit a.md` | marks a point ready for handoff; `--commit` takes only the named paths |
| `/session:doctor` | `/session:doctor` | checks the setup |
| `/session:report` | `/session:report --since 2026-09-01` | shows the ledger, one row per ended session |
| `/session:gate` | `/session:gate --json` | shows the gate queue: running, queued, and the last five done |
| `/session:install-cli` | `/session:install-cli` | writes the terminal's launcher |

Skills:

- `session`: covers profiles, session-only settings, the budget (the meter, the zones, CHECKPOINT and EXIT), the charter, and the priority and pacing rules.
- `read` (`/session:read <file> [SPEC]`) reads a markdown record section by section, never the whole file. For example: `/session:read design/overhaul-r1.md '§5'`.
- `unattended` (`/session:unattended [report]`) shows the newest run's status or report. It never starts one.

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

Hooks (`plugin/hooks/hooks.json`) cover SessionStart; PreToolUse on every tool (it gates `Agent|Task`, denies `Workflow`, and refuses writes to files that the checkout's, a folder's or the user's gate list names, with `*` matching one path segment; `agentik session guard` says what arms each rule and what each rule refused); PostToolUse; PostToolUseFailure; PostToolBatch; UserPromptSubmit; Stop; SessionEnd; and PreCompact, which blocks an automatic compaction (a sitting restarts instead; `starter` allows it) but never blocks a typed `/compact`.

## Profiles

Profiles ship in `plugin/lib/claude_session/profiles.yaml`. `defaults` carries every field; a profile carries only what it changes. Each profile holds `tiers`: design fable, build opus, words, mend sonnet, lookup haiku. `start` exports build as `CLAUDE_CODE_SUBAGENT_MODEL`.

| profile | for |
|---|---|
| `starter` | the default: turns the meter on; no charter, priority, pacing or respawn |
| `frontier` | runs everything on the seat, at full effort |
| `balanced` | Opus as main thread, Sonnet as subagents |
| `local` | seat main thread, with local subagents via `agentik-agents local` |
| `local-only` | main thread and subagents both on the local model; posture `off` |
| `scratch` | for a test project; posture `off`, no charter |
| `review` | read-only, using Read, Glob and Grep; permission mode `plan` |
| `packets` | writes packets and designs, never builds |
| `builder` | what the relay spawns; posture `deny` |
| `orchestrator` | for large, complex work: Fable 5.1 on its 1M window |
| `orchestrator-opus` | for small and medium orchestrated work: Opus 5.5 on its 1M window |

- `agentik session start <profile>` launches Claude Code with that profile using flags, never `settings.json`. `--max-turns N` sets `CLAUDE_SESSION_MAX_TURNS`, a cap on the turn ceiling. At a terminal on the seat lane, outside any session, `start` runs under the launcher the same way `run` does, so a RESPAWN close restarts the sitting with `run.prompt`, never the first prompt. One `run` holds a checkout at a time: a second exits 2, a `start` there goes ahead with no launcher, and `security-review` takes no lock. With `--no-launcher`, or where no launcher can hold it, it sets `CLAUDE_SESSION_DEPTH` to the parent's depth plus one. A `start` nested inside such a start exits 2 without `--nested`.
- `agentik session set <knob> <value>` changes this session only. A launch-time knob prints its in-session form, if it has one. `set tier.<role> <model>` and `set cap <model>` (each with `--until`) hold the tiers. `--save` writes a tier to a layer file. `posture` applies at once. `set fill <reset|opus> [--until <zoned time>]` is the owner's word alone: it gives an orchestrator's 1M main thread this session, never past the week's reset; `run` hands it on. `set fill off` ends it from any seat.
- A session's profile is its role. SessionStart reads it from `CLAUDE_SESSION_PROFILE` (or `CLAUDE_SESSION_CONFIG`, set by `start`), else from `session.profile` in `config.local.yaml`, then `config.yaml`, then the user's `defaults.profile`, else `starter`. Naming `frontier` takes on the sitting discipline. A helper (`CLAUDE_SESSION_HELPER=1`) inherits the profile but resolves as `builder`.
- The measured window (`context.window`) decides this: a model change moves the window, the ceilings and the ctx % at its next measurement. Before the first measurement, the `models:` table in `profiles.yaml` sets it: fable and mythos get 1M; a bare `opus` gets 200k, or 1M as `opus[1m]`; sonnet and haiku get 200k.
- The role decides the ceilings: `ceilings` applies on 200k, `ceilings_1m` on 1M. Every role gets 400 turns and 180000 context tokens on 200k, or 400000 on 1M; `builder` keeps 180000 on both.
- Precedence: a user or project layer's `ceilings` (both windows) or `ceilings_1m` (1M) wins first, field by field. Then the role's settings apply, then the shipped defaults, then the turn cap (`CLAUDE_SESSION_MAX_TURNS`) last.

An orchestrator session (quote `opus[1m]`, since zsh treats brackets as a glob):

```sh
CLAUDE_SESSION_PROFILE=orchestrator claude --model fable
CLAUDE_SESSION_PROFILE=orchestrator-opus claude --model 'opus[1m]'
```

A repo that always orchestrates names it in `.claude/agentik/config.local.yaml`: `session: {profile: orchestrator-opus}`.

House rules: by default, the plugin denies `Workflow` and denies a helper that runs above its session's model family. `house_rules: off` under the user file's `defaults:` turns both off, except under a profile that states `house_rules: keep`, as the suite's six profiles do. `agentik session rules` shows which rule holds. With `helpers.fable: review` set in the user file's `defaults:` or in a profile (a repository's file cannot set it), a session below Fable may start Fable reviewers: agent types with no Edit, no helpers of their own, and no `memory:` or `mcpServers:` key. It may start at most `helpers.fable_max` (2) in a session, or in a day for a whole chain.

## Budget

- After each tool call, PostToolUse reads the transcript's new lines, writes `meter.json` (each ceiling's used share), re-picks the window (the engine's choice first), and records `window_source` and `limits_source`.
- Zones are set by the larger share: clear from 0%, notice at 80%, wind-down at 90%, reserve at 92%, exhausted at 100%.
- `CHECKPOINT: ...` fires at the profile's `checkpoint_at` (80%), then every tenth tool call: bring the charter current, commit, and run `agentik session checkpoint`. Under `agentik session run`, `ALL IN` past `burst.line` (50%; a layer may spell it `burst.threshold` instead, one spelling per layer, and the resolved key stays `burst.line`) brings it too, with no background call of its own going out.
- `EXIT: ...` fires at 100%: land the act in flight, then exit.
- A RESPAWN close is the sitting's last act, run by Bash: `agentik-session checkpoint --respawn --charter <file>` reads only its `## Next act` section, which must open on `RESPAWN` (otherwise it exits 2 and writes nothing). It checkpoints, writes `sessions/<session_id>/respawn.json`, then ends the turn. Claude Code optionally hands off a checked file with `--state <s>`. See `agentik session checkpoint --help` for an example. Codex omits this flag. PostToolUse confirms the mark only for the main thread's own Bash.
- `respawn` (`cap: 40`, `floor: 600`, `settle: 60`) holds a chain's guards and layers, like any other session key.
- Codex and agy [session styles](RUNBOOK.md#session-styles) use `--style`.
- `run --harness` (alias `--host`) takes `claude` (default), `codex`, `agy` or `auggie`. Native args follow `--`.
- Claude Code gets a new `--session-id` after confirmed RESPAWN, idle `settle` and 10 s. Cap, floor and `respawn/[<chain>/]STOP` guard restarts. `--profile NAME` sets `run.model` and `run.prompt` defaults. `draft.json` delays exit for recovery.
- `agentik session run --harness agy` and `agentik session run --harness auggie` start on `run.prompt`, unless you give a prompt or resume a conversation, and use Harness and hooks for idle handoff. With `wake.auggie: on` (off by default), a waiting line reopens an idle Auggie session in the same conversation. `--cap` limits daily switches. `--settle` sets quiet seconds.
- The spawn gate (a PreToolUse hook) acts by posture: `off` stays silent; `signal` (the default) speaks but never blocks; `ask` asks first from wind-down onward; `deny` also refuses a spawn in the reserve zone.
- `agentik session status` prints the one-line meter. `report` reads the SessionEnd ledger, `<state>/ledger.jsonl`, with a row per ended session (if resumed, its last row). `--chains` prints a chain's restart and stop lines. `report --hooks` prints only this plugin's hooks, per event: count, p50, p95, and nonzero exits (`hooks.jsonl`), then `claude_md_bytes`.

## Priority and pacing

- Two session keys exist: `session.priority` (S1 harm, S2 blocks the goal, S3 the build order, S4 the rest) and `session.pacing` (the wakeup rides the act's last tool call; a pending helper is the wake; a wait is stated as `WAITING <n>: <what>; <how to tell>; by <who>; est <zoned time|none>`, or `STALLED` at `waiting`; fill off).
- SessionStart's line carries both in one block of at most 320 bytes. `agentik session rules` prints both in full, as resolved.
- Any layer overrides them, field by field; `set` does not. A level's text is quoted, since it holds ": ". No hook enforces either.

## Sharing the resolved configuration

Layers apply lowest first: the shipped profiles; `~/.claude/agentik/profiles.yaml`; the repo's `.claude/agentik/config.yaml`, then `config.local.yaml` beside it (gitignored); the launch profile; the session's overlay; and the invocation.

SessionStart writes the result to `${XDG_STATE_HOME:-~/.local/state}/agentik-session/sessions/<session_id>/resolved.json`, shaped like `{"provider": {plugin, version, profile, resolved_at, inputs: [{path, sha256}]}, "<plugin>": {...}}`.

A dependent plugin takes `session_id` from hook stdin or `$CLAUDE_CODE_SESSION_ID`. It accepts the file only when `provider.version` is in range, reads its own section, and never writes it; with no file, it runs alone. `agentik session config show --resolved` prints this session's file.

The sibling plugins `decisions`, `respeak` and `relay` are optional. This plugin needs none of them and works with any version of each. `agentik session doctor` notes an absent one and what it would add.

## The charter

There is one file per sitting, `history/sittings/<date>-<n>.md` (the profile's `charter.dir`).

- `agentik session charter open "<goal>"` writes the charter.
- `agentik session charter check <file>` exits 2, naming the failing part, or exits 1 on a red result.
- `agentik session charter close --exit "<text>"` appends the meter's exit line.
- With `session.priority` on, `open` writes `- open by level: none yet` under Handover, listing open items by level, highest first.
- `check` and `close` warn on a missing line, or on a `WAITING` line that is misshapen or stuck at `waiting`.

It has six parts, under 4,096 bytes: a title; a table (goal, budget, pin, window, agents); `## Done-ness`; `## Handover`; `## While waiting` (either `- none`, or ready/owed lines; a wait beside an S1 to S3 item, or an owed line, is red); and `## Next act`.

## Reading records

- `scripts/record FILE --sections` lists a record's sections. `--section SPEC` prints the named ones: an index like `3`, a list like `3,5`, a range like `3-5`, or a heading prefix like `'§5'`.
- It exits 3 past `--max-bytes` (8192) without `--force`, naming the subsections to ask for instead.

## The gate queue

Gates queue one per repo. See RUNBOOK §5 for `gate.load_ceiling`, `gate.load_hold_max` and the timeout `gate.wall`.

- `gate run <repo> [--lock PATH]... -- <command>` prints `queued <id>`, then prints `est <m> min` on stderr (the median of the key's last green runs; none under 3). An existing lock path, or a running gate's own lock, holds it back.
- Wake on a background `gate wait <id>` or on the hook's line; successors re-arm `## Gates`. It exits 0 normally, 2 for no such id, or 1 on timeout. `gate wait <id> --strict` reports the job's own exit: 124 for the wall, 125 for a dead runner, 126 for a lock past it. Results keep `head`.
- `gate land` marks red a nested worktree, a branch behind main, or a bad merge file.

## The unattended loop

`agentik session unattended run <repo> [--rows a,b] [--until HH:MM] [--max-rows N] [--land PATH]` runs `relay/queue.yaml`'s rows in order, each as a `claude -p` builder in its own worktree, never alongside a relay run.

- After each turn, the packet's acceptance lines run in a fresh tree. A failing line resumes the session in a continuation that names it, two at most; then the row is red `acceptance`. The builder's `--effort` is the row's `effort`, else the `builder` profile's, else `high`.
- A `merge-on-green` row lands as one gate job, through `--land` or `<repo>/scripts/land`. A verdict other than the log's `ok` or `red <step>` reads as red `gate-unrun`.
- It exits 0 at the queue's end, at `--until`, or at `--max-rows`; it exits 3 on a limit, an auth error, or the run's `stop` file. `status` and `report` read its ledger.

## Codex

See `CODEX.md` for `run --harness codex`, the meter, the start prompt, messages and readiness diagnostics.

## Design of record

- `design/overhaul-r1.md` holds this version's design.
- `design/conventions.md` holds the sibling plugins' shared conventions.
- `design/packets/` holds a packet per build row.
- A sitting's decisions live in its charter's `## Handover` section.

## Tests

- `make test` runs the whole suite, with a fake `claude` on PATH, spending no quota.
- To run one file: `.venv/bin/python -m pytest -q tests/<file>.py`. `tests/test_readme.py` checks this README.
- `make check` is the gate: it runs test, lint, doclint, hygiene, and validate (`claude plugin validate`), then checks README freshness against `design/readme/rendered.sha256` (`readme: stale` exits 2).
- `make readme` renders this README from `design/readme/source.md` (using respeak, technical mode) and writes both sidecar lines. Edit the source, never the README directly.

## Conventions shared with the sibling plugins

`session`, `decisions`, `respeak` and `relay` each work alone, under these shared conventions.

- `scripts/hygiene` (public hygiene) and `scripts/doclint` (docs) stay byte-identical across the four repos.
- Siblings are named only by their plugin id.

## Status

Status: version `v2.0.0-alpha.434`, rendered `2026-12-26`, `16352` tests in the suite.

## Credit

Two ideas come from [claude-nextsession](https://github.com/pcx-wave/claude-nextsession) by pcx-wave (MIT): the reset time from Claude Code's statusline `rate_limits` payload, and a working `claude --resume` line from a headless run's JSON `session_id`. The implementation here is new.

## License

MIT
