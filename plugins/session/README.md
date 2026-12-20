# agentik-session

<img src="assets/icon.svg" alt="" width="56" align="left">

`session` is a Claude Code plugin that gives each session a visible budget: a meter over context and turns, a checkpoint at 80%, and a note of what is done and what is next.

Use it when a session runs long enough to lose its thread.

Install it in a terminal, then type the second line in a new Claude Code session:

```
claude plugin marketplace add agentik-dev/agentik-commons; claude plugin install session@agentik
/session:status
```

It needs Claude Code and the system's Python 3.9+, and it refuses Claude Code's Workflow tool. No clone, no package: it works alone.
Part of [agentik](https://github.com/agentik-dev): the other tools, and how to leave.

## Why it exists

Each session gets a named profile, a budget with a stop, and a written charter: what it may spend, and what happens when it runs out.

## Install

- The plugin carries its own code (`plugin/lib/claude_session/`) and runs it under `/usr/bin/python3`. Hooks never use PATH, so a session keeps its version until it respawns.
- `/session:install-cli` gives the terminal the CLI a fresh Mac's relay band needs: it freezes the plugin's `lib/` under `~/.local/share/agentik-session/<hash>/` and writes `~/.local/bin/agentik-session`, which runs with `-I` under `/usr/bin/python3`. From a clone, run `make install`; a dirty tree exits 2.
- Then `agentik session doctor` checks the tool, the plugin, and the hooks, notes an absent optional sibling, and lists the instruction files the repo's last session loaded. Exit 2 names the failing check and the remedy.
- Upgrade with `claude plugin update session@agentik`: new sessions pick it up, live ones at their respawn, and a new session moves a launcher forward.
- At run time, the tool is stdlib Python only.

## Commands and skills

Each command wraps one CLI verb.

| command | example | what it does |
|---|---|---|
| `/session:status` | `/session:status --json` | this session's meter: context, turns, and zone |
| `/session:profile` | `/session:profile builder` | list the profiles, or one resolved for this repo |
| `/session:set` | `/session:set posture ask` | change one setting for this session |
| `/session:checkpoint` | `/session:checkpoint -m "act 2 landed" --commit a.md` | a handoff-ready point; `--commit` takes only the named paths |
| `/session:doctor` | `/session:doctor` | check the setup |
| `/session:report` | `/session:report --since 2026-09-01` | the ledger, one row per ended session |
| `/session:gate` | `/session:gate --json` | the gate queue: running, queued, and the last five done |
| `/session:install-cli` | `/session:install-cli` | write the terminal's launcher |

Skills:

- `session`: profiles, session-only settings, the budget (the meter, the zones, CHECKPOINT and EXIT), the charter, the priority and pacing rules.
- `read` (`/session:read <file> [SPEC]`) reads a markdown record by sections, never whole: `/session:read design/overhaul-r1.md '§5'`.
- `unattended` (`/session:unattended [report]`): the newest run's status or report; it never starts one.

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
| `run --host codex` | `agentik session run --host codex --profile frontier -- -m <model>` |
| `codex-statusline` | a Codex status line provider (see [Codex](#codex)) |
| `gate` | `agentik session gate run . -- make check` |
| `reconcile` | `agentik session reconcile` |
| `unattended` | `agentik session unattended run . --until 06:30` |
| `akt` | `akt --dry-run`; `akt` is `run --`, alone with `run.prompt` (needs an agentik setup) |

Hooks (`plugin/hooks/hooks.json`) include SessionStart; PreToolUse on every tool, which gates `Agent|Task`, denies `Workflow`, refuses writes to files that the checkout's, a folder's, or the user's gate list names, with `*` matching one path segment (`agentik session guard` says which guards hold, what arms each, and what each refused this session); PostToolUse; PostToolUseFailure; PostToolBatch; UserPromptSubmit; Stop; SessionEnd; and PreCompact, which blocks an automatic compaction (a sitting restarts instead; `starter` allows it) but never a typed `/compact`.

## Profiles

Profiles ship in `plugin/lib/claude_session/profiles.yaml`: `defaults` carries every field, a profile only what it changes. Each holds `tiers`: design fable, build opus, words, mend sonnet, lookup haiku; `start` exports build as `CLAUDE_CODE_SUBAGENT_MODEL`.

| profile | for |
|---|---|
| `starter` | the default: the meter on; no charter, priority, pacing or respawn |
| `frontier` | everything on the seat, full effort |
| `balanced` | Opus main thread, Sonnet subagents |
| `local` | seat main thread, local subagents via `agentik-agents local` |
| `local-only` | main thread and subagents on the local model; posture `off` |
| `scratch` | a test project; posture `off`, no charter |
| `review` | read-only: Read, Glob, Grep; permission mode `plan` |
| `packets` | writes packets and designs, never builds |
| `builder` | what the relay spawns; posture `deny` |
| `orchestrator` | large, complex work: Fable 5.1 on its 1M window |
| `orchestrator-opus` | small and medium orchestrated work: Opus 5.5 on its 1M window |

- `agentik session start <profile>` launches Claude Code with that profile by flags, never `settings.json`. `--max-turns N` sets `CLAUDE_SESSION_MAX_TURNS`, a cap on the turn ceiling; at a terminal on the seat lane, outside any session, `start` runs under the launcher as `run` does, so a RESPAWN close restarts the sitting with `run.prompt`, never the first prompt; with `--no-launcher`, or where no launcher can hold it, it sets `CLAUDE_SESSION_DEPTH` to the parent's depth plus one; a `start` nested in such a start exits 2 without `--nested`.
- `agentik session set <knob> <value>` changes this session only; a launch-time knob prints its in-session form, if any. `set tier.<role> <model>` and `set cap <model>` (each `--until`) hold the tiers; `--save` writes a tier to a layer file; `posture` applies at once. `set fill <reset|opus> [--until <zoned time>]`, the owner's word alone: an orchestrator's 1M main thread this session, never past the week's reset; `run` hands it on; `set fill off` ends it from any seat.
- A session's profile is its role; SessionStart reads it from `CLAUDE_SESSION_PROFILE` (or `CLAUDE_SESSION_CONFIG`, set by `start`), else `session.profile` in `config.local.yaml`, then `config.yaml`, then the user's `defaults.profile`, else `starter`; naming `frontier` takes up the sitting discipline. A helper (`CLAUDE_SESSION_HELPER=1`) inherits it but resolves as `builder`.
- The measured window (`context.window`) decides: a model change moves window, ceilings and ctx % at its next measure. Before the first, `profiles.yaml`'s `models:` table does: fable and mythos 1M; a bare `opus` 200k, or 1M as `opus[1m]`; sonnet and haiku 200k.
- The role decides the ceilings: `ceilings` on 200k, `ceilings_1m` on 1M. Every role gets 400 turns and 180000 context tokens on 200k, 400000 on 1M; `builder` keeps 180000 on both.
- Precedence: a user or project layer's `ceilings` (both windows) or `ceilings_1m` (1M) wins, field by field; then the role's; then the shipped defaults; the turn cap (`CLAUDE_SESSION_MAX_TURNS`) last.

An orchestrator session (quote `opus[1m]`: zsh globs brackets):

```sh
CLAUDE_SESSION_PROFILE=orchestrator claude --model fable
CLAUDE_SESSION_PROFILE=orchestrator-opus claude --model 'opus[1m]'
```

A repo that always orchestrates names it in `.claude/agentik/config.local.yaml`: `session: {profile: orchestrator-opus}`.

House rules: by default the plugin denies `Workflow` and a helper above its session's model family. `house_rules: off` under the user file's `defaults:` turns both off, except under a profile stating `house_rules: keep`, as the suite's six do. `agentik session rules` says which holds.

## Budget

- After each tool PostToolUse reads the transcript's new lines, writes `meter.json` (each ceiling's used share), re-picks the window (engine's first) and records `window_source` and `limits_source`.
- Zones, by the larger share: clear from 0%, notice 80%, wind-down 90%, reserve 92%, exhausted 100%.
- `CHECKPOINT: ...` at the profile's `checkpoint_at` (80%), then every tenth tool: bring the charter current, commit, run `agentik session checkpoint`. Under `agentik session run`, `ALL IN` past `burst.line` (50%) brings it too, with no background call of its own out.
- `EXIT: ...`, at 100%: land the act in flight, exit.
- A RESPAWN close is the sitting's last act, by Bash: `agentik-session checkpoint --respawn --charter <file>` reads only its `## Next act`, which must open on `RESPAWN` (else exit 2, no write), checkpoints and writes `sessions/<session_id>/respawn.json`; then end the turn; `--state <s>` hands the successor a checked state file. PostToolUse confirms the mark only for the main thread's own Bash.
- `respawn` (`cap: 40`, `floor: 600`, `settle: 60`) holds a chain's guards and layers like any session key.
- `agentik session run` is the respawn chain: each start, the same `claude` arguments and a fresh `--session-id`. After a confirmed RESPAWN, `settle` idle seconds with no helper open, it ends the sitting, waits 10 s, starts the next; never a compaction, resume or crash restart. The cap (restarts per 24 h), floor (a sitting's least age) or a STOP file (`respawn/[<chain>/]STOP`) holds a restart; `status` names it. Each stop but a hangup prints a restart line. With no first prompt or `--model`, it adds `run.prompt` (none without an agentik setup: `history/sittings/` in a git repo or records) or `run.model` (`null`: the profile's). `--profile NAME` names its profile. Under `starter` a bare `run` points to `agentik session setup`, exit 2. An unsent prompt (`draft.json`) holds the end; a successor restores it.
- The spawn gate (PreToolUse hook), by posture: `off` is silent; `signal` (default) speaks, never blocks; `ask` asks first from wind-down on; `deny` also refuses a spawn in the reserve.
- `agentik session status` prints the one-line meter. `report` reads the SessionEnd ledger, `<state>/ledger.jsonl`, a row per ended session (if resumed, its last); `--chains` prints a chain's restart and stop lines. `report --hooks` prints only this plugin's hooks, per event: count, p50, p95, nonzero exits (`hooks.jsonl`), then `claude_md_bytes`.

## Priority and pacing

- Two session keys exist: `session.priority` (S1 harm, S2 blocks the goal, S3 the build order, S4 the rest) and `session.pacing` (the wakeup rides the act's last tool call; a pending helper counts as the wake; a wait is said as `WAITING <n>: <what>; <how to tell>; by <who>; est <zoned time|none>`, `STALLED` at `waiting`; fill off).
- SessionStart's line carries both in one block of at most 320 bytes; `agentik session rules` prints both whole, as resolved.
- Any layer overrides them, field by field; `set` does not. A level's text is quoted, since it holds ": ". No hook enforces either.

## Sharing the resolved configuration

The layers apply lowest first: the shipped profiles; `~/.claude/agentik/profiles.yaml`; the repo's `.claude/agentik/config.yaml`, then `config.local.yaml` beside it (gitignored); the launch profile; the session's overlay; and the invocation.

SessionStart writes the result to `${XDG_STATE_HOME:-~/.local/state}/agentik-session/sessions/<session_id>/resolved.json`, shaped `{"provider": {plugin, version, profile, resolved_at, inputs: [{path, sha256}]}, "<plugin>": {...}}`.

A dependent plugin reads `session_id` from hook stdin or `$CLAUDE_CODE_SESSION_ID`, accepts the file only when `provider.version` is in range, reads its own section, never writes it, and runs alone when no file exists. `agentik session config show --resolved` prints this session's file.

The sibling plugins `decisions`, `respeak` and `relay` are optional: this plugin needs none and takes any version of each. `agentik session doctor` notes an absent one and what it adds.

## The charter

Each sitting gets one file, `history/sittings/<date>-<n>.md` (the profile's `charter.dir`).

- `agentik session charter open "<goal>"` writes it.
- `agentik session charter check <file>` exits 2 naming the failing part, 1 on the red.
- `agentik session charter close --exit "<text>"` appends the meter's exit line.
- With `session.priority` on, `open` writes `- open by level: none yet` under Handover: open items by level, highest first.
- `check` and `close` warn on a missing line, or a `WAITING` misshapen or at `waiting`.

Six parts, under 4,096 bytes: title; table (goal, budget, pin, window, agents); `## Done-ness`; `## Handover`; `## While waiting`, `- none` or ready/owed lines (a wait beside an S1 to S3 or owed line is red); `## Next act`.

## Reading records

- `scripts/record FILE --sections` lists a record's sections; `--section SPEC` prints the named ones: an index `3`, a list `3,5`, a range `3-5`, or a heading prefix `'§5'`.
- Exit 3 past `--max-bytes` (8192) without `--force`, naming the subsections to ask for.

## The gate queue

Gates queue: one per repo under a load ceiling (RUNBOOK §5), cut at `gate.wall`.

- `gate run <repo> [--lock PATH]... -- <command>` prints `queued <id>`, then `est <m> min` on stderr (the key's last 3 to 5 greens' median; none under 3); an existing lock path, or a running gate's, holds it.
- Wake on a background `gate wait <id>` or the hook's line; successors re-arm `## Gates`. It exits 0, 2 no such id, 1 timeout; `gate wait <id> --strict`, the job's: 124 the wall, 125 a dead runner, 126 a lock past it. Results keep `head`.
- `gate land` reds a nested worktree, a branch behind main or a bad merge file.

## The unattended loop

`agentik session unattended run <repo> [--rows a,b] [--until HH:MM] [--max-rows N] [--land PATH]` runs `relay/queue.yaml`'s rows in order, a `claude -p` builder each in its worktree, never beside a relay run.

- After each turn the packet's acceptance lines run in a fresh tree; a failing line resumes the session in a continuation that names it, two at most, then the row is red `acceptance`. The builder's `--effort` is the row's `effort`, else the `builder` profile's, else `high`.
- A `merge-on-green` row lands as one gate job through `--land` or `<repo>/scripts/land`; a verdict other than the log's `ok` or `red <step>` reads red `gate-unrun`.
- Exit 0 at the queue's end, `--until` or `--max-rows`; 3 on a limit, an auth error or the run's `stop` file; `status` and `report` read its ledger.

## Codex

`agentik session run --host codex [--profile P] [-- <codex options>]` runs a Codex sitting
that restarts from its charter, as `run` does for Claude Code. Run it at a terminal, from a
folder with `history/sittings/`; `-n` prints the first start's command. Each start runs
`codex <your options> -- <the start prompt>`: the profile's `run.prompt`, then the rule to
run `agentik session status --host codex` after each act. The launcher reads the record
Codex writes under `$CODEX_HOME/sessions/` (the one its start made, by start time and
folder) and changes nothing of Codex. When the newest charter's Next act opens `RESPAWN`,
written after that start, and the turn has ended and stood `settle` seconds, past `floor`
and under `cap`, it interrupts that Codex (TERM, then KILL, if it does not end) and starts a
fresh one. Before each start, and in its stop line, it prints the band: the project, the
model, and Codex's 5-hour and weekly use with their resets (`unknown` until a record holds
them). Its lock and saved start are under `respawn-codex/<name>/` in the state folder, apart
from a Claude Code chain's.

`agentik session status --host codex` (the default inside Codex, where `CODEX_THREAD_ID` is
set) prints the band, the context's percent of the record's window and its zone, a
`CHECKPOINT` line past the profile's `checkpoint_at`, and an `EXIT` line past 90%.

You end the chain by quitting Codex, or with a stop file (`touch
<state>/respawn-codex/<name>/STOP`, or `<state>/respawn/STOP` for every chain): it then ends
when Codex does. A crash, an unreadable record, or a record it cannot tell apart from
another Codex of the same folder ends the chain with the reason.

Not yet for Codex: no guards by hook (the edit gate, the sweep and spawn rules do not hold
inside Codex), no observer sight, and no helpers or model routing.

**The band in Codex's own footer.** The suite writes no Codex configuration. Codex 0.178.0
and later can show it two ways; add one to `~/.codex/config.toml`:

```toml
# 1. Codex's built-in items: the project, the model, the context, the 5-hour and weekly use.
[tui]
status_line = ["project-name", "model-with-reasoning", "context-used", "five-hour-limit", "weekly-limit"]
```

```toml
# 2. The suite's provider, one line: <project> · <model> · ctx <n>% · 5h <n>% · week <n>% (resets <day time>).
[mcp_servers.agentik-band]
command = "agentik"
args = ["session", "codex-statusline"]
```

For the second, open `/statusline` in Codex, choose **Choose a status line provider**, and
pick **agentik band**. Codex takes a provider only as a stdio MCP server; a command as a
status line source does not exist.

## Design of record

- `design/overhaul-r1.md`: this version's design.
- `design/conventions.md`: the sibling plugins' shared conventions.
- `design/packets/`: a packet per build row.
- A sitting's decisions: its charter's `## Handover`.

## Tests

- `make test`: the whole suite, a fake `claude` on PATH, no quota spent.
- One file: `.venv/bin/python -m pytest -q tests/<file>.py`; `tests/test_readme.py` checks this README.
- `make check` is the gate: test, lint, doclint, hygiene, validate (`claude plugin validate`), then README freshness by `design/readme/rendered.sha256` (`readme: stale` is exit 2).
- `make readme` renders this README from `design/readme/source.md` (respeak, technical mode) and writes both sidecar lines; edit the source, never the README.

## Conventions shared with the sibling plugins

`session`, `decisions`, `respeak` and `relay` each work alone, under shared conventions.

- `scripts/hygiene` (public hygiene) and `scripts/doclint` (docs) are byte-identical in the four repos.
- The README sidecar: `design/readme/rendered.sha256`, two `shasum -a 256` lines.
- Siblings are named by plugin id only.

## Status

Status: version `v2.0.0-alpha.381`, rendered `2026-12-04`, `11773` tests in the suite.

## Credit

Two ideas come from [claude-nextsession](https://github.com/pcx-wave/claude-nextsession) by pcx-wave (MIT): the reset time from Claude Code's statusline `rate_limits` payload, and a working `claude --resume` line from a headless run's JSON `session_id`. The implementation itself is new.

## License

MIT
